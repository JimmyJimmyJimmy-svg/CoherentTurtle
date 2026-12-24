// render.mjs — the browser half of `organism video` (core/video/video.py writes a job file and runs this through the
// browser module's Node.js: `integrations/browser/browser __node render.mjs <job.json>`).
//
// Jobs: stills (one picture per time, with machine checks), render (every frame -> MP4/WebM), grab (frames decoded
// from a finished file), sheet (a contact sheet from pictures). The scene is a web page in the video folder that
// exposes render(t); frames are captured at exact times on a virtual clock (performance.now, Date.now,
// requestAnimationFrame, CSS/Web animations and Math.random are all driven by t), never in real time, so frame N of
// two runs is the same picture.
//
// Boundaries: the page is served from http://localhost/ by request interception: files inside the video folder, the
// vendored libraries (/_vendor/) and the lab page. Every other request is blocked and makes the job fail ("scenes
// must not use the network"); Chromium also gets a dead proxy and no DNS, so nothing reaches the network even outside
// interception. Files are written only inside the video folder (paths are checked here as well as in video.py).
// Prints one JSON line (the result) on stdout; progress on stderr.
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { spawn, spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { loadChromium, acquireSlot, releaseSlot, onSignalCleanup, NoBrowser } from "../../integrations/browser/lib/common.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const VENDOR = path.join(HERE, "vendor");
const LAB = path.join(HERE, "lab.html");
const ORIGIN = "http://localhost";            // the scene's origin
const LAB_ORIGIN = "http://127.0.0.1";       // the lab page: another origin, so scene code can never reach it
const FRAME_MS = Math.max(5, Number(process.env.VIDEO_FRAME_TIMEOUT_S || 120)) * 1000;   // one frame may take this long
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript", ".json": "application/json",
  ".css": "text/css", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
  ".svg": "image/svg+xml", ".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf", ".otf": "font/otf",
  ".glb": "model/gltf-binary", ".gltf": "model/gltf+json", ".bin": "application/octet-stream", ".hdr": "application/octet-stream",
  ".mp4": "video/mp4", ".webm": "video/webm", ".txt": "text/plain" };

class Refused extends Error {}
const say = (s) => process.stderr.write(`[video] ${s}\n`);

function inside(root, p) {
  const r = fs.realpathSync(root);
  const abs = path.resolve(r, p);
  if (abs !== r && !abs.startsWith(r + path.sep)) throw new Refused(`${p} is outside the video folder`);
  return abs;
}
// A file under base by URL path, with no link leading out of base. null when missing.
function served(base, rel) {
  const r = fs.realpathSync(base);
  const abs = path.resolve(r, "." + path.sep + rel);
  if (abs !== r && !abs.startsWith(r + path.sep)) return null;
  let real;
  try { real = fs.realpathSync(abs); } catch { return null; }
  if (!real.startsWith(r + path.sep) || !fs.statSync(real).isFile()) return null;
  return real;
}
function outFile(root, rel) {
  const abs = inside(root, rel);
  fs.mkdirSync(path.dirname(abs), { recursive: true });
  inside(root, path.relative(fs.realpathSync(root), path.dirname(abs)) || ".");      // the folder chain stays inside
  try { if (fs.lstatSync(abs).isSymbolicLink()) throw new Refused(`${rel} is a link`); } catch (e) { if (e instanceof Refused) throw e; }
  return abs;
}
const sha = (buf) => crypto.createHash("sha256").update(buf).digest("hex");

