// assess — "done" needs evidence. Runs a list of requirements against a site in a real browser, records what was
// actually there for each one (DOM facts with ok true/false, screenshots), and leaves the judging of anything that
// needs eyes to a DIFFERENT session. Design from NVIDIA NOCA's assessor (Apache-2.0; design only, no code copied).
//
//   organism browser assess SPEC.json --base URL --out DIR [--width 1440,390] [--theme light,dark] [--timeout MS]
//   organism browser assess-brief DIR [--look]
//
// SPEC = {"task": "...", "base"?: URL, "requirements": [{"id", "says", "how": "dom"|"visual"|"both", "page": "/path",
//         "steps"?: [flow steps], "expect"?: [DOM facts], "look_at"?: target, "full_page"?: true}]}
// DOM facts (target = "css" or {role,name} / {label} / {placeholder} / {text} / {selector}, as in flow steps):
//   {"visible": T}  {"hidden": T}  {"enabled": T}  {"disabled": T}
//   {"text": T, "equals"|"contains"|"matches": "..."}     {"attribute": T, "name": "href", "equals"|"contains"|"matches"?: "..."}
//   {"count": T, "equals"|"min"|"max": N}   {"url": "regex on path+query"}   {"title": "regex"}
//   {"request": {"url": "regex", "method"?, "body_has"?, "body_equals"?, "status"?}}  (a request the page sent; armed
//                before the page opens, so it may be sent on load or by a step)
// Every requirement runs in a fresh tab at every width x theme. Each fact goes in as dom (or request) evidence with
// ok yes/no and what was observed; visual/both requirements also get a screenshot (look_at = element crop, else the
// viewport). Evidence enters ONLY through core/runtime/assess.py (`organism assess add`), which stamps the session.
// Steps may not leave the base origin: an absolute goto elsewhere is refused before the run, and a navigation that
// leaves it during the run is blocked and fails the requirement. Writes DIR/requirements.json + evidence (core),
// DIR/spec.json and DIR/ASSESS.md. Exit 0 every machine check passed, 1 a check failed, 2 usage, 5 no Chromium.
// assess-brief prints the checker's task (what to look at, evidence files, verdict shape, next commands); --look asks
// `organism app look` about each screenshot and records the answers as context (DIR/look_notes.json), never a verdict.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import crypto from "node:crypto";
import { parseArgs, viewports, themes, withBrowser, readJson, writeJson, nowIso, usageError, navTimeout, MODULE_DIR } from "./common.mjs";
import { runSteps, validateSteps, checkWatchers, locate, redactUrl } from "./steps.mjs";

const KIT = path.resolve(MODULE_DIR, "..", "..");
const ASSESS_PY = path.join(KIT, "core", "runtime", "assess.py");
const HOW = ["dom", "visual", "both"];
const ID = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;
const SUBJECTS = ["visible", "hidden", "enabled", "disabled", "text", "attribute", "count", "url", "title", "request"];

// ---------- the core (assess.py) ----------
function core(args) {
  const py = process.env.ASSESS_PYTHON || "python3";
  const r = spawnSync(py, ["-B", ASSESS_PY, ...args], { encoding: "utf8", timeout: 120000 });
  if (r.error) throw new Error(`cannot run ${py} ${ASSESS_PY}: ${r.error.message}`);
  return { code: r.status, out: r.stdout || "", err: (r.stderr || "").trim() };
}
function coreOk(args) {
  const r = core(args);
  if (r.code !== 0) throw new Error(r.err || `assess.py ${args[0]} exited ${r.code}`);
  try { return JSON.parse(r.out); } catch { return r.out; }
}

// ---------- spec ----------
const isAbs = (u) => /^[a-z][a-z0-9+.-]*:/i.test(u);
const originOf = (u) => { try { return new URL(u).origin; } catch { return null; } };

