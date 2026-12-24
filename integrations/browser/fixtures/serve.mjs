// serve.mjs — the local fixture site for tests and for trying the commands without a site of your own.
//   node integrations/browser/fixtures/serve.mjs [PORT]     (0 or none = a free port; prints the URL)
// Pages: / (passes check), /broken.html (fails on purpose), /signup.html (form; ?bug=nested sends the wrong body
// shape), /thanks.html, /login.html -> /account.html (cookie), /app.html (app shell that scrolls inside <main>),
// /leave.html (a link off the site, for assess), /boom (HTTP 500), /hang (never answers). API: POST /api/signup, GET /api/submissions, POST /api/login, GET /api/items (slow on purpose).
// Binds 127.0.0.1 only. Keeps submissions in memory.
import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), "site");
const TYPES = { ".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml", ".png": "image/png", ".json": "application/json" };
const submissions = [];
const json = (res, code, obj, extra = {}) => { res.writeHead(code, { "content-type": "application/json", ...extra }); res.end(JSON.stringify(obj)); };
const body = (req) => new Promise((r) => { let b = ""; req.on("data", (c) => { b += c; if (b.length > 1e5) req.destroy(); }); req.on("end", () => r(b)); });

const server = http.createServer(async (req, res) => {
  const u = new URL(req.url, "http://x");
  const cookie = req.headers.cookie || "";
  if (u.pathname === "/api/signup" && req.method === "POST") {
    let b; try { b = JSON.parse(await body(req)); } catch { return json(res, 400, { ok: false, error: "bad json" }); }
    if (!b.email || !/@/.test(b.email)) return json(res, 422, { ok: false, error: "email required" });
    const row = { id: submissions.length + 1, email: b.email, name: b.name || null, utm_source: b.utm_source ?? null, utm_campaign: b.utm_campaign ?? null };
    submissions.push(row); return json(res, 200, { ok: true, id: row.id });
  }
  if (u.pathname === "/api/submissions") return json(res, 200, submissions);
  if (u.pathname === "/api/login" && req.method === "POST") {
    let b; try { b = JSON.parse(await body(req)); } catch { b = {}; }
    if (b.password !== "fixture-password") return json(res, 401, { ok: false });
    return json(res, 200, { ok: true }, { "set-cookie": "fixture_session=1; Path=/; HttpOnly; SameSite=Lax" });
  }
  if (u.pathname === "/api/items") { await new Promise((r) => setTimeout(r, 300)); return json(res, 200, Array.from({ length: 40 }, (_, i) => ({ id: i + 1, name: `Item ${i + 1}` }))); }
  if (u.pathname === "/hang") return; // never answers (timeout tests)
  if (u.pathname === "/boom") { res.writeHead(500, { "content-type": "text/html" }); return res.end("<!doctype html><title>Error</title><p>Internal Server Error</p>"); }
  if (u.pathname === "/account.html" && !/fixture_session=1/.test(cookie)) { res.writeHead(302, { location: "/login.html" }); return res.end(); }
  let p = u.pathname === "/" ? "/index.html" : u.pathname;
  const f = path.join(ROOT, path.normalize(p).replace(/^(\.\.[/\\])+/, ""));
  if (!f.startsWith(ROOT) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) { res.writeHead(404, { "content-type": "text/html" }); return res.end("<!doctype html><meta name=viewport content='width=device-width'><title>Not found</title><h1>Page not found</h1>"); }
  res.writeHead(200, { "content-type": TYPES[path.extname(f)] || "application/octet-stream" });
  fs.createReadStream(f).pipe(res);
});
server.listen(Number(process.argv[2] || 0), "127.0.0.1", () => console.log(`fixture site: http://127.0.0.1:${server.address().port}`));
for (const s of ["SIGINT", "SIGTERM"]) process.on(s, () => server.close(() => process.exit(0)));