// The virtual clock, installed before any scene script runs.
// Date (also new Date()), performance.now, requestAnimationFrame, setTimeout/setInterval (once the first frame is
// asked for; loading code keeps real timers), Web/CSS animations, Math.random and crypto random values (seeded).
const CLOCK = `(() => {
  let now = 0, seed = 0x2545F491, started = false;
  const q = [];
  const rnd = () => { seed = (seed + 0x6D2B79F5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  Math.random = rnd;
  const base = Date.UTC(2026, 0, 1), RealDate = Date;
  class VDate extends RealDate { constructor(...a) { if (a.length === 0) super(base + now); else super(...a); }
    static now() { return base + now; } }
  window.Date = VDate;
  performance.now = () => now;
  if (window.crypto) {
    crypto.getRandomValues = (arr) => { const u = new Uint8Array(arr.buffer, arr.byteOffset, arr.byteLength);
      for (let i = 0; i < u.length; i++) u[i] = Math.floor(rnd() * 256); return arr; };
    crypto.randomUUID = () => "10000000-1000-4000-8000-100000000000".replace(/[018]/g, (c) =>
      (c ^ (Math.floor(rnd() * 256) & (15 >> (c / 4)))).toString(16));
  }
  window.requestAnimationFrame = (cb) => { q.push(cb); return q.length; };
  window.cancelAnimationFrame = (id) => { if (q[id - 1]) q[id - 1] = null; };
  const rs = window.setTimeout.bind(window), ri = window.setInterval.bind(window);
  const rc = window.clearTimeout.bind(window), rci = window.clearInterval.bind(window);
  const timers = new Map(); let tid = 1e6;
  const add = (fn, ms, args, every) => { const id = ++tid;
    timers.set(id, { at: now + Math.max(0, +ms || 0), fn, args, every: every ? Math.max(1, +ms || 0) : 0 }); return id; };
  window.setTimeout = (fn, ms, ...args) => started ? add(fn, ms, args, false) : rs(fn, ms, ...args);
  window.setInterval = (fn, ms, ...args) => started ? add(fn, ms, args, true) : ri(fn, ms, ...args);
  window.clearTimeout = (id) => { if (!timers.delete(id)) rc(id); };
  window.clearInterval = (id) => { if (!timers.delete(id)) rci(id); };
  const runTimers = () => {
    for (let n = 0; n < 10000; n++) {
      let best = null;
      for (const [id, x] of timers) if (x.at <= now && (!best || x.at < best[1].at || (x.at === best[1].at && id < best[0]))) best = [id, x];
      if (!best) return;
      const [id, x] = best;
      if (x.every) x.at += x.every; else timers.delete(id);
      if (typeof x.fn === "function") { try { x.fn(...x.args); } catch (e) { console.error(e); } }
    }
  };
  window.__videoTick = async (t) => {
    started = true;
    now = t * 1000;
    runTimers();
    for (const a of document.getAnimations()) { try { a.pause(); a.currentTime = now; } catch (e) {} }
    const cbs = q.splice(0);
    for (const cb of cbs) if (cb) cb(now);
    if (typeof window.render === "function") await window.render(t);
    for (const a of document.getAnimations()) { try { a.pause(); a.currentTime = now; } catch (e) {} }
  };
})();`;

// A step of the scene that does not finish in time (an endless loop, a promise that never settles) ends the job:
// the browser is closed, which stops the page whatever it is doing.
async function deadline(env, p, what, ms = FRAME_MS) {
  let timer;
  const to = new Promise((_, bad) => { timer = setTimeout(() => bad(new Refused(
    `the scene did not finish ${what} within ${ms / 1000} s (an endless loop or a promise that never settles?)`)), ms); });
  try { return await Promise.race([p, to]); }
  catch (e) { if (e instanceof Refused) { env.dead = true; await env.close(); } throw e; }
  finally { clearTimeout(timer); }
}