export function loadSpec(file, base) {
  const s = readJson(file, "assess spec");
  if (!s || typeof s !== "object" || !Array.isArray(s.requirements) || !s.requirements.length) usageError(`${file}: needs a non-empty "requirements" list`);
  if (typeof s.task !== "string" || !s.task.trim()) usageError(`${file}: needs "task" (what the work was meant to do)`);
  const origin = originOf(base);
  const seen = new Set();
  s.requirements.forEach((r, i) => {
    const w = `${file} requirements[${i}]`;
    if (!r || typeof r !== "object") usageError(`${w}: must be an object`);
    if (typeof r.id !== "string" || !ID.test(r.id)) usageError(`${w}: "id" is letters, digits, '.', '_' or '-' (max 64)`);
    if (seen.has(r.id)) usageError(`${w}: id ${r.id} is used twice`); seen.add(r.id);
    if (typeof r.says !== "string" || !r.says.trim()) usageError(`${w}: "says" (what must be true) is empty`);
    if (/[|\n]/.test(r.says)) usageError(`${w}: "says" may not contain '|' or a line break`);
    if (!HOW.includes(r.how)) usageError(`${w}: "how" is dom, visual or both`);
    if (r.page !== undefined && typeof r.page !== "string") usageError(`${w}: "page" is a path like "/signup"`);
    if (r.steps !== undefined) validateSteps(r.steps, `${w} steps`);
    if (r.expect !== undefined && !Array.isArray(r.expect)) usageError(`${w}: "expect" must be a list`);
    if ((r.how === "dom" || r.how === "both") && !(r.expect || []).length) usageError(`${w}: a ${r.how} requirement needs at least one "expect" fact (a machine check)`);
    (r.expect || []).forEach((e, j) => checkExpect(e, `${w} expect[${j}]`));
    for (const u of [r.page, ...(r.steps || []).map((st) => st && st.goto)]) {
      if (typeof u === "string" && isAbs(u) && originOf(u) !== origin) usageError(`${w}: ${u} leaves the site under test (${origin}); assess stays on --base`);
    }
  });
  return s;
}

function checkExpect(e, w) {
  const keys = e && typeof e === "object" ? Object.keys(e).filter((k) => SUBJECTS.includes(k)) : [];
  if (keys.length !== 1) usageError(`${w}: each fact has exactly one of ${SUBJECTS.join(", ")} (got ${JSON.stringify(e)})`);
  const k = keys[0], cmp = ["equals", "contains", "matches"].filter((c) => c in e);
  if (k === "text" && cmp.length !== 1) usageError(`${w}: text needs one of equals, contains, matches`);
  if (k === "attribute" && (typeof e.name !== "string" || !e.name || cmp.length > 1)) usageError(`${w}: attribute needs "name" and at most one of equals, contains, matches`);
  if (k === "count" && !["equals", "min", "max"].some((c) => Number.isInteger(e[c]))) usageError(`${w}: count needs an integer equals, min or max`);
  if ((k === "url" || k === "title") && typeof e[k] !== "string") usageError(`${w}: ${k} is a regex string`);
  if (k === "request" && (!e.request || typeof e.request.url !== "string" || !e.request.url)) usageError(`${w}: request needs "url" (a regex string)`);
  const rx = [["matches", e.matches], [k, k === "url" || k === "title" ? e[k] : undefined], ["request url", k === "request" ? e.request.url : undefined]];
  for (const [c, v] of rx) if (typeof v === "string") try { new RegExp(v); } catch { usageError(`${w}: ${c} is not a valid regex`); }
}

