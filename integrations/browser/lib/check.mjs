// check — render pages at phone, tablet and desktop widths, take screenshots, and run the layout and legibility
// checks that a screenshot review reliably misses. It finds the BROKEN look; it cannot judge whether a design is good
// or distinctive (that is `review`).
//
//   organism browser check [--out DIR] [--widths 320,390,768,1024,1440] [--themes light[,dark]] [--strict]
//                          [--base URL] [--timeout MS] [--kind site|app] URL|PATH ...
//
// --kind app (an app's screens, not a marketing page): the headline / supporting line / action-above-the-fold rules
// and the "default typeface" note are skipped (an app uses the system font on purpose: docs/APP_DESIGN.md), and a
// console error is a FAIL (a working app logs none).
//
// Writes DIR/<page>__<width>__<theme>__{top,scrolled,full}.png, DIR/report.json and DIR/REPORT.md.
// Exit 0 = no FAIL findings; 1 = at least one FAIL (with --strict, WARN also fails); 2 = usage / nothing could load;
// 5 = Chromium not installed.
import fs from "node:fs";
import path from "node:path";
import { parseArgs, viewports, themes, withBrowser, outDir, writeJson, slug, nowIso, joinUrl, usageError, navTimeout } from "./common.mjs";

const DEFAULT_FACES = "^(inter|roboto|arial|helvetica|helvetica neue|system-ui|-apple-system|blinkmacsystemfont|segoe ui|open sans|sans-serif|ui-sans-serif)$";

