// review — the design review loop as files and a gate, usable with any reviewer (a vision model on any pipe, or a
// person). The builder never certifies their own design: a different reviewer writes the verdict, and the gate counts
// passes and stops after the limit.
//
//   organism browser review prepare --check DIR --dir REVIEW_DIR --author NAME [--direction FILE]
//                                   [--references "url, url"] [--widths 1440,768,390] [--max 5] [--kind site|app]
//       makes REVIEW_DIR/pass_N/ with the screenshots (per page: each width x first screen, scrolled, full page),
//       REVIEWER_BRIEF.md (from templates/REVIEWER_BRIEF.md, or templates/APP_REVIEWER_BRIEF.md with --kind app: the
//       hard rules of an app's screens instead of a landing page's) and a verdict.json to fill. N = next pass number.
//   organism browser review status --dir REVIEW_DIR [--max 5]
//       exit 0 = latest pass is a valid PASS (and its check had no FAIL); 1 = not yet (FAIL, pending, invalid);
//       4 = ESCALATE (max passes used without a PASS: a person decides). Prints why.
//
// A verdict is invalid when the reviewer is empty or equals the author, when "verdict" is not PASS/FAIL, when a PASS
// lists a hard-rule fail or a blocker/major defect, or when the pass's mechanical check had FAIL findings.
// The author, the pass limit and the check result come from what `prepare` recorded, never from verdict.json. The
// record is written twice: pass.json in the pass folder (for people to read) and a sealed, read-only copy in a ledger
// OUTSIDE the review folder (BROWSER_REVIEW_LEDGER, default ~/.local/state/organism-browser/reviews/, keyed by the
// review folder's real path). `status` trusts only the ledger copy: a pass with no ledger record, or whose pass.json
// differs from it, is invalid. So editing or deleting files in the review folder cannot turn a self-review or a PASS
// over a failing check into a PASS. Moving the review folder breaks the link (prepare again). The ledger belongs to
// the user who ran prepare; it stops mistakes and self-certification by a member, not the box's owner rewriting it
// on purpose. Where that matters, give the ledger to a different user and run status as that user.
import fs from "node:fs";
import os from "node:os";
import crypto from "node:crypto";
import path from "node:path";
import { parseArgs, MODULE_DIR, readJson, writeJson, usageError, nowIso } from "./common.mjs";

const RULES = ["1", "2", "3", "4", "5", "6", "7", "8"], SEVERITIES = ["blocker", "major", "minor"];
const sha = (f) => crypto.createHash("sha256").update(fs.readFileSync(f)).digest("hex");
const canon = (o) => JSON.stringify(Object.keys(o).sort().reduce((a, k) => ((a[k] = o[k]), a), {}));
// the sealed record of each prepared pass lives outside the review folder
function ledgerDir(reviewDir) {
  const root = process.env.BROWSER_REVIEW_LEDGER || path.join(os.homedir(), ".local", "state", "organism-browser", "reviews");
  return path.join(root, crypto.createHash("sha256").update(fs.realpathSync(reviewDir)).digest("hex").slice(0, 32));
}
function sealRecord(reviewDir, n, rec) {
  const d = ledgerDir(reviewDir);
  fs.mkdirSync(d, { recursive: true, mode: 0o700 });
  const f = path.join(d, `pass_${n}.json`);
  if (fs.existsSync(f)) usageError(`the ledger already holds a record for pass ${n} of ${reviewDir}: a pass cannot be prepared twice`);
  fs.writeFileSync(f, JSON.stringify({ ...rec, review_dir: fs.realpathSync(reviewDir) }, null, 1) + "\n", { mode: 0o400, flag: "wx" });
}
function sealedRecord(reviewDir, n) {
  if (!fs.existsSync(reviewDir)) return null;
  const f = path.join(ledgerDir(reviewDir), `pass_${n}.json`);
  if (!fs.existsSync(f)) return null;
  const r = readJson(f, "sealed pass record"); delete r.review_dir; return r;
}
// the pass limit is fixed by pass 1's sealed record; later --max values cannot move it
function recordedMax(dir) {
  const r = sealedRecord(dir, 1);
  const m = Number(r && r.max);
  return Number.isInteger(m) && m > 0 ? m : null;
}
const passes = (dir) => (fs.existsSync(dir) ? fs.readdirSync(dir).map((d) => d.match(/^pass_(\d+)$/)).filter(Boolean).map((m) => Number(m[1])).sort((a, b) => a - b) : []);

