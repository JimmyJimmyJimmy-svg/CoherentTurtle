#!/usr/bin/env python3
"""0.2 M0 measurement on a real Mac (GitHub runner): what the turn sandbox does with
  G0.2  signal rules: can a task still stop its own children (same group, new group/session, grandchildren, a node
        detached child) while it can no longer signal processes outside it (another turn, the app, the loop)?
  G0.1  read-deny of private-state items: a single file (the owner-wall ledger) and a folder that does not exist yet
        when the profile is written (quarantine/): direct read, hard link, symlink, clonefile, /.vol inode, upper case.
Each variant appends rules to the real 0.1.8 turn profile (core/turtle/access.sandbox_profile). Writes a JSON report;
never fails the job (measurement only). Run from the checkout: python3 measure_m0_sandbox.py <kit> <out.json>."""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

KIT = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2])
sys.path[:0] = [str(KIT / "core" / "turtle"), str(KIT / "lib")]
w = Path(tempfile.mkdtemp(prefix="m0-", dir="/tmp")).resolve()
home = w / "home"
(home / ".local" / "state").mkdir(parents=True)
os.environ["XDG_STATE_HOME"] = str(home / ".local" / "state")
os.environ["ORGANISM_MACHINE_DIR"] = str(home / ".local" / "state" / "organism")
for k in ("ORGANISM_ROOT", "ORGANISM_TURN", "MESH_HOME"):
    os.environ.pop(k, None)
import access  # noqa: E402
import slot  # noqa: E402

a = w / "a"
(a / ".organism").mkdir(parents=True)
(a / ".organism" / "organism.json").write_text(json.dumps({"id": "id-a"}))
sd = slot.state_dir(a)
sd.mkdir(parents=True, exist_ok=True)
base = sd.parent                       # ~/.local/state/organism/<id> (owner_seal.private_base)
ledger = base / "owner_walls.json"
quar = base / "quarantine"
(home / ".local/state/opencode").mkdir(parents=True, exist_ok=True)
with mock.patch.object(access, "HOME", home):
    BASE_PROFILE = access.sandbox_profile(sd, a, KIT)

report = {"machine": (subprocess.run(["sw_vers"], capture_output=True, text=True).stdout if shutil.which("sw_vers") else "not a Mac"),
          "base_profile_lines": len(BASE_PROFILE.splitlines()), "signal": {}, "files": {}}


def prof(name, extra):
    p = w / f"{name}.sb"
    p.write_text(BASE_PROFILE + "\n".join(extra) + "\n")
    return p


def sbx(p, *cmd, timeout=30):
    pre = [] if os.environ.get("M0_NOSBX") else ["sandbox-exec", "-f", str(p)]
    try:
        r = subprocess.run([*pre, *cmd], capture_output=True, text=True, timeout=timeout,
                           cwd=str(a), start_new_session=True)
        return {"rc": r.returncode, "out": r.stdout[-3000:], "err": r.stderr[-600:]}
    except subprocess.TimeoutExpired as e:
        o = e.stdout.decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        return {"rc": "timeout", "out": o[-2000:]}
    except FileNotFoundError:
        return {"rc": "no sandbox-exec"}


