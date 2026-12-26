"""W4c measurement (not a gate): can Git for Windows' bash (MSYS2 runtime) run inside a turn's jail?

Run 51994719956: a jailed bash dies at start: NtCreateDirectoryObject(\\BaseNamedObjects\\msys-2.0S5-<key>):
0xC0000022. The MSYS2 runtime keeps its shared state in a kernel object directory named from a hash of its own install
path, created in the session's BaseNamedObjects, where an AppContainer may not create anything. Measured here:

  A  jailed bash as it is                                                   (expected: the same fatal error)
  B  Turtle (outside) creates that directory first, with inheritable entries for the user and ALL APPLICATION
     PACKAGES, and keeps it open; then a jailed bash: echo, a pipeline, a subshell, ls /, a Python
  C  as B, the entry names the kit capability SID instead of ALL APPLICATION PACKAGES
  D  a second copy of the runtime (hard links under another folder: another key, so no state shared with the bash
     programs Turtle runs outside) used by a jail, with its own directory made as in B

Prints one JSON object.  python measure_msys_jail.py <kit>
"""
from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from ctypes import wintypes
from pathlib import Path

KIT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "lib" / "win"), str(KIT / "core" / "turtle")]
import winjail as wj  # noqa: E402

nt = ctypes.WinDLL("ntdll")
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
adv = ctypes.WinDLL("advapi32", use_last_error=True)


class UNICODE_STRING(ctypes.Structure):
    _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT), ("Buffer", wintypes.LPWSTR)]


class OBJECT_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Length", wintypes.ULONG), ("RootDirectory", wintypes.HANDLE), ("ObjectName", ctypes.c_void_p),
                ("Attributes", wintypes.ULONG), ("SecurityDescriptor", ctypes.c_void_p),
                ("SecurityQualityOfService", ctypes.c_void_p)]


def ustr(s: str) -> UNICODE_STRING:
    b = ctypes.create_unicode_buffer(s)
    u = UNICODE_STRING(len(s) * 2, len(s) * 2 + 2, ctypes.cast(b, wintypes.LPWSTR))
    u._keep = b
    return u


def session() -> int:
    s = wintypes.DWORD()
    k32.ProcessIdToSessionId(os.getpid(), ctypes.byref(s))
    return s.value


BNO = f"\\Sessions\\{session()}\\BaseNamedObjects"