function prepare(opts) {
  for (const k of ["check", "dir", "author"]) if (!opts[k]) usageError(`review prepare needs --${k}`);
  const report = readJson(path.join(opts.check, "report.json"), "check report");
  const fixed = recordedMax(opts.dir);
  if (fixed && opts.max && Number(opts.max) !== fixed) usageError(`the pass limit was fixed at ${fixed} by pass 1; it cannot be changed`);
  const max = fixed || Number(opts.max || 5);
  if (!Number.isInteger(max) || max < 1) usageError("--max must be a positive integer");
  const done = passes(opts.dir);
  const n = (done.at(-1) || 0) + 1;
  if (n > max) usageError(`already ${done.length} passes (max ${max}): run 'review status' — it escalates to a person`);
  const widths = String(opts.widths || "1440,768,390").split(",").map(Number);
  const pdir = path.join(opts.dir, `pass_${n}`);
  fs.mkdirSync(pdir, { recursive: true });
  const listed = [];
  for (const pg of report.pages) {
    const want = pg.screenshots.filter((s) => { const m = path.basename(s).match(/__(\d+)__[a-z]+__(top|scrolled|full)\.png$/); return m && widths.includes(Number(m[1])); });
    for (const s of want) {
      const src = path.isAbsolute(s) ? s : path.resolve(s);
      if (!fs.existsSync(src)) continue;
      fs.copyFileSync(src, path.join(pdir, path.basename(s)));
      listed.push(`  - ${path.basename(s)}  (${pg.url})`);
    }
  }
  if (!listed.length) usageError(`no screenshots at widths ${widths.join(",")} in ${opts.check} (run 'organism browser check' with those widths)`);
  const c = report.counts || { FAIL: 0, WARN: 0 };
  const summary = `${report.verdict} (${c.FAIL} fail, ${c.WARN} warn); full list in check_REPORT.md`;
  fs.copyFileSync(path.join(opts.check, "REPORT.md"), path.join(pdir, "check_REPORT.md"));
  fs.copyFileSync(path.join(opts.check, "report.json"), path.join(pdir, "check_report.json"));
  let direction = "none supplied (judge against the hard rules and the references)";
  if (opts.direction) { fs.copyFileSync(opts.direction, path.join(pdir, "DIRECTION.md")); direction = "DIRECTION.md in this folder"; }
  const kind = opts.kind || report.kind || "site";
  if (!["site", "app"].includes(kind)) usageError("--kind is site or app");
  const tpl = fs.readFileSync(path.join(MODULE_DIR, "templates", kind === "app" ? "APP_REVIEWER_BRIEF.md" : "REVIEWER_BRIEF.md"), "utf8");
  const brief = tpl.replaceAll("{{ITERATION}}", String(n)).replaceAll("{{MAX}}", String(max)).replaceAll("{{SCREENSHOTS}}", listed.join("\n"))
    .replaceAll("{{CHECK_SUMMARY}}", summary).replaceAll("{{DIRECTION}}", direction).replaceAll("{{REFERENCES}}", opts.references || "none supplied")
    .replaceAll("{{AUTHOR}}", opts.author);
  fs.writeFileSync(path.join(pdir, "REVIEWER_BRIEF.md"), brief);
  writeJson(path.join(pdir, "verdict.json"), { iteration: n, reviewer: "", author: opts.author, verdict: "PENDING", hard_rules: {}, defects: [], notes: "" });
  const rec = { pass: n, max, kind, author: opts.author, prepared_at: nowIso(), check_verdict: report.verdict, check_counts: c,
    check_report_sha256: sha(path.join(pdir, "check_report.json")), screenshots: listed.length };
  sealRecord(opts.dir, n, rec);
  writeJson(path.join(pdir, "pass.json"), rec);
  console.log(`review pass ${n} of ${max} prepared: ${pdir}\n  give the reviewer (not the author) REVIEWER_BRIEF.md and the screenshots in that folder; it writes verdict.json`);
  return 0;
}

