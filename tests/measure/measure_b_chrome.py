#!/usr/bin/env python3
"""0.2 milestone B spike on a real Mac (GitHub runner): which way can Turtle drive the person's own Chrome?
  1. CDP remote debugging on the DEFAULT profile: does Chrome refuse it (Chrome 136+ guard)?  control: a temp profile.
  2. An unpacked extension: does branded Google Chrome still load --load-extension (removed in 137+)? Chrome for
     Testing (same engine) as the CI stand-in.
  3. Native Messaging: extension -> chrome.runtime.connectNative -> a stdio host (no port) -> reply; host manifest
     allowed_origins = this extension id only.
  4. chrome.debugger on a tab the extension opened itself (inside a "Turtle" tab group): read the page title via CDP,
     click a button, and report back through the host.
Writes a JSON report (r2: re-run, r1 got no Mac runner); never fails the job. Usage: measure_b_chrome.py <out.json>"""
import base64
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import http.server
from pathlib import Path

OUT = Path(sys.argv[1])
W = Path(tempfile.mkdtemp(prefix="bspike-", dir="/tmp")).resolve()
HOST_NAME = "to.organism.turtle.bridge_spike"
rep: dict = {"w": str(W)}
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def run(cmd, **kw):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=kw.pop("timeout", 120), **kw)
        return {"rc": r.returncode, "out": r.stdout[-1500:], "err": r.stderr[-1500:]}
    except Exception as e:      # noqa: BLE001
        return {"rc": "exc", "err": f"{type(e).__name__}: {e}"}


def port_free():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def devtools_up(port, wait=12.0):
    import urllib.request
    t = time.time()
    while time.time() - t < wait:
        try:
            return json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=2).read())
        except Exception:      # noqa: BLE001
            time.sleep(0.5)
    return None


