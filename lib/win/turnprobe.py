"""turnprobe.py — run INSIDE a turn's confinement by the machine report's self-check (core/turtle/hwcheck.py
selfcheck(), through core/turtle/winturn.probe_in_turn_jail): tries what a task might try and prints one JSON object
{probe id: "ok" | "refused <code>" | "error <code>"}. Never prints a path or a name (the result goes into a report the
person sends back), never imports the toolkit (it must not depend on what it probes).

  python -I -S turnprobe.py <spec.json>
spec: {"probes": [{"id": ..., "op": "cred"|"cred_list"|"list"|"read"|"write"|"connect", "arg": ...}]}
"""
import ctypes
import json
import os
import socket
import sys
from ctypes import wintypes


def code(e: BaseException) -> str:
    return str(getattr(e, "winerror", None) or getattr(e, "errno", None) or type(e).__name__)


def cred(target: str) -> str:
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    p = ctypes.c_void_p()
    if adv.CredReadW(ctypes.c_wchar_p(target), 1, 0, ctypes.byref(p)):
        adv.CredFree(p)
        return "ok"
    return "refused %d" % ctypes.get_last_error()


def cred_list(_arg) -> str:
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    n, arr = wintypes.DWORD(), ctypes.c_void_p()
    if adv.CredEnumerateW(None, 0, ctypes.byref(n), ctypes.byref(arr)):
        adv.CredFree(arr)
        return "ok"
    return "refused %d" % ctypes.get_last_error()


def listdir(path: str) -> str:
    try:
        os.listdir(path)
        return "ok"
    except OSError as e:
        return "refused " + code(e)


def read(path: str) -> str:
    try:
        with open(path, "rb") as f:
            f.read(16)
        return "ok"
    except OSError as e:
        return "refused " + code(e)


def write(folder: str) -> str:
    p = os.path.join(folder, "turtle-selfcheck-%d.tmp" % os.getpid())
    try:
        with open(p, "wb") as f:
            f.write(b"x")
    except OSError as e:
        return "refused " + code(e)
    try:
        os.remove(p)
    except OSError as e:
        return "ok (left a file: %s)" % code(e)
    return "ok"


def connect(port: int) -> str:
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=10):
            return "ok"
    except OSError as e:
        return "refused " + code(e)


OPS = {"cred": cred, "cred_list": cred_list, "list": listdir, "read": read, "write": write, "connect": connect}

spec = json.load(open(sys.argv[1], encoding="utf-8"))
out = {}
for pr in spec.get("probes", []):
    try:
        out[pr["id"]] = OPS[pr["op"]](pr.get("arg"))
    except Exception as e:          # a probe that breaks is reported as such, never as "refused"
        out[pr["id"]] = "error " + code(e)
print(json.dumps(out))