export function judge(pdir) {
  const n = Number((path.basename(pdir).match(/^pass_(\d+)$/) || [])[1]);
  const meta = sealedRecord(path.dirname(pdir), n);
  if (!meta) return { state: "invalid", why: ["no sealed record of this pass in the review ledger (was it made by 'review prepare' as this user, in this folder?)"] };
  const pj = path.join(pdir, "pass.json");
  if (!fs.existsSync(pj)) return { state: "invalid", why: ["pass.json (the record 'prepare' wrote) is missing: prepare the pass again"] };
  let local = null; try { local = JSON.parse(fs.readFileSync(pj, "utf8")); } catch { /* unreadable */ }
  if (!local || canon(local) !== canon(meta)) return { state: "invalid", why: ["pass.json differs from the sealed record made at prepare: it was edited"] };
  if (Number(meta.max) > 0 && Number(meta.max) !== recordedMax(path.dirname(pdir))) return { state: "invalid", why: ["pass limit differs from pass 1's record"] };
  const v = readJson(path.join(pdir, "verdict.json"), "verdict");
  const why = [];
  if (v.verdict === "PENDING" || v.verdict === undefined) return { state: "pending", why: ["verdict.json not filled in yet"] };
  if (!["PASS", "FAIL"].includes(v.verdict)) why.push(`verdict must be PASS or FAIL (got ${JSON.stringify(v.verdict)})`);
  const norm = (x) => String(x || "").trim().toLowerCase();
  const rev = norm(v.reviewer), auth = norm(meta.author);
  if (!auth) why.push("pass.json has no author: prepare the pass again");
  if (v.author !== undefined && norm(v.author) !== auth) why.push(`verdict.json author "${v.author}" differs from the author recorded at prepare ("${meta.author}")`);
  if (!rev) why.push("reviewer is empty");
  else if (rev === auth) why.push("reviewer is the author: a self-review does not count");
  if (!Array.isArray(v.defects)) why.push("defects must be a list");
  const badSev = (v.defects || []).filter((d) => !SEVERITIES.includes(norm(d && d.severity)));
  if (badSev.length) why.push(`${badSev.length} defect(s) without a severity of ${SEVERITIES.join("|")}`);
  // the check result: from the copy taken at prepare, verified against its recorded hash
  const cr = path.join(pdir, "check_report.json");
  let checkVerdict = null;
  if (!fs.existsSync(cr) || !meta.check_report_sha256 || sha(cr) !== meta.check_report_sha256) why.push("check_report.json is missing or changed after prepare");
  else checkVerdict = readJson(cr, "check report").verdict;
  if (meta.check_verdict === "FAIL") checkVerdict = "FAIL";
  if (v.verdict === "PASS") {
    const hr = v.hard_rules && typeof v.hard_rules === "object" ? v.hard_rules : {};
    const keys = Object.keys(hr).sort();
    if (keys.join(",") !== RULES.join(",")) why.push(`PASS must record exactly hard rules ${RULES.join(",")} (got ${keys.join(",") || "none"})`);
    const bad = RULES.filter((k) => k in hr && !["pass", "fail"].includes(norm(hr[k])));
    if (bad.length) why.push(`hard rule value(s) must be "pass" or "fail" (rule ${bad.join(", ")})`);
    const failed = RULES.filter((k) => norm(hr[k]) === "fail");
    if (failed.length) why.push(`PASS with failed hard rule(s) ${failed.join(", ")}`);
    const heavy = (v.defects || []).filter((d) => ["blocker", "major"].includes(norm(d && d.severity)));
    if (heavy.length) why.push(`PASS with ${heavy.length} blocker/major defect(s) open`);
    if (checkVerdict === "FAIL") why.push("the mechanical check for this pass had FAIL findings: fix those first");
  }
  if (why.length) return { state: "invalid", why };
  return { state: v.verdict === "PASS" ? "pass" : "fail", why: v.verdict === "FAIL" ? [`${(v.defects || []).length} defect(s) to fix`] : [] };
}

function status(opts) {
  if (!opts.dir) usageError("review status needs --dir");
  const fixed = recordedMax(opts.dir), done = passes(opts.dir);
  if (fixed && opts.max && Number(opts.max) !== fixed) console.log(`review: note: --max ${opts.max} ignored; the limit was fixed at ${fixed} by pass 1`);
  const max = fixed || Number(opts.max || 5);
  if (!done.length) { console.log("review: no passes yet (run 'review prepare')"); return 1; }
  const last = done.at(-1), j = judge(path.join(opts.dir, `pass_${last}`));
  if (j.state === "pass") { console.log(`review: PASS at pass ${last} of ${max}`); return 0; }
  if (last >= max && j.state !== "pending") { console.log(`review: ESCALATE — ${last} passes without a valid PASS (last: ${j.state}: ${j.why.join("; ")}). A person decides now.`); return 4; }
  console.log(`review: NOT YET — pass ${last} of ${max} is ${j.state}: ${j.why.join("; ")}`);
  return 1;
}

export async function run(argv) {
  const sub = argv[0];
  const { opts } = parseArgs(argv.slice(1), { opts: ["check", "dir", "author", "direction", "references", "widths", "max", "kind"] });
  if (sub === "prepare") return prepare(opts);
  if (sub === "status") return status(opts);
  usageError("review prepare|status (see --help)");
}