// ---------- observing ----------
const norm = (s) => String(s ?? "").replace(/\s+/g, " ").trim();
const short = (s, n = 200) => { const t = norm(s); return t.length > n ? t.slice(0, n) + "..." : t; };
export function describe(t) {
  if (typeof t === "string") return t;
  if (!t || typeof t !== "object") return String(t);
  const parts = [];
  for (const k of ["role", "label", "placeholder", "text", "selector"]) if (t[k] !== undefined) parts.push(`${k}=${JSON.stringify(t[k])}`);
  if (t.name !== undefined) parts.push(`name=${JSON.stringify(t.name)}`);
  if (t.nth) parts.push(`nth=${t.nth}`);
  return parts.join(" ") || JSON.stringify(t);
}
function compare(e, got) {
  if ("equals" in e) return { ok: norm(got) === norm(e.equals), want: `equals ${JSON.stringify(e.equals)}` };
  if ("contains" in e) return { ok: norm(got).includes(norm(e.contains)), want: `contains ${JSON.stringify(e.contains)}` };
  if ("matches" in e) return { ok: new RegExp(e.matches).test(String(got ?? "")), want: `matches /${e.matches}/` };
  return { ok: got !== null && got !== undefined, want: "is present" };
}

// one observation of a fact -> {ok, want, observed}
async function observe(page, e) {
  const k = SUBJECTS.find((x) => x in e);
  const loc = () => (typeof e[k] === "string" ? page.locator(e[k]).first() : locate(page, e[k]));
  const n = async (l) => { try { return await l.count(); } catch { return 0; } };
  switch (k) {
    case "visible": case "hidden": {
      const l = loc(), present = (await n(l)) > 0, vis = present && (await l.isVisible().catch(() => false));
      return { ok: k === "visible" ? vis : !vis, want: `${describe(e[k])} is ${k}`, observed: present ? (vis ? "visible" : "present but not visible") : "not on the page" };
    }
    case "enabled": case "disabled": {
      const l = loc(); if (!(await n(l))) return { ok: false, want: `${describe(e[k])} is ${k}`, observed: "not on the page" };
      const en = await l.isEnabled().catch(() => false);
      return { ok: k === "enabled" ? en : !en, want: `${describe(e[k])} is ${k}`, observed: en ? "enabled" : "disabled" };
    }
    case "text": {
      const l = loc(); if (!(await n(l))) return { ok: false, want: `text of ${describe(e[k])} ${compare(e, "").want}`, observed: "not on the page" };
      const got = await l.innerText({ timeout: 2000 }).catch(() => null); const c = compare(e, got);
      return { ok: got !== null && c.ok, want: `text of ${describe(e[k])} ${c.want}`, observed: got === null ? "no text could be read" : JSON.stringify(short(got)) };
    }
    case "attribute": {
      const l = loc(); if (!(await n(l))) return { ok: false, want: `${describe(e[k])} [${e.name}] ${compare(e, null).want}`, observed: "not on the page" };
      const got = await l.getAttribute(e.name, { timeout: 2000 }).catch(() => null); const c = compare(e, got);
      return { ok: c.ok && got !== null, want: `${describe(e[k])} [${e.name}] ${c.want}`, observed: got === null ? "attribute not set" : JSON.stringify(short(got)) };
    }
    case "count": {
      let c; try { c = typeof e[k] === "string" ? await page.locator(e[k]).count() : await countTarget(page, e[k]); } catch { c = 0; }
      const ok = (e.equals === undefined || c === e.equals) && (e.min === undefined || c >= e.min) && (e.max === undefined || c <= e.max);
      const want = [e.equals !== undefined && `= ${e.equals}`, e.min !== undefined && `>= ${e.min}`, e.max !== undefined && `<= ${e.max}`].filter(Boolean).join(" and ");
      return { ok, want: `number of ${describe(e[k])} ${want}`, observed: String(c) };
    }
    case "url": { const u = new URL(page.url()), p = u.pathname + u.search; return { ok: new RegExp(e.url).test(p), want: `url matches /${e.url}/`, observed: p }; }
    case "title": { const t = await page.title(); return { ok: new RegExp(e.title).test(t), want: `title matches /${e.title}/`, observed: JSON.stringify(short(t)) }; }
  }
  throw new Error(`unknown fact ${JSON.stringify(e)}`);
}
// count of a target object: same lookup as locate() without the nth(0)
async function countTarget(page, t) {
  if (t.role) return page.getByRole(t.role, { name: t.name, exact: t.exact }).count();
  if (t.label) return page.getByLabel(t.label, { exact: t.exact }).count();
  if (t.placeholder) return page.getByPlaceholder(t.placeholder, { exact: t.exact }).count();
  if (t.text) return page.getByText(t.text, { exact: t.exact }).count();
  if (t.selector) return page.locator(t.selector).count();
  throw new Error(`cannot locate ${JSON.stringify(t)}`);
}
// facts are polled until they hold or the time is up (pages settle); the last observation is what gets recorded
async function settle(page, e, ms) {
  const t0 = Date.now(), deadline = t0 + ms; let o;
  for (;;) {
    try { o = await observe(page, e); } catch (err) { o = { ok: false, want: JSON.stringify(e), observed: `error: ${short(err.message, 160)}` }; }
    // negative facts (hidden, disabled) are true before a page has rendered: they must hold until the deadline,
    // capped at 2 s, so an element that shows up late is not missed
    const negative = "hidden" in e || "disabled" in e;
    if (o.ok && negative && Date.now() < Math.min(deadline, t0 + 2000)) { await page.waitForTimeout(250); continue; }
    if (o.ok || Date.now() > deadline) return o;
    await page.waitForTimeout(250);
  }
}

