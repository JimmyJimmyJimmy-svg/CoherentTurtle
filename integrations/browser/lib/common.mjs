// common.mjs — shared core for every `organism browser` command: argument parsing, Playwright loading, viewports,
// the box-wide browser slot pool (with a memory guard), and report writing. Commands import from here; they do not
// copy it.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

export const HERE = path.dirname(fileURLToPath(import.meta.url));
export const MODULE_DIR = path.resolve(HERE, "..");

// ---------- arguments ----------
// parseArgs(argv, {flags: ["strict"], opts: ["out", "widths"]}) -> {flags:{strict:true}, opts:{out:"x"}, rest:[...]}
export function parseArgs(argv, spec = {}) {
  const flags = {}, opts = {}, rest = [];
  const F = new Set(spec.flags || []), O = new Set(spec.opts || []);
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--") { rest.push(...argv.slice(i + 1)); break; }
    if (a.startsWith("--")) {
      let [k, v] = a.slice(2).split(/=(.*)/s, 2);
      if (F.has(k)) { flags[k] = true; continue; }
      if (O.has(k)) {
        if (v === undefined) { v = argv[++i]; if (v === undefined) usageError(`--${k} needs a value`); }
        opts[k] = v; continue;
      }
      usageError(`unknown option --${k}`);
    }
    rest.push(a);
  }
  return { flags, opts, rest };
}

export class UsageError extends Error {}
export function usageError(msg) { throw new UsageError(msg); }

// Page-load timeout in ms for every navigation: --timeout on the command, else BROWSER_TIMEOUT_MS, else 45000.
export function navTimeout(opt) {
  const v = Number(opt ?? process.env.BROWSER_TIMEOUT_MS ?? 45000);
  if (!Number.isFinite(v) || v < 1000) usageError(`bad --timeout '${opt}' (milliseconds, >= 1000)`);
  return v;
}

export const EXIT = { PASS: 0, FAIL: 1, USAGE: 2, SKIP: 3, ESCALATE: 4, NO_BROWSER: 5 };

// ---------- widths and themes ----------
export const ALL_VIEWPORTS = {
  320: { w: 320, h: 700, mobile: true },
  390: { w: 390, h: 844, mobile: true },
  768: { w: 768, h: 1024, mobile: false },
  1024: { w: 1024, h: 768, mobile: false },
  1280: { w: 1280, h: 800, mobile: false },
  1440: { w: 1440, h: 900, mobile: false },
};
// "390,1440" -> viewport list. Unknown widths get a 900px-high desktop (>= 768) or 844px phone viewport.
export function viewports(spec, dflt) {
  const list = String(spec || dflt).split(",").map((s) => s.trim()).filter(Boolean);
  return list.map((s) => {
    const w = Number(s);
    if (!Number.isInteger(w) || w < 200 || w > 4000) usageError(`bad width '${s}' (integer 200..4000)`);
    return ALL_VIEWPORTS[w] || { w, h: w < 768 ? 844 : 900, mobile: w < 768 };
  });
}
export function themes(spec, dflt = "light") {
  const t = String(spec || dflt).split(",").map((s) => s.trim()).filter(Boolean);
  for (const x of t) if (x !== "light" && x !== "dark") usageError(`bad theme '${x}' (light|dark)`);
  return t;
}

