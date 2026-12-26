"""W4c-2 measurement (not a gate): run 52013571047 — OpenCode under the turn's restricted token stops at its first
child with "EPERM uv_spawn cmd.exe"; libuv makes a named pipe (\\\\.\\pipe\\uv\\...) for each child's stdio. Can a
restricted token create a named pipe, and which extra restricting SID (if any) makes it work?

Prints the pipe root's access list, this token's groups, and per variant: CreateNamedPipeW under \\\\.\\pipe\\uv\\,
under \\\\.\\pipe\\LOCAL\\, a node-style child spawn with a stdio pipe (Python subprocess.PIPE uses anonymous pipes,
so the named-pipe call is made directly). One JSON object.   python measure_token_pipe.py
"""
from __future__ import annotations

import ctypes
import json
import os
import sys
import tempfile
from ctypes import wintypes
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "lib" / "win")]
import winjail as wj  # noqa: E402

CHILD = r'''
import ctypes, json, os
from ctypes import wintypes
k = ctypes.WinDLL("kernel32", use_last_error=True)
k.CreateNamedPipeW.restype = wintypes.HANDLE
k.CreateNamedPipeW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                               wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
out = {}
for name in (r"\\.\pipe\uv\turtle-%d" % os.getpid(), r"\\.\pipe\LOCAL\turtle-%d" % os.getpid(),
             r"\\.\pipe\turtle-plain-%d" % os.getpid()):
    for flags in (0x3, 0x3 | 0x00080000):
        h = k.CreateNamedPipeW(name, flags, 0, 1, 4096, 4096, 0, None)
        if h and h != wintypes.HANDLE(-1).value:
            out[name.split("\\")[-2] + "/" + hex(flags)] = "ok"
            k.CloseHandle(h)
        else:
            out[name.split("\\")[-2] + "/" + hex(flags)] = "error %d" % ctypes.get_last_error()
print(json.dumps(out))
'''


def token_groups() -> list[tuple[str, int]]:
    tok = wj.H()
    wj.OpenProcessToken(wj.winjobs.GetCurrentProcess(), 0x8, ctypes.byref(tok))
    n = wintypes.DWORD()
    wj.GetTokenInformation(tok, 2, None, 0, ctypes.byref(n))
    buf = ctypes.create_string_buffer(n.value)
    wj.GetTokenInformation(tok, 2, buf, n, ctypes.byref(n))
    cnt = ctypes.cast(buf, ctypes.POINTER(wintypes.DWORD))[0]
    arr = ctypes.cast(ctypes.addressof(buf) + ctypes.sizeof(ctypes.c_void_p),
                      ctypes.POINTER(wj.SID_AND_ATTRIBUTES * cnt)).contents
    return [(wj._sid_str(a.Sid), a.Attributes) for a in arr]


def root_sddl() -> str:
    try:
        return wj._dacl_sddl("\\\\.\\pipe\\")[0]
    except OSError as e:
        return f"unreadable {e}"


def run(extra: list[str]) -> str:
    h = Path(tempfile.mkdtemp(prefix="w4pipe-"))
    t = wj.TokenJail("measure.pipe", wj.turn_sid("measure-pipe"), [wj.turn_kit_sid(), *extra], str(h / "tmp"))
    try:
        wj.add_ace(KIT, wj.turn_kit_sid(), wj.READ_RUN)
        wj.grant_path_attributes(KIT, wj.turn_kit_sid())
        r, w = os.pipe()
        py = str(KIT / ".tools" / "python" / "python.exe")
        p = t.spawn([py, "-I", "-S", "-c", CHILD], env={"SYSTEMROOT": os.environ["SYSTEMROOT"], "TEMP": str(h)},
                    stdout=w, stderr=w)
        os.close(w)
        rc = p.wait(60)
        out = os.read(r, 65536).decode("utf-8", "replace")
        os.close(r)
        return f"rc={rc} {out.strip()[-800:]}"
    finally:
        t.close()


def main() -> int:
    R: dict = {"pipe_root": root_sddl()}
    groups = token_groups()
    R["groups"] = [f"{s} 0x{a:08x}" for s, a in groups]
    logon = [s for s, a in groups if a & 0xC0000000 == 0xC0000000]
    R["user"] = wj.user_sid()
    variants = {"base": [], "interactive+local": ["S-1-5-4", "S-1-2-0"], "logon": logon,
                "logon+interactive+local": [*logon, "S-1-5-4", "S-1-2-0"]}
    for k, extra in variants.items():
        try:
            R[k] = run(extra)
        except Exception as e:      # noqa: BLE001
            R[k] = f"failed {e!r}"
    print(json.dumps(R, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