def launch(binary, args, wait=12.0, port=None):
    p = subprocess.Popen([binary, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    up = devtools_up(port, wait) if port else None
    time.sleep(0 if port else wait)
    p.terminate()
    try:
        out, err = p.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        p.kill()
        out, err = p.communicate()
    return {"devtools": bool(up), "browser": (up or {}).get("Browser"), "err_tail": err[-800:]}


rep["chrome_present"] = Path(CHROME).exists()
if rep["chrome_present"]:
    rep["chrome_version"] = run([CHROME, "--version"])["out"].strip()
    # 1. default profile (no --user-data-dir) vs temp profile
    p1 = port_free()
    rep["cdp_default_profile"] = launch(CHROME, [f"--remote-debugging-port={p1}", "--no-first-run",
                                                 "--no-default-browser-check", "about:blank"], port=p1)
    p2 = port_free()
    rep["cdp_temp_profile"] = launch(CHROME, [f"--remote-debugging-port={p2}", f"--user-data-dir={W / 'ud-temp'}",
                                              "--no-first-run", "--no-default-browser-check", "about:blank"], port=p2)

# ---------------------------------------------------------------- the extension + host
key = subprocess.run(["openssl", "genrsa", "2048"], capture_output=True).stdout
der = subprocess.run(["openssl", "rsa", "-pubout", "-outform", "DER"], input=key, capture_output=True).stdout
ext_id = "".join(chr(ord("a") + int(c, 16)) for c in hashlib.sha256(der).hexdigest()[:32])
rep["ext_id"] = ext_id
ext = W / "ext"
ext.mkdir()
(ext / "manifest.json").write_text(json.dumps({
    "manifest_version": 3, "name": "Turtle bridge spike", "version": "0.0.1",
    "key": base64.b64encode(der).decode(),
    "permissions": ["nativeMessaging", "debugger", "tabs", "tabGroups"],
    "background": {"service_worker": "sw.js"}}))
(ext / "sw.js").write_text(r"""
const HOST = "%HOST%";
let port = null;
function send(m) { try { port && port.postMessage(m); } catch (e) {} }
async function drive(url) {
  const tab = await chrome.tabs.create({url, active: false});
  let group = null;
  try { group = await chrome.tabs.group({tabIds: [tab.id]}); await chrome.tabGroups.update(group, {title: "Turtle"}); }
  catch (e) { send({step: "group", error: String(e)}); }
  await new Promise(r => setTimeout(r, 1500));
  const target = {tabId: tab.id};
  try {
    await chrome.debugger.attach(target, "1.3");
    const t = await chrome.debugger.sendCommand(target, "Runtime.evaluate", {expression: "document.title", returnByValue: true});
    await chrome.debugger.sendCommand(target, "Runtime.evaluate", {expression: "document.getElementById('b').click()"});
    const c = await chrome.debugger.sendCommand(target, "Runtime.evaluate", {expression: "document.getElementById('out').textContent", returnByValue: true});
    // another tab the extension did NOT open: never driven (the rule is in the extension, checked here)
    const all = await chrome.tabs.query({});
    send({step: "drive", title: t.result.value, clicked: c.result.value, group, tabs: all.length});
    await chrome.debugger.detach(target);
    send({step: "detached"});
  } catch (e) { send({step: "drive", error: String(e)}); }
}
function start() {
  try {
    port = chrome.runtime.connectNative(HOST);
    port.onMessage.addListener(m => { if (m && m.cmd === "drive") drive(m.url); });
    port.onDisconnect.addListener(() => { const e = chrome.runtime.lastError; console.log("disc", e && e.message); });
    send({step: "hello", id: chrome.runtime.id});
  } catch (e) { console.log("connect failed", String(e)); }
}
chrome.runtime.onStartup.addListener(start);
chrome.runtime.onInstalled.addListener(start);
""".replace("%HOST%", HOST_NAME))
log = W / "host.log"
page_port = port_free()
host = W / "host.py"
host.write_text(f"""#!{sys.executable}
import json, struct, sys, time
log = open({str(log)!r}, "a")
def rd():
    h = sys.stdin.buffer.read(4)
    if len(h) < 4: return None
    n = struct.unpack("<I", h)[0]
    return json.loads(sys.stdin.buffer.read(n))
def wr(o):
    b = json.dumps(o).encode(); sys.stdout.buffer.write(struct.pack("<I", len(b)) + b); sys.stdout.buffer.flush()
log.write(json.dumps({{"argv": sys.argv[1:]}}) + "\\n"); log.flush()
while True:
    m = rd()
    if m is None: break
    log.write(json.dumps(m) + "\\n"); log.flush()
    if m.get("step") == "hello":
        wr({{"cmd": "drive", "url": "http://127.0.0.1:{page_port}/"}})
""")
host.chmod(0o755)
manifest = json.dumps({"name": HOST_NAME, "description": "spike", "path": str(host), "type": "stdio",
                       "allowed_origins": [f"chrome-extension://{ext_id}/"]})


class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"<title>Spike page</title><button id=b onclick=\"out.textContent='clicked'\">go</button>"
                         b"<p id=out>no</p>")

    def log_message(self, *a):
        pass


srv = http.server.ThreadingHTTPServer(("127.0.0.1", page_port), Page)
threading.Thread(target=srv.serve_forever, daemon=True).start()
nm_dirs = [Path.home() / "Library/Application Support/Google/Chrome/NativeMessagingHosts",
           Path.home() / "Library/Application Support/Google/Chrome for Testing/NativeMessagingHosts",
           Path.home() / "Library/Application Support/Chromium/NativeMessagingHosts"]


def try_ext(label, binary, extra=()):
    ud = W / f"ud-{label}"
    for d in [*nm_dirs, ud / "NativeMessagingHosts"]:
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{HOST_NAME}.json").write_text(manifest)
    if log.exists():
        log.unlink()
    r = launch(binary, [f"--user-data-dir={ud}", f"--load-extension={ext}",
                        f"--disable-extensions-except={ext}", "--no-first-run", "--no-default-browser-check",
                        *extra, "about:blank"], wait=20.0)
    r["host_log"] = log.read_text()[-2000:] if log.exists() else None
    return r


if rep["chrome_present"]:
    rep["ext_branded_headful"] = try_ext("branded", CHROME)
    rep["ext_branded_headless"] = try_ext("branded-hl", CHROME, ["--headless=new"])
# Chrome for Testing (same engine as Chrome; --load-extension still honoured there)
cft = run(["npx", "-y", "@puppeteer/browsers@2", "install", "chrome@stable", "--path", str(W / "cft")], timeout=600)
rep["cft_install"] = {k: cft.get(k) for k in ("rc", "out")}
cbin = next((p for p in (W / "cft").rglob("Google Chrome for Testing") if p.is_file() and os.access(p, os.X_OK)),
            None) if (W / "cft").exists() else None
rep["cft_bin"] = str(cbin) if cbin else None
if cbin:
    rep["cft_version"] = run([str(cbin), "--version"])["out"].strip()
    rep["ext_cft_headful"] = try_ext("cft", str(cbin))
    rep["ext_cft_headless"] = try_ext("cft-hl", str(cbin), ["--headless=new"])
    # an extension NOT in allowed_origins cannot reach the host: change the manifest's id
    good = manifest
    manifest = json.dumps({**json.loads(good), "allowed_origins": ["chrome-extension://" + "a" * 32 + "/"]})
    rep["ext_cft_wrong_origin"] = try_ext("cft-wrong", str(cbin))
    manifest = good
OUT.write_text(json.dumps(rep, indent=1))
print(json.dumps(rep, indent=1))