def list_dir(path: str) -> list[str]:
    h = wintypes.HANDLE()
    u = ustr(path)
    oa = OBJECT_ATTRIBUTES(ctypes.sizeof(OBJECT_ATTRIBUTES), None, ctypes.addressof(u), 0x40, None, None)
    st = nt.NtOpenDirectoryObject(ctypes.byref(h), 0x1, ctypes.byref(oa))       # DIRECTORY_QUERY
    if st != 0:
        return [f"open failed 0x{st & 0xffffffff:08x}"]
    names, ctx = [], wintypes.ULONG(0)
    buf = ctypes.create_string_buffer(1 << 16)
    try:
        while True:
            ret = wintypes.ULONG()
            st = nt.NtQueryDirectoryObject(h, buf, len(buf), False, ctx.value == 0, ctypes.byref(ctx), ctypes.byref(ret))
            if st not in (0, 0x105):                     # STATUS_SUCCESS / STATUS_MORE_ENTRIES
                break
            off = 0
            while True:
                name = UNICODE_STRING.from_buffer(buf, off)
                if not name.Length:
                    break
                names.append(ctypes.wstring_at(name.Buffer, name.Length // 2))
                off += 2 * ctypes.sizeof(UNICODE_STRING)
            if st == 0:
                break
    finally:
        k32.CloseHandle(h)
    return names


def make_dir(path: str, sddl: str):
    sd = ctypes.c_void_p()
    if not adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(sd), None):
        raise OSError(f"sddl {ctypes.get_last_error()}")
    h = wintypes.HANDLE()
    u = ustr(path)
    oa = OBJECT_ATTRIBUTES(ctypes.sizeof(OBJECT_ATTRIBUTES), None, ctypes.addressof(u), 0x40 | 0x80, sd, None)
    st = nt.NtCreateDirectoryObject(ctypes.byref(h), 0xF000F, ctypes.byref(oa))   # OBJ_CASE_INSENSITIVE|OPENIF
    k32.LocalFree(sd)
    return h if st in (0, 0x40000000) else f"create failed 0x{st & 0xffffffff:08x}"


def msys_names() -> list[str]:
    return [n for n in list_dir(BNO) if n.startswith("msys-2.0")]


def learn_name(bash: str) -> list[str]:
    p = subprocess.Popen([bash, "-c", "sleep 4"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    time.sleep(2)
    names = msys_names()
    p.wait(30)
    end = time.time() + 20
    while time.time() < end and any(n in msys_names() for n in names):
        time.sleep(0.5)                                 # gone once no process holds it
    return names


def jailed(bash: str, caps: list[str], script: str, extra_env: dict | None = None) -> str:
    j = wj.Jail("msys-measure", caps)
    try:
        env = {k: os.environ[k] for k in wj.PROFILE_ENV if k in os.environ}
        env.update(TEMP=j.temp, TMP=j.temp, PATH=str(Path(bash).parent) + os.pathsep + os.environ.get("PATH", ""),
                   **(extra_env or {}))
        r, w = os.pipe()
        try:
            p = j.spawn([bash, "-c", script], env=env, stdout=w, stderr=w)
        finally:
            os.close(w)
        out: list[bytes] = []
        t = threading.Thread(target=lambda: out.append(os.read(r, 1 << 20) + b"".join(iter(lambda: os.read(r, 65536), b""))),
                         daemon=True)
        t.start()
        try:
            rc = p.wait(60)
        except subprocess.TimeoutExpired:
            rc = "timeout"
        j.terminate()
        t.join(5)
        os.close(r)
        return f"rc={rc} " + b"".join(out).decode("utf-8", "replace").strip()[:600]
    finally:
        j.close()


SCRIPT = ("echo hi; echo a | cat; x=$(echo sub); echo $x; ls / | head -3; "
          "\"$PY\" -c 'print(\"py ok\")'; echo end")


def both(target: str) -> list[str]:
    """The global directory the runtime asked for and its per-session twin (\\Sessions\\BNOLINKS\\<n> links to the
    session's BaseNamedObjects); measured: it needs both (run 51996030232)."""
    name = target.rsplit("\\", 1)[1]
    return [f"\\BaseNamedObjects\\{name}", f"{BNO}\\{name}"]


def make_all(target: str, sddl: str):
    hs, notes = [], []
    for p in both(target):
        h = make_dir(p, sddl)
        if isinstance(h, str):
            notes.append(f"{p}: {h}")
        else:
            hs.append(h)          # kept open: the directory exists only while a handle to it is open
    return hs, notes


def path_from_error(text: str) -> str | None:
    import re
    m = re.search(r"NtCreateDirectoryObject\((\\[^)]+)\)", text)
    if not m:
        return None
    p = m.group(1)
    return p if p.startswith("\\Sessions\\") else p     # \BaseNamedObjects\... (global) or a session path


def main() -> int:
    bash = str(KIT / ".tools" / "git" / "usr" / "bin" / "bash.exe")
    py = str(KIT / ".tools" / "python" / "python.exe")
    ks, user = wj.kit_sid(), wj.user_sid()
    wj.ensure_grant(KIT, ks, "RX")
    R: dict = {"bno": BNO}
    names = learn_name(bash)
    R["names"] = names
    env = {"PY": py}
    R["A_plain"] = jailed(bash, [ks], SCRIPT, env)
    target = path_from_error(R["A_plain"])
    R["target"] = target
    if target:
        for tag, sid in (("B_all_app_packages", "S-1-15-2-1"), ("C_kit_capability", ks)):
            hs, notes = make_all(target, f"D:(A;OICI;GA;;;{user})(A;OICI;GA;;;SY)(A;OICI;GA;;;{sid})")
            R[tag + "_made"] = notes or "both"
            try:
                R[tag] = jailed(bash, [ks], SCRIPT, env)
                R[tag + "_outside_bash_after"] = subprocess.run([bash, "-c", "echo outside ok"], capture_output=True,
                                                                text=True, timeout=60).stdout.strip()
            finally:
                for h in hs:
                    k32.CloseHandle(h)
            time.sleep(1)
    # D: a hard-linked second copy of the runtime under another folder (another key)
    try:
        src = KIT / ".tools" / "git"
        dst = KIT / ".tools" / "git-jail-measure"
        if not dst.exists():
            for d, _dirs, files in os.walk(src):
                rel = Path(d).relative_to(src)
                (dst / rel).mkdir(parents=True, exist_ok=True)
                for f in files:
                    try:
                        os.link(Path(d) / f, dst / rel / f)
                    except OSError:
                        shutil.copy2(Path(d) / f, dst / rel / f)
        b2 = str(dst / "usr" / "bin" / "bash.exe")
        a2 = jailed(b2, [ks], "echo hi", env)
        t2 = path_from_error(a2)
        R["D_target"] = t2
        if t2:
            hs, notes = make_all(t2, f"D:(A;OICI;GA;;;{user})(A;OICI;GA;;;SY)(A;OICI;GA;;;S-1-15-2-1)")
            R["D_made"] = notes or "both"
            try:
                R["D_copy"] = jailed(b2, [ks], SCRIPT, env)
                R["D_outside_original_bash_meanwhile"] = subprocess.run(
                    [bash, "-c", "echo outside ok"], capture_output=True, text=True, timeout=60).stdout.strip()
            finally:
                for h in hs:
                    k32.CloseHandle(h)
    except Exception as e:      # noqa: BLE001
        R["D_copy"] = f"error {e!r}"
    print(json.dumps(R, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