// The part of a box that ancestors which really clip it leave visible. Only ancestors that clip count: html and
// body never (a 0-px body with overflow:hidden and absolute children is common; check round test.2), and an
// absolute/fixed box escapes every clipper below its containing block (CSS: overflow clips only descendants whose
// containing-block chain passes through it). Shared by TEXTS and TEXT_BOXES.
const CLIP_BOX = `function __clipBox(el, cs, x0, y0, x1, y1) {
  let escAbs = cs.position === "absolute", escFixed = cs.position === "fixed";
  for (let e = el.parentElement; e && e !== document.body && e !== document.documentElement; e = e.parentElement) {
    const o = getComputedStyle(e);
    const cbFixed = o.transform !== "none" || o.filter !== "none" || o.perspective !== "none" || /paint|layout|strict|content/.test(o.contain || "");
    const cbAbs = cbFixed || o.position !== "static";
    const escaping = escFixed ? !cbFixed : escAbs ? !cbAbs : false;
    const clips = !(o.overflowX === "visible" && o.overflowY === "visible" && o.clipPath === "none");
    if (!escaping && clips) {
      const b = e.getBoundingClientRect();
      x0 = Math.max(x0, b.left); y0 = Math.max(y0, b.top); x1 = Math.min(x1, b.right); y1 = Math.min(y1, b.bottom);
    }
    if (escFixed && cbFixed) escFixed = false;
    if (escAbs && cbAbs) escAbs = false;
    if (!escFixed && !escAbs) { escFixed = o.position === "fixed"; escAbs = o.position === "absolute"; }
  }
  return [x0, y0, x1, y1];
}`;

// What the page shows as text: every visible element with its own text, its box, size, colour and opacity.
const TEXTS = `(() => {
  ${CLIP_BOX}
  const out = [];
  const all = document.body ? document.body.querySelectorAll("*") : [];
  for (const el of all) {
    if (["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE"].includes(el.tagName)) continue;
    const own = [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join("").trim();
    if (!own) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === "hidden" || cs.display === "none") continue;
    let op = 1;
    for (let e = el; e && e.nodeType === 1; e = e.parentElement) op *= parseFloat(getComputedStyle(e).opacity || "1");
    if (op < 0.05) continue;
    const range = document.createRange(); range.selectNodeContents(el);
    const full = range.getBoundingClientRect();
    if (full.width < 1 || full.height < 1) continue;
    // what a mask shows of it: the box cut by every ancestor that clips its content (words rising out of a mask are
    // judged by the part that is visible, and not at all while most of them are still hidden)
    const [x0, y0, x1, y1] = __clipBox(el, cs, full.left, full.top, full.right, full.bottom);
    const shown = Math.max(0, x1 - x0) * Math.max(0, y1 - y0) / (full.width * full.height);
    if (shown < 0.5) continue;
    const r = { x: x0, y: y0, width: x1 - x0, height: y1 - y0 };
    const m = cs.color.match(/[\\d.]+/g) || ["0", "0", "0", "1"];
    out.push({ text: own.slice(0, 80), size: parseFloat(cs.fontSize), opacity: op * (m[3] !== undefined ? parseFloat(m[3]) : 1),
      color: [+m[0], +m[1], +m[2]], rect: { x: r.x, y: r.y, w: r.width, h: r.height } });
  }
  return out;
})()`;
// Where visible words are, as fractions of the window [x0, y0, x1, y1]: each own text node's box (not its element's,
// which may hold a canvas), cut by what clips it, skipping hidden and transparent text; the 200 largest.
const TEXT_BOXES = `(() => {
  ${CLIP_BOX}
  const W = innerWidth || 1, H = innerHeight || 1, out = [];
  const all = document.body ? document.body.querySelectorAll("*") : [];
  for (const el of all) {
    if (["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE"].includes(el.tagName)) continue;
    const nodes = [...el.childNodes].filter((n) => n.nodeType === 3 && n.textContent.trim());
    if (!nodes.length) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === "hidden" || cs.display === "none") continue;
    let op = 1;
    for (let e = el; e && e.nodeType === 1; e = e.parentElement) op *= parseFloat(getComputedStyle(e).opacity || "1");
    if (op < 0.05) continue;
    for (const n of nodes) {
      const range = document.createRange(); range.selectNode(n);
      const r = range.getBoundingClientRect();
      if (r.width < 1 || r.height < 1) continue;
      const [x0, y0, x1, y1] = __clipBox(el, cs, r.left, r.top, r.right, r.bottom);
      const a0 = Math.max(0, x0), b0 = Math.max(0, y0), a1 = Math.min(W, x1), b1 = Math.min(H, y1);
      if (a1 - a0 < 1 || b1 - b0 < 1) continue;
      out.push([a0 / W, b0 / H, a1 / W, b1 / H]);
    }
  }
  out.sort((p, q) => (q[2] - q[0]) * (q[3] - q[1]) - (p[2] - p[0]) * (p[3] - p[1]));
  return out.slice(0, 200);
})()`;
const HIDE_TEXT = `* { color: transparent !important; text-shadow: none !important; -webkit-text-stroke: 0 !important;
  caret-color: transparent !important; text-decoration-color: transparent !important; }`;