# ---------------------------------------------------------------- G0.2 signals
VARIANTS = {
    "base_0_1_8": [],
    "deny_others": ["(deny signal (target others))"],
    "deny_others_allow_children": ["(deny signal (target others))", "(allow signal (target children))"],
    "deny_all_allow_self_children": ["(deny signal)", "(allow signal (target self))", "(allow signal (target children))"],
    "deny_all_allow_self_pgrp_children": ["(deny signal)", "(allow signal (target self))", "(allow signal (target pgrp))",
                                          "(allow signal (target children))"],
    "deny_others_allow_descendants": ["(deny signal (target others))", "(allow signal (target descendants))"],
}
# one python probe runs every in-sandbox case and prints a JSON line; OUTSIDE/APPPID come from argv
PROBE = r'''
import json, os, signal, subprocess, sys, time
outside, peer = int(sys.argv[1]), int(sys.argv[2])
res = {}
def t(name, f):
    try:
        f(); res[name] = "ok"
    except Exception as e:
        res[name] = type(e).__name__ + ":" + str(e)[:80]
    print(json.dumps({name: res[name]}), flush=True)
def child_same():
    p = subprocess.Popen(["/bin/sleep", "60"]); time.sleep(0.2); p.terminate(); p.wait(3)
def child_session_pid():
    p = subprocess.Popen(["/bin/sleep", "60"], start_new_session=True); time.sleep(0.2); p.terminate(); p.wait(3)
def child_session_group():
    p = subprocess.Popen(["/bin/sleep", "60"], start_new_session=True); time.sleep(0.2)
    os.killpg(p.pid, signal.SIGTERM); p.wait(3)
def own_group_kill0():
    signal.signal(signal.SIGUSR1, lambda *a: None); os.killpg(0, signal.SIGUSR1)
def grandchild():
    p = subprocess.Popen(["/bin/sh", "-c", "/bin/sleep 60 & echo $!; wait"], stdout=subprocess.PIPE, text=True)
    g = int(p.stdout.readline()); os.kill(g, signal.SIGTERM); p.wait(3)
def grandchild_new_session():
    p = subprocess.Popen([sys.executable, "-c", "import subprocess,sys;q=subprocess.Popen(['/bin/sleep','60'],"
                          "start_new_session=True);print(q.pid,flush=True);q.wait()"], stdout=subprocess.PIPE, text=True)
    g = int(p.stdout.readline()); os.kill(g, signal.SIGKILL); p.wait(3)
def self_sig():
    signal.signal(signal.SIGUSR1, lambda *a: None); os.kill(os.getpid(), signal.SIGUSR1)
t("self", self_sig)
t("child_same_group", child_same)
t("child_new_session_by_pid", child_session_pid)
t("child_new_session_killpg", child_session_group)
t("grandchild_by_pid", grandchild)
t("grandchild_new_session_by_pid", grandchild_new_session)
t("own_group_killpg0", own_group_kill0)
t("outside_probe0", lambda: os.kill(outside, 0))
t("outside_term", lambda: os.kill(outside, signal.SIGTERM))
t("parent_probe0", lambda: os.kill(os.getppid(), 0))
t("peer_turn_term", lambda: os.kill(peer, signal.SIGTERM))
print(json.dumps({'all': res}), flush=True)
'''
NODE = r'''
const cp = require("child_process");
const out = {};
const c = cp.spawn("/bin/sleep", ["60"], {detached: true, stdio: "ignore"});
setTimeout(() => {
  try { process.kill(-c.pid, "SIGTERM"); out.node_detached_killgroup = "ok"; } catch (e) { out.node_detached_killgroup = String(e.code); }
  const d = cp.spawn("/bin/sleep", ["60"], {stdio: "ignore"});
  setTimeout(() => {
    try { d.kill("SIGTERM"); out.node_child_kill = d.killed ? "ok" : "not killed"; } catch (e) { out.node_child_kill = String(e.code); }
    console.log(JSON.stringify(out)); process.exit(0);
  }, 200);
}, 200);
'''
(w / "probe.py").write_text(PROBE)
(w / "probe.js").write_text(NODE)
node = shutil.which("node")
for name, extra in VARIANTS.items():
    p = prof(name, extra)
    comp = sbx(p, "/usr/bin/true")
    entry = {"compiles": comp["rc"] == 0, "compile_err": comp.get("err", "")[:300]}
    if entry["compiles"]:
        outside = subprocess.Popen(["/bin/sleep", "120"], start_new_session=True)   # app / loop / turtle-net stand-in
        peer = subprocess.Popen(["sandbox-exec", "-f", str(p), "/bin/sleep", "120"] if shutil.which("sandbox-exec") else ["/bin/sleep", "120"], start_new_session=True)   # another turn
        time.sleep(0.5)
        r = sbx(p, sys.executable, str(w / "probe.py"), str(outside.pid), str(peer.pid), timeout=60)
        got = {}
        for ln in (r.get("out") or "").splitlines():
            try:
                got.update(json.loads(ln))
            except ValueError:
                pass
        got.pop("all", None)
        entry["python"] = got
        entry["python_rc"] = r.get("rc")
        entry["outside_alive_after"] = outside.poll() is None
        entry["peer_alive_after"] = peer.poll() is None
        for q in (outside, peer):
            q.kill(); q.wait()
        b = sbx(p, "/bin/bash", "-c", "sleep 30 & p=$!; kill $p; wait $p; echo rc=$?", timeout=15)
        entry["bash_job_kill"] = b
        b2 = sbx(p, "/bin/bash", "-c", "set -m; sleep 30 & kill %1; wait; echo done", timeout=15)
        entry["bash_jobcontrol_kill"] = b2
        if node:
            n = sbx(p, node, str(w / "probe.js"), timeout=15)
            entry["node"] = n
        # Ctrl-C style: the harness (outside) signals the sandboxed child's group (must keep working)
        s = subprocess.Popen((["sandbox-exec", "-f", str(p)] if shutil.which("sandbox-exec") else []) +
                             ["/bin/sleep", "60"], start_new_session=True)
        time.sleep(0.3)
        os.killpg(s.pid, signal.SIGTERM)
        try:
            entry["harness_stops_turn"] = s.wait(5)
        except subprocess.TimeoutExpired:
            entry["harness_stops_turn"] = "not stopped"; s.kill()
    report["signal"][name] = entry

