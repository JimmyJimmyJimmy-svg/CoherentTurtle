"""winlocked.py — tasks that must run WITHOUT the internet on Windows (safe mode, the person's own browser).

Measured (WINDOWS_PORT_PLAN.md, net-lock records): a firewall rule keyed to a SID a restricted turn carries does not
stop it (run 52099122471); a separate local account with an outbound block rule for its own user SID does (run
52110378417: internet by address and by name refused, 127.0.0.1 reachable, the person's Documents unreadable).

  setup(password_file)   ELEVATED, once (the one administrator prompt at install): the account (hidden from the
                         sign-in screen, password from the file Turtle wrote; never expires, cannot be changed by it),
                         and the block rule for its SID. remove() undoes both (elevated too).
  status()               anyone: account, rule (enabled, outbound, block, for that SID), firewall profiles on,
                         password saved -> {"ready": bool, "why": "..."}. Never ready on a guess.
  new_password(...)      the person's side: a random password into Turtle's Credential Manager item and a private
                         file for the elevated step (deleted after)
  Locked                 a process AS the account (CreateProcessWithLogonW, the secondary logon service: no admin at
                         use), created suspended, put in a kill-on-close job of Turtle's, then resumed. Popen-like
                         through winjail.Proc; pids/terminate/close like winjail's jails.

Name lookups still resolve for the account (Windows' DNS client asks on its behalf): a low-bandwidth channel that is
stated, not hidden. Windows only; stdlib + ctypes.
"""
from __future__ import annotations

import ctypes
import json
import os
import secrets
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path

ACCOUNT = "CoherentTurtleTasks"                  # <= 20 characters (SAM name)
FULL_NAME = "Coherent Turtle tasks"
RULE = "Coherent Turtle: tasks without internet"
CRED = "Coherent Turtle/tasks-account"
USERLIST = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon\SpecialAccounts\UserList"
CREATE_NO_WINDOW = 0x08000000
READ_ATTRIBUTES = "0x100080"                     # FILE_READ_ATTRIBUTES | SYNCHRONIZE: see a folder, not its contents
_SEEN: set = set()                               # folders see_path() looked at in this process
LOGON_CMD_MAX = 1000                             # CreateProcessWithLogonW: lpCommandLine at most 1024 characters

_net = ctypes.WinDLL("netapi32", use_last_error=True)
_adv = ctypes.WinDLL("advapi32", use_last_error=True)
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
for _f, _a in (("ResumeThread", [wintypes.HANDLE]), ("TerminateProcess", [wintypes.HANDLE, wintypes.UINT]),
               ("CloseHandle", [wintypes.HANDLE]), ("LocalFree", [ctypes.c_void_p])):
    getattr(_k32, _f).argtypes = _a                      # 64-bit handles: never through ctypes' default int
_k32.LocalFree.restype = ctypes.c_void_p


class USER_INFO_1(ctypes.Structure):
    _fields_ = [("name", wintypes.LPWSTR), ("password", wintypes.LPWSTR), ("password_age", wintypes.DWORD),
                ("priv", wintypes.DWORD), ("home_dir", wintypes.LPWSTR), ("comment", wintypes.LPWSTR),
                ("flags", wintypes.DWORD), ("script_path", wintypes.LPWSTR)]


class USER_INFO_1003(ctypes.Structure):
    _fields_ = [("password", wintypes.LPWSTR)]


USER_PRIV_USER = 1
UF_SCRIPT, UF_PASSWD_CANT_CHANGE, UF_DONT_EXPIRE_PASSWD = 0x1, 0x40, 0x10000
NERR_UserExists, NERR_UserNotFound = 2224, 2221


def _ps(cmd: str, timeout: int = 120) -> tuple[int, str]:
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd], capture_output=True,
                       text=True, timeout=timeout, creationflags=CREATE_NO_WINDOW)
    return r.returncode, (r.stdout + r.stderr).strip()


def account_sid() -> str | None:
    sid = ctypes.c_void_p()
    n, dn = wintypes.DWORD(256), wintypes.DWORD(256)
    buf = ctypes.create_string_buffer(256)
    dom = ctypes.create_unicode_buffer(256)
    use = wintypes.DWORD()
    if not _adv.LookupAccountNameW(None, ACCOUNT, buf, ctypes.byref(n), dom, ctypes.byref(dn), ctypes.byref(use)):
        return None
    s = wintypes.LPWSTR()
    if not _adv.ConvertSidToStringSidW(buf, ctypes.byref(s)):
        return None
    try:
        return s.value
    finally:
        _k32.LocalFree(ctypes.cast(s, ctypes.c_void_p))