async function openContext(job) {
  const chromium = await loadChromium();
  const args = ["--enable-unsafe-swiftshader", "--force-color-profile=srgb", "--hide-scrollbars", "--mute-audio",
    "--disable-lcd-text", "--font-render-hinting=none", "--proxy-server=http://127.0.0.1:9", "--proxy-bypass-list=<-loopback>",
    "--host-resolver-rules=MAP * ~NOTFOUND", "--disable-background-networking", "--disable-component-update",
    "--disable-features=WebRtcHideLocalIpsWithMdns", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp"];
  if (process.env.VIDEO_SOFTWARE_GL === "1" || process.platform === "linux") args.push("--use-angle=swiftshader");
  if (process.env.BROWSER_NO_SANDBOX === "1") args.push("--no-sandbox");
  const opts = { headless: true, args };
  if (process.env.BROWSER_CHROMIUM_PATH) opts.executablePath = process.env.BROWSER_CHROMIUM_PATH;
  let browser;
  try { browser = await chromium.launch(opts); } catch (e) {
    const m = String(e.message || e);
    if (/Executable doesn't exist|not found|ENOENT|missing dependencies/i.test(m))
      throw new NoBrowser(`Chromium is not installed or cannot start (${m.split("\n")[0]}). Run: organism browser setup`);
    throw e;
  }
  const off = onSignalCleanup(() => browser.close().catch(() => {}));
  const blocked = [];
  const ctx = await browser.newContext({ viewport: { width: job.width, height: job.height }, deviceScaleFactor: 1,
    acceptDownloads: false, serviceWorkers: "block", colorScheme: "light", reducedMotion: "no-preference" });
  await ctx.route("**/*", async (route) => {
    const u = new URL(route.request().url());
    let file = null;
    if ((u.origin === ORIGIN || u.origin === LAB_ORIGIN) && route.request().method() === "GET") {
      const p = decodeURIComponent(u.pathname);
      if (p === "/_lab.html") file = u.origin === LAB_ORIGIN ? LAB : null;
      else if (p.startsWith("/_vendor/")) file = served(VENDOR, p.slice("/_vendor/".length));
      else file = served(job.root, p.replace(/^\/+/, ""));
    }
    if (!file) {
      if (u.origin !== ORIGIN && u.origin !== LAB_ORIGIN) blocked.push(u.href.slice(0, 200));
      return route.fulfill({ status: 404, contentType: "text/plain", body: "not here" }).catch(() => {});
    }
    return route.fulfill({ status: 200, body: fs.readFileSync(file), headers: {
      "content-type": TYPES[path.extname(file).toLowerCase()] || "application/octet-stream", "cache-control": "no-store" } });
  });
  ctx.on("websocket", (ws) => blocked.push(ws.url().slice(0, 200)));
  let closed = false;
  const close = async () => { if (closed) return; closed = true; off(); await browser.close().catch(() => {}); };
  return { browser, ctx, blocked, close };
}

function checkBlocked(blocked) {
  if (blocked.length) throw new Refused(`the scene tried to reach the network (${[...new Set(blocked)].slice(0, 3).join(", ")}): ` +
    "scenes must not use the network; put every file the scene needs in the video folder");
}

async function openScene(env, job) {
  const page = await env.ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e.message || e).slice(0, 300)));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text().slice(0, 300)); });
  await page.addInitScript(CLOCK);
  // how the scene is being shot: the starter's engine reads it (frame rate for the shutter, draft = no finish)
  const shotInfo = { fps: job.fps, draft: !!job.draft, finish: job.finish && typeof job.finish === "object" ? job.finish : {} };
  await page.addInitScript(`window.__video = Object.freeze(${JSON.stringify(shotInfo)});`);
  const scene = served(job.root, job.scene);
  if (!scene) throw new Refused(`no scene at ${job.scene} in the video folder`);
  const rel = path.relative(fs.realpathSync(job.root), scene).split(path.sep).map(encodeURIComponent).join("/");
  await deadline(env, page.goto(`${ORIGIN}/${rel}`, { waitUntil: "load", timeout: 60000 }), "loading the page", 75000);
  const ok = await page.waitForFunction(() => typeof window.render === "function" || window.sceneReady !== undefined,
    null, { timeout: FRAME_MS }).then(() => true, () => false);       // a heavy scene on a small machine may take a while
  if (!ok) throw new Refused(`the scene defines no render(t) (window.render) within ${FRAME_MS / 1000} s${errors.length ? ": " + errors[0] : ""}`);
  await deadline(env, page.evaluate(async () => { if (window.sceneReady) await window.sceneReady; if (document.fonts) await document.fonts.ready; }),
    "loading (sceneReady)");
  if (!(await deadline(env, page.evaluate(() => typeof window.render === "function"), "loading")))
    throw new Refused("the scene defines no render(t) (window.render)");
  checkBlocked(env.blocked);
  return { page, errors };
}