// ---------- Playwright ----------
// Resolution order: BROWSER_PLAYWRIGHT (path to an existing playwright-core or playwright package dir), then the
// module's own node_modules (made by `organism browser setup`). Returns the `chromium` launcher or throws NoBrowser.
export class NoBrowser extends Error {}
export async function loadChromium() {
  // Exact paths only: never let Node's resolver walk up into some parent node_modules (a hidden dependency that
  // works on the author's box and nowhere else).
  const req = createRequire(path.join(MODULE_DIR, "package.json"));
  const t = process.env.BROWSER_PLAYWRIGHT ? path.resolve(process.env.BROWSER_PLAYWRIGHT) : path.join(MODULE_DIR, "node_modules", "playwright-core");
  let mod = null;
  try { mod = req(t); } catch { /* missing */ }
  if (mod && mod.chromium) return mod.chromium;
  throw new NoBrowser(process.env.BROWSER_PLAYWRIGHT
    ? `BROWSER_PLAYWRIGHT=${process.env.BROWSER_PLAYWRIGHT} is not a playwright-core (or playwright) package directory`
    : "playwright-core is not installed. Run: organism browser setup   (see integrations/browser/SETUP.md)");
}

export async function launch() {
  const chromium = await loadChromium();
  const opts = { headless: true };
  if (process.env.BROWSER_CHROMIUM_PATH) opts.executablePath = process.env.BROWSER_CHROMIUM_PATH;
  if (process.env.BROWSER_NO_SANDBOX === "1") opts.args = ["--no-sandbox"];
  try {
    return await chromium.launch(opts);
  } catch (e) {
    const msg = String(e.message || e).split("\n")[0];
    if (/Executable doesn't exist|browserType\.launch: .*(not found|ENOENT)|Host system is missing dependencies/i.test(String(e.message || e)))
      throw new NoBrowser(`Chromium is not installed or cannot start (${msg}). Run: organism browser setup` +
        (process.platform === "linux" ? "   (if it is installed, Linux may lack its system libraries: organism browser setup --npm --with-deps)" : ""));
    throw e;
  }
}

// ---------- slot pool + memory guard ----------
// At most BROWSER_SLOTS (default 2) browsers run at once for everyone who shares BROWSER_SLOT_DIR. A slot is a file
// created with O_EXCL holding the owner pid; a slot whose pid is dead is reclaimed. Before taking a slot we also wait
// until the box has BROWSER_MIN_FREE_MB (default 700) of available memory (Linux /proc/meminfo; skipped elsewhere).
export function slotDir() {
  if (process.env.BROWSER_SLOT_DIR) return process.env.BROWSER_SLOT_DIR;
  let root = process.env.ORGANISM_ROOT;
  if (!root) for (let d = process.cwd(); ; d = path.dirname(d)) { // nearest organism above the working directory
    if (fs.existsSync(path.join(d, ".organism", "organism.json"))) { root = d; break; }
    if (path.dirname(d) === d) break;
  }
  if (root && fs.existsSync(path.join(root, ".organism"))) return path.join(root, ".organism", "slots", "browser");
  return path.join(os.tmpdir(), `organism-browser-slots-${process.getuid ? process.getuid() : "u"}`);
}
const alive = (pid) => { try { process.kill(pid, 0); return true; } catch (e) { return e.code === "EPERM"; } };
export function memAvailableMb() {
  try {
    const m = fs.readFileSync("/proc/meminfo", "utf8").match(/^MemAvailable:\s+(\d+) kB/m);
    return m ? Math.floor(Number(m[1]) / 1024) : null;
  } catch { return null; }
}
let held = null;
// Cleanup on SIGINT/SIGTERM: run every registered cleanup (stop servers, children, browsers), free the slot, then exit
// 128+signal. Commands register what they start with onSignalCleanup(fn).
const cleanups = [];
export function onSignalCleanup(fn) { cleanups.push(fn); return () => { const i = cleanups.indexOf(fn); if (i >= 0) cleanups.splice(i, 1); }; }
let handlersInstalled = false, stopping = false;
export function installSignalHandlers() {
  if (handlersInstalled) return; handlersInstalled = true;
  for (const [sig, n] of [["SIGINT", 2], ["SIGTERM", 15], ["SIGHUP", 1]]) process.on(sig, async () => {
    if (stopping) return; stopping = true;
    await Promise.race([Promise.allSettled(cleanups.map((f) => Promise.resolve().then(f))), new Promise((r) => setTimeout(r, 8000))]);
    releaseSlot(); process.exit(128 + n);
  });
}
export async function acquireSlot({ quiet = false } = {}) {
  if (process.env.BROWSER_SLOT_HELD === "1") { installSignalHandlers(); return null; } // the caller (slot run) already holds one for us
  const dir = slotDir(), n = Math.max(1, Number(process.env.BROWSER_SLOTS || 2));
  const minFree = Number(process.env.BROWSER_MIN_FREE_MB || 700);
  const maxWait = Number(process.env.BROWSER_SLOT_WAIT || 1800) * 1000;
  fs.mkdirSync(dir, { recursive: true });
  const t0 = Date.now(); let said = false;
  for (;;) {
    const free = memAvailableMb();
    if (free === null || free >= minFree) {
      for (let i = 0; i < n; i++) {
        const f = path.join(dir, `slot${i}`);
        try {
          fs.writeFileSync(f, String(process.pid), { flag: "wx" });
          held = f;
          process.on("exit", releaseSlot);
          installSignalHandlers();
          return f;
        } catch {
          try { const pid = Number(fs.readFileSync(f, "utf8")); if (!pid || !alive(pid)) fs.rmSync(f, { force: true }); } catch { /* raced */ }
        }
      }
    }
    if (Date.now() - t0 > maxWait)
      throw new Error(`no browser slot free after ${maxWait / 1000}s (${dir}, BROWSER_SLOTS=${n}, available memory ${free ?? "?"} MB, need ${minFree} MB)`);
    if (!said && !quiet) { process.stderr.write(`[browser] waiting for a slot (${dir}, ${n} slots, memory ${free ?? "?"} MB free)\n`); said = true; }
    await new Promise((r) => setTimeout(r, 1000 + Math.random() * 1500));
  }
}
export function releaseSlot() {
  if (!held) return;
  try { if (fs.readFileSync(held, "utf8") === String(process.pid)) fs.rmSync(held, { force: true }); } catch { /* gone */ }
  held = null;
}
// withBrowser(fn): slot -> launch -> fn(browser) -> close -> release, always.
export async function withBrowser(fn) {
  await acquireSlot();
  let browser;
  const off = onSignalCleanup(() => browser && browser.close().catch(() => {}));
  try {
    browser = await launch();
    return await fn(browser);
  } finally {
    off();
    if (browser) await browser.close().catch(() => {});
    releaseSlot();
  }
}

// ---------- output ----------
export function outDir(dir, dflt) {
  const d = path.resolve(dir || dflt);
  fs.mkdirSync(d, { recursive: true });
  return d;
}
export function writeJson(file, obj) { fs.writeFileSync(file, JSON.stringify(obj, null, 1) + "\n"); }
export function slug(u) {
  try {
    const x = new URL(u);
    const s = (x.pathname + (x.search ? "_" + x.search : "")).replace(/[^a-z0-9]+/gi, "_").replace(/^_|_$/g, "");
    return (s || "home").slice(0, 60);
  } catch { return String(u).replace(/[^a-z0-9]+/gi, "_").replace(/^_|_$/g, "").slice(0, 60) || "page"; }
}
export function nowIso() { return new Date().toISOString(); }
export function readJson(file, what = "file") {
  let txt;
  try { txt = fs.readFileSync(file, "utf8"); } catch { usageError(`cannot read ${what} ${file}`); }
  try { return JSON.parse(txt); } catch (e) { usageError(`${what} ${file} is not valid JSON: ${e.message}`); }
}
// Join a base URL and a path: absolute URLs pass through.
export function joinUrl(base, p) {
  if (/^[a-z]+:\/\//i.test(p) || p.startsWith("data:")) return p;
  if (!base) usageError(`relative path '${p}' needs --base URL`);
  return base.replace(/\/+$/, "") + (p.startsWith("/") ? p : "/" + p);
}
