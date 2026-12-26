"""W4c-2 measurement (not a gate): run 52013571047 — OpenCode under the turn's restricted token stops at its first
child with "EPERM uv_spawn 'C:\\Windows\\system32\\cmd.exe'" (ERROR_ACCESS_DENIED from CreateProcessW, or a step
before it). Named pipes are fine (measure_token_pipe.py, run 52014322682). This starts cmd.exe /c echo from inside a
turn's token jail with libuv's flag sets and several working folders, and OpenCode itself from a few folders.
One JSON object.   python measure_token_spawn.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "lib" / "win"), str(KIT / "core" / "turtle")]
import winturn  # noqa: E402

CHILD = r'''
import ctypes, json, os, sys
from ctypes import wintypes
k = ctypes.WinDLL("kernel32", use_last_error=True)
class SI(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("r", wintypes.LPWSTR), ("d", wintypes.LPWSTR), ("t", wintypes.LPWSTR),
                ("x", wintypes.DWORD * 8), ("f", wintypes.DWORD), ("w", wintypes.WORD), ("c2", wintypes.WORD),
                ("r2", ctypes.c_void_p), ("i", wintypes.HANDLE), ("o", wintypes.HANDLE), ("e", wintypes.HANDLE)]
class PI(ctypes.Structure):
    _fields_ = [("hp", wintypes.HANDLE), ("ht", wintypes.HANDLE), ("pid", wintypes.DWORD), ("tid", wintypes.DWORD)]
k.CreateProcessW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL,
                             wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p]
spec = json.loads(sys.argv[1])
cmd = os.path.join(os.environ["SYSTEMROOT"], "system32", "cmd.exe")
out = {}
flagsets = {"plain": 0x400, "nowin": 0x400 | 0x08000000, "breakaway": 0x400 | 0x08000000 | 0x01000000,
            "detached": 0x400 | 0x8 | 0x200 | 0x4, "detached+breakaway": 0x400 | 0x8 | 0x200 | 0x4 | 0x01000000}
for cname, cwd in spec["cwds"].items():
    for fname, fl in flagsets.items():
        si = SI(); si.cb = ctypes.sizeof(si); si.f = 0x1; si.w = 0
        pi = PI()
        ok = k.CreateProcessW(cmd, ctypes.create_unicode_buffer('cmd.exe /d /s /c "echo hi"'), None, None, True, fl,
                              None, cwd, ctypes.byref(si), ctypes.byref(pi))
        if ok:
            if fl & 0x4:
                k.ResumeThread(pi.ht)
            k.WaitForSingleObject(pi.hp, 10000)
            k.CloseHandle(pi.hp); k.CloseHandle(pi.ht)
            out[cname + "/" + fname] = "ok"
        else:
            out[cname + "/" + fname] = "error %d" % ctypes.get_last_error()
print(json.dumps(out))
'''


def main() -> int:
    R: dict = {}
    h = Path(tempfile.mkdtemp(prefix="w4spawn-"))
    root, state = h / "Turtle", h / "state"
    (root / "sub").mkdir(parents=True)
    state.mkdir()
    py = str(KIT / ".tools" / "python" / "python.exe")
    cwds = {"root": str(root), "rootsub": str(root / "sub"), "parent": str(h), "kit": str(KIT),
            "windows": os.environ["SYSTEMROOT"], "c": os.environ.get("SYSTEMDRIVE", "C:") + "\\",
            "inherit": None}
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT") if k in os.environ}
    R["cmd"] = "all ok in run 52015134229 (5 flag sets x 7 folders)"
    gitexe = str(KIT / ".tools" / "git" / "cmd" / "git.exe")
    subprocess.run([gitexe, "init", "-q", str(root)], check=False)
    for name, argv in (("git_version", [gitexe, "--version"]), ("git_status", [gitexe, "-C", str(root), "status",
                                                                                "--short"])):
        rc, out = winturn.probe_in_turn_jail(root, state, KIT, "measure-spawn", argv, [])
        R[name] = f"rc={rc} {out.strip()[-600:]}"
    oc = str(KIT / ".tools" / "opencode" / "opencode.exe")
    home = winturn.agent_home(root)
    for sub in ("data", "state", "cache", "config", "tmp"):
        (home / sub / "opencode").mkdir(parents=True, exist_ok=True)
    oenv = dict(os.environ, OPENCODE_DISABLE_AUTOUPDATE="1", OPENCODE_DISABLE_MODELS_FETCH="1",
                OPENCODE_DISABLE_LSP_DOWNLOAD="1", XDG_DATA_HOME=str(home / "data"), XDG_STATE_HOME=str(home / "state"),
                XDG_CACHE_HOME=str(home / "cache"), XDG_CONFIG_HOME=str(home / "config"), HOME=str(home),
                USERPROFILE=str(home))
    sysroot = os.environ["SYSTEMROOT"]
    bb = str(KIT / ".tools" / "busybox")
    agent_path = os.pathsep.join([bb, str(KIT / ".tools" / "python"), sysroot + "\\System32", sysroot])
    runs = {"run_gitrepo_fullpath": (oenv, [oc, "run", "--print-logs", "--log-level", "DEBUG", "say hi"]),
            "run_gitrepo_agentpath_nogit": (dict(oenv, PATH=agent_path, OPENCODE_GIT_BASH_PATH=bb + "\\bash.exe"),
                                            [oc, "run", "--print-logs", "--log-level", "DEBUG", "say hi"]),
            "run_gitrepo_agentpath_git": (dict(oenv, PATH=str(Path(gitexe).parent) + os.pathsep + agent_path,
                                               OPENCODE_GIT_BASH_PATH=bb + "\\bash.exe"),
                                          [oc, "run", "--print-logs", "--log-level", "DEBUG", "say hi"])}
    for name, (e, argv) in runs.items():
        t = winturn.start(root, state, KIT, "measure-spawn", argv, e, [])
        import threading
        buf: list = []
        th = threading.Thread(target=lambda: buf.append(t.stdout.read()), daemon=True)
        th.start()
        try:
            rc = t.wait(90)
        except subprocess.TimeoutExpired:
            rc = "timeout"
        t.close()
        th.join(5)
        txt = b"".join(buf).decode("utf-8", "replace")
        R["opencode_" + name] = f"rc={rc} " + "\n".join(x for x in txt.splitlines() if "rror" in x or "EPERM" in x
                                                         or "fromDirectory" in x or "exiting" in x or "shell" in x)[-1500:]
    shutil.rmtree(h, ignore_errors=True)
    print(json.dumps(R, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
