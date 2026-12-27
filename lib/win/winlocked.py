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
OWNER_RIGHTS = "OW"                              # S-1-3-4 (SDDL alias)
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
    rc, left = _ps(f"if (Get-NetFirewallRule -DisplayName '{RULE}' -ErrorAction SilentlyContinue) {{ 'LEFT' }} else {{ 'GONE' }}")
    out["rule_removed"] = left.strip().endswith("GONE")
    return {"ok": out["account_removed"] and out["rule_removed"], **out}


# ------------------------------------------------------------------ anyone: is it really in place?

def status() -> dict:
    sid = account_sid()
    if not sid:
        return {"ready": False, "why": "the tasks account is not set up (one administrator step)"}
    # the ACTIVE policy store: what Windows enforces now, after group policy (a managed PC may ignore local rules;
    # then the rule is not in force and must not count; review r2 M3)
    rc, out = _ps(f"$r = Get-NetFirewallRule -PolicyStore ActiveStore -DisplayName '{RULE}' -ErrorAction "
                  "SilentlyContinue | Select-Object -First 1; if ($r) { "
                  "$u = ($r | Get-NetFirewallSecurityFilter).LocalUser; "
                  "'{0}|{1}|{2}|{3}' -f $r.Enabled,$r.Direction,$r.Action,$u }; "
                  "'P' + ((Get-NetFirewallProfile -PolicyStore ActiveStore | Where-Object { -not $_.Enabled }) | "
                  "Measure-Object).Count")
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    rule = next((ln for ln in lines if "|" in ln), "")
    off = next((ln for ln in lines if ln.startswith("P")), "P?")
    if not rule:
        return {"ready": False, "sid": sid, "why": "the firewall rule for the tasks account is missing or not in force"}
    en, direction, action, lu = rule.split("|", 3)
    if en != "True" or direction != "Outbound" or action != "Block" or sid not in lu:
        return {"ready": False, "sid": sid, "why": f"the firewall rule is not as Turtle made it ({rule[:120]})"}
    if off != "P0":
        return {"ready": False, "sid": sid, "why": "Windows Firewall is off for a network profile"}
    if not password():
        return {"ready": False, "sid": sid, "why": "the tasks account's password is not saved for this Windows user"}
    return {"ready": True, "sid": sid, "why": ""}


# ------------------------------------------------------------------ the account's entries on the person's folders

def _journal() -> Path:
    """Where Turtle notes the folders it gave the account entries on (the person's app data; uninstall reads it)."""
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    return base / "Coherent Turtle" / "tasks-account-entries.json"


