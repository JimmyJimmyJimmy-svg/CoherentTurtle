// cli.mjs — entry for `organism browser <command>`. Each command lives in its own file; this file only dispatches,
// prints help, and maps errors to exit codes (2 usage, 5 Chromium/Playwright missing).
import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { UsageError, NoBrowser, MODULE_DIR, EXIT, withBrowser, slotDir, memAvailableMb, releaseSlot } from "./common.mjs";

const HELP = `usage: organism browser <command> [args]      (every command takes --help)

  setup [--pinned|--npm]       one-time install of Chromium for the checks. Mac (and Linux without Node.js): pinned
                               Node.js + playwright-core + Chrome Headless Shell, sha256-checked (~152 MB), into the
                               data folder. Linux with Node.js: npm ci (package-lock.json) + Playwright's installer
                               (--with-deps adds system libraries via sudo/apt). lib/install/browser.lock
  doctor                       show what is installed and whether Chromium starts
  fixture [PORT]               serve the bundled fixture site on 127.0.0.1 (default 8123) to try the commands on
  check URL|PATH ...           layout + legibility checks at 5 widths, screenshots, REPORT.md   (exit 1 on FAIL)
  capture --routes FILE        screenshot every route x state x width x theme, overflow + action checks
  runtime URL|PATH ...         script errors, console errors, failed requests, error screens   (exit 1 on FAIL)
  flow FLOW.json ...           drive a real user journey; check pages AND the request bodies the page sends
  review prepare|status        independent design review loop: pass folders, reviewer brief, max-5 gate
  slot status|run              shared browser/dev-server slots with a memory guard
  read URL [--proxy URL]       open one page and print its title and visible text as JSON (apps: turtle.web.read)
  assess SPEC.json --base URL --out DIR   check every requirement against evidence (DOM facts, screenshots);
                               "done" needs a different session's look for visual ones   (exit 1 on a failed check)
  assess-brief DIR [--look]    print the checker's task for an assess folder (what to look at, verdict shape)

Exit codes: 0 pass, 1 fail, 2 usage, 4 escalate (review), 5 Chromium or playwright-core not installed.
Docs: docs/BROWSER.md`;

const COMMANDS = { check: "check.mjs", capture: "capture.mjs", runtime: "runtime.mjs", flow: "flow.mjs", review: "review.mjs", slot: "slot.mjs", read: "read.mjs", assess: "assess.mjs", "assess-brief": "assess.mjs" };

function fileHelp(file) {
  const src = fs.readFileSync(path.join(MODULE_DIR, "lib", file), "utf8").split("\n");
  const out = [];
  for (const l of src) { if (!l.startsWith("//")) break; out.push(l.replace(/^\/\/ ?/, "")); }
  return out.join("\n");
}

// The npm path (the wrapper sends Macs, and boxes without Node.js, to lib/pinned.py instead). `npm ci` installs exactly
// package-lock.json and checks each package's sha512 integrity.
function setup(argv) {
  const npm = spawnSync("npm", ["ci", "--no-audit", "--no-fund", "--omit=dev", "--loglevel=error"], { cwd: MODULE_DIR, stdio: "inherit" });
  if (npm.status !== 0) { console.error("browser setup: npm ci failed (is Node.js 18+ with npm installed?). Without npm: organism browser setup --pinned"); return 1; }
  const cli = path.join(MODULE_DIR, "node_modules", "playwright-core", "cli.js");
  const args = [cli, "install", ...(argv.includes("--with-deps") ? ["--with-deps"] : []), "chromium"];
  const inst = spawnSync(process.execPath, args, { stdio: "inherit" });
  if (inst.status !== 0) { console.error("browser setup: Chromium download failed. Linux servers may also need system libraries: organism browser setup --with-deps (uses sudo/apt)"); return 1; }
  console.log("browser setup: done. Next: organism browser doctor");
  return 0;
}

async function doctor() {
  let ok = true;
  const say = (good, msg) => { console.log(`${good ? "ok  " : "FAIL"} ${msg}`); if (!good) ok = false; };
  const major = Number(process.versions.node.split(".")[0]);
  say(major >= 18, `node ${process.versions.node} (need 18+)`);
  let version = null;
  try {
    const pj = process.env.BROWSER_PLAYWRIGHT ? path.join(path.resolve(process.env.BROWSER_PLAYWRIGHT), "package.json") : path.join(MODULE_DIR, "node_modules", "playwright-core", "package.json");
    version = JSON.parse(fs.readFileSync(pj, "utf8")).version;
  } catch { /* missing */ }
  const where = process.env.BROWSER_PINNED === "1" ? " (pinned, organism browser setup)" : process.env.BROWSER_PLAYWRIGHT ? " (BROWSER_PLAYWRIGHT)" : "";
  say(!!version, version ? `playwright-core ${version}${where}` : "playwright-core not installed: run organism browser setup");
  console.log(`info node ${process.execPath}`);
  if (process.env.PLAYWRIGHT_BROWSERS_PATH) console.log(`info browsers ${process.env.PLAYWRIGHT_BROWSERS_PATH}`);
  if (version) {
    try { await withBrowser(async (b) => say(true, `Chromium starts (${b.version()})`)); }
    catch (e) { say(false, String(e.message).split("\n")[0]); }
  }
  console.log(`info slots ${slotDir()} size ${process.env.BROWSER_SLOTS || 2}; memory available ${memAvailableMb() ?? "?"} MB (min ${process.env.BROWSER_MIN_FREE_MB || 700})`);
  return ok ? 0 : EXIT.NO_BROWSER;
}

async function main() {
  const [cmd, ...rest] = process.argv.slice(2);
  if (!cmd || cmd === "help" || cmd === "-h" || cmd === "--help") { console.log(HELP); return cmd ? 0 : 2; }
  if (cmd === "setup") return setup(rest);
  if (cmd === "doctor") return doctor();
  if (!COMMANDS[cmd]) { console.error(`organism browser: unknown command '${cmd}'\n\n${HELP}`); return 2; }
  if (rest.includes("--help") || rest.includes("-h")) { console.log(fileHelp(COMMANDS[cmd])); return 0; }
  const mod = await import(`./${COMMANDS[cmd]}`);
  return cmd === "assess-brief" ? mod.runBrief(rest) : mod.run(rest);
}

main().then((code) => { releaseSlot(); process.exitCode = code ?? 0; }, (e) => {
  releaseSlot();
  if (e instanceof UsageError) { console.error(`organism browser: ${e.message}`); process.exitCode = EXIT.USAGE; }
  else if (e instanceof NoBrowser) { console.error(`organism browser: ${e.message}`); process.exitCode = EXIT.NO_BROWSER; }
  else { console.error(`organism browser: ${e && e.stack ? e.stack.split("\n").slice(0, 4).join("\n") : e}`); process.exitCode = 1; }
});