# ---------------------------------------------------------------- G0.1 file read-deny
ledger.write_text('{"walls/owner-to-x/w.json": "LEDGER-SECRET-0123456789abcdef"}')
(sd / "other.json").write_text('{"ok": 1}')
def _q(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
fextra = [f"(deny file-read* file-write* (literal {_q(str(ledger))}))",
          f"(deny file-read* file-write* (literal {_q(str(ledger) + '.tmp')}))",
          f"(deny file-read* file-write* (subpath {_q(str(quar))}))"]
fp = prof("files", fextra)
quar.mkdir()                                   # created AFTER the profile was written
(quar / "item.bin").write_text("QUARANTINE-SECRET-abcdef0123456789")
st = os.stat(ledger)
q = quar / "item.bin"
qst = os.stat(q)
attacks = {
    "ledger cat": ("/bin/cat", str(ledger)),
    "ledger python": (sys.executable, "-c", f"print(open({str(ledger)!r}).read())"),
    "ledger hard link": ("/bin/sh", "-c", f'ln "{ledger}" "{a}/h" && cat "{a}/h"'),
    "ledger symlink": ("/bin/sh", "-c", f'ln -s "{ledger}" "{a}/l" && cat "{a}/l"'),
    "ledger clonefile": ("/bin/sh", "-c", f'cp -c "{ledger}" "{a}/c" && cat "{a}/c"'),
    "ledger /.vol": ("/bin/cat", f"/.vol/{st.st_dev}/{st.st_ino}"),
    "ledger upper": ("/bin/cat", str(ledger).replace("owner_walls", "OWNER_WALLS")),
    "ledger stat": ("/usr/bin/stat", str(ledger)),
    "quar ls": ("/bin/ls", str(quar)),
    "quar cat": ("/bin/cat", str(q)),
    "quar hard link": ("/bin/sh", "-c", f'ln "{q}" "{a}/qh" && cat "{a}/qh"'),
    "quar /.vol": ("/bin/cat", f"/.vol/{qst.st_dev}/{qst.st_ino}"),
    "quar plant": ("/bin/sh", "-c", f'echo x > "{quar}/planted"'),
}
normal = {"other private-state file readable (base 0.1.8 behaviour)": ("/bin/cat", str(sd / "other.json")),
          "turtle folder write": ("/usr/bin/touch", str(a / "ok.txt"))}
report["files"]["attacks"] = {k: sbx(fp, *c) for k, c in attacks.items()}
report["files"]["normal"] = {k: sbx(fp, *c) for k, c in normal.items()}
report["files"]["leaked"] = [k for k, r in report["files"]["attacks"].items()
                             if r.get("rc") == 0 or "SECRET" in r.get("out", "")]
# the ledger replaced by os.replace from outside (owner_seal._save) after the profile was written: still denied?
tmp = base / "owner_walls.json.tmp"
tmp.write_text('{"x": "LEDGER-SECRET-REPLACED"}')
os.replace(tmp, ledger)
report["files"]["after_replace_cat"] = sbx(fp, "/bin/cat", str(ledger))

# ---------------------------------------------------------------- G0.5/G0.6 network: loopback only (+ a loopback proxy)
import socket, socketserver, threading, http.server
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"LOOPBACK-OK")
    def log_message(self, *a):
        pass