def _note(kind: str, path: str, add: bool) -> None:
    """One change to the journal, under a lock (two turns' runners may write it at once; review r3 D5)."""
    j = _journal()
    try:
        j.parent.mkdir(parents=True, exist_ok=True)
        lk = os.open(str(j) + ".lock", os.O_RDWR | os.O_CREAT)
    except OSError:
        return
    try:
        try:
            import fcntl                                   # the toolkit's Windows stand-in (lib/win/fcntl.py)
            fcntl.flock(lk, fcntl.LOCK_EX)
        except (ImportError, OSError):
            pass
        try:
            d = json.loads(j.read_text(encoding="utf-8"))
            if not isinstance(d, dict):
                raise ValueError
        except FileNotFoundError:
            d = {}
        except (OSError, ValueError):
            return                                         # unreadable: never replace it with less (uninstall reads it)
        lst = set(d.get(kind) or [])
        (lst.add if add else lst.discard)(path)
        d[kind] = sorted(lst)
        tmp = j.with_name(f"{j.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
        tmp.write_text(json.dumps(d, indent=1), encoding="utf-8")
        os.replace(tmp, j)
    except OSError:
        pass
    finally:
        os.close(lk)


def _explicit_for(wj, path: str, sid: str) -> list[str]:
    """The explicit (not inherited) entries of a folder's own list that name sid."""
    import re
    sddl = wj._dacl_sddl(path)[0]
    return [a for a in re.findall(r"\([^()]*\)", sddl) if a.upper().endswith(f";;;{sid.upper()})")
            and "ID" not in a.split(";")[1]]


def forget_entries() -> dict:
    """The person's side of uninstall (no admin): take the account's entries off every folder Turtle noted: the
    attributes-only entries above the turtle folders and any folder grant a turn left behind (it crashed before it
    could take it back). Run BEFORE the account is removed (its SID names the entries)."""
    sid = account_sid()
    j = _journal()
    try:
        d = json.loads(j.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    left = []
    if sid and isinstance(d, dict):
        import winjail
        for p in d.get("seen") or []:
            if not os.path.exists(p):
                continue
            try:
                _remove_attr_entry(winjail, p, sid)
                if _explicit_for(winjail, p, sid):
                    left.append(p)
            except OSError:
                left.append(p)
        for p in d.get("granted") or []:
            if os.path.exists(p):
                winjail.revoke(p, sid)
                if winjail.names_sid(p, sid):          # (icacls prints the account's NAME, so not granted())
                    left.append(p)
        for p in d.get("owner_rights") or []:
            if os.path.exists(p):
                try:
                    winjail.remove_aces(p, OWNER_RIGHTS, kind="A", rights="RC")
                except OSError:
                    left.append(p)
    if not left:
        try:
            j.unlink()
        except OSError:
            pass
    return {"ok": not left, "left": left, "sid": sid}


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


def _remove_attr_entry(wj, path: str, sid: str) -> bool:
    """Undo _add_attr_entry: drop the explicit attributes-only allow for sid (nothing else), same write path."""
    import re
    sddl, _protected = wj._dacl_sddl(path)
    head = sddl[:sddl.index("(")] if "(" in sddl else sddl
    aces = re.findall(r"\([^()]*\)", sddl[len(head):])
    keep = [a for a in aces if a != f"(A;;{READ_ATTRIBUTES};;;{sid})" and a.upper() != f"(A;;{READ_ATTRIBUTES};;;{sid})".upper()]
    if len(keep) == len(aces):
        return False
    sd = ctypes.c_void_p()
    if not wj.ConvertSDDL(head + "".join(keep), 1, ctypes.byref(sd), None):
        raise OSError(ctypes.get_last_error(), f"access list for {path}")
    try:
        _adv.SetFileSecurityW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p]
        if not _adv.SetFileSecurityW(path, 4, sd):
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

    def __init__(self, procs: int = 0, mem_mb: int = 0, job_mem_mb: int = 0, desktop: bool = True):
        import winjail
        self._wj = winjail
        self.closed = False
        self.spawned = False
        self._winsta = self._desk = None
        self.desktop = None
        self._turn_grants: list[str] = []
        self.sid = account_sid()
        if not self.sid:
            raise OSError("the tasks account is not set up")
        self.job = winjail._Job(procs, mem_mb, job_mem_mb)
        try:
            if desktop:
                # its own window station and desktop, never the person's (review r2 B1: on WinSta0\Default a process
                # of another account at Medium can hook keys, take pictures of the screen and type into the person's
                # windows); the same code as the turn jail's desktop (winjail.TokenJail), with the account's SID
                winjail.TokenJail._make_desktop(self)
        except BaseException:
            self.close()
            raise

    def grant_for_turn(self, path) -> None:
        """Modify on one of the person's folders for THIS turn only (the organism, a given folder): taken back when
        the turn closes, so a locked turn of one turtle never keeps access to another's folder or to a folder the
        person took back (review r2 M1). Noted in the journal until taken back (uninstall cleans what a crash left)."""
        p = str(path)
        self._turn_grants.append(p)                  # noted BEFORE the grant: a half-applied grant is still cleaned
        _note("granted", p, True)
        # what the account creates there it owns, and an owner may always rewrite a file's access list; an
        # inheritable OWNER RIGHTS entry limits every owner there to reading the list (lasting, once per folder): a
        # later locked turn of another turtle cannot re-open a file the account made here (review r3 D1). The
        # person's own access comes from their explicit entries, not from owning.
        # (fail closed: a folder whose list Turtle cannot extend is not given to the account; the turn does not start)
        if self._wj.add_ace(p, OWNER_RIGHTS, "RC", inherit=True):
            _note("owner_rights", p, True)
        self._wj.grant(p, self.sid, "M")

    def grant(self, path, rights: str = "M") -> None:
        """A lasting grant (the kit: read and run Turtle's own programs). The person owns these, so no admin.
        Checked through the access list's SIDs (icacls prints the account's name, so winjail.granted never matches
        it and every turn would walk the whole kit again)."""
        if not self._wj.names_sid(str(path), self.sid):
            self._wj.grant(path, self.sid, rights)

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
                    _note("seen", str(a), True)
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
            import hashlib
            af = Path(argdir) / f"locked-exec-{secrets.token_hex(8)}.json"
            data = json.dumps({"argv": list(argv)}).encode("utf-8")
            fd = os.open(af, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0))
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            self._argfile = af
            # the launcher runs only the file whose sha256 it was given (a file swapped in the folder is refused)
            argv = [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).with_name("locked_exec.py")), str(af),
                    hashlib.sha256(data).hexdigest()]
            if len(subprocess.list2cmdline(argv)) > LOGON_CMD_MAX:
                self._drop_argfile()
                raise OSError("the path to Turtle is too long to start a task as the tasks account")
        pw = password()
        if not pw:
            self._drop_argfile()
            raise OSError("the tasks account's password is not saved")
        si = STARTUPINFO()
        si.cb = ctypes.sizeof(si)
        desk = ctypes.create_unicode_buffer(self.desktop) if self.desktop else None
        if desk is not None:
            si.lpDesktop = ctypes.cast(desk, wintypes.LPWSTR)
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
                err = ctypes.get_last_error()
                self._drop_argfile()
                raise OSError(err, "starting a task as the tasks account failed")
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

    def _drop_argfile(self) -> None:
        af = getattr(self, "_argfile", None)
        if af:
            try:
                af.unlink()
            except OSError:
                pass
            self._argfile = None

    def pids(self) -> list[int]:
        return self.job.pids()

    def terminate(self, code: int = 1) -> None:
        self.job.terminate(code)

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            job = getattr(self, "job", None)
            if job:
                job.terminate(1)
                job.close()
            for p in self._turn_grants:              # this turn's folder grants go back
                try:
                    self._wj.revoke(p, self.sid)
                    if not self._wj.names_sid(p, self.sid):
                        _note("granted", p, False)
                except OSError:
                    pass
            self._turn_grants = []
            self._drop_argfile()
            if self._desk:
                self._wj.CloseDesktop(self._desk)
                self._desk = None
            if self._winsta:
                self._wj.CloseWindowStation(self._winsta)
                self._winsta = None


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
    elif cmd == "forget":                       # the person's side of uninstall (not elevated)
        r = forget_entries()
        print(json.dumps(r))
        return 0 if r.get("ok") else 1
    else:
        print("usage: winlocked.py setup <password file> | remove | status | forget", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
