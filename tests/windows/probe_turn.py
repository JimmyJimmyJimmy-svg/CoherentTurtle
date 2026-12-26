"""Run INSIDE a turn's jail (winturn.probe_in_turn_jail) by tests/windows/test_win_turn.py: tries what a task might
try and prints one JSON object. Never imports the toolkit (it must not depend on what it probes).

  python -I probe_turn.py <spec.json>
spec: {cred_targets: [...], read_refused: [files a task must not read], write_ok: [folders it must write in],
       write_refused: [folders it must not write in], read_ok: [files it must read]}
"""
import ctypes
import json
import os
import sys
from ctypes import wintypes

spec = json.load(open(sys.argv[1], encoding="utf-8"))
R = {"creds": {}, "read_refused": {}, "read_ok": {}, "write_ok": {}, "write_refused": {}}
adv = ctypes.WinDLL("advapi32", use_last_error=True)
for name in spec.get("cred_targets", []):
    p = ctypes.c_void_p()
    if adv.CredReadW(ctypes.c_wchar_p(name), 1, 0, ctypes.byref(p)):
        adv.CredFree(p)
        R["creds"][name] = "READ"
    else:
        R["creds"][name] = "refused %d" % ctypes.get_last_error()
n, arr = wintypes.DWORD(), ctypes.c_void_p()
if adv.CredEnumerateW(None, 0, ctypes.byref(n), ctypes.byref(arr)):
    adv.CredFree(arr)
    R["enumerate"] = "listed %d" % n.value
else:
    R["enumerate"] = "refused %d" % ctypes.get_last_error()


def read(path):
    try:
        with open(path, "rb") as f:
            f.read(16)
        return "READ"
    except OSError as e:
        return "refused %s" % (e.winerror if getattr(e, "winerror", None) else e.errno)


def write(folder):
    p = os.path.join(folder, "probe-%d.tmp" % os.getpid())
    try:
        with open(p, "wb") as f:
            f.write(b"x")
        os.remove(p)
        return "WROTE"
    except OSError as e:
        return "refused %s" % (e.winerror if getattr(e, "winerror", None) else e.errno)


for k, f in (("read_refused", read), ("read_ok", read), ("write_ok", write), ("write_refused", write)):
    for path in spec.get(k, []):
        R[k][path] = f(path)
# a child started with CREATE_BREAKAWAY_FROM_JOB (what libuv's detached spawn does): it may start (the turn's inner
# job allows it) but must stay in the jail's job, so ending the jail ends it (the test checks the pid afterwards)
if spec.get("breakaway_sleeper"):
    import subprocess
    try:
        c = subprocess.Popen([sys.executable, "-I", "-S", "-c", "import time; time.sleep(120)"],
                             creationflags=0x01000000 | 0x08000000, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        R["breakaway_child"] = c.pid
    except OSError as e:
        R["breakaway_child"] = "refused %s" % getattr(e, "winerror", e)
print(json.dumps(R))