# ------------------------------------------------------------------ the person's side

def new_password(state_dir: Path) -> Path:
    """A fresh random password: saved in Turtle's Credential Manager item (task turns cannot read it: W4c keys gate)
    and in a private file for the elevated step, which reads it and the caller deletes it right after."""
    import winsecret
    pw = "Ct" + secrets.token_urlsafe(30) + "!9"
    winsecret.cred_put(CRED, pw.encode())
    p = Path(state_dir) / "locked-account.pw"
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(pw)
    return p


def password() -> str | None:
    import winsecret
    b = winsecret.cred_get(CRED)
    return b.decode() if b else None


# ------------------------------------------------------------------ elevated (the one admin prompt)

def setup(password_file: Path) -> dict:
    pw = Path(password_file).read_text().strip()
    ui = USER_INFO_1(ACCOUNT, pw, 0, USER_PRIV_USER, None, FULL_NAME,
                     UF_SCRIPT | UF_PASSWD_CANT_CHANGE | UF_DONT_EXPIRE_PASSWD, None)
    err = wintypes.DWORD()
    rc = _net.NetUserAdd(None, 1, ctypes.byref(ui), ctypes.byref(err))
    if rc == NERR_UserExists:                      # made before (an earlier install): give it the new password
        rc = _net.NetUserSetInfo(None, ACCOUNT, 1003, ctypes.byref(USER_INFO_1003(pw)), None)
    if rc != 0:
        raise OSError(rc, f"making the tasks account failed (NetUserAdd {rc})")
    sid = account_sid()
    if not sid:
        raise OSError("the tasks account was made but its SID cannot be read")
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, USERLIST, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, ACCOUNT, 0, winreg.REG_DWORD, 0)          # not on the sign-in screen
    _ps(f"Remove-NetFirewallRule -DisplayName '{RULE}' -ErrorAction SilentlyContinue")
    rc2, out = _ps(f"New-NetFirewallRule -DisplayName '{RULE}' -Description 'Coherent Turtle: tasks that must run "
                   f"without the internet run as {ACCOUNT}; this blocks its connections' -Direction Outbound "
                   f"-Action Block -Profile Any -LocalUser 'D:(A;;CC;;;{sid})' | Out-Null; 'ok'")
    if rc2 != 0 or not out.endswith("ok"):
        raise OSError(f"the firewall rule could not be made: {out[-300:]}")
    return {"ok": True, "account": ACCOUNT, "sid": sid, "rule": RULE}


def remove() -> dict:
    out = {}
    _ps(f"Remove-NetFirewallRule -DisplayName '{RULE}' -ErrorAction SilentlyContinue")
    rc = _net.NetUserDel(None, ACCOUNT)
    out["account_removed"] = rc in (0, NERR_UserNotFound)
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, USERLIST, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, ACCOUNT)
    except OSError:
        pass
    _ps(f"Get-CimInstance Win32_UserProfile | Where-Object {{ $_.LocalPath -like '*\\{ACCOUNT}' }} | Remove-CimInstance")
    return {"ok": out["account_removed"], **out}


# ------------------------------------------------------------------ anyone: is it really in place?

def status() -> dict:
    sid = account_sid()
    if not sid:
        return {"ready": False, "why": "the tasks account is not set up (one administrator step)"}
    rc, out = _ps(f"$r = Get-NetFirewallRule -DisplayName '{RULE}' -ErrorAction SilentlyContinue; if ($r) {{ "
                  "$u = ($r | Get-NetFirewallSecurityFilter).LocalUser; "
                  "'{0}|{1}|{2}|{3}' -f $r.Enabled,$r.Direction,$r.Action,$u }; "
                  "'P' + ((Get-NetFirewallProfile | Where-Object { -not $_.Enabled }) | Measure-Object).Count")
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    rule = next((ln for ln in lines if "|" in ln), "")
    off = next((ln for ln in lines if ln.startswith("P")), "P?")
    if not rule:
        return {"ready": False, "sid": sid, "why": "the firewall rule for the tasks account is missing"}
    en, direction, action, lu = rule.split("|", 3)
    if en != "True" or direction != "Outbound" or action != "Block" or sid not in lu:
        return {"ready": False, "sid": sid, "why": f"the firewall rule is not as Turtle made it ({rule[:120]})"}
    if off != "P0":
        return {"ready": False, "sid": sid, "why": "Windows Firewall is off for a network profile"}
    if not password():
        return {"ready": False, "sid": sid, "why": "the tasks account's password is not saved for this Windows user"}
    return {"ready": True, "sid": sid, "why": ""}