// ---------- one requirement at one viewport ----------
async function runReq(browser, r, vp, theme, o) {
  const tag = `[${vp.w} ${theme}]`, items = [];
  const ctx = await browser.newContext({ viewport: { width: vp.w, height: vp.h }, isMobile: vp.mobile, hasTouch: vp.mobile, colorScheme: theme });
  const page = await ctx.newPage();
  const blocked = [];
  await ctx.route("**/*", (route) => {
    const q = route.request();
    if (q.isNavigationRequest() && q.frame() === page.mainFrame() && originOf(q.url()) !== o.origin) { blocked.push(redactUrl(q.url())); return route.abort("blockedbyclient"); }
    return route.continue();
  });
  const sctx = { base: o.base, runId: o.runId, timeout: o.timeout, watchers: [], secrets: o.secrets, shot: async () => null };
  const reqFacts = (r.expect || []).filter((e) => "request" in e), domFacts = (r.expect || []).filter((e) => !("request" in e));
  let stepError = null, armed = [];
  try {
    await runSteps(page, reqFacts.map((e) => ({ expect_request: e.request })), sctx);   // armed before the page opens
    armed = sctx.watchers.slice();
    await runSteps(page, [{ goto: r.page || "/" }, ...(r.steps || [])], sctx);
  } catch (e) { stepError = String(e.message || e); }
  const left = originOf(page.url()) !== o.origin && page.url() !== "about:blank";
  if (blocked.length) items.push({ kind: "dom", ok: false, fact: `${tag} the page tried to leave the site under test (${o.origin}) for ${blocked[0]}; refused` });
  else if (left) items.push({ kind: "dom", ok: false, fact: `${tag} the page left the site under test: now at ${redactUrl(page.url())}` });
  if (stepError) items.push({ kind: "dom", ok: false, fact: `${tag} the steps did not finish: ${short(stepError.replace(/^step (\d+) \(goto\)/, (m, i) => (i === "0" ? `opening ${r.page || "/"}` : m)).replace(/^step (\d+)/, (m, i) => (i === "0" ? m : `step ${Number(i) - 1}`)), 400)}` });
  else {
    for (const e of domFacts) {
      const x = await settle(page, e, Number(e.timeout_ms ?? o.expectMs));
      items.push({ kind: "dom", ok: x.ok, fact: `${tag} ${x.want}: ${x.ok ? "yes" : "NO"}; observed ${x.observed} (on ${pathOf(page)})` });
    }
    if (sctx.watchers.some((w) => !w.checked)) try { await checkWatchers(sctx, o.expectMs, null); } catch { /* per-watcher problems below */ }
    for (const w of sctx.watchers.filter((x) => !armed.includes(x) && x.problems.length))
      items.push({ kind: "request", ok: false, fact: `${tag} an expect_request in the steps failed: ${w.problems.join("; ")}` });
    if (armed.length) {
      armed.forEach((w, i) => {
        const sp = reqFacts[i].request, ok = !w.problems.length && !!w.seen;
        const seen = w.seen ? `${w.seen.method} ${short(w.seen.url, 120)} body ${short(JSON.stringify(w.seen.body), 300)}${w.seen.status !== undefined ? ` -> ${w.seen.status}` : ""}` : "no matching request";
        items.push({ kind: "request", ok, fact: `${tag} ${sp.method || "a"} request matching /${sp.url}/${sp.body_has ? ` with ${sp.body_has.join(", ")}` : ""}${sp.body_equals ? ` where ${JSON.stringify(sp.body_equals)}` : ""}${sp.status !== undefined ? ` answered ${sp.status}` : ""}: ${ok ? "yes" : "NO (" + w.problems.join("; ") + ")"}; observed ${seen}` });
      });
    }
  }
  if (r.how !== "dom") {
    const f = path.join(o.tmp, `${r.id}_${vp.w}_${theme}.png`);
    let what = "the viewport";
    try {
      if (r.look_at) {
        const l = locate(page, typeof r.look_at === "string" ? { selector: r.look_at } : r.look_at);
        if (await l.count() && await l.isVisible().catch(() => false)) { await l.screenshot({ path: f, timeout: o.timeout }); what = describe(r.look_at); }
        else { await page.screenshot({ path: f, fullPage: !!r.full_page }); what = `the ${r.full_page ? "full page" : "viewport"} (${describe(r.look_at)} was not visible)`; }
      } else { await page.screenshot({ path: f, fullPage: !!r.full_page }); if (r.full_page) what = "the full page"; }
      items.push({ kind: "screenshot", ok: null, file: f, fact: `${tag} screenshot of ${what} on ${pathOf(page)}${stepError ? " (after the steps failed)" : ""}` });
    } catch (e) { items.push({ kind: "dom", ok: false, fact: `${tag} no screenshot could be taken: ${short(e.message, 200)}` }); }
  }
  await ctx.close();
  return items;
}
function pathOf(page) { try { const u = new URL(page.url()); return redactUrl(u.pathname + u.search); } catch { return page.url(); } }

