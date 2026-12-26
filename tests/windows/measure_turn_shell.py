"""W4c measurement (not a gate): which shell can an agent use inside a confined turn on Windows?

Measured (runs 51994719956..51996680814): Git for Windows' bash (MSYS2 runtime) cannot run in an AppContainer: past
its object directories (which Turtle can make for it) it must create named pipes with names of its own, which an
AppContainer may create only under \\\\.\\pipe\\LOCAL\\ ("couldn't create signal pipe, Win32 error 5"). Two ways out:

  i   AppContainer jail as it is (core/turtle/winturn.py) + a native Win32 shell: busybox-w32 (GPL-2.0, frippery.org;
      no Cygwin layer, anonymous pipes), as bash.exe for the agent
  ii  real bash under a RESTRICTED TOKEN instead of an AppContainer (Chromium's way): restricting SIDs = Everyone,
      RESTRICTED, Users, Authenticated Users and a turn SID granted to the organism and the kit; default DACL naming
      them so the runtime can reopen what it makes. Then what it can read/write/reach is probed like the jail

Each prints what a shell session does (echo, pipeline, subshell, ls, Python) and, for ii, the key/file probes of
tests/windows/probe_turn.py. One JSON object.   python measure_turn_shell.py <kit>
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
from ctypes import wintypes
from pathlib import Path

KIT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "lib" / "win"), str(KIT / "core" / "turtle")]
import winjail as wj  # noqa: E402
import winsecret  # noqa: E402

# busybox-w32 as built and shipped inside w64devkit (frippery.org refuses GitHub's runners: 403 by address)
BB_URL = "https://github.com/skeeto/w64devkit/releases/download/v2.12.1/w64devkit-x64-2.12.1.7z.exe"
BB_SHA = "4b83a2d99084cd47a63d7845cfcf6cb21423a2b941ef59f7b17d152d82e3333a"     # GitHub asset digest
PY = str(KIT / ".tools" / "python" / "python.exe")
BASH = str(KIT / ".tools" / "git" / "usr" / "bin" / "bash.exe")
SCRIPT = "echo hi; echo a | cat; x=$(echo sub); echo $x; ls / | head -3; \"$PY\" -c 'print(\"py ok\")'; echo end"

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
adv = ctypes.WinDLL("advapi32", use_last_error=True)
H, B, D, P = wintypes.HANDLE, wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p
k32.GetCurrentProcess.restype = H
k32.WaitForSingleObject.argtypes = [H, D]
k32.GetExitCodeProcess.argtypes = [H, ctypes.POINTER(D)]
k32.TerminateProcess.argtypes = [H, ctypes.c_uint]
k32.CloseHandle.argtypes = [H]
adv.OpenProcessToken.argtypes = [H, D, ctypes.POINTER(H)]
adv.CreateRestrictedToken.argtypes = [H, D, D, P, D, P, D, P, ctypes.POINTER(H)]
adv.SetTokenInformation.argtypes = [H, ctypes.c_int, P, D]
adv.CreateProcessAsUserW.argtypes = [H, wintypes.LPCWSTR, P, P, P, B, D, P, wintypes.LPCWSTR, P, P]
adv.GetNamedSecurityInfoW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, D, P, P, ctypes.POINTER(P), P, ctypes.POINTER(P)]
adv.SetNamedSecurityInfoW.argtypes = [wintypes.LPWSTR, ctypes.c_int, D, P, P, P, P]
adv.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [P, D, D, ctypes.POINTER(wintypes.LPWSTR), P]
k32.LocalFree.argtypes = [P]


def read_all(r: int, out: list) -> None:
    chunks = []
    while True:
        b = os.read(r, 65536)
        if not b:
            break
        chunks.append(b)
    out.append(b"".join(chunks))


def in_jail(argv: list[str], caps: list[str], env_extra: dict, grants: list[tuple[str, str]] = ()) -> str:
    j = wj.Jail("shell-measure", caps)
    try:
        for path, rights in grants:
            wj.grant(path, j.sid, rights)
        env = {k: os.environ[k] for k in wj.PROFILE_ENV if k in os.environ}
        env.update({"TEMP": j.temp, "TMP": j.temp, "PATH": os.environ.get("PATH", ""), **env_extra})
        r, w = os.pipe()
        try:
            p = j.spawn(argv, env=env, stdout=w, stderr=w)
        finally:
            os.close(w)
        out: list = []
        t = threading.Thread(target=read_all, args=(r, out), daemon=True)
        t.start()
        try:
            rc = p.wait(90)
        except subprocess.TimeoutExpired:
            rc = "timeout"
        j.terminate()
        t.join(5)
        os.close(r)
        return f"rc={rc} " + b"".join(out).decode("utf-8", "replace").strip()[:700]
    finally:
        j.close()


# ---------------------------------------------------------------- restricted token
class SID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR),
                ("lpTitle", wintypes.LPWSTR), ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
                ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD), ("dwXCountChars", wintypes.DWORD),
                ("dwYCountChars", wintypes.DWORD), ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD), ("lpReserved2", ctypes.c_void_p),
                ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE), ("dwProcessId", wintypes.DWORD),
                ("dwThreadId", wintypes.DWORD)]


class ACL_HDR(ctypes.Structure):
    _fields_ = [("p", ctypes.c_void_p)]


def sid_ptr(s: str):
    p = ctypes.c_void_p()
    if not adv.ConvertStringSidToSidW(s, ctypes.byref(p)):
        raise OSError(f"sid {s} {ctypes.get_last_error()}")
    return p


def restricted_token(turn_sid: str):
    tok = wintypes.HANDLE()
    if not adv.OpenProcessToken(k32.GetCurrentProcess(), 0x2 | 0x1 | 0x8 | 0x80 | 0x100, ctypes.byref(tok)):
        raise OSError("open token")
    sids = ["S-1-1-0", "S-1-5-12", "S-1-5-32-545", "S-1-5-11", turn_sid]
    ptrs = [sid_ptr(s) for s in sids]
    arr = (SID_AND_ATTRIBUTES * len(ptrs))(*[SID_AND_ATTRIBUTES(p.value, 0) for p in ptrs])
    new = wintypes.HANDLE()
    if not adv.CreateRestrictedToken(tok, 0x1, 0, None, 0, None, len(ptrs), arr, ctypes.byref(new)):  # DISABLE_MAX_PRIVILEGE
        raise OSError(f"restricted token {ctypes.get_last_error()}")
    # default DACL for what it creates: the user, SYSTEM, RESTRICTED and the turn SID (else its own pipes are closed to
    # it under the restricting check)
    sd = ctypes.c_void_p()
    sddl = f"D:(A;;GA;;;{wj.user_sid()})(A;;GA;;;SY)(A;;GA;;;RC)(A;;GA;;;{turn_sid})"
    if not adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(sd), None):
        raise OSError("sddl")
    present, dacl, defaulted = wintypes.BOOL(), ctypes.c_void_p(), wintypes.BOOL()
    adv.GetSecurityDescriptorDacl(sd, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(defaulted))
    td = ACL_HDR(dacl.value)
    if not adv.SetTokenInformation(new, 6, ctypes.byref(td), ctypes.sizeof(td)):     # TokenDefaultDacl
        raise OSError(f"default dacl {ctypes.get_last_error()}")
    return new


def add_ace(path: str, sid: str, rights: str = "0x1301bf") -> None:
    """Add an inheritable allow entry for sid on a folder through the security API (icacls cannot name this SID).
    0x1301bf = modify (read, write, execute, delete)."""
    psd, pdacl = ctypes.c_void_p(), ctypes.c_void_p()
    st = adv.GetNamedSecurityInfoW(path, 1, 4, None, None, ctypes.byref(pdacl), None, ctypes.byref(psd))
    if st:
        raise OSError(f"get security {st}")
    s = wintypes.LPWSTR()
    if not adv.ConvertSecurityDescriptorToStringSecurityDescriptorW(psd, 1, 4, ctypes.byref(s), None):
        raise OSError("to sddl")
    sddl = s.value
    k32.LocalFree(s)
    k32.LocalFree(psd)
    head, _, rest = sddl.partition("(")
    sddl = f"{head}(A;OICI;{rights};;;{sid})(" + rest if rest else f"{head}(A;OICI;{rights};;;{sid})"
    sd = ctypes.c_void_p()
    if not adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(sd), None):
        raise OSError(f"from sddl {ctypes.get_last_error()}: {sddl}")
    present, dacl, defaulted = wintypes.BOOL(), ctypes.c_void_p(), wintypes.BOOL()
    adv.GetSecurityDescriptorDacl(sd, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(defaulted))
    st = adv.SetNamedSecurityInfoW(path, 1, 4, None, None, dacl, None)
    k32.LocalFree(sd)
    if st:
        raise OSError(f"set security {st}")


def env_block(env: dict):
    s = "".join(f"{k}={v}\0" for k, v in sorted(env.items(), key=lambda kv: kv[0].upper())) + "\0"
    return ctypes.create_unicode_buffer(s, len(s))


def in_restricted(argv: list[str], turn_sid: str, env: dict, job=None, cwd: str | None = None) -> str:
    tok = restricted_token(turn_sid)
    r, w = os.pipe()
    import msvcrt
    import _winapi
    hw = _winapi.DuplicateHandle(_winapi.GetCurrentProcess(), msvcrt.get_osfhandle(w), _winapi.GetCurrentProcess(),
                                 0, True, _winapi.DUPLICATE_SAME_ACCESS)
    si = STARTUPINFOW()
    si.cb = ctypes.sizeof(si)
    si.dwFlags = 0x100
    si.hStdInput, si.hStdOutput, si.hStdError = None, hw, hw
    pi = PROCESS_INFORMATION()
    ok = adv.CreateProcessAsUserW(tok, None, ctypes.create_unicode_buffer(subprocess.list2cmdline(argv)), None, None,
                                  True, 0x400 | 0x08000000, env_block(env), cwd, ctypes.byref(si), ctypes.byref(pi))
    err = ctypes.get_last_error()
    _winapi.CloseHandle(hw)
    os.close(w)
    if not ok:
        os.close(r)
        return f"CreateProcessAsUser failed {err}"
    out: list = []
    t = threading.Thread(target=read_all, args=(r, out), daemon=True)
    t.start()
    rc = k32.WaitForSingleObject(pi.hProcess, 90000)
    code = wintypes.DWORD()
    k32.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
    if rc != 0:
        k32.TerminateProcess(pi.hProcess, 1)
    t.join(5)
    os.close(r)
    for h in (pi.hProcess, pi.hThread, tok):
        k32.CloseHandle(h)
    return f"rc={code.value if rc == 0 else 'timeout'} " + b"".join(out).decode("utf-8", "replace").strip()[:1500]


def main() -> int:
    R: dict = {}
    ks = wj.kit_sid()
    wj.ensure_grant(KIT, ks, "RX")
    # i: busybox-w32 in the AppContainer jail
    bbdir = KIT / ".tools" / "busybox-measure"
    bbdir.mkdir(parents=True, exist_ok=True)
    bb = bbdir / "busybox.exe"
    try:
        if not bb.exists():
            req = urllib.request.Request(BB_URL, headers={"User-Agent": "coherent-turtle-ci"})
            with urllib.request.urlopen(req, timeout=300) as resp:
                data = resp.read()
            got = hashlib.sha256(data).hexdigest()
            if got != BB_SHA:
                raise RuntimeError(f"w64devkit sha256 {got} != {BB_SHA}")
            td = Path(tempfile.mkdtemp(prefix="w64dk-"))
            sfx = td / "w64devkit.7z.exe"
            sfx.write_bytes(data)
            subprocess.run([str(sfx), "-y", f"-o{td / 'x'}"], check=True, timeout=600, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
            found = next((td / "x").rglob("busybox.exe"))
            R["i_all_busybox"] = [str(x) for x in (td / "x").rglob("busybox*.exe")][:5]
            R["i_sh_files"] = [str(x) for x in (td / "x").rglob("sh.exe")][:5]
            shutil.copyfile(found, bb)
            shutil.copyfile(found.parent / "sh.exe", bbdir / "sh.exe")       # w64devkit's shell is its own program
            shutil.copyfile(found.parent / "sh.exe", bbdir / "bash.exe")
            R["i_busybox_version"] = subprocess.run([str(bb)], capture_output=True, text=True,
                                                    timeout=30).stdout.splitlines()[:1]
        envi = {"PY": PY, "PATH": str(bbdir) + os.pathsep + os.environ.get("PATH", "")}
        lst = subprocess.run([str(bb), "--list"], capture_output=True, text=True, timeout=30)
        R["i_list_n"] = len(lst.stdout.split())
        R["i_found_at"] = str(bb)
        R["i_outside_sh"] = subprocess.run([str(bbdir / "sh.exe"), "-c", "echo outside; echo a | cat"], capture_output=True,
                                           text=True, timeout=30, env=dict(os.environ, **envi))
        R["i_outside_sh"] = (R["i_outside_sh"].returncode, R["i_outside_sh"].stdout + R["i_outside_sh"].stderr)
        R["i_busybox_sh"] = in_jail([str(bbdir / "sh.exe"), "-c", SCRIPT], [ks], envi)
        R["i_busybox_as_bash"] = in_jail([str(bbdir / "bash.exe"), "-c", SCRIPT + "; [[ -n $x ]] && echo dbl ok; "
                                          "a=(1 2); echo arr ${a[1]}"], [ks], envi)
    except Exception as e:      # noqa: BLE001
        R["i_error"] = repr(e)
    # ii: bash under a restricted token
    try:
        # a plain SID under the resource-manager authority (capability SIDs are refused as restricting SIDs: 87)
        turn_sid = "S-1-9-" + "-".join(str(int.from_bytes(os.urandom(4), "little")) for _ in range(4))
        h = Path(tempfile.mkdtemp(prefix="w4shell-"))
        org, state, docs = h / "Turtle", h / "state", h / "Documents"
        for d in (org, state, docs):
            d.mkdir()
        (docs / "notes.txt").write_text("the person's own file")
        second = state / "second.test"
        fd = os.open(second, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600)
        os.write(fd, b"s" * 32)
        os.close(fd)
        add_ace(str(org), turn_sid)
        add_ace(str(KIT), turn_sid, "0x1200a9")          # read + execute
        target = "Coherent Turtle test/" + os.urandom(4).hex()
        winsecret.cred_put(target, b"sk-test")
        try:
            env = {k: os.environ[k] for k in wj.PROFILE_ENV if k in os.environ}
            env.update(TEMP=str(org), TMP=str(org), PY=PY, PATH=str(Path(BASH).parent) + os.pathsep +
                       os.environ.get("PATH", ""))
            R["ii_bash"] = in_restricted([BASH, "-c", SCRIPT], turn_sid, env)
            # ii-b: the jail-only runtime copy (its own key: nothing shared with Turtle's own bash), its two object
            # directories made by Turtle first with entries for the restricting SIDs
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            import measure_msys_jail as mm
            copy = KIT / ".tools" / "git-jail-measure"
            if not copy.exists():
                src = KIT / ".tools" / "git"
                for d, _dirs, files in os.walk(src):
                    rel = Path(d).relative_to(src)
                    (copy / rel).mkdir(parents=True, exist_ok=True)
                    for f in files:
                        try:
                            os.link(Path(d) / f, copy / rel / f)
                        except OSError:
                            shutil.copy2(Path(d) / f, copy / rel / f)
            b2 = str(copy / "usr" / "bin" / "bash.exe")
            env2 = dict(env, PATH=str(Path(b2).parent) + os.pathsep + os.environ.get("PATH", ""))
            first = in_restricted([b2, "-c", "echo hi"], turn_sid, env2)
            R["ii_b_first"] = first
            t2 = mm.path_from_error(first)
            if t2:
                hs, notes = mm.make_all(t2, f"D:(A;OICI;GA;;;{wj.user_sid()})(A;OICI;GA;;;SY)(A;OICI;GA;;;RC)"
                                            f"(A;OICI;GA;;;{turn_sid})")
                R["ii_b_made"] = notes or "both"
                try:
                    R["ii_b_bash"] = in_restricted([b2, "-c", SCRIPT], turn_sid, env2)
                    R["ii_b_outside_bash_meanwhile"] = subprocess.run([BASH, "-c", "echo outside ok"],
                                                                      capture_output=True, text=True,
                                                                      timeout=60).stdout.strip()
                finally:
                    for hh in hs:
                        k32.CloseHandle(hh)
            spec = {"cred_targets": [target], "read_refused": [str(second), str(docs / "notes.txt")],
                    "read_ok": [str(KIT / "bin" / "organism.py")], "write_ok": [str(org)],
                    "write_refused": [str(state), str(h)]}
            sp = org / "spec.json"
            sp.write_text(json.dumps(spec))
            R["ii_probe"] = in_restricted([PY, "-I", "-S", str(KIT / "tests" / "windows" / "probe_turn.py"), str(sp)],
                                          turn_sid, env)
            R["ii_net_loopback_and_internet"] = in_restricted(
                [PY, "-I", "-S", "-c", "import socket\nfor a in (('127.0.0.1', 445), ('1.1.1.1', 443)):\n try:\n  "
                 "socket.create_connection(a, 5).close(); print(a, 'open')\n except OSError as e: print(a, e)"],
                turn_sid, env)
        finally:
            winsecret.cred_delete(target)
            shutil.rmtree(h, ignore_errors=True)
    except Exception as e:      # noqa: BLE001
        R["ii_error"] = repr(e)
    print(json.dumps(R, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