# ------------------------------------------------------------------ a process AS the account

def _add_attr_entry(wj, path: str, sid: str) -> bool:
    """One allow entry (attributes only, this folder only) through SetFileSecurityW, which writes this folder's list
    and nothing below it: SetNamedSecurityInfo would walk the whole tree under the folder (a profile: everything in
    it). Inherited entries keep their flags; the list keeps its protected state. False if sid has an explicit allow."""
    import re
    sddl, _protected = wj._dacl_sddl(path)
    if re.search(rf"\(A;(?![^;]*ID)[^;]*;[^;]*;;;{re.escape(sid)}\)", sddl):
        return False
    head = sddl[:sddl.index("(")] if "(" in sddl else sddl
    aces = re.findall(r"\([^()]*\)", sddl[len(head):])
    if "".join(aces) != sddl[len(head):]:
        raise OSError(f"access list of {path} has entries Turtle cannot edit safely")
    n = 0
    while n < len(aces) and aces[n].startswith("(D;") and "ID" not in aces[n].split(";")[1]:
        n += 1                                   # after the explicit denies (canonical order)
    aces.insert(n, f"(A;;{READ_ATTRIBUTES};;;{sid})")
    sd = ctypes.c_void_p()
    if not wj.ConvertSDDL(head + "".join(aces), 1, ctypes.byref(sd), None):
        raise OSError(ctypes.get_last_error(), f"access list for {path}")
    try:
        _adv.SetFileSecurityW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p]
        if not _adv.SetFileSecurityW(path, 4, sd):           # DACL_SECURITY_INFORMATION
            raise OSError(ctypes.get_last_error(), f"write access list of {path}")
    finally:
        wj.LocalFree(sd)
    return True


class STARTUPINFO(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR),
                ("lpTitle", wintypes.LPWSTR), ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
                ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD), ("dwXCountChars", wintypes.DWORD),
                ("dwYCountChars", wintypes.DWORD), ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD), ("lpReserved2", ctypes.c_void_p),
                ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE), ("dwProcessId", wintypes.DWORD),
                ("dwThreadId", wintypes.DWORD)]