function mask(s, secrets) { return [...secrets].filter((v) => v.length >= 3).sort((a, b) => b.length - a.length).reduce((t, v) => t.split(v).join("***"), s); }

export async function run(argv) {
  const { opts, rest } = parseArgs(argv, { opts: ["base", "out", "width", "theme", "timeout"] });
  if (rest.length !== 1) usageError("assess needs exactly one SPEC.json (see templates/assess.example.json)");
  if (!opts.out) usageError("assess needs --out DIR (a new folder for the requirement list and the evidence)");
  const timeout = opts.timeout !== undefined ? navTimeout(opts.timeout) : 15000;
  const pre = readJson(rest[0], "assess spec");
  const base = String(opts.base || (pre && pre.base) || "").replace(/\/+$/, "");
  if (!/^https?:\/\/[^/]+/i.test(base)) usageError("assess needs --base URL (http or https; the site under test)");
  const spec = loadSpec(rest[0], base);
  const VPS = viewports(opts.width, "1440"), THEMES = themes(opts.theme, "light");
  const dir = path.resolve(opts.out);
  if (fs.existsSync(path.join(dir, "requirements.json"))) usageError(`${dir} already has a requirement list: use a new --out folder`);
  coreOk(["new", dir, "--task", spec.task, ...spec.requirements.flatMap((r) => ["--req", `${r.id}|${norm(r.says)}|${r.how}`])]);
  writeJson(path.join(dir, "spec.json"), { ...spec, base, widths: VPS.map((v) => v.w), themes: THEMES, ran_at: nowIso() });
  const o = { base, origin: originOf(base), timeout, expectMs: Math.min(timeout, 5000), secrets: new Set(),
    runId: `${Date.now().toString(36)}${crypto.randomBytes(3).toString("hex")}`, tmp: fs.mkdtempSync(path.join(os.tmpdir(), "organism-assess-")) };
  const results = [];
  try {
    await withBrowser(async (browser) => {
      for (const r of spec.requirements) for (const theme of THEMES) for (const vp of VPS) {
        for (const it of await runReq(browser, r, vp, theme, o)) {
          const args = ["add", dir, "--req", r.id, "--kind", it.kind, "--fact", mask(it.fact, o.secrets)];
          if (it.ok !== null) args.push("--ok", it.ok ? "yes" : "no", "--tool", "browser-assess");   // pass/fail only from this tool
          if (it.file) args.push("--file", it.file);
          const ev = coreOk(args);
          results.push({ req: r.id, how: r.how, ok: it.ok, id: ev.id, kind: it.kind, fact: mask(it.fact, o.secrets), path: ev.path });
        }
      }
    });
  } finally { fs.rmSync(o.tmp, { recursive: true, force: true }); }
  const failed = results.filter((x) => x.ok === false);
  const needLook = spec.requirements.filter((r) => r.how !== "dom");
  const md = [`# browser assess: ${failed.length ? "FAIL" : needLook.length ? "machine checks pass; a look is still needed" : "PASS"}`, "",
    `Task: ${spec.task}`, `Base ${base}; widths ${VPS.map((v) => v.w).join(",")}; themes ${THEMES.join(",")}; ${nowIso()}`, "",
    ...spec.requirements.flatMap((r) => [`## ${r.id} (${r.how}): ${r.says}`, "",
      ...results.filter((x) => x.req === r.id).map((x) => `- ${x.id} ${x.ok === true ? "ok  " : x.ok === false ? "FAIL" : "look"} ${x.fact}${x.path ? ` (${x.path})` : ""}`), ""]),
    "Evidence: evidence.json (written by organism assess; each item stamped with the session that added it)."];
  fs.writeFileSync(path.join(dir, "ASSESS.md"), md.join("\n") + "\n");
  for (const r of spec.requirements) {
    const mine = results.filter((x) => x.req === r.id), bad = mine.filter((x) => x.ok === false);
    console.log(`${bad.length ? "FAIL" : r.how === "dom" ? "ok  " : "look"} ${r.id} (${r.how}): ${bad.length ? bad[0].fact : `${mine.length} evidence item(s)`}`);
  }
  console.log(`report: ${path.join(dir, "ASSESS.md")}`);
  if (failed.length) console.log(`Not done: ${failed.length} machine check(s) failed. Fix the work, then assess again into a new folder.`);
  else if (needLook.length) console.log(`Machine checks pass. Not done yet: now a different session must look: organism browser assess-brief ${dir}`);
  else console.log(`Every machine check passed. Confirm: organism assess check ${dir}`);
  return failed.length ? 1 : 0;
}