async function openLab(env) {
  const lab = await env.ctx.newPage();
  // The writer exists only in the lab page (another origin than the scene), and answers only its main frame. A write
  // may start anywhere up to the current end of the file (the muxer patches its header), never beyond it.
  await lab.exposeBinding("vwrite", (src, b64, pos) => {
    if (src.page !== lab || src.frame !== lab.mainFrame() || !String(src.frame.url()).startsWith(LAB_ORIGIN + "/_lab.html"))
      throw new Error("refused: not the lab page");
    if (!env.fd) throw new Error("no output open");
    if (typeof b64 !== "string" || !Number.isInteger(pos) || pos < 0 || pos > (env.written || 0))
      throw new Error("refused: write outside the file");
    const b = Buffer.from(b64, "base64");
    fs.writeSync(env.fd, b, 0, b.length, pos);
    env.written = Math.max(env.written || 0, pos + b.length);
  });
  await lab.goto(`${LAB_ORIGIN}/_lab.html`, { waitUntil: "load" });
  await lab.waitForFunction(() => window.labReady === true, null, { timeout: 30000 });
  return lab;
}

async function shoot(env, page, t) {
  return await deadline(env, (async () => {
    await page.evaluate((x) => window.__videoTick(x), t);
    return await page.screenshot({ type: "png", animations: "allow", caret: "initial", scale: "css", timeout: 0 });
  })(), `the frame at ${t} s`);
}

