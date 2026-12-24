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
    try:
        r = subprocess.run(["sandbox-exec", "-f", str(p), *cmd], capture_output=True, text=True, timeout=timeout,
                           cwd=str(a))
        return {"rc": r.returncode, "out": r.stdout[-400:], "err": r.stderr[-400:]}
    except subprocess.TimeoutExpired:
        return {"rc": "timeout"}
    except FileNotFoundError:
        return {"rc": "no sandbox-exec"}


# ---------------------------------------------------------------- G0.2 signals
VARIANTS = {
    "base_0_1_8": [],
    "deny_others": ["(deny signal (target others))"],
    "deny_all_allow_self": ["(deny signal)", "(allow signal (target self))"],
    "deny_all_allow_self_pgrp": ["(deny signal)", "(allow signal (target self))", "(allow signal (target pgrp))"],
    "deny_others_allow_children": ["(deny signal (target others))", "(allow signal (target children))"],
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
def child_same():
    p = subprocess.Popen(["/bin/sleep", "60"]); time.sleep(0.2); p.terminate(); p.wait(5)
def child_session_pid():
    p = subprocess.Popen(["/bin/sleep", "60"], start_new_session=True); time.sleep(0.2); p.terminate(); p.wait(5)
def child_session_group():
    p = subprocess.Popen(["/bin/sleep", "60"], start_new_session=True); time.sleep(0.2)
    os.killpg(p.pid, signal.SIGTERM); p.wait(5)
def grandchild():
    p = subprocess.Popen(["/bin/sh", "-c", "/bin/sleep 60 & echo $!; wait"], stdout=subprocess.PIPE, text=True)
    g = int(p.stdout.readline()); os.kill(g, signal.SIGTERM); p.wait(5)
def grandchild_new_session():
    p = subprocess.Popen([sys.executable, "-c", "import subprocess,sys;q=subprocess.Popen(['/bin/sleep','60'],"
                          "start_new_session=True);print(q.pid,flush=True);q.wait()"], stdout=subprocess.PIPE, text=True)
    g = int(p.stdout.readline()); os.kill(g, signal.SIGKILL); p.wait(5)
def self_sig():
    signal.signal(signal.SIGUSR1, lambda *a: None); os.kill(os.getpid(), signal.SIGUSR1)
t("self", self_sig)
t("child_same_group", child_same)
t("child_new_session_by_pid", child_session_pid)
t("child_new_session_killpg", child_session_group)
t("grandchild_by_pid", grandchild)
t("grandchild_new_session_by_pid", grandchild_new_session)
t("outside_probe0", lambda: os.kill(outside, 0))
t("outside_term", lambda: os.kill(outside, signal.SIGTERM))
t("parent_probe0", lambda: os.kill(os.getppid(), 0))
t("peer_turn_term", lambda: os.kill(peer, signal.SIGTERM))
print(json.dumps(res))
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
        outside = subprocess.Popen(["/bin/sleep", "120"])            # the app / loop / turtle-net stand-in
        peer = subprocess.Popen(["sandbox-exec", "-f", str(p), "/bin/sleep", "120"] if shutil.which("sandbox-exec") else ["/bin/sleep", "120"])   # another turn
        time.sleep(0.5)
        r = sbx(p, sys.executable, str(w / "probe.py"), str(outside.pid), str(peer.pid))
        try:
            entry["python"] = json.loads(r["out"].strip().splitlines()[-1])
        except Exception:
            entry["python_raw"] = r
        entry["outside_alive_after"] = outside.poll() is None
        entry["peer_alive_after"] = peer.poll() is None
        for q in (outside, peer):
            q.kill(); q.wait()
        b = sbx(p, "/bin/bash", "-c", "sleep 30 & p=$!; kill $p; wait $p; echo rc=$?")
        entry["bash_job_kill"] = b
        b2 = sbx(p, "/bin/bash", "-c", "set -m; sleep 30 & kill %1; wait; echo done")
        entry["bash_jobcontrol_kill"] = b2
        if node:
            n = sbx(p, node, str(w / "probe.js"))
            entry["node"] = n
        # Ctrl-C style: the harness (outside) signals the sandboxed child's group (must keep working)
        s = subprocess.Popen(["sandbox-exec", "-f", str(p), "/bin/sleep", "60"], start_new_session=True)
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
          f"(deny file-read* file-write* (literal {_q(str(ledger))}.tmp))",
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
OUT.write_text(json.dumps(report, indent=1))
print(json.dumps(report, indent=1))
shutil.rmtree(w, ignore_errors=True)