class Locked:
    """Processes that run as the tasks account, in one kill-on-close job (the same job class as Turtle's jails)."""

    def __init__(self, procs: int = 0, mem_mb: int = 0, job_mem_mb: int = 0):
        import winjail
        self._wj = winjail
        self.job = winjail._Job(procs, mem_mb, job_mem_mb)
        self.closed = False
        self.spawned = False
        self.sid = account_sid()
        if not self.sid:
            raise OSError("the tasks account is not set up")

    def grant(self, path, rights: str = "M") -> None:
        """Let the account into one of the person's folders (organism, given folder: modify; the kit: read+run).
        The person owns these, so no admin is needed."""
        self._wj.ensure_grant(path, self.sid, rights)

    def see_path(self, path) -> list[str]:
        """Let the account read the ATTRIBUTES (not the contents) of each folder above `path`: programs resolve a
        path by looking at every folder on the way (OpenCode: lstat), and the person's profile folders deny other
        accounts even that (run 52124796220: EPERM, lstat 'C:\\Users\\<person>\\AppData'). One entry per folder,
        this folder only, never inherited. Folders whose list Turtle may not change (C:\\, C:\\Users, another
        person's) are left alone: they are readable already or not Turtle's to open. Returns the folders changed."""
        changed = []
        p = Path(path).resolve()
        for a in p.parents:
            if a == Path(a.anchor) or str(a) in _SEEN:
                continue
            try:
                if _add_attr_entry(self._wj, str(a), self.sid):
                    changed.append(str(a))
                _SEEN.add(str(a))
            except OSError:
                _SEEN.add(str(a))
        return changed

    def spawn(self, argv: list[str], cwd: str, env: dict, stdout: int | None = None, stderr: int | None = None,
              argdir: str | None = None):
        """ONE process per Locked (a turn's agent; what it starts joins the job). The secondary logon puts each
        process it makes in a job of its own; Turtle's job then nests under that one, and a job nests under one
        parent only (measured, run 52112896713: a second spawn into the same job: access denied).
        A command line over LOGON_CMD_MAX characters (CreateProcessWithLogonW's limit is 1024; a turn's OpenCode
        command carries its prompt) goes through lib/win/locked_exec.py: the real command in a file in `argdir`, a
        folder the account can read (the turn's own TEMP inside the organism)."""
        import msvcrt
        if self.spawned:
            raise RuntimeError("one process per locked job: make a new Locked for another")
        self.spawned = True
        if len(subprocess.list2cmdline(argv)) > LOGON_CMD_MAX:
            if not argdir:
                raise OSError("this command is too long to start as the tasks account without a folder for it")
            af = Path(argdir) / f"locked-exec-{secrets.token_hex(8)}.json"
            af.write_text(json.dumps({"argv": list(argv)}), encoding="utf-8")
            argv = [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).with_name("locked_exec.py")), str(af)]
            if len(subprocess.list2cmdline(argv)) > LOGON_CMD_MAX:
                af.unlink()
                raise OSError("the path to Turtle is too long to start a task as the tasks account")
        pw = password()
        if not pw:
            raise OSError("the tasks account's password is not saved")
        si = STARTUPINFO()
        si.cb = ctypes.sizeof(si)
        nul = os.open(os.devnull, os.O_RDONLY)
        hs = []
        try:
            for fd in (nul, stdout if stdout is not None else nul, stderr if stderr is not None else nul):
                h = msvcrt.get_osfhandle(fd)
                os.set_handle_inheritable(h, True)
                hs.append(h)
            si.dwFlags = 0x100                                   # STARTF_USESTDHANDLES
            si.hStdInput, si.hStdOutput, si.hStdError = hs
            pi = PROCESS_INFORMATION()
            cmd = ctypes.create_unicode_buffer(subprocess.list2cmdline(argv))
            block = self._wj._env_block(env)
            flags = 0x4 | 0x400 | CREATE_NO_WINDOW                # SUSPENDED | UNICODE_ENVIRONMENT
            # LOGON_WITH_PROFILE (1): the account's own profile (its HKCU, its Credential Manager), never the person's
            if not _adv.CreateProcessWithLogonW(ACCOUNT, ".", pw, 1, None, cmd, flags, block, cwd, ctypes.byref(si),
                                                ctypes.byref(pi)):
                raise OSError(ctypes.get_last_error(), "starting a task as the tasks account failed")
        finally:
            for h in hs:
                try:
                    os.set_handle_inheritable(h, False)
                except OSError:
                    pass
            os.close(nul)
        try:
            if not self._wj.winjobs.AssignProcessToJobObject(self.job.h, pi.hProcess):
                _k32.TerminateProcess(pi.hProcess, 1)
                raise OSError(ctypes.get_last_error(), "putting the task in its job failed")
            _k32.ResumeThread(pi.hThread)
        finally:
            _k32.CloseHandle(pi.hThread)
        return self._wj.Proc(pi.hProcess, pi.dwProcessId)

    def pids(self) -> list[int]:
        return self.job.pids()

    def terminate(self, code: int = 1) -> None:
        self.job.terminate(code)

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self.job.terminate(1)
            self.job.close()


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else ""
    if cmd == "setup":
        # run elevated by the installer (ShellExecute runas: no console to read); the answer goes to --out
        out = Path(argv[argv.index("--out") + 1]) if "--out" in argv else None
        try:
            r = setup(Path(argv[1]))
        except Exception as e:      # noqa: BLE001 -- said to the installer, never a silent half state
            r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        if out:
            out.write_text(json.dumps(r), encoding="utf-8")
        print(json.dumps(r))
        return 0 if r.get("ok") else 1
    elif cmd == "remove":
        out = Path(argv[argv.index("--out") + 1]) if "--out" in argv else None
        try:
            r = remove()
        except Exception as e:      # noqa: BLE001
            r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        if out:
            out.write_text(json.dumps(r), encoding="utf-8")
        print(json.dumps(r))
        return 0 if r.get("ok") else 1
    elif cmd == "status":
        print(json.dumps(status()))
    else:
        print("usage: winlocked.py setup <password file> | remove | status", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