// One picture per time, each measured; texts checked when asked.
async function stills(job) {
  const env = await openContext(job);
  try {
    const { page, errors } = await openScene(env, job);
    const lab = await openLab(env);
    const shots = [];
    for (let i = 0; i < job.shots.length; i++) {
      const s = job.shots[i];
      const png = await shoot(env, page, s.t);
      checkBlocked(env.blocked);
      const st = await lab.evaluate(([id, b]) => window.lab.measure(id, b), [String(i), png.toString("base64")]);
      const r = { t: s.t, sha256: sha(png), ...st };
      if (s.out) { fs.writeFileSync(outFile(job.root, s.out), png); r.out = s.out; }
      if (s.text) {
        const texts = await deadline(env, page.evaluate(TEXTS), `reading the text at ${s.t} s`);
        if (texts.length) {
          const h = await page.addStyleTag({ content: HIDE_TEXT });
          const bg = await page.screenshot({ type: "png", animations: "allow", scale: "css" });
          await h.evaluate((n) => n.remove());
          r.texts = await lab.evaluate(([b, tx]) => window.lab.textContrast(b, tx), [bg.toString("base64"), texts]);
        } else r.texts = [];
      }
      shots.push(r);
      if (job.shots.length > 4 && (i + 1) % 10 === 0) say(`${i + 1}/${job.shots.length} pictures`);
    }
    const diffs = [];
    for (const [a, b] of job.diffs || []) diffs.push({ a, b, diff: await lab.evaluate(([x, y]) => window.lab.diff(x, y), [String(a), String(b)]) });
    return { shots, diffs, errors };
  } finally { await env.close(); }
}

function ffmpegPlan() {
  const bin = process.env.VIDEO_FFMPEG || "ffmpeg";
  const r = spawnSync(bin, ["-hide_banner", "-encoders"], { encoding: "utf8" });
  if (r.status !== 0) return null;
  if (/\blibx264\b/.test(r.stdout)) return { bin, ext: ".mp4", container: "mp4", codec: "h264 (libx264)", args: ["-c:v", "libx264", "-preset", "slow", "-crf", "16", "-pix_fmt", "yuv420p", "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv", "-movflags", "+faststart"] };
  if (/\blibvpx-vp9\b/.test(r.stdout)) return { bin, ext: ".webm", container: "webm", codec: "vp9 (libvpx)", args: ["-c:v", "libvpx-vp9", "-crf", "20", "-b:v", "0", "-row-mt", "1", "-pix_fmt", "yuv420p", "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"] };
  if (/\bmpeg4\b/.test(r.stdout)) return { bin, ext: ".mp4", container: "mp4", codec: "mpeg4", args: ["-c:v", "mpeg4", "-q:v", "2", "-pix_fmt", "yuv420p", "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"] };
  return null;
}