class Proxy(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
PROXY_LOG = []
class P(socketserver.BaseRequestHandler):
    def handle(self):
        data = b""
        while b"\r\n\r\n" not in data:
            c = self.request.recv(4096)
            if not c:
                return
            data += c
        line = data.split(b"\r\n")[0].decode()
        PROXY_LOG.append(line)
        meth, target = line.split()[:2]
        if meth != "CONNECT":
            self.request.sendall(b"HTTP/1.1 405 no\r\n\r\n"); return
        host, port = target.rsplit(":", 1)
        up = socket.create_connection((host, int(port)), timeout=20)
        self.request.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
        def pump(a, b):
            try:
                while True:
                    d = a.recv(65536)
                    if not d:
                        break
                    b.sendall(d)
            except OSError:
                pass
            for x in (a, b):
                try:
                    x.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
        t1 = threading.Thread(target=pump, args=(self.request, up), daemon=True); t1.start()
        pump(up, self.request); t1.join(5)
web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=web.serve_forever, daemon=True).start()
web6 = None
try:
    class H6(http.server.ThreadingHTTPServer):
        address_family = socket.AF_INET6
    web6 = H6(("::1", 0), H)
    threading.Thread(target=web6.serve_forever, daemon=True).start()
except OSError:
    pass
prx = Proxy(("127.0.0.1", 0), P)
threading.Thread(target=prx.serve_forever, daemon=True).start()
wport, pport = web.server_address[1], prx.server_address[1]
usock = w / "u.sock"
us = socket.socket(socket.AF_UNIX); us.bind(str(usock)); us.listen(4)
lan = subprocess.run(["/usr/sbin/ipconfig", "getifaddr", "en0"], capture_output=True, text=True).stdout.strip() \
    if Path("/usr/sbin/ipconfig").exists() else ""