// ---------- the checker's brief ----------
export async function runBrief(argv) {
  const { flags, rest } = parseArgs(argv, { flags: ["look"] });
  if (rest.length !== 1) usageError("assess-brief needs DIR (the --out folder of organism browser assess)");
  const dir = path.resolve(rest[0]);
  if (!fs.existsSync(path.join(dir, "requirements.json"))) usageError(`${dir} has no requirement list (organism browser assess ... --out ${rest[0]})`);
  const reqs = readJson(path.join(dir, "requirements.json"), "requirement list");
  const ev = fs.existsSync(path.join(dir, "evidence.json")) ? readJson(path.join(dir, "evidence.json"), "evidence").items || [] : [];
  const spec = fs.existsSync(path.join(dir, "spec.json")) ? readJson(path.join(dir, "spec.json"), "spec") : { requirements: [] };
  const state = core(["check", dir, "--json"]);
  let judged = null; try { judged = JSON.parse(state.out); } catch { /* shown below */ }
  const needs = reqs.requirements.filter((r) => r.how !== "dom" || ev.some((e) => e.req === r.id && e.ok !== true && e.ok !== false));
  let notes = null;
  if (flags.look) notes = lookAll(dir, needs, ev);
  const L = [`# Checker's task: ${reqs.task}`, "",
    "You are the CHECKER. You did not gather this evidence, and you do not change the site or any file in this folder",
    "except the verdict file you write. Judge only from the evidence listed here; a picture you cannot open is not a pass.",
    `Folder: ${dir}`, "", `State now: ${judged ? (judged.done ? "done" : "not done") : "unknown (" + (state.err || "assess check failed") + ")"}`,
    ...(judged && !judged.done ? judged.open.map((x) => `  - ${x}`) : []), ""];
  for (const r of reqs.requirements) {
    const mine = ev.filter((e) => e.req === r.id), sr = (spec.requirements || []).find((x) => x.id === r.id) || {};
    L.push(`## ${r.id} (${r.how}): ${r.says}`, `page ${sr.page || "/"}${sr.steps ? ` after ${sr.steps.length} step(s)` : ""}`);
    for (const e of mine) L.push(`- ${e.id} [${e.kind}] ${e.ok === true ? "machine check ok" : e.ok === false ? "machine check FAILED" : "look"}: ${e.fact}${e.path ? `\n    file: ${path.join(dir, e.path)}` : ""}`);
    if (!mine.length) L.push("- no evidence: this requirement cannot pass");
    if (needs.includes(r)) {
      L.push(`Look: open each file above and decide whether it shows that "${r.says}". Check every width and theme; one bad picture is a fail.`);
      for (const n of (notes || []).filter((x) => x.req === r.id)) L.push(`  context from organism app look on ${n.evidence} (not a verdict): ${n.answer ? short(n.answer, 600) : n.why}`);
    } else L.push("Machine checks decide this one; nothing to look at.");
    L.push("");
  }
  const example = { per_req: needs.map((r) => ({ req: r.id, pass: false, evidence: ev.filter((e) => e.req === r.id && e.ok !== true && e.ok !== false).map((e) => e.id), why: "what you saw in each picture" })) };
  L.push("## Your verdict", "",
    needs.length ? "Write a JSON file (outside this folder or as verdict-input.json) in this shape, one entry per requirement you looked at; cite the evidence ids you looked at and say why:"
      : "Nothing here needs a look; the machine checks decide.", "",
    ...(needs.length ? ["```json", JSON.stringify(example, null, 1), "```", "",
      `Then: organism assess verdict ${dir} --file YOUR_VERDICT.json`] : []),
    `Then: organism assess check ${dir}      (done only if every requirement has evidence, no check failed and the looks passed)`,
    ...(notes ? ["", `Answers from organism app look are saved in ${path.join(dir, "look_notes.json")} as context only.`] : []));
  console.log(L.join("\n"));
  return 0;
}