// Runs inside the page. Returns findings for this viewport and scroll state. Must be self-contained (serialised).
export function audit({ vw, mobile, scrolled, faces, kind }) {
  const APP = kind === "app";
  const DEFAULT_FACES = new RegExp(faces, "i");
  const F = [];
  const add = (level, check, detail, el) => F.push({ level, check, detail, where: el ? describe(el) : null });
  function describe(el) {
    const t = (el.innerText || el.alt || el.getAttribute("aria-label") || "").trim().replace(/\s+/g, " ").slice(0, 60);
    const cls = typeof el.className === "string" && el.className ? "." + el.className.trim().split(/\s+/).slice(0, 3).join(".") : "";
    return `${el.tagName.toLowerCase()}${el.id ? "#" + el.id : ""}${cls}${t ? ` "${t}"` : ""}`;
  }
  const visible = (el) => {
    const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none" && parseFloat(s.opacity) > 0.05;
  };
  const parse = (c) => { const m = c.match(/rgba?\(([^)]+)\)/); if (!m) return null; const p = m[1].split(/[ ,\/]+/).filter(Boolean).map(Number); return { r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1 }; };
  const lum = ({ r, g, b }) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); };
  const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  const blend = (top, under) => ({ r: top.r * top.a + under.r * (1 - top.a), g: top.g * top.a + under.g * (1 - top.a), b: top.b * top.a + under.b * (1 - top.a), a: 1 });
  function background(el) { // effective solid background; null when an image/gradient sits behind the text
    const layers = [];
    for (let n = el; n; n = n.parentElement) {
      const s = getComputedStyle(n);
      if (s.backgroundImage && s.backgroundImage !== "none") return null;
      const c = parse(s.backgroundColor);
      if (c && c.a > 0) { layers.push(c); if (c.a >= 1) break; }
    }
    const scheme = getComputedStyle(document.documentElement).colorScheme;
    let bg = /dark/.test(scheme) && !/light/.test(scheme) ? { r: 0, g: 0, b: 0, a: 1 } : { r: 255, g: 255, b: 255, a: 1 };
    for (let i = layers.length - 1; i >= 0; i--) bg = blend(layers[i], bg);
    return bg;
  }
  // rendered line count of an element's text = distinct tops of its text rects (robust to padding and line-height)
  const lineCount = (el) => { const r = document.createRange(); r.selectNodeContents(el); return new Set([...r.getClientRects()].filter((q) => q.width > 0).map((q) => Math.round(q.top))).size; };
  const doc = document.documentElement;

  if (!scrolled) {
    if (!document.querySelector('meta[name="viewport"]')) add("FAIL", "viewport-meta", "no <meta name=viewport>: phones render the desktop layout zoomed out");
    // 1. horizontal scroll, and who causes it
    if (doc.scrollWidth > vw + 1) {
      const culprits = [...document.querySelectorAll("body *")].filter((e) => visible(e) && e.getBoundingClientRect().right > vw + 1)
        .sort((a, b) => b.getBoundingClientRect().right - a.getBoundingClientRect().right).slice(0, 5);
      add("FAIL", "horizontal-scroll", `page is ${doc.scrollWidth}px wide in a ${vw}px viewport; widest: ${culprits.map(describe).join(" | ")}`);
    }
    // 2. controls outside their container
    for (const e of document.querySelectorAll("input, select, textarea, button, form, [role=button]")) {
      if (!visible(e) || !e.parentElement) continue;
      const r = e.getBoundingClientRect(), p = e.parentElement.getBoundingClientRect();
      if (r.right > p.right + 2 || r.left < p.left - 2 || r.right > vw + 1 || r.left < -1)
        add("FAIL", "control-out-of-bounds", `extends ${Math.round(Math.max(r.right - p.right, p.left - r.left, r.right - vw, -r.left))}px past its container or the screen`, e);
    }
    // 3. images: broken, the same picture in two content slots, stretched
    const seen = new Map();
    for (const img of document.images) {
      if (!visible(img)) continue;
      if (img.complete && img.naturalWidth === 0) add("FAIL", "broken-image", img.currentSrc || img.src, img);
      const r = img.getBoundingClientRect();
      if (r.width >= 120 && r.height >= 80) { const k = (img.currentSrc || img.src).split("?")[0]; if (k) { if (seen.has(k)) add("FAIL", "repeated-image", `same image as ${seen.get(k)}: every slot needs its own picture (or leave it out)`, img); else seen.set(k, describe(img)); } }
      if (r.width > 40 && img.naturalWidth && img.naturalHeight) {
        const drift = Math.abs((r.width / r.height) / (img.naturalWidth / img.naturalHeight) - 1), fit = getComputedStyle(img).objectFit;
        if (drift > 0.08 && (fit === "fill" || !fit)) add("FAIL", "stretched-image", `rendered aspect differs from the file by ${Math.round(drift * 100)}% (use object-fit: cover)`, img);
      }
    }
    // 4. leftover / broken text
    const text = document.body.innerText;
    for (const [re, what] of [[/lorem ipsum/i, "lorem ipsum"], [/\bTODO\b|\bFIXME\b|\bTBD\b/, "TODO/TBD"], [/\[object Object\]|\bundefined\b|\bNaN\b/, "a rendering bug (undefined/NaN/[object Object])"], [/(^|\s)\*\*\S|^#{1,4} /m, "literal markdown (** or #)"], [/your (headline|company|tagline) here/i, "template placeholder copy"]]) {
      const m = text.match(re); if (m) add("FAIL", "leftover-text", `${what}: "…${text.slice(Math.max(0, m.index - 30), m.index + 40).replace(/\s+/g, " ")}…"`);
    }
    // 5. type: fallback fonts, tiny text, thin text, default typefaces, input zoom on phones
    const cv = document.createElement("canvas").getContext("2d"), sample = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJ0123456789";
    const width = (f) => { cv.font = f; return cv.measureText(sample).width; };
    const families = new Map();
    for (const e of document.querySelectorAll("body *")) {
      if (!visible(e) || ![...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())) continue;
      const s = getComputedStyle(e), fam = s.fontFamily.split(",")[0].trim().replace(/^["']|["']$/g, ""), size = parseFloat(s.fontSize);
      families.set(fam, (families.get(fam) || 0) + 1);
      if (size < 12) add("WARN", "tiny-text", `${size}px text (nothing readable under 12px)`, e);
      else if (mobile && size < 14 && !/^(small|sup|sub)$/i.test(e.tagName)) add("WARN", "small-mobile-text", `${size}px text on a phone (body text 16px; nothing under 14px)`, e);
      if (parseInt(s.fontWeight) <= 300 && size < 24) add("WARN", "thin-text", `weight ${s.fontWeight} at ${size}px disappears on phones`, e);
    }
    for (const [fam] of families) {
      if (/^(serif|sans-serif|monospace|system-ui|ui-[a-z-]+|-apple-system|blinkmacsystemfont|cursive|fantasy)$/i.test(fam)) continue;
      if (width(`16px "${fam}", monospace`) === width("16px monospace") && width(`16px "${fam}", serif`) === width("16px serif"))
        /^(georgia|times new roman|times|arial|helvetica|helvetica neue|verdana|tahoma|trebuchet ms|courier new|segoe ui|roboto|palatino|garamond|baskerville)$/i.test(fam)
          ? add("WARN", "font-system-only", `"${fam}" is not installed here and is not loaded as a web font; it renders only where the visitor's device has it`)
          : add("FAIL", "font-not-loaded", `"${fam}" is asked for but not available; the browser falls back to a default face`);
    }
    const heading = document.querySelector("h1") || document.querySelector("h2");
    const top = [...families.entries()].sort((a, b) => b[1] - a[1]).map(([f]) => f);
    const hfam = heading ? getComputedStyle(heading).fontFamily.split(",")[0].trim().replace(/^["']|["']$/g, "") : null;
    if (!APP && vw >= 1280 && hfam && DEFAULT_FACES.test(hfam) && top[0] && DEFAULT_FACES.test(top[0]))
      add("WARN", "default-typeface", `headings and body both use a default face (${hfam}); choose type on purpose`);
    if (mobile) for (const e of document.querySelectorAll("input:not([type=checkbox]):not([type=radio]):not([type=hidden]), select, textarea"))
      if (visible(e) && parseFloat(getComputedStyle(e).fontSize) < 16) add("FAIL", "input-zoom", `${getComputedStyle(e).fontSize} input: iPhones zoom the page when it is focused (use 16px+)`, e);
    // 6. tap targets on phones (inline links inside running text are exempt)
    if (mobile) for (const e of document.querySelectorAll("a, button, [role=button], input, select, summary")) {
      if (!visible(e) || (e.tagName === "A" && e.closest("p, li") && getComputedStyle(e).display === "inline")) continue;
      const r = e.getBoundingClientRect(), m = Math.min(r.width, r.height);
      if (m < 32) add("FAIL", "tap-target", `${Math.round(r.width)}x${Math.round(r.height)}px (44px minimum)`, e);
      else if (m < 44) add("WARN", "tap-target", `${Math.round(r.width)}x${Math.round(r.height)}px (44px minimum)`, e);
    }
    // 7. the first screen: one headline of at most 2 lines (desktop) / 3 (phones and tablets), a short supporting
    //    line, and a primary action visible without scrolling
    const h1s = APP ? [] : [...document.querySelectorAll("h1")].filter(visible);
    if (!APP && h1s.length !== 1) add("WARN", "h1-count", `${h1s.length} visible h1 elements (expected 1)`);
    if (h1s[0]) {
      const lines = lineCount(h1s[0]), max = vw >= 1024 ? 2 : 3;
      if (lines > max) add("FAIL", "headline-lines", `headline wraps to ${lines} lines (max ${max} at this width): shorten it or reduce its size`, h1s[0]);
      const words = h1s[0].innerText.trim().split(/\s+/).length;
      if (words > 12 && vw >= 1280) add("WARN", "headline-words", `headline has ${words} words (aim for 5-10, never over 12)`, h1s[0]);
      const sub = [...document.querySelectorAll("p")].find((p) => visible(p) && (h1s[0].compareDocumentPosition(p) & Node.DOCUMENT_POSITION_FOLLOWING) && p.getBoundingClientRect().top < innerHeight);
      if (sub) {
        const chars = sub.innerText.trim().length, sl = lineCount(sub), smax = vw >= 1024 ? 2 : 4;
        if (chars > 150 && vw >= 1280) add("WARN", "subtitle-length", `supporting line under the headline is ${chars} characters (aim for under 150)`, sub);
        if (sl > smax) add("WARN", "subtitle-lines", `supporting line wraps to ${sl} lines (max ${smax} at this width)`, sub);
      }
    }
    const isAction = (e) => e.tagName === "BUTTON" || (parse(getComputedStyle(e).backgroundColor)?.a || 0) > 0.5 || /btn|button|cta/i.test(typeof e.className === "string" ? e.className : "");
    const cta = [...document.querySelectorAll("a, button")].some((e) => visible(e) && e.getBoundingClientRect().top < innerHeight && e.getBoundingClientRect().bottom > 0 && isAction(e));
    if (!APP && !cta && (vw === 390 || vw >= 1280)) add("WARN", "no-action-above-fold", "no button-like action visible on the first screen");
    // 8. navigation on phones: if the page has a navigation with several links and none of them is visible, a menu
    //    control (button / aria-expanded / "menu") must be visible on the first paint
    if (mobile) {
      const navs = [...document.querySelectorAll("header nav, nav, [role=navigation]")];
      const links = navs.flatMap((n) => [...n.querySelectorAll("a[href]")]);
      const shown = links.filter((a) => visible(a) && a.getBoundingClientRect().top < innerHeight);
      if (links.length >= 2 && shown.length === 0) {
        const menu = [...document.querySelectorAll("button, [role=button], summary, a")].find((e) => visible(e) && e.getBoundingClientRect().top < innerHeight &&
          (e.hasAttribute("aria-expanded") || e.hasAttribute("aria-controls") || /menu|navigation|nav\b/i.test((e.getAttribute("aria-label") || "") + " " + (e.innerText || "") + " " + (typeof e.className === "string" ? e.className : ""))));
        if (!menu) add("FAIL", "no-mobile-nav", `${links.length} navigation links exist but none is reachable on a phone: no visible menu control on the first screen`);
        else { const r = menu.getBoundingClientRect(); if (Math.min(r.width, r.height) < 44) add("WARN", "mobile-nav-target", `menu control is ${Math.round(r.width)}x${Math.round(r.height)}px (44px minimum)`, menu); }
      }
    }
    // 9. footer: nothing in the footer clipped by an overflow box or poking outside the footer / screen
    const f = document.querySelector("footer");
    if (f && visible(f)) {
      const fb = f.getBoundingClientRect();
      for (const el of f.querySelectorAll("img, svg, a, p, span, small")) {
        const rr = el.getBoundingClientRect(); if (!rr.width || !rr.height || !visible(el)) continue;
        let vis = { l: rr.left, r: rr.right, t: rr.top, b: rr.bottom };
        for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) {
          const cs = getComputedStyle(a);
          if (cs.overflowX !== "visible" || cs.overflowY !== "visible") { const ab = a.getBoundingClientRect(); vis = { l: Math.max(vis.l, ab.left), r: Math.min(vis.r, ab.right), t: Math.max(vis.t, ab.top), b: Math.min(vis.b, ab.bottom) }; }
          if (a === f) break;
        }
        const tol = 0.5;
        const clipped = vis.l > rr.left + tol || vis.r < rr.right - tol || vis.t > rr.top + tol || vis.b < rr.bottom - tol;
        const outside = rr.left < fb.left - tol || rr.right > fb.right + tol || rr.right > vw + tol || rr.left < -tol;
        if (clipped || outside) { add("FAIL", "footer-clipped", `footer item is ${clipped ? "cut off by an overflow box" : "outside the footer or the screen"}`, el); break; }
      }
    }
    // 10. tables on desktop: the last column (often the one people decide on) mostly visible in its scroll box
    if (vw >= 1280) for (const t of document.querySelectorAll("table")) {
      if (!visible(t) || !t.parentElement) continue;
      const ths = t.querySelectorAll("thead th, tr:first-child th, tr:first-child td"), th = ths[ths.length - 1]; if (!th) continue;
      const box = t.parentElement.getBoundingClientRect(), r = th.getBoundingClientRect();
      const share = Math.max(0, Math.min(r.right, box.right, vw) - Math.max(r.left, box.left)) / Math.max(1, r.width);
      if (share < 0.8) add("WARN", "table-last-column", `only ${Math.round(share * 100)}% of the last table column is visible at ${vw}px`, t);
    }
  }
  // 11. contrast (both states: sticky and fixed bars are judged against their own background)
  const done = new Set();
  for (const e of document.querySelectorAll("body *")) {
    if (!visible(e) || ![...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())) continue;
    const pos = (() => { for (let n = e; n; n = n.parentElement) { const p = getComputedStyle(n).position; if (p === "fixed" || p === "sticky") return n; } return null; })();
    if (scrolled && !pos) continue;
    const r = e.getBoundingClientRect(); if (r.bottom < 0 || r.top > innerHeight * (scrolled ? 1 : 50)) continue;
    const s = getComputedStyle(e), fg = parse(s.color), bg = background(e); if (!fg || !bg) continue;
    const size = parseFloat(s.fontSize), large = size >= 24 || (size >= 18.66 && parseInt(s.fontWeight) >= 700);
    const cr = ratio(fg.a < 1 ? blend(fg, bg) : fg, bg), need = large ? 3 : 4.5;
    const key = `${s.color}|${bg.r},${bg.g},${bg.b}|${large}`;
    if (cr < need && !done.has(key)) { done.add(key); add("FAIL", pos ? "contrast-sticky" : "contrast", `${cr.toFixed(2)}:1 (needs ${need}:1) ${s.color} on rgb(${Math.round(bg.r)},${Math.round(bg.g)},${Math.round(bg.b)})`, e); }
  }
  if (!scrolled) for (const e of document.querySelectorAll("header, nav, body *")) {
    const s = getComputedStyle(e);
    if ((s.position === "fixed" || s.position === "sticky") && s.backdropFilter && s.backdropFilter !== "none" && visible(e)) {
      add("WARN", "sticky-backdrop-blur", "backdrop-filter on a fixed/sticky bar traps fixed mobile menus; use a solid background", e); break;
    }
  }
  return F;
}

export async function run(argv) {
  const { flags, opts, rest } = parseArgs(argv, { flags: ["strict"], opts: ["out", "widths", "themes", "base", "timeout", "kind"] });
  const KIND = opts.kind || "site";
  if (!["site", "app"].includes(KIND)) usageError("--kind is site or app");
  const TIMEOUT = navTimeout(opts.timeout);
  if (!rest.length) usageError("check needs at least one URL or PATH (with --base)");
  const urls = rest.map((u) => joinUrl(opts.base, u));
  const out = outDir(opts.out, "browser-check");
  const VPS = viewports(opts.widths, "320,390,768,1024,1440"), THEMES = themes(opts.themes, "light");
  const report = { tool: "organism browser check", kind: KIND, generated_at: nowIso(), viewports: VPS.map((v) => v.w), themes: THEMES, pages: [] };
  let attempts = 0, loadFailures = 0;
  await withBrowser(async (browser) => {
    for (const url of urls) {
      const pg = { url, findings: [], screenshots: [], errors: [] };
      for (const theme of THEMES) for (const vp of VPS) {
        attempts++;
        const ctx = await browser.newContext({ viewport: { width: vp.w, height: vp.h }, deviceScaleFactor: vp.mobile ? 2 : 1, isMobile: vp.mobile, hasTouch: vp.mobile, colorScheme: theme });
        const page = await ctx.newPage();
        const tag = { w: vp.w, theme };
        page.on("pageerror", (e) => pg.errors.push({ ...tag, level: "FAIL", msg: "script error: " + String(e.message).slice(0, 200) }));
        page.on("console", (m) => { if (m.type() === "error") pg.errors.push({ ...tag, level: KIND === "app" ? "FAIL" : "WARN", msg: "console error: " + m.text().slice(0, 200) }); });
        try {
          const res = await page.goto(url, { waitUntil: "load", timeout: TIMEOUT });
          if (res && res.status() >= 400) pg.errors.push({ ...tag, level: "FAIL", msg: `HTTP ${res.status()}` });
          await page.waitForLoadState("networkidle", { timeout: 8000 }).catch(() => {});
          // scroll through once so lazy images and in-view animations settle, then back to the top
          await page.evaluate(async () => { for (let y = 0; y < document.body.scrollHeight; y += innerHeight) { scrollTo(0, y); await new Promise((r) => setTimeout(r, 80)); } scrollTo(0, 0); });
          await page.evaluate(() => document.fonts.ready);
          await page.waitForTimeout(400);
          const base = path.join(out, `${slug(url)}__${vp.w}__${theme}`);
          await page.screenshot({ path: `${base}__top.png` });
          for (const f of await page.evaluate(audit, { vw: vp.w, mobile: vp.mobile, scrolled: false, faces: DEFAULT_FACES, kind: KIND })) pg.findings.push({ ...tag, ...f });
          await page.evaluate(() => scrollTo(0, Math.max(0, Math.min(innerHeight * 1.5, document.body.scrollHeight - innerHeight))));
          await page.waitForTimeout(300);
          await page.screenshot({ path: `${base}__scrolled.png` });
          for (const f of await page.evaluate(audit, { vw: vp.w, mobile: vp.mobile, scrolled: true, faces: DEFAULT_FACES, kind: KIND })) pg.findings.push({ ...tag, ...f, scrolled: true });
          await page.evaluate(() => scrollTo(0, 0));
          await page.screenshot({ path: `${base}__full.png`, fullPage: true });
          pg.screenshots.push(`${base}__top.png`, `${base}__scrolled.png`, `${base}__full.png`);
        } catch (e) { loadFailures++; pg.errors.push({ ...tag, level: "FAIL", msg: "could not load: " + String(e.message).split("\n")[0] }); }
        await ctx.close();
      }
      for (const e of pg.errors) pg.findings.push({ w: e.w, theme: e.theme, level: e.level, check: "page-error", detail: e.msg, where: null });
      delete pg.errors;
      report.pages.push(pg);
    }
  });
  // collapse the same finding seen at several widths/themes into one line
  const lines = [], counts = { FAIL: 0, WARN: 0 };
  for (const p of report.pages) {
    const groups = new Map();
    for (const f of p.findings) {
      const k = `${f.level}|${f.check}|${f.detail}|${f.where}|${!!f.scrolled}`;
      if (!groups.has(k)) groups.set(k, { level: f.level, check: f.check, detail: f.detail, where: f.where, scrolled: !!f.scrolled, widths: [], themes: [] });
      const g = groups.get(k);
      if (!g.widths.includes(f.w)) g.widths.push(f.w);
      if (!g.themes.includes(f.theme)) g.themes.push(f.theme);
    }
    p.grouped = [...groups.values()].sort((a, b) => (a.level === b.level ? a.check.localeCompare(b.check) : a.level === "FAIL" ? -1 : 1));
    for (const g of p.grouped) counts[g.level]++;
    lines.push(`## ${p.url}`, "", p.grouped.length ? p.grouped.map((g) => `- **${g.level}** ${g.check} @ ${g.widths.join("/")}px${THEMES.length > 1 ? " " + g.themes.join("/") : ""}${g.scrolled ? " (scrolled)" : ""}: ${g.detail}${g.where ? ` — \`${g.where}\`` : ""}`).join("\n") : "- no findings", "");
  }
  const verdict = counts.FAIL || (flags.strict && counts.WARN) ? "FAIL" : "PASS";
  writeJson(path.join(out, "report.json"), { ...report, counts, verdict });
  fs.writeFileSync(path.join(out, "REPORT.md"), [`# browser check: ${verdict} (${counts.FAIL} fail, ${counts.WARN} warn)`, "",
    `Widths ${VPS.map((v) => v.w).join(", ")}; themes ${THEMES.join(", ")}; screenshots per width: top, scrolled, full page.`,
    "This check finds broken layout and legibility only. Whether the design is good, on-brand and distinct is judged by",
    "looking at the screenshots (`organism browser review prepare`).", "", ...lines].join("\n"));
  const shots = report.pages.reduce((n, p) => n + p.screenshots.length, 0);
  console.log(`browser check: ${verdict} — ${counts.FAIL} fail, ${counts.WARN} warn; ${shots} screenshots; ${path.join(out, "REPORT.md")}`);
  return loadFailures === attempts ? 2 : verdict === "FAIL" ? 1 : 0;
}