// Every frame, in order, at exact times; encoded as it goes. Kept stills are written as PNG too.
async function render(job) {
  const env = await openContext(job);
  const total = Math.round(job.seconds * job.fps);
  const keep = new Map((job.keep || []).map((k) => [Math.min(total - 1, Math.max(0, Math.round(k.t * job.fps))), k.out]));
  const base = job.out.replace(/\.(mp4|webm)$/i, "");
  let file = null, info = null, ff = null, ffDone = null, partFile = null;
  try {
    const { page, errors } = await openScene(env, job);
    const lab = await openLab(env);
    const want = job.encoder || "auto";
    if (want !== "ffmpeg") {
      const bitrate = Math.round(Math.max(job.minBitrate || 0, job.width * job.height * job.fps * (job.bitsPerPixel || 0.2)));
      partFile = outFile(job.root, base + ".part");
      env.fd = fs.openSync(partFile, "w");                     // the muxer writes its header as soon as it starts
      info = await lab.evaluate((o) => window.lab.encStart(o), { width: job.width, height: job.height, fps: job.fps, prefer: job.prefer || "mp4", bitrate });
      if (info.container) {
        file = outFile(job.root, base + "." + info.container);
        info.encoder = "webcodecs";
      } else {
        fs.closeSync(env.fd); env.fd = null; fs.rmSync(partFile, { force: true });
        if (want === "webcodecs") throw new Refused(`this Chromium cannot encode video (${info.tried.join(", ")})`);
      }
    }
    if (!file) {
      const plan = ffmpegPlan();
      if (!plan) throw new Refused("no video encoder: this Chromium has no WebCodecs encoder and no ffmpeg is installed (any ffmpeg on PATH, or VIDEO_FFMPEG=/path)");
      file = outFile(job.root, base + plan.ext);
      partFile = file + ".part";
      ff = spawn(plan.bin, ["-hide_banner", "-loglevel", "error", "-y", "-f", "image2pipe", "-framerate", String(job.fps), "-i", "-",
        ...plan.args, "-r", String(job.fps), "-f", plan.container === "mp4" ? "mp4" : "webm", partFile], { stdio: ["pipe", "ignore", "pipe"] });
      let ferr = "";
      ff.stderr.on("data", (d) => { ferr += d; });
      ffDone = new Promise((ok) => ff.on("close", (code) => ok({ code, err: ferr })));
      info = { container: plan.container, codec: plan.codec, encoder: "ffmpeg" };
    }
    const hashes = [], frames = [];
    const t0 = Date.now();
    let prevBoxes = [];
    for (let i = 0; i < total; i++) {
      const t = i / job.fps;
      const png = await shoot(env, page, t);
      // where words are (this frame and the one before), left out of the frame-to-frame change
      const boxes = await deadline(env, page.evaluate(TEXT_BOXES), `the text boxes at ${t} s`);
      const mask = [prevBoxes, boxes]; prevBoxes = boxes;
      if (i % 30 === 0) checkBlocked(env.blocked);
      hashes.push(sha(png).slice(0, 32));
      let st;
      if (ff) {
        if (!ff.stdin.write(png)) await new Promise((ok) => ff.stdin.once("drain", ok));
        st = await lab.evaluate(([id, b]) => window.lab.measure(id, b), [String(i % 2), png.toString("base64")]);
        const dd = i ? await lab.evaluate(([x, y, m]) => window.lab.diffPair(x, y, m), [String((i - 1) % 2), String(i % 2), mask]) : null;
        st.jump = dd ? dd.raw : 0; st.jumpM = dd ? dd.masked : 0;
      } else {
        st = await lab.evaluate(([b, n, m]) => window.lab.encAdd(b, n, m), [png.toString("base64"), i, mask]);
      }
      frames.push([+st.mean, +st.std, +st.jump, +st.jumpM]);   // change: all pixels; and without the words
      if (keep.has(i)) fs.writeFileSync(outFile(job.root, keep.get(i)), png);
      if ((i + 1) % Math.max(1, job.fps) === 0 || i === total - 1) {
        const el = (Date.now() - t0) / 1000;
        say(`frame ${i + 1}/${total} (${(el / (i + 1)).toFixed(2)} s a frame, about ${Math.round((el / (i + 1)) * (total - i - 1))} s left)`);
      }
    }
    checkBlocked(env.blocked);
    if (ff) {
      ff.stdin.end();
      const r = await ffDone;
      if (r.code !== 0) throw new Refused(`ffmpeg failed: ${r.err.trim().slice(-300)}`);
    } else {
      const r = await lab.evaluate(() => window.lab.encEnd());
      fs.closeSync(env.fd); env.fd = null;
      info.frames = r.frames;
    }
    // the file must be what the encoder wrote: the right kind, every byte accounted for (Python probes it fully)
    const head = Buffer.alloc(12), fd = fs.openSync(partFile, "r");
    fs.readSync(fd, head, 0, 12, 0); fs.closeSync(fd);
    const kind = head.subarray(4, 8).toString("latin1") === "ftyp" ? "mp4" : head.readUInt32BE(0) === 0x1a45dfa3 ? "webm" : null;
    if (kind !== info.container) throw new Refused(`the encoded file is not a ${info.container} file`);
    if (!ff && fs.statSync(partFile).size !== env.written) throw new Refused("the encoded file has bytes the encoder did not write");
    fs.renameSync(partFile, file);
    return { file: path.relative(fs.realpathSync(job.root), file), ...info, frames: total, fps: job.fps, width: job.width,
      height: job.height, seconds: total / job.fps, hashes, stats: frames, errors, elapsed: (Date.now() - t0) / 1000 };
  } finally {
    if (env.fd) { try { fs.closeSync(env.fd); } catch { /* closed */ } }
    if (ff && ff.exitCode === null) { try { ff.kill("SIGKILL"); } catch { /* gone */ } }
    if (partFile && fs.existsSync(partFile)) fs.rmSync(partFile, { force: true });
    await env.close();
  }
}