function lookAll(dir, needs, ev) {
  const org = process.env.ORGANISM_BIN || path.join(KIT, "bin", "organism");
  const out = []; let none = null;
  for (const r of needs) for (const e of ev.filter((x) => x.req === r.id && x.path && /\.png$/i.test(x.path))) {
    if (none) { out.push({ req: r.id, evidence: e.id, answer: null, why: none }); continue; }
    const ask = `A requirement for this screen says: "${r.says}". Does this screenshot show that it is true? Answer yes or no first, then say exactly what you see that decides it.`;
    const x = spawnSync(org, ["app", "look", path.join(dir, e.path), "--ask", ask, "--json"], { encoding: "utf8", timeout: 3700000 });
    let j = null; try { j = JSON.parse((x.stdout || "").trim().split("\n").pop()); } catch { /* not json */ }
    if (j && j.answer) out.push({ req: r.id, evidence: e.id, by: j.by, model: j.model, answer: j.answer });
    else { none = (j && j.why) || short(x.stderr || x.stdout || `organism app look exited ${x.status}`, 300); out.push({ req: r.id, evidence: e.id, answer: null, why: none }); }
  }
  writeJson(path.join(dir, "look_notes.json"), { note: "context for the checker from organism app look; NOT a verdict and NOT evidence", at: nowIso(), items: out });
  return out;
}