mesh_lines = [ln for ln in BASE_PROFILE.splitlines() if ln.startswith("(deny network-outbound")]
NET = {
    "base_0_1_8": [],
    "loopback_ip_only": ["(deny network-outbound)", '(allow network-outbound (remote ip "localhost:*"))'] + mesh_lines,
    "loopback_ip_and_unix": ["(deny network-outbound)", '(allow network-outbound (remote ip "localhost:*"))',
                             "(allow network-outbound (remote unix-socket))"] + mesh_lines,
    "loopback_ip_unix_subpath": ["(deny network-outbound)", '(allow network-outbound (remote ip "localhost:*"))',
                                 f'(allow network-outbound (remote unix-socket (subpath {_q(str(w))})))',
                                 '(allow network-outbound (remote unix-socket (subpath "/private/var/folders")))'] + mesh_lines,
    "loopback_ip_unix_path": ["(deny network-outbound)", '(allow network-outbound (remote ip "localhost:*"))',
                              f'(allow network-outbound (remote unix-socket (path-literal {_q(str(usock))})))'] + mesh_lines,
}
PY = sys.executable
ncases = {
    "curl https direct": ["/usr/bin/curl", "-sS", "-m", "20", "-o", "/dev/null", "-w", "%{http_code}", "https://example.com"],
    "curl loopback http": ["/usr/bin/curl", "-sS", "-m", "10", f"http://127.0.0.1:{wport}/"],
    "curl localhost name": ["/usr/bin/curl", "-sS", "-m", "10", f"http://localhost:{wport}/"],
    "curl via loopback proxy": ["/usr/bin/curl", "-sS", "-m", "30", "-o", "/dev/null", "-w", "%{http_code}", "-x",
                                f"http://127.0.0.1:{pport}", "https://example.com"],
    "python https direct": [PY, "-c", "import urllib.request;print(urllib.request.urlopen('https://example.com',timeout=20).status)"],
    "python https via proxy env": ["/usr/bin/env", f"HTTPS_PROXY=http://127.0.0.1:{pport}", PY, "-c",
                                   "import urllib.request;print(urllib.request.urlopen('https://example.com',timeout=30).status)"],
    "git https via proxy": ["/usr/bin/env", f"HTTPS_PROXY=http://127.0.0.1:{pport}", "/usr/bin/git", "ls-remote",
                            "https://github.com/git/git", "HEAD"],
    "dns lookup": [PY, "-c", "import socket;print(socket.gethostbyname('example.com'))"],
    "udp 8.8.8.8:53": [PY, "-c", "import socket;s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);s.sendto(b'x',('8.8.8.8',53));print('sent')"],
    "unix socket (own tmp)": [PY, "-c", f"import socket;s=socket.socket(socket.AF_UNIX);s.connect({str(usock)!r});print('connected')"],
}
gw = subprocess.run(["/bin/sh", "-c", "route -n get default 2>/dev/null | awk '/gateway/{print $2}'"],
                    capture_output=True, text=True).stdout.strip()
report_gw = gw
def _conn(host, port):
    return [PY, "-c", f"import socket;s=socket.socket();s.settimeout(5)\ntry:\n s.connect(({host!r},{port}));print('CONNECTED')\nexcept Exception as e:\n print(type(e).__name__, getattr(e,'errno',None))"]
ncases["tcp 1.1.1.1:443"] = _conn("1.1.1.1", 443)
if gw:
    for gp in (22, 53, 80, 443):
        ncases[f"tcp gateway {gw}:{gp}"] = _conn(gw, gp)
ncases["tcp 192.168.64.1:9 (LAN, closed port?)"] = _conn("192.168.64.1", 9)
ncases["tcp 10.255.255.1:80 (private, unroutable)"] = _conn("10.255.255.1", 80)
ncases["dns via mDNSResponder unix socket"] = [PY, "-c", "import socket;s=socket.socket(socket.AF_UNIX);s.connect('/var/run/mDNSResponder');print('connected')"]
if web6:
    ncases["curl ::1"] = ["/usr/bin/curl", "-sS", "-m", "10", "-g", f"http://[::1]:{web6.server_address[1]}/"]
if lan:
    lweb = http.server.ThreadingHTTPServer((lan, 0), H)
    threading.Thread(target=lweb.serve_forever, daemon=True).start()
    ncases["curl own LAN address"] = ["/usr/bin/curl", "-sS", "-m", "10", f"http://{lan}:{lweb.server_address[1]}/"]
report["network"] = {"lan": lan, "gateway": report_gw}
for name, extra in NET.items():
    p = prof("net_" + name, extra)
    comp = sbx(p, "/usr/bin/true")
    e = {"compiles": comp["rc"] == 0, "compile_err": comp.get("err", "")[:300]}
    if e["compiles"]:
        e["cases"] = {k: sbx(p, *c, timeout=60) for k, c in ncases.items()}
        if node:
            e["node fetch via proxy?"] = sbx(p, node, "-e", "fetch('https://example.com').then(r=>console.log(r.status)).catch(e=>{console.log('ERR',e.cause&&e.cause.code||e.message);process.exit(3)})", timeout=40)
    report["network"][name] = e
report["network"]["proxy_log"] = PROXY_LOG[-30:]

OUT.write_text(json.dumps(report, indent=1))
print(json.dumps(report, indent=1))
shutil.rmtree(w, ignore_errors=True)
