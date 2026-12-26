"""W4c-2 measurement (not a gate): runs 52015134229/52015946031 — under the turn's restricted token OpenCode's first
child start fails with "EPERM uv_spawn" (git or cmd.exe) as soon as the organism is a git repository, while Python's
child starts in the same jail work (5 flag sets x 7 folders). OpenCode is a Bun program; BUN_BE_BUN=1 makes it run
plain JavaScript. This runs the same spawn calls under: outside (control), the turn's jail, and jail variants
(no own desktop, no nested breakaway job, the person's SID among the restricting SIDs). One JSON object.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "lib" / "win"), str(KIT / "core" / "turtle")]
import winjail as wj  # noqa: E402
import winturn  # noqa: E402

JS = r'''
const cp = require("child_process");
const out = {};
const C = ["cmd.exe", "/d", "/c", "echo hi"];
const fmt = e => "throw " + (e.code || "") + " " + (e.syscall || "") + " errno " + (e.errno || "") + " " + String(e.message).slice(0, 120);
const tries = {
  sync_pipe: () => { const r = Bun.spawnSync({cmd: C, stdout: "pipe", stderr: "pipe"}); return "exit " + r.exitCode; },
  sync_ignore: () => { const r = Bun.spawnSync({cmd: C, stdin: "ignore", stdout: "ignore", stderr: "ignore"}); return "exit " + r.exitCode; },
  sync_inherit: () => { const r = Bun.spawnSync({cmd: C, stdout: "inherit", stderr: "inherit"}); return "exit " + r.exitCode; },
  node_sync: () => { const r = cp.spawnSync(C[0], C.slice(1)); return r.error ? fmt(r.error) : "exit " + r.status; },
};
for (const [k, f] of Object.entries(tries)) { try { out[k] = f(); } catch (e) { out[k] = fmt(e); } }
const asyncs = {
  async_pipe: {stdout: "pipe"}, async_ignore: {stdin: "ignore", stdout: "ignore", stderr: "ignore"},
  async_inherit: {stdout: "inherit", stderr: "inherit"}, async_stdin_pipe: {stdin: "pipe", stdout: "ignore"},
};
(async () => {
  for (const [k, o] of Object.entries(asyncs)) {
    try { const p = Bun.spawn({cmd: C, ...o}); out[k] = "exit " + await p.exited; } catch (e) { out[k] = fmt(e); }
  }
  await new Promise(res => { try { const c = cp.spawn(C[0], C.slice(1), {stdio: "pipe"}); c.on("error", e => { out.node_async = fmt(e); res(); }); c.on("exit", x => { out.node_async = "exit " + x; res(); }); } catch (e) { out.node_async = fmt(e); res(); } });
  await new Promise(res => { try { const c = cp.spawn(C[0], C.slice(1), {stdio: "ignore"}); c.on("error", e => { out.node_async_ignore = fmt(e); res(); }); c.on("exit", x => { out.node_async_ignore = "exit " + x; res(); }); } catch (e) { out.node_async_ignore = fmt(e); res(); } });
  console.log(JSON.stringify(out));
})();
'''


UVPAIR = r'''
import ctypes, json, os, sys
from ctypes import wintypes
k = ctypes.WinDLL("kernel32", use_last_error=True)
adv = ctypes.WinDLL("advapi32", use_last_error=True)
HV = ctypes.c_void_p
k.CreateNamedPipeW.restype = HV
k.CreateNamedPipeW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                               wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
k.CreateFileW.restype = HV
k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                          wintypes.DWORD, HV]
k.CloseHandle.argtypes = [HV]
adv.GetSecurityInfo.argtypes = [HV, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
adv.GetSecurityInfo.restype = wintypes.DWORD
adv.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                                                                     ctypes.POINTER(wintypes.LPWSTR), ctypes.c_void_p]
adv.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD,
                                                                     ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
class SA(ctypes.Structure):
    _fields_ = [("n", wintypes.DWORD), ("sd", ctypes.c_void_p), ("inh", wintypes.BOOL)]
BAD = ctypes.c_void_p(-1).value
def sddl_of(h):
    psd = ctypes.c_void_p()
    st = adv.GetSecurityInfo(h, 6, 0x1 | 0x4, None, None, None, None, ctypes.byref(psd))
    t = wintypes.LPWSTR()
    if st == 0 and adv.ConvertSecurityDescriptorToStringSecurityDescriptorW(psd, 1, 0x1 | 0x4, ctypes.byref(t), None):
        return t.value
    return "unreadable %d" % st
turn = sys.argv[1]
out = {}
if len(sys.argv) > 2:
    c = k.CreateFileW(sys.argv[2], 0x80000000 | 0x40000000, 0, None, 3, 0, None)
    out["outside_made_pipe"] = "ok" if c and c != BAD else "client error %d" % ctypes.get_last_error()
    if c and c != BAD:
        k.CloseHandle(c)
sds = {"null": None, "everyone": "D:(A;;GA;;;WD)"}
for prefix in ("\\\\.\\pipe\\",):
    for sname, sddl in sds.items():
        label = ("q" if "?" in prefix else "dot") + "/" + sname
        sa = None
        if sddl:
            psd = ctypes.c_void_p()
            adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(psd), None)
            sa = SA(ctypes.sizeof(SA), psd, False)
        name = prefix + "turtle-%d-%s" % (os.getpid(), sname)
        s = k.CreateNamedPipeW(name, 0x1 | 0x40000000 | 0x00080000, 0, 1, 65536, 65536, 0,
                               ctypes.byref(sa) if sa else None)
        if not s or s == BAD:
            out[label] = "server error %d" % ctypes.get_last_error(); continue
        if sname == "null":
            out[label + "/sd"] = sddl_of(s)
        c = k.CreateFileW(name, 0x80000000, 0, None, 3, 0x40000000, None)
        out[label] = "ok" if c and c != BAD else "client error %d" % ctypes.get_last_error()
        if c and c != BAD:
            k.CloseHandle(c)
        k.CloseHandle(s)
print(json.dumps(out))
'''


def run_in(t, argv, env, cwd) -> str:
    r, w = os.pipe()
    try:
        p = t.spawn(argv, cwd=cwd, env=env, stdout=w, stderr=w)
    finally:
        os.close(w)
    buf: list = []
    th = threading.Thread(target=lambda: buf.append(os.fdopen(r, "rb").read()), daemon=True)
    th.start()
    try:
        rc = p.wait(90)
    except subprocess.TimeoutExpired:
        rc = "timeout"
    t.close()
    th.join(5)
    return f"rc={rc} " + b"".join(buf).decode("utf-8", "replace").strip()[-1500:]


def main() -> int:
    R: dict = {}
    h = Path(tempfile.mkdtemp(prefix="w4bun-"))
    root = h / "Turtle"
    root.mkdir()
    (root / "probe.js").write_text(JS, encoding="utf-8")
    oc = str(KIT / ".tools" / "opencode" / "opencode.exe")
    py = str(KIT / ".tools" / "python" / "python.exe")
    env = dict(os.environ, BUN_BE_BUN="1", TURTLE_PY=py, TEMP=str(h), TMP=str(h))
    argv = [oc, str(root / "probe.js")]
    r = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=120, cwd=str(root))
    R["outside"] = f"rc={r.returncode} {(r.stdout + r.stderr).strip()[-1500:]}"
    ts, ks = winturn.grants(wj, "measure-bun", root, KIT, [])
    variants = {}
    for name, kw in variants.items():
        extra = [ks, *kw.pop("_extra", [])]
        try:
            t = wj.TokenJail("measure.bun", ts, extra, str(h / ("tmp-" + name)), **kw)
            R[name] = run_in(t, argv, dict(env, TEMP=str(h / ("tmp-" + name))), str(root))
        except Exception as e:      # noqa: BLE001
            R[name] = f"failed {e!r}"
    # a pipe made outside (by Turtle's own, unrestricted token) that grants Everyone full access
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateNamedPipeW.restype = ctypes.c_void_p
    k32.CreateNamedPipeW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                                     wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
    sd = ctypes.c_void_p()
    wj.ConvertSDDL("D:(A;;GA;;;WD)(A;;GA;;;RC)", 1, ctypes.byref(sd), None)
    sa = wj.SECURITY_ATTRIBUTES(ctypes.sizeof(wj.SECURITY_ATTRIBUTES), sd, False)
    outside = "\\\\.\\pipe\\turtle-outside-%d" % os.getpid()
    hout = k32.CreateNamedPipeW(outside, 0x3, 0, 255, 4096, 4096, 0, ctypes.byref(sa))
    R["outside_pipe_made"] = bool(hout and hout != ctypes.c_void_p(-1).value)

    def custom(restricting, flags):
        tok = wj.H()
        wj.OpenProcessToken(wj.winjobs.GetCurrentProcess(), 0x1 | 0x2 | 0x8 | 0x80, ctypes.byref(tok))
        ptrs = wj._sid_ptrs(restricting)
        arr = (wj.SID_AND_ATTRIBUTES * max(1, len(ptrs)))(*[wj.SID_AND_ATTRIBUTES(p.value, 0) for p in ptrs])
        new = wj.H()
        ok = wj.CreateRestrictedToken(tok, flags, 0, None, 0, None, len(ptrs), arr if ptrs else None,
                                      ctypes.byref(new))
        if not ok:
            raise OSError(f"token {ctypes.get_last_error()}")
        return new.value

    base = [*wj.RESTRICTING, ts, ks]
    nr = [x for x in base if x != "S-1-5-12"]
    variants = {"jail": None, "jail_bare": "bare", "no_RESTRICTED_sid": (nr, 1), "keep_privileges": (base, 0),
                "write_restricted": (base, 1 | 0x8), "unrestricted_token_in_jail": ([], 1)}
    py = str(KIT / ".tools" / "python" / "python.exe")
    for name, v in variants.items():
        try:
            if v == "bare":
                t = wj.TokenJail("measure.pipe", ts, [ks], str(h / "tmp-p"), desktop=False, inner_breakaway=False)
            else:
                t = wj.TokenJail("measure.pipe", ts, [ks], str(h / "tmp-p"))
                if v is not None:
                    wj.winjobs.CloseHandle(t._token)
                    t._token = custom(*v)
            R["pipes_" + name] = run_in(t, [py, "-I", "-S", "-c", UVPAIR, ts, outside],
                                        dict(os.environ, TEMP=str(h / "tmp-p")), str(root))
        except Exception as e:      # noqa: BLE001
            R["pipes_" + name] = f"failed {e!r}"
    shutil.rmtree(h, ignore_errors=True)
    print(json.dumps(R, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