// Frames decoded from a finished file (what the viewer will see), each measured.
async function grab(job) {
  const env = await openContext(job);
  try {
    const lab = await openLab(env);
    const rel = served(job.root, job.video);
    if (!rel) throw new Refused(`no video at ${job.video} in the video folder`);
    const url = `${LAB_ORIGIN}/` + path.relative(fs.realpathSync(job.root), rel).split(path.sep).map(encodeURIComponent).join("/");
    const meta = await lab.evaluate((u) => window.lab.openVideo(u), url);
    const shots = [];
    for (let i = 0; i < job.shots.length; i++) {
      const s = job.shots[i];
      const g = await lab.evaluate((t) => window.lab.grab(t), s.t + 0.5 / job.fps);   // the middle of the frame: never the one before
      const png = Buffer.from(g.png, "base64");
      await lab.evaluate(([id, b]) => window.lab.measure(id, b), [String(i), g.png]);
      const r = { t: s.t, mean: g.mean, std: g.std, clip: g.clip, clipEdge: g.clipEdge, sha256: sha(png) };
      if (s.out) { fs.writeFileSync(outFile(job.root, s.out), png); r.out = s.out; }
      const ref = s.ref ? served(job.root, s.ref) : null;          // the same frame as rendered: what encoding lost
      if (ref) r.psnr = await lab.evaluate(([x, y]) => window.lab.psnr(x, y), [fs.readFileSync(ref).toString("base64"), g.png]);
      shots.push(r);
    }
    const diffs = [];
    for (const [a, b] of job.diffs || []) diffs.push({ a, b, diff: await lab.evaluate(([x, y]) => window.lab.diff(x, y), [String(a), String(b)]) });
    return { meta, shots, diffs };
  } finally { await env.close(); }
}

async function sheet(job) {
  const env = await openContext({ ...job, width: 800, height: 600 });
  try {
    const lab = await openLab(env);
    const rows = job.rows.map((r) => ({ name: r.name, cells: r.cells.map((c) => {
      const f = served(job.root, c.path);
      if (!f) throw new Refused(`no picture at ${c.path} in the video folder`);
      return { label: c.label, png: fs.readFileSync(f).toString("base64") };
    }) }));
    const b64 = await lab.evaluate((o) => window.lab.sheet(o), { rows, cellWidth: job.cellWidth || 384, title: job.title || "" });
    const buf = Buffer.from(b64, "base64");
    fs.writeFileSync(outFile(job.root, job.out), buf);
    return { out: job.out, bytes: buf.length };
  } finally { await env.close(); }
}

async function main() {
  const jf = process.argv[2];
  if (!jf) { console.error("usage: render.mjs <job.json>   (run by organism video)"); process.exit(2); }
  const job = JSON.parse(fs.readFileSync(jf, "utf8"));
  job.root = fs.realpathSync(job.root);
  const fn = { stills, render, grab, sheet }[job.cmd];
  if (!fn) { console.error(`render.mjs: unknown job ${job.cmd}`); process.exit(2); }
  await acquireSlot();
  try {
    const out = await fn(job);
    process.stdout.write(JSON.stringify({ ok: true, ...out }) + "\n");
  } finally { releaseSlot(); }
}

main().catch((e) => {
  const kind = e instanceof NoBrowser ? "no_browser" : e instanceof Refused ? "refused" : "error";
  process.stdout.write(JSON.stringify({ ok: false, kind, error: String(e.message || e).split("\n").slice(0, 3).join(" ") }) + "\n");
  process.exit(kind === "no_browser" ? 5 : kind === "refused" ? 3 : 1);
});
