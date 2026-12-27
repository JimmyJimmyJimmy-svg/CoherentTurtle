"""winjail.py — task confinement on Windows (W3, plan WINDOWS_PORT_PLAN.md section 10): the Windows counterpart of the
macOS turn sandbox (core/turtle/access.py) and of `organism confine` (core/turtle/confine.py).

A jail is three things, made together, released together:
  container  an AppContainer profile per task (CoherentTurtle.<tag>.<nonce>). Inside it a process can open only what
             an access list grants to its container SID or to one of its capability SIDs, or to every app package
             (Windows' own system files). The private lists of lib/win/winacl.py name no container, so keys, sealed
             files and state stay out of reach by construction. Loopback across the boundary is blocked both ways
             (measured, W3a); each task has its own container, so one task cannot reach another task's servers.
  grants     folders are granted ONCE to capability SIDs, not per task: the organism's folder and the folders the
             person added (modify) to `files_sid(org)`, the toolkit's programs (read+run) to `kit_sid()`. A task's
             container carries the capability SIDs it may use; a stranger's code check (confine) carries only the kit
             one and a fresh scratch folder granted to its own container SID.
  job        a NEW Job Object made here and nowhere else (never winjobs.make_group): breakaway is not allowed (both
             BREAKAWAY_OK and SILENT_BREAKAWAY_OK asserted clear after setting), the clipboard, display settings,
             system parameters, desktops and log-off are cut, and the first process is created inside it
             (PROC_THREAD_ATTRIBUTE_JOB_LIST: no window before it joins). Stop = TerminateJobObject; Pause = suspend
             every process in it. Processes are found by the job's own list, never by seedling group membership.
  bridge     loopback across the boundary through named pipes Turtle serves (lib/win/jailrelay.py): forward(port)
             gives the task a 127.0.0.1 port inside that reaches a server outside (the model, the network proxy);
             expose() gives Turtle a 127.0.0.1 port outside that reaches a server the task runs. The pipes' access
             list names only this task's container; their names are random and claimed first (FIRST_PIPE_INSTANCE).

Handles: only the standard handles given to spawn() are inherited (PROC_THREAD_ATTRIBUTE_HANDLE_LIST); the child gets
exactly the environment given (the caller removes secrets). Stdlib + ctypes; imported on Windows only.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import msvcrt
import os
import queue
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

import _winapi

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)) if str(HERE) not in sys.path else None
import jailrelay  # noqa: E402
import winjobs  # noqa: E402

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_adv = ctypes.WinDLL("advapi32", use_last_error=True)
_uenv = ctypes.WinDLL("userenv")
_kb = ctypes.WinDLL("kernelbase", use_last_error=True)
_ole = ctypes.WinDLL("ole32")
H = wintypes.HANDLE

CAP_INTERNET_CLIENT = "S-1-15-3-1"
EXTENDED_STARTUPINFO_PRESENT, CREATE_UNICODE_ENVIRONMENT = 0x80000, 0x400
CREATE_SUSPENDED, CREATE_NO_WINDOW = 0x4, 0x08000000
ATTR_HANDLE_LIST, ATTR_SECURITY_CAPABILITIES, ATTR_JOB_LIST = 0x20002, 0x20009, 0x2000D
ATTR_ALL_APP_PACKAGES_POLICY, ALL_APP_PACKAGES_OPT_OUT = 0x2000F, 1
# desktop rights a task needs to run programs with windows on its own desktop (never SWITCHDESKTOP, hooks, journals)
DESKTOP_TASK = 0x1 | 0x2 | 0x4 | 0x40 | 0x80 | 0x20000
STARTF_USESTDHANDLES = 0x100
LIMIT_ACTIVE_PROCESS, LIMIT_PROCESS_MEMORY, LIMIT_JOB_MEMORY = 0x8, 0x100, 0x200
LIMIT_DIE_ON_UNHANDLED_EXCEPTION, LIMIT_BREAKAWAY_OK, LIMIT_SILENT_BREAKAWAY_OK = 0x400, 0x800, 0x1000
LIMIT_KILL_ON_JOB_CLOSE = 0x2000
DETACHED_PROCESS = 0x8
# clipboard read/write, system parameters, display settings, desktops, log-off (not HANDLES / GLOBALATOMS: those break
# ordinary programs and browsers; no person's data behind them)
UI_LIMITS = 0x2 | 0x4 | 0x8 | 0x10 | 0x40 | 0x80
HRESULT_ALREADY_EXISTS = 0x800700B7
PIPE_ACCESS_DUPLEX, FILE_FLAG_FIRST_PIPE_INSTANCE, FILE_FLAG_OVERLAPPED = 0x3, 0x00080000, 0x40000000
PIPE_REJECT_REMOTE_CLIENTS = 0x8


def _fn(dll, name, args, res=wintypes.BOOL):
    f = getattr(dll, name)
    f.argtypes, f.restype = args, res
    return f


class SID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]


class SECURITY_CAPABILITIES(ctypes.Structure):
    _fields_ = [("AppContainerSid", ctypes.c_void_p), ("Capabilities", ctypes.POINTER(SID_AND_ATTRIBUTES)),
                ("CapabilityCount", wintypes.DWORD), ("Reserved", wintypes.DWORD)]


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR),
                ("lpTitle", wintypes.LPWSTR), ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
                ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD), ("dwXCountChars", wintypes.DWORD),
                ("dwYCountChars", wintypes.DWORD), ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD), ("lpReserved2", ctypes.c_void_p),
                ("hStdInput", H), ("hStdOutput", H), ("hStdError", H)]


class STARTUPINFOEXW(ctypes.Structure):
    _fields_ = [("StartupInfo", STARTUPINFOW), ("lpAttributeList", ctypes.c_void_p)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", H), ("hThread", H), ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD)]


class SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("nLength", wintypes.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p), ("bInheritHandle", wintypes.BOOL)]


CreateAppContainerProfile = _fn(_uenv, "CreateAppContainerProfile",
                                [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD,
                                 ctypes.POINTER(ctypes.c_void_p)], ctypes.c_long)
DeriveAppContainerSidFromAppContainerName = _fn(_uenv, "DeriveAppContainerSidFromAppContainerName",
                                                [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)], ctypes.c_long)
DeleteAppContainerProfile = _fn(_uenv, "DeleteAppContainerProfile", [wintypes.LPCWSTR], ctypes.c_long)
GetAppContainerFolderPath = _fn(_uenv, "GetAppContainerFolderPath",
                                [wintypes.LPCWSTR, ctypes.POINTER(wintypes.LPWSTR)], ctypes.c_long)
DeriveCapabilitySidsFromName = _fn(_kb, "DeriveCapabilitySidsFromName",
                                   [wintypes.LPCWSTR, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)),
                                    ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)),
                                    ctypes.POINTER(wintypes.DWORD)])
ConvertSidToStringSidW = _fn(_adv, "ConvertSidToStringSidW", [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)])
ConvertStringSidToSidW = _fn(_adv, "ConvertStringSidToSidW", [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)])
ConvertSDDL = _fn(_adv, "ConvertStringSecurityDescriptorToSecurityDescriptorW",
                  [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.ULONG)])
FreeSid = _fn(_adv, "FreeSid", [ctypes.c_void_p], ctypes.c_void_p)
LocalFree = _fn(_k32, "LocalFree", [ctypes.c_void_p], ctypes.c_void_p)
CoTaskMemFree = _fn(_ole, "CoTaskMemFree", [ctypes.c_void_p], None)
InitializeProcThreadAttributeList = _fn(_k32, "InitializeProcThreadAttributeList",
                                        [ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                                         ctypes.POINTER(ctypes.c_size_t)])
UpdateProcThreadAttribute = _fn(_k32, "UpdateProcThreadAttribute",
                                [ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t,
                                 ctypes.c_void_p, ctypes.c_void_p])
DeleteProcThreadAttributeList = _fn(_k32, "DeleteProcThreadAttributeList", [ctypes.c_void_p], None)
CreateProcessW = _fn(_k32, "CreateProcessW",
                     [wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL,
                      wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_void_p,
                      ctypes.POINTER(PROCESS_INFORMATION)])
CreateProcessAsUserW = _fn(_adv, "CreateProcessAsUserW",
                           [H, wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL,
                            wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_void_p,
                            ctypes.POINTER(PROCESS_INFORMATION)])
CreateRestrictedToken = _fn(_adv, "CreateRestrictedToken",
                            [H, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                             wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(H)])
SetTokenInformation = _fn(_adv, "SetTokenInformation", [H, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD])
GetSecurityDescriptorDacl = _fn(_adv, "GetSecurityDescriptorDacl",
                                [ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL), ctypes.POINTER(ctypes.c_void_p),
                                 ctypes.POINTER(wintypes.BOOL)])
GetSecurityDescriptorSacl = _fn(_adv, "GetSecurityDescriptorSacl",
                                [ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL), ctypes.POINTER(ctypes.c_void_p),
                                 ctypes.POINTER(wintypes.BOOL)])
GetSecurityDescriptorControl = _fn(_adv, "GetSecurityDescriptorControl",
                                   [ctypes.c_void_p, ctypes.POINTER(wintypes.WORD), ctypes.POINTER(wintypes.DWORD)])
GetNamedSecurityInfoW = _fn(_adv, "GetNamedSecurityInfoW",
                            [wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p,
                             ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
                            wintypes.DWORD)
SetNamedSecurityInfoW = _fn(_adv, "SetNamedSecurityInfoW",
                            [wintypes.LPWSTR, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p,
                             ctypes.c_void_p, ctypes.c_void_p], wintypes.DWORD)
SDtoSDDL = _fn(_adv, "ConvertSecurityDescriptorToStringSecurityDescriptorW",
               [ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(wintypes.LPWSTR), ctypes.c_void_p])
ResumeThread = _fn(_k32, "ResumeThread", [H], wintypes.DWORD)
GetExitCodeProcess = _fn(_k32, "GetExitCodeProcess", [H, ctypes.POINTER(wintypes.DWORD)])
OpenProcessToken = _fn(_adv, "OpenProcessToken", [H, wintypes.DWORD, ctypes.POINTER(H)])
GetTokenInformation = _fn(_adv, "GetTokenInformation",
                          [H, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)])
_u32 = ctypes.WinDLL("user32", use_last_error=True)
CreateDesktopW = _fn(_u32, "CreateDesktopW", [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD,
                                              wintypes.DWORD, ctypes.c_void_p], H)
CloseDesktop = _fn(_u32, "CloseDesktop", [H])
GetNamedPipeClientProcessId = _fn(_k32, "GetNamedPipeClientProcessId", [H, ctypes.POINTER(wintypes.ULONG)])
GetProcessWindowStation = _fn(_u32, "GetProcessWindowStation", [], H)
GetUserObjectInformationW = _fn(_u32, "GetUserObjectInformationW",
                                [H, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)])
NtSetInformationJobObject = _fn(ctypes.WinDLL("ntdll"), "NtSetInformationJobObject",
                                [H, ctypes.c_int, ctypes.c_void_p, wintypes.ULONG], ctypes.c_long)


def _err(what: str) -> OSError:
    code = ctypes.get_last_error()
    e = ctypes.WinError(code)
    return OSError(e.errno, f"{what}: {e.strerror}", None, code)


def _sid_str(psid) -> str:
    s = wintypes.LPWSTR()
    if not ConvertSidToStringSidW(psid, ctypes.byref(s)):
        raise _err("sid to string")
    try:
        return s.value
    finally:
        LocalFree(s)


def user_sid() -> str:
    """The current user's SID (TokenUser)."""
    tok = H()
    if not OpenProcessToken(winjobs.GetCurrentProcess(), 0x8, ctypes.byref(tok)):   # TOKEN_QUERY
        raise _err("open token")
    try:
        n = wintypes.DWORD()
        GetTokenInformation(tok, 1, None, 0, ctypes.byref(n))
        buf = ctypes.create_string_buffer(n.value)
        if not GetTokenInformation(tok, 1, buf, n, ctypes.byref(n)):
            raise _err("token user")
        return _sid_str(ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0])
    finally:
        winjobs.CloseHandle(tok)


def capability_sid(name: str) -> str:
    """The capability SID Windows derives from a name (the same name gives the same SID on every PC)."""
    gs, cs = ctypes.POINTER(ctypes.c_void_p)(), ctypes.POINTER(ctypes.c_void_p)()
    gn, cn = wintypes.DWORD(), wintypes.DWORD()
    if not DeriveCapabilitySidsFromName(name, ctypes.byref(gs), ctypes.byref(gn), ctypes.byref(cs), ctypes.byref(cn)):
        raise _err("derive capability")
    try:
        return _sid_str(cs[0])
    finally:
        for arr, n in ((gs, gn.value), (cs, cn.value)):
            for i in range(n):
                LocalFree(arr[i])
            LocalFree(arr)


def _short(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:12]


def files_sid(org_id: str) -> str:
    """Capability for an organism's folder and the folders its person added (modify)."""
    return capability_sid(f"CoherentTurtle.files.{_short(org_id)}")


def kit_sid() -> str:
    """Capability for the toolkit's own programs (read + run): Python, OpenCode, the shell."""
    return capability_sid("CoherentTurtle.kit")


def granted(path: str | os.PathLike, sid: str) -> bool:
    """True if the folder's own list names sid (icacls prints capability and container SIDs as SIDs)."""
    r = subprocess.run(["icacls", str(path)], capture_output=True, text=True, creationflags=CREATE_NO_WINDOW)
    return r.returncode == 0 and f"{sid}:" in r.stdout


def ensure_grant(path: str | os.PathLike, sid: str, rights: str = "RX") -> None:
    """grant() unless the folder already names sid (one cheap read instead of a walk on every run)."""
    if not granted(path, sid):
        grant(path, sid, rights)


def grant(path: str | os.PathLike, sid: str, rights: str = "M", recursive: bool = False) -> None:
    """Add an inheritable allow entry for `sid` on a folder (or a file). Windows carries it to what is already inside
    (except private items: their protected lists take no inherited entries, which is the point). rights: "M" modify,
    "RX" read and run. Idempotent; costs a walk of the folder, so callers do it once per folder, not per task."""
    p = str(path)
    spec = f"*{sid}:(OI)(CI){rights}" if os.path.isdir(p) else f"*{sid}:{rights}"
    # recursive: also on items whose own lists are protected (a check's private scratch copies), via /T
    r = subprocess.run(["icacls", p, "/grant", spec, "/Q", "/C"] + (["/T"] if recursive else []),
                       capture_output=True, text=True,
                       creationflags=CREATE_NO_WINDOW)
    if r.returncode != 0:
        raise OSError(f"grant {rights} on {p}: {(r.stdout + r.stderr).strip()[-300:]}")


def revoke(path: str | os.PathLike, sid: str) -> None:
    subprocess.run(["icacls", str(path), "/remove:g", f"*{sid}", "/Q", "/C"], capture_output=True,
                   creationflags=CREATE_NO_WINDOW)


# Windows builds an AppContainer process's environment from these (run 51939782368: without LOCALAPPDATA etc.
# CreateProcess fails with ERROR_ENVVAR_NOT_FOUND); they name folders, never secrets, so they are always passed
PROFILE_ENV = ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "HOMEDRIVE", "HOMEPATH",
               "USERNAME", "USERDOMAIN", "COMPUTERNAME", "PROGRAMDATA", "PUBLIC", "ALLUSERSPROFILE", "PROGRAMFILES",
               "COMMONPROGRAMFILES", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS", "OS", "COMSPEC", "PATHEXT")


def _env_block(env: dict) -> ctypes.Array:
    env = dict(env)
    upper = {k.upper() for k in env}
    for k in PROFILE_ENV:
        if k not in upper and k in os.environ:
            env[k] = os.environ[k]
    items = sorted(env.items(), key=lambda kv: kv[0].upper())
    text = "".join(f"{k}={v}\0" for k, v in items if "=" not in k[1:] and "\0" not in k + str(v)) + "\0"
    return ctypes.create_unicode_buffer(text, len(text))


class _Job:
    def __init__(self, procs: int = 0, mem_mb: int = 0, job_mem_mb: int = 0):
        self.h = winjobs.CreateJobObjectW(None, None)                     # unnamed: only this handle reaches it
        if not self.h:
            raise _err("create job")
        eli = winjobs._ELI()
        # kill on close: the job's only handle is Turtle's; if Turtle ends (crash, kill), every jailed process ends
        # with it instead of running on without its watchdog, limits and bridge (review W3 r1 M1)
        flags = LIMIT_DIE_ON_UNHANDLED_EXCEPTION | LIMIT_KILL_ON_JOB_CLOSE
        if procs:
            flags |= LIMIT_ACTIVE_PROCESS
            eli.Basic.ActiveProcessLimit = procs
        if mem_mb:
            flags |= LIMIT_PROCESS_MEMORY
            eli.ProcessMemoryLimit = mem_mb << 20
        if job_mem_mb:
            flags |= LIMIT_JOB_MEMORY
            eli.JobMemoryLimit = job_mem_mb << 20
        eli.Basic.LimitFlags = flags
        if not winjobs.SetInformationJobObject(self.h, 9, ctypes.byref(eli), ctypes.sizeof(eli)):
            raise _err("job limits")
        ui = wintypes.DWORD(UI_LIMITS)
        if not winjobs.SetInformationJobObject(self.h, 4, ctypes.byref(ui), 4):
            raise _err("job ui limits")
        got = winjobs._ELI()
        if not winjobs.QueryInformationJobObject(self.h, 9, ctypes.byref(got), ctypes.sizeof(got), None):
            raise _err("job limits read back")
        if got.Basic.LimitFlags & (LIMIT_BREAKAWAY_OK | LIMIT_SILENT_BREAKAWAY_OK):
            raise OSError("jail job allows breakaway")                      # review r2 binding note: never
        self.limit_flags = got.Basic.LimitFlags

    def pids(self) -> list[int]:
        return winjobs.job_pids(self.h)

    def active(self) -> int:
        return winjobs.active(self.h)

    def write_bytes(self) -> int:
        """Bytes every process of the job has written so far (files, pipes, sockets): JobObjectBasicAndIoAccounting
        Information, IO_COUNTERS.WriteTransferCount. Counts what was written even if it was deleted afterwards."""
        buf = (ctypes.c_ubyte * 96)()
        if not winjobs.QueryInformationJobObject(self.h, 8, buf, 96, None):
            raise _err("job io accounting")
        return int.from_bytes(bytes(buf[80:88]), "little")

    def terminate(self, code: int = 1) -> None:
        winjobs.TerminateJobObject(self.h, code)

    def close(self) -> None:
        if self.h:
            winjobs.CloseHandle(self.h)
            self.h = None


class Proc:
    """A process started in a jail: pid, wait(), returncode."""

    def __init__(self, hproc, pid: int):
        self._h, self.pid, self.returncode = hproc, pid, None

    def poll(self):
        if self.returncode is None and winjobs.WaitForSingleObject(self._h, 0) == 0:
            code = wintypes.DWORD()
            GetExitCodeProcess(self._h, ctypes.byref(code))
            self.returncode = code.value
        return self.returncode

    def wait(self, timeout: float | None = None):
        ms = 0xFFFFFFFF if timeout is None else int(timeout * 1000)
        if winjobs.WaitForSingleObject(self._h, ms) != 0:
            raise subprocess.TimeoutExpired("jail", timeout)
        return self.poll()

    def close(self) -> None:
        if self._h:
            winjobs.CloseHandle(self._h)
            self._h = None


class _PipeServer:
    """Serves one pipe name: always one instance waiting; each connection goes to on_conn(PipeEnd) in a thread."""

    def __init__(self, name: str, container_sid: str, on_conn, verify=None, sddl: str | None = None):
        self.name, self.on_conn, self.verify = name, on_conn, verify
        # the container may read/write data, never make instances (no GENERIC_WRITE: m1). An AppContainer's access
        # check also needs its user to pass (run 51949620325: without a user entry the container was refused), so the
        # user's entry stays; other programs of the same user are kept out after connecting instead: the client must
        # be a process of this jail's job (verify), else the instance is dropped (review W3 r1 m2).
        # Low label: the container runs at low integrity
        # user: FILE_GENERIC_READ|FILE_GENERIC_WRITE (0x12019F): Windows checks Turtle's own CreateNamedPipe of each
        # further instance against this list for its open mode (review W3 r2 N1: with less, only one instance at a
        # time could exist and parallel connections waited)
        # sddl given (own browser, W8): the caller's list instead of the container's
        sddl = sddl or (f"D:P(A;;0x12019f;;;{user_sid()})(A;;0x{jailrelay.PIPE_CLIENT_ACCESS:x};;;{container_sid})"
                        "S:(ML;;NW;;;LW)")
        self.errors: list[str] = []
        self._sd = ctypes.c_void_p()
        if not ConvertSDDL(sddl, 1, ctypes.byref(self._sd), None):
            raise _err("pipe security")
        self._sa = SECURITY_ATTRIBUTES(ctypes.sizeof(SECURITY_ATTRIBUTES), self._sd, False)
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._ov = None
        self._first = True
        self._h = self._instance()                     # claim the name now (FIRST_PIPE_INSTANCE), before the task runs
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()

    def _instance(self) -> int:
        mode = PIPE_ACCESS_DUPLEX | FILE_FLAG_OVERLAPPED | (FILE_FLAG_FIRST_PIPE_INSTANCE if self._first else 0)
        self._first = False
        return _winapi.CreateNamedPipe(self.name, mode, PIPE_REJECT_REMOTE_CLIENTS, 255, 65536, 65536, 0,
                                       ctypes.addressof(self._sa))

    def _loop(self) -> None:
        h = self._h
        while True:
            with self._lock:
                if self._stop.is_set():
                    _winapi.CloseHandle(h)
                    return
                try:
                    ov = _winapi.ConnectNamedPipe(h, overlapped=True)
                except OSError:
                    ov = None
                self._ov = ov
            err = -1
            if ov is not None:
                try:
                    _, err = ov.GetOverlappedResult(True)
                except OSError:
                    err = -1
            self._ov = None
            if self._stop.is_set() or err or (self.verify is not None and not self.verify(h)):
                _winapi.CloseHandle(h)
            else:
                threading.Thread(target=self.on_conn, args=(jailrelay.PipeEnd(h),), daemon=True).start()
            h = None
            while h is None:                           # keep serving: retry instance creation until closed (m3)
                if self._stop.is_set():
                    return
                try:
                    h = self._instance()
                except OSError as e:
                    if len(self.errors) < 20:
                        self.errors.append(f"instance: winerror {getattr(e, 'winerror', None)}")
                    time.sleep(0.1)

    def close(self) -> None:
        with self._lock:                               # either the loop sees stop before connecting, or we cancel it
            self._stop.set()
            ov = self._ov
        if ov is not None:
            try:
                ov.cancel()
            except OSError:
                pass
        self._t.join(5)
        if self._sd:
            LocalFree(self._sd)
            self._sd = None


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def remove_profile(name: str) -> bool:
    """Delete an AppContainer profile and its folder WITHOUT following links. The task could write there, so it could
    leave a junction to the person's files in it; Turtle empties the folder itself first, removing links as links
    (Python 3.12 shutil.rmtree does not descend into junctions or symlinks on Windows), then lets Windows delete the
    rest (review W3 r1 M3)."""
    psid = ctypes.c_void_p()
    if DeriveAppContainerSidFromAppContainerName(name, ctypes.byref(psid)) != 0:
        return False
    try:
        p = wintypes.LPWSTR()
        if GetAppContainerFolderPath(_sid_str(psid), ctypes.byref(p)) != 0:
            return False                               # folder unknown: never let Windows delete blind (r2 N3)
        folder = Path(p.value)
        CoTaskMemFree(p)
    finally:
        FreeSid(psid)
    isj = getattr(os.path, "isjunction", lambda _: False)
    for top in (folder.parent, folder):                # the profile folder and its AC folder
        if top.is_symlink() or isj(str(top)):
            os.unlink(top)                             # a link where the folder should be: remove the link only
    if folder.is_dir():
        shutil.rmtree(folder, ignore_errors=True)
    if folder.exists():
        # something the task made could not be removed as a link or a file (it changed a list, or marked it). Windows'
        # own profile delete is not trusted to stop at links, so the profile is kept (a leak, never a deletion
        # outside); its record stays for sweep() to report and retry (review W3 r2 N3)
        return False
    DeleteAppContainerProfile(name)
    return True


class _Record:
    """A file per live jail in Turtle's records folder, locked while the jail lives. sweep() removes the profiles of
    records nobody holds any more (Turtle crashed or was killed; review W3 r1 m5)."""

    def __init__(self, folder: Path, name: str):
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(folder, 0o700)
        self.path = folder / (name + ".jail")
        self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        msvcrt.locking(self.fd, msvcrt.LK_NBLCK, 1)

    def release(self, remove: bool = True) -> None:
        try:
            msvcrt.locking(self.fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        os.close(self.fd)
        if remove:
            try:
                os.unlink(self.path)
            except OSError:
                pass


def sweep(records: str | os.PathLike) -> list[str]:
    """Remove the profiles of jails whose Turtle is gone (their record is no longer locked). Returns the names
    removed; a profile that could not be emptied safely keeps its record (reported again next time). The records
    folder must be private to Turtle (an owner-only list): sweep acts on what it finds there."""
    out = []
    folder = Path(records)
    if not folder.is_dir():
        return out
    if os.stat(folder).st_mode & 0o077:               # lib/win reports 0o700 only for a private, own folder
        raise OSError(f"jail records folder {folder} is not private")
    for rec in folder.glob("CoherentTurtle.*.jail"):
        try:
            fd = os.open(rec, os.O_RDWR)
        except OSError:
            continue
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            os.close(fd)                               # held: that jail is alive
            continue
        name = rec.name[:-len(".jail")]
        gone = remove_profile(name)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        os.close(fd)
        if gone:
            try:
                os.unlink(rec)
            except OSError:
                pass
            out.append(name)
    return out


def _winsta_name() -> str:
    n = wintypes.DWORD()
    h = GetProcessWindowStation()
    GetUserObjectInformationW(h, 2, None, 0, ctypes.byref(n))                     # UOI_NAME
    buf = ctypes.create_unicode_buffer(n.value // 2 + 1)
    if not GetUserObjectInformationW(h, 2, buf, n, ctypes.byref(n)):
        raise _err("window station name")
    return buf.value


class Jail:
    """One task's confinement. caps: capability SIDs the task may use (files_sid(org), kit_sid(), and
    CAP_INTERNET_CLIENT for the internet; without it the task has no network beyond its own loopback and the bridge).

    lpac: a less privileged AppContainer (opts out of what Windows grants to every app package). Measured on the
    attack run 51941005660: an ordinary AppContainer reads parts of the person's registry (recent documents, the
    environment key), granted to every package; LPAC would be granted only what Turtle grants and what Windows grants
    to restricted packages. OFF by default: on windows-latest (runs 51941427499..51944828516) Turtle's Python does not
    start under LPAC (0xC0000022 at load) even with its folder granted to the package SID or to ALL RESTRICTED
    APPLICATION PACKAGES and traverse on every parent, while cmd.exe starts; cause not found yet (open W3 item).
    desktop: the jail's processes run on a desktop of their own that is never shown. Measured on the same run: on the
    person's desktop a task could take a picture of the screen (BitBlt); on its own desktop it sees only its own
    windows, cannot send messages to the person's programs, and cannot see keyboard or mouse input.
    """

    def __init__(self, tag: str, caps: list[str], procs: int = 0, mem_mb: int = 0, job_mem_mb: int = 0,
                 lpac: bool = False, desktop: bool = True, records: str | os.PathLike | None = None,
                 inner_breakaway: bool = False):
        self.name = f"CoherentTurtle.{_short(tag)}.{secrets.token_hex(6)}"
        self.closed = False
        self._psid, self._capsids, self.job, self._desk = None, [], None, None
        self._servers, self._listeners, self._relay, self._record = [], [], None, None
        self._inner = None
        self.inner_breakaway = inner_breakaway
        self._idle = queue.Queue()
        try:
            self._make(caps, procs, mem_mb, job_mem_mb, lpac, desktop, records)
        except BaseException:
            self.close()                               # nothing half-made is left behind (review W3 r1 m4)
            raise

    def _make(self, caps, procs, mem_mb, job_mem_mb, lpac, desktop, records) -> None:
        if records is not None:                        # claimed before the profile exists: a crash leaves a record
            self._record = _Record(Path(records), self.name)
        psid = ctypes.c_void_p()
        hr = CreateAppContainerProfile(self.name, self.name, "Coherent Turtle task", None, 0, ctypes.byref(psid))
        if hr != 0:
            raise OSError(f"CreateAppContainerProfile 0x{hr & 0xffffffff:08x}")
        self._psid = psid
        self.sid = _sid_str(psid)
        self.caps = list(caps)
        self._capsids = []
        for c in self.caps:
            p = ctypes.c_void_p()
            if not ConvertStringSidToSidW(c, ctypes.byref(p)):
                raise _err("capability sid")
            self._capsids.append(p)
        self.lpac = lpac
        self.job = _Job(procs, mem_mb, job_mem_mb)
        if self.inner_breakaway:
            # Programs that start their children with CREATE_BREAKAWAY_FROM_JOB (libuv's detached spawn: OpenCode,
            # run 52009688507 'EPERM uv_spawn cmd.exe') fail in a job that refuses breakaway. A job nested inside the
            # jail's job that allows it lets such a start succeed while the child stays in the jail's job: Windows
            # climbs the chain to the first job that refuses (measured W1, run 51929604444). The jail's own job still
            # refuses breakaway (asserted in _Job), so nothing leaves the jail.
            self._inner = winjobs.CreateJobObjectW(None, None)
            if not self._inner:
                raise _err("create inner job")
            eli = winjobs._ELI()
            eli.Basic.LimitFlags = LIMIT_BREAKAWAY_OK | LIMIT_KILL_ON_JOB_CLOSE
            if not winjobs.SetInformationJobObject(self._inner, 9, ctypes.byref(eli), ctypes.sizeof(eli)):
                raise _err("inner job limits")
        self._desk = None
        self.desktop = None
        if desktop:
            dname = f"CoherentTurtle-{secrets.token_hex(6)}"
            sddl = (f"D:P(A;;GA;;;SY)(A;;GA;;;{user_sid()})(A;;0x{DESKTOP_TASK:x};;;{self.sid})"
                    "S:(ML;;NW;;;LW)")
            sd = ctypes.c_void_p()
            if not ConvertSDDL(sddl, 1, ctypes.byref(sd), None):
                raise _err("desktop security")
            try:
                sa = SECURITY_ATTRIBUTES(ctypes.sizeof(SECURITY_ATTRIBUTES), sd, False)
                self._desk = CreateDesktopW(dname, None, None, 0, 0x10000000, ctypes.byref(sa))   # GENERIC_ALL
                if not self._desk:
                    raise _err("create desktop")
            finally:
                LocalFree(sd)
            self.desktop = _winsta_name() + "\\" + dname
        self.folder = self._folder()                  # the container's own folder (Windows made it for this SID)
        self.temp = os.path.join(self.folder, "Temp")
        os.makedirs(self.temp, exist_ok=True)
        self._reverse_pipe: str | None = None

    def _folder(self) -> str:
        p = wintypes.LPWSTR()
        hr = GetAppContainerFolderPath(self.sid, ctypes.byref(p))
        if hr != 0:
            raise OSError(f"GetAppContainerFolderPath 0x{hr & 0xffffffff:08x}")
        try:
            return p.value
        finally:
            CoTaskMemFree(p)

    # ------------------------------------------------------------------ processes
    def spawn(self, argv: list[str], cwd: str | None = None, env: dict | None = None, stdin=None, stdout=None,
              stderr=None, detached: bool = False) -> Proc:
        """Start argv inside the container and the job. stdin/stdout/stderr: open files (or None = nothing).
        env: exactly what the program gets (plus the folder variables Windows needs); None = only those, never
        Turtle's own environment (it may hold keys: review W3 r1 m6). detached: no console at all (no conhost.exe
        in the job), so a process cap counts only the program's own processes."""
        if self.closed:
            raise OSError("jail closed")
        handles = []
        for f in (stdin, stdout, stderr):
            if f is None:
                handles.append(None)
                continue
            src = msvcrt.get_osfhandle(f.fileno() if hasattr(f, "fileno") else f)
            dup = _winapi.DuplicateHandle(_winapi.GetCurrentProcess(), src, _winapi.GetCurrentProcess(), 0, True,
                                          _winapi.DUPLICATE_SAME_ACCESS)
            handles.append(dup)
        inherit = sorted({h for h in handles if h})
        token = getattr(self, "_token", None)          # TokenJail: a restricted token instead of a container
        n_attr = (1 if token else 2) + bool(inherit) + bool(self.lpac)
        size = ctypes.c_size_t()
        InitializeProcThreadAttributeList(None, n_attr, 0, ctypes.byref(size))
        alist = ctypes.create_string_buffer(size.value)
        try:
            if not InitializeProcThreadAttributeList(alist, n_attr, 0, ctypes.byref(size)):
                raise _err("attribute list")
            arr = (SID_AND_ATTRIBUTES * max(1, len(self._capsids)))()
            for i, c in enumerate(self._capsids):
                arr[i].Sid, arr[i].Attributes = c.value, 0x4                   # SE_GROUP_ENABLED
            sc = None if token else SECURITY_CAPABILITIES(self._psid.value, arr if self._capsids else None,
                                                           len(self._capsids), 0)
            jobs = (H * 2)(self.job.h, self._inner) if self._inner else (H * 1)(self.job.h)
            hl = (H * max(1, len(inherit)))(*inherit)
            opt_out = wintypes.DWORD(ALL_APP_PACKAGES_OPT_OUT)
            for attr, val, n in ((() if token else ((ATTR_SECURITY_CAPABILITIES, ctypes.byref(sc),
                                                     ctypes.sizeof(sc)),)) +
                                 ((ATTR_JOB_LIST, jobs, ctypes.sizeof(jobs)),)) + \
                    (((ATTR_HANDLE_LIST, hl, ctypes.sizeof(H) * len(inherit)),) if inherit else ()) + \
                    (((ATTR_ALL_APP_PACKAGES_POLICY, ctypes.byref(opt_out), 4),) if self.lpac else ()):
                if not UpdateProcThreadAttribute(alist, 0, attr, ctypes.cast(val, ctypes.c_void_p), n, None, None):
                    raise _err(f"attribute 0x{attr:x}")
            si = STARTUPINFOEXW()
            si.StartupInfo.cb = ctypes.sizeof(si)
            si.lpAttributeList = ctypes.cast(alist, ctypes.c_void_p)
            desk = ctypes.create_unicode_buffer(self.desktop) if self.desktop else None
            if desk is not None:
                si.StartupInfo.lpDesktop = ctypes.cast(desk, wintypes.LPWSTR)
            if inherit:
                si.StartupInfo.dwFlags = STARTF_USESTDHANDLES
                si.StartupInfo.hStdInput, si.StartupInfo.hStdOutput, si.StartupInfo.hStdError = \
                    [h or None for h in handles]
            pi = PROCESS_INFORMATION()
            envb = _env_block(env if env is not None else {})
            flags = EXTENDED_STARTUPINFO_PRESENT | CREATE_SUSPENDED | CREATE_UNICODE_ENVIRONMENT | \
                (DETACHED_PROCESS if detached else CREATE_NO_WINDOW)
            line = ctypes.create_unicode_buffer(subprocess.list2cmdline(argv))
            if token:
                ok = CreateProcessAsUserW(token, None, line, None, None, bool(inherit), flags, envb, cwd,
                                          ctypes.byref(si), ctypes.byref(pi))
            else:
                ok = CreateProcessW(None, line, None, None, bool(inherit), flags, envb, cwd, ctypes.byref(si),
                                    ctypes.byref(pi))
            if not ok:
                raise _err("start in jail")
        finally:
            DeleteProcThreadAttributeList(alist)
            for h in handles:
                if h:
                    _winapi.CloseHandle(h)
        inside = wintypes.BOOL()
        winjobs.IsProcessInJob(pi.hProcess, self.job.h, ctypes.byref(inside))
        if not inside.value:                           # never run a process that is not in the jail's job
            winjobs.TerminateProcess(pi.hProcess, 1)
            winjobs.CloseHandle(pi.hThread)
            winjobs.CloseHandle(pi.hProcess)
            raise OSError("process not in the jail job")
        ResumeThread(pi.hThread)
        winjobs.CloseHandle(pi.hThread)
        return Proc(pi.hProcess, pi.dwProcessId)

    def pids(self) -> list[int]:
        return self.job.pids()

    def suspend(self) -> None:
        """Freeze the whole job at once (JobObjectFreezeInformation, what Windows itself uses to suspend apps): no
        process of the job runs, so none can resume another (review W3 r2 N2: per-process suspend can be undone by two
        processes resuming each other), and a process started later is frozen too."""
        self._freeze(True)

    def resume(self) -> None:
        self._freeze(False)

    def _freeze(self, on: bool) -> None:
        info = (ctypes.c_ubyte * 16)()                 # JOBOBJECT_FREEZE_INFORMATION
        info[0] = 0x1                                  # Flags.FreezeOperation
        info[4] = 1 if on else 0                       # Freeze
        st = NtSetInformationJobObject(self.job.h, 18, info, 16)
        if st != 0:
            raise OSError(f"job freeze 0x{st & 0xffffffff:08x}")

    def terminate(self, code: int = 1) -> None:
        self.job.terminate(code)

    # ------------------------------------------------------------------ bridge
    def _client_in_jail(self, h: int) -> bool:
        """The process at the other end of a pipe instance is one of this jail's (its job holds it)."""
        pid = wintypes.ULONG()
        if not GetNamedPipeClientProcessId(h, ctypes.byref(pid)):
            return False
        hp = winjobs.OpenProcess(0x1000, False, pid.value)                  # QUERY_LIMITED
        if not hp:
            return False
        try:
            inside = wintypes.BOOL()
            return bool(winjobs.IsProcessInJob(hp, self.job.h, ctypes.byref(inside)) and inside.value)
        finally:
            winjobs.CloseHandle(hp)

    def _pipe_name(self, kind: str) -> str:
        return rf"\\.\pipe\coherent-turtle-{secrets.token_hex(12)}-{kind}"

    def bridge(self, python: str, forwards: dict[int, int] | None = None, reverse: bool = False,
               pool: int = 4, timeout: float = 30, log=None) -> dict[int, int]:
        """Start the relay inside the jail. forwards: {outside port: inside port or 0}; returns {outside: inside}.
        reverse=True lets expose() reach the task's servers. python: an interpreter the container may run (kit)."""
        spec = {"forward": [], "reverse": None, "ready": os.path.join(self.temp, f"relay-{secrets.token_hex(4)}.json"),
                "server_pid": os.getpid()}        # the relay talks only to pipe instances Turtle itself made (m-D)
        mapping = {}
        for out_port, in_port in (forwards or {}).items():
            name = self._pipe_name("f")
            self._servers.append(_PipeServer(name, self.sid, lambda p, o=out_port: self._to_outside(p, o),
                                             self._client_in_jail))
            in_port = in_port or free_port()
            spec["forward"].append({"port": in_port, "pipe": name})
            mapping[out_port] = in_port
        if reverse:
            self._reverse_pipe = self._pipe_name("r")
            self._servers.append(_PipeServer(self._reverse_pipe, self.sid, self._park, self._client_in_jail))
            spec["reverse"] = {"pipe": self._reverse_pipe, "pool": pool}
        spec_path = os.path.join(self.temp, f"relay-{secrets.token_hex(4)}.spec.json")
        with open(spec_path, "w", encoding="utf-8") as f:
            json.dump(spec, f)
        env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "PATH") if k in os.environ}
        env.update(TEMP=self.temp, TMP=self.temp)
        if os.environ.get("TURTLE_JAIL_DEBUG"):
            env["TURTLE_JAIL_DEBUG"] = "1"
        self._relay = self.spawn([python, "-I", "-S", str(HERE / "jailrelay.py"), spec_path], env=env, stderr=log)
        end = time.time() + timeout
        while not os.path.exists(spec["ready"]):
            if self._relay.poll() is not None:
                raise OSError(f"jail relay ended at start (exit {self._relay.returncode})")
            if time.time() > end:
                raise OSError("jail relay did not start")
            time.sleep(0.02)
        if reverse:
            end = time.time() + timeout
            while self._idle.qsize() < 1 and time.time() < end:
                time.sleep(0.02)
        return mapping

    def _to_outside(self, pipe, out_port: int) -> None:
        try:
            c = jailrelay.nodelay(socket.create_connection(("127.0.0.1", out_port), timeout=10))
            c.settimeout(None)
        except OSError:
            pipe.close()
            return
        jailrelay.pump(c, pipe)

    def _park(self, pipe) -> None:
        if self.closed:
            pipe.close()                               # arrived after close (m-G)
        else:
            self._idle.put(pipe)

    def expose(self, inside_port: int) -> int:
        """A 127.0.0.1 port outside that reaches the task's server on inside_port (bridge(reverse=True) first)."""
        if not self._reverse_pipe:
            raise OSError("bridge started without reverse")
        srv = socket.socket()
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        srv.bind(("127.0.0.1", 0))
        srv.listen(64)
        self._listeners.append(srv)

        def loop():
            while True:
                try:
                    c, _ = srv.accept()
                except OSError:
                    return
                threading.Thread(target=self._to_inside, args=(jailrelay.nodelay(c), inside_port),
                                 daemon=True).start()

        threading.Thread(target=loop, daemon=True).start()
        return srv.getsockname()[1]

    def _to_inside(self, c: socket.socket, port: int) -> None:
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                p = self._idle.get(timeout=max(0.01, deadline - time.time()))
            except queue.Empty:
                break
            if p.write_all(port.to_bytes(4, "big")):
                jailrelay.pump(c, p)
                return
            p.close()                                  # a stale idle pipe (its relay thread ended): try the next
        c.close()

    # ------------------------------------------------------------------ end
    def close(self) -> None:
        """End every process, the bridge and the container (its folder too)."""
        if self.closed:
            return
        self.closed = True
        try:
            if self.job:
                self.job.terminate(1)
                end = time.time() + 10
                while self.job.active() and time.time() < end:
                    time.sleep(0.02)
        finally:
            for s in self._listeners:
                s.close()
            for srv in self._servers:
                srv.close()
            while not self._idle.empty():
                self._idle.get_nowait().close()
            if self._relay:
                self._relay.close()
            if self.job:
                self.job.close()
            if self._inner:
                winjobs.CloseHandle(self._inner)
                self._inner = None
            if self._desk:
                CloseDesktop(self._desk)
                self._desk = None
            for c in self._capsids:
                LocalFree(c)
            self._capsids = []
            removed = True
            if self._psid:
                removed = remove_profile(self.name)
                FreeSid(self._psid)
                self._psid = None
            if self._record:
                self._record.release(remove=removed)   # kept (unlocked) if the profile could not be removed

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


# ---------------------------------------------------------------------------------------------- the turn token (W4c-3)
# Measured on windows-latest (runs 52007730959..52021057946). OpenCode cannot run in an AppContainer (NUL and a drive's
# root are closed to it), nor under a Chromium-style restricting-SID token: a new named pipe's access list is fixed by
# Windows (SYSTEM, Administrators, owner: full; Everyone: read), so libuv's piped child starts fail (EPERM). The turn
# token that works, and matches the macOS turn sandbox (everything allowed except writing outside the turn's folders
# and reading the person's private places and Turtle's keys):
#   integrity LOW        no write to anything the person has (medium) except folders Turtle labels low: the organism,
#                        the folders the person added. Other processes (medium) cannot be read or written.
#   restricting SIDs     the person's enabled groups (NOT the user SID) + Administrators + the turn SID + TURNS_SID.
#                        Without the user SID, Credential Manager refuses the turn (measured); with Administrators,
#                        the turn opens its own pipes (and reads what Administrators may read: closed below).
#   deny entries         TURNS_SID is denied on Turtle's private lists (lib/win/winacl.py); a write-deny follows each
#                        organism's own allow, so one organism's turn cannot write another's folder.
#   labels               the person's PRIVATE places (core/turtle/winturn.py, the Windows form of the Mac list) carry
#                        Medium + no-read-up: a Low turn reads nothing below, whatever the lists inside say.
#   kept privilege       bypass traverse only (without it, on a standard account, NUL and child starts fail).
# NOT isolated: the network (needs admin); network-locked turns are refused on Windows (core/turtle/winturn.py).
# `confine` checks keep the AppContainer Jail above (no OpenCode there).

DACL_INFO, LABEL_INFO, PROTECTED_DACL, UNPROTECTED_DACL = 0x4, 0x10, 0x80000000, 0x20000000
SE_DACL_PROTECTED = 0x1000
MODIFY = "0x1301bf"
ADMINISTRATORS, LOCAL_ADMIN, LOW_IL = "S-1-5-32-544", "S-1-5-114", "S-1-16-4096"
_WINSTA_LOCK = threading.Lock()

CreateWindowStationW = _fn(_u32, "CreateWindowStationW", [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                                          ctypes.c_void_p], H)
SetProcessWindowStation = _fn(_u32, "SetProcessWindowStation", [H])
CloseWindowStation = _fn(_u32, "CloseWindowStation", [H])


def _resource_sid(name: str) -> str:
    """A SID of Windows' resource-manager authority (S-1-9), the same on every PC for the same name. It names no
    account: only the access lists Turtle writes mention it, so a token restricted to it opens exactly those."""
    d = hashlib.sha256(name.encode("utf-8")).digest()
    return "S-1-9-" + "-".join(str(int.from_bytes(d[i:i + 4], "little")) for i in range(0, 16, 4))


def turn_sid(org_id: str) -> str:
    """The SID an organism's turns carry: its folder and the folders its person added are granted to it (modify)."""
    return _resource_sid(f"CoherentTurtle.turn.{_short(org_id)}")


def turns_sid() -> str:
    """The SID every turn carries; private lists and PRIVATE folders deny it (lib/win/winacl.py TURNS_SID)."""
    import winacl
    return winacl.TURNS_SID


FILE_OBJECT, REGISTRY_KEY = 1, 4      # SE_OBJECT_TYPE: a file or folder; a registry key ("CURRENT_USER\\Software\\..")


def _dacl_sddl(path: str, objtype: int = FILE_OBJECT) -> tuple[str, bool]:
    psd, pdacl = ctypes.c_void_p(), ctypes.c_void_p()
    st = GetNamedSecurityInfoW(path, objtype, DACL_INFO, None, None, ctypes.byref(pdacl), None, ctypes.byref(psd))
    if st:
        raise OSError(st, f"read access list of {path}", None, st)
    try:
        ctl, rev = wintypes.WORD(), wintypes.DWORD()
        GetSecurityDescriptorControl(psd, ctypes.byref(ctl), ctypes.byref(rev))
        s = wintypes.LPWSTR()
        if not SDtoSDDL(psd, 1, DACL_INFO, ctypes.byref(s), None):
            raise _err("access list to text")
        try:
            return s.value, bool(ctl.value & SE_DACL_PROTECTED)
        finally:
            LocalFree(s)
    finally:
        LocalFree(psd)


def names_sid(path: str | os.PathLike, sid: str, objtype: int = FILE_OBJECT) -> bool:
    """True if the item's own access list names sid (explicitly or inherited)."""
    return f";;;{sid})" in _dacl_sddl(str(path), objtype)[0]


def explicit_aces(path: str | os.PathLike, sid: str, objtype: int = FILE_OBJECT) -> list[str]:
    """The item's EXPLICIT entries naming sid, in list order (SDDL)."""
    import re
    return [a for a in re.findall(r"\([^()]*\)", _dacl_sddl(str(path), objtype)[0])
            if a.endswith(f";;;{sid})") and "ID" not in a.split(";")[1]]


def remove_aces(path: str | os.PathLike, sid: str, kind: str | None = None, rights: str | None = None,
                objtype: int = FILE_OBJECT) -> bool:
    """Remove the EXPLICIT entries naming sid (of kind "A"/"D", or both; with these rights, or any) from an item's
    list; True if any was. Refuses (OSError) a list this simple parser does not fully cover, like add_ace (a
    conditional entry has nested parentheses: rewriting it would drop or break it; review r4 m9)."""
    import re
    p = str(path)
    sddl, protected = _dacl_sddl(p, objtype)
    head = sddl[:sddl.find("(")] if "(" in sddl else sddl
    aces = re.findall(r"\([^()]*\)", sddl[len(head):])
    if "".join(aces) != sddl[len(head):]:
        raise OSError(f"access list of {p} has entries Turtle cannot edit safely")
    keep = [a for a in aces if not (a.endswith(f";;;{sid})") and "ID" not in a.split(";")[1]
                                    and (kind is None or a[1:].split(";")[0] == kind)
                                    and (rights is None or a.split(";")[2].lower() == rights.lower()))]
    if len(keep) == len(aces):
        return False
    _write_dacl(p, head + "".join(keep), protected, objtype)
    return True


def _write_dacl(p: str, sddl: str, protected: bool, objtype: int = FILE_OBJECT) -> None:
    sd = ctypes.c_void_p()
    if not ConvertSDDL(sddl, 1, ctypes.byref(sd), None):
        raise _err(f"access list for {p}")
    try:
        present, dacl, dflt = wintypes.BOOL(), ctypes.c_void_p(), wintypes.BOOL()
        GetSecurityDescriptorDacl(sd, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(dflt))
        st = SetNamedSecurityInfoW(p, objtype, DACL_INFO | (PROTECTED_DACL if protected else UNPROTECTED_DACL), None,
                                   None, dacl, None)
        if st:
            raise OSError(st, f"write access list of {p}", None, st)
    finally:
        LocalFree(sd)


def add_ace(path: str | os.PathLike, sid: str, rights: str, inherit: bool = True, deny: bool = False,
            after: str | None = None, first: bool = False, flags: str | None = None,
            objtype: int = FILE_OBJECT) -> bool:
    """Add an allow entry for sid through the security API (icacls cannot name an S-1-9 SID). inherit: folders and
    files below get it too (private items keep their protected lists: they take no inherited entries); flags, if
    given, are the entry's own SDDL flags instead (e.g. "OICIIO": only what is inside, not the item itself; "CI" for
    a registry key). The entry goes after the explicit deny entries (canonical order) and the list keeps its
    protected/unprotected state. Returns False if the list already names sid (nothing written)."""
    import re
    p = str(path)
    sddl, protected = _dacl_sddl(p, objtype)
    kind = "D" if deny else "A"
    # already there: an EXPLICIT entry of the same kind for sid (an inherited one, e.g. a deny from a PRIVATE folder
    # above a folder the person granted, does not count; run 52020270542)
    if re.search(rf"\({kind};(?![^;]*ID)[^;]*;[^;]*;;;{re.escape(sid)}\)", sddl):
        return False
    head, sep, _rest = sddl.partition("(")
    body = sddl[len(head):]
    aces = re.findall(r"\([^()]*\)", body)
    if "".join(aces) != body:                       # an entry this simple parser does not know: never rewrite it
        raise OSError(f"access list of {p} has entries Turtle cannot edit safely")
    n = 0
    while n < len(aces) and aces[n].startswith("(D;") and "ID" not in aces[n].split(";")[1]:
        n += 1
    if first:                       # before everything, even explicit denies (a deliberate exception to the order)
        n = 0
    elif after:                     # right after this SID's explicit entry (e.g. the turns' write-deny after an
        for i, a in enumerate(aces):    # organism's own allow: that organism passes, every other turn is stopped)
            if a.endswith(f";;;{after})") and "ID" not in a.split(";")[1]:
                n = i + 1
                break
    elif deny:
        n = 0
    fl = flags if flags is not None else ("OICI" if inherit else "")
    aces.insert(n, f"({'D' if deny else 'A'};{fl};{rights};;;{sid})")
    _write_dacl(p, head + "".join(aces), protected, objtype)
    return True


def _sid_ptrs(sids: list[str]) -> list:
    out = []
    for s in sids:
        p = ctypes.c_void_p()
        if not ConvertStringSidToSidW(s, ctypes.byref(p)):
            for q in out:
                LocalFree(q)
            raise _err(f"sid {s}")
        out.append(p)
    return out


def own_sids() -> list[str]:
    """The person's user SID and every enabled group of this process's token (never deny-only groups, never the
    integrity label): a restricting list made of these passes exactly where the person passes."""
    tok = H()
    if not OpenProcessToken(winjobs.GetCurrentProcess(), 0x8, ctypes.byref(tok)):
        raise _err("open own token")
    try:
        n = wintypes.DWORD()
        GetTokenInformation(tok, 2, None, 0, ctypes.byref(n))
        buf = ctypes.create_string_buffer(n.value)
        if not GetTokenInformation(tok, 2, buf, n, ctypes.byref(n)):
            raise _err("token groups")
        cnt = ctypes.cast(buf, ctypes.POINTER(wintypes.DWORD))[0]
        arr = ctypes.cast(ctypes.addressof(buf) + ctypes.sizeof(ctypes.c_void_p),
                          ctypes.POINTER(SID_AND_ATTRIBUTES * cnt)).contents
        out = [user_sid()]
        for a in arr:
            s = _sid_str(a.Sid)
            # enabled, not deny-only, not the integrity label, not the logon SID (it opens the person's own window
            # station and desktop, WinSta0\Default: review W4c-3 M5)
            if a.Attributes & 0x4 and not a.Attributes & 0x10 and not s.startswith("S-1-16-") \
                    and a.Attributes & 0xC0000000 != 0xC0000000:
                out.append(s)
        return out
    finally:
        winjobs.CloseHandle(tok)


def label_of(path: str | os.PathLike, objtype: int = FILE_OBJECT) -> str:
    """The item's own mandatory label entry in SDDL ('' if none)."""
    psd = ctypes.c_void_p()
    st = GetNamedSecurityInfoW(str(path), objtype, LABEL_INFO, None, None, None, None, ctypes.byref(psd))
    if st:
        raise OSError(st, f"read label of {path}", None, st)
    try:
        s = wintypes.LPWSTR()
        if not SDtoSDDL(psd, 1, LABEL_INFO, ctypes.byref(s), None):
            raise _err("label to text")
        try:
            # a SACL with control flags but no entry ("S:AINO_ACCESS_CONTROL", what clearing a label leaves; CI run
            # 52034841684) has no label: '' as for an item that never had one
            v = s.value or ""
            return v if "(" in v else ""
        finally:
            LocalFree(s)
    finally:
        LocalFree(psd)


def set_private_label(path: str | os.PathLike) -> None:
    """Medium + NO READ UP + no write up, carried to what is inside: a Low turn can neither read nor write anything
    below. A label travels in the SACL, so it reaches items whose access list is protected (review W4c-3 B2: a deny
    entry did not, and a turn keeps bypass-traverse). A file (a history file, .netrc) gets the same label without the
    inherit flags, which only folders carry (review r4 m4)."""
    _set_label(path, "S:(ML;OICI;NRNW;;;ME)" if os.path.isdir(path) else "S:(ML;;NRNW;;;ME)")


def set_medium_label(path: str | os.PathLike) -> None:
    """Undo set_low_label: an explicit inheritable Medium label (Windows' default), carried to what is inside."""
    _set_label(path, "S:(ML;OICI;NW;;;ME)")


def set_low_label(path: str | os.PathLike, inherit: bool = True) -> None:
    """Mark a folder (and what it will hold) writable from low integrity: (ML;OICI;NW;;;LW). A low-integrity turn can
    write only where this label is; everything the person has is medium (no write up)."""
    _set_label(path, f"S:(ML;{'OICI' if inherit else ''};NW;;;LW)")


def _set_label(path, sddl: str, objtype: int = FILE_OBJECT) -> None:
    sd = ctypes.c_void_p()
    if not ConvertSDDL(sddl, 1, ctypes.byref(sd), None):
        raise _err("label")
    try:
        present, sacl, dflt = wintypes.BOOL(), ctypes.c_void_p(), wintypes.BOOL()
        GetSecurityDescriptorSacl(sd, ctypes.byref(present), ctypes.byref(sacl), ctypes.byref(dflt))
        st = SetNamedSecurityInfoW(str(path), objtype, LABEL_INFO, None, None, None, sacl)
        if st:
            raise OSError(st, f"label {path}", None, st)
    finally:
        LocalFree(sd)


class LUID_AND_ATTRIBUTES(ctypes.Structure):           # 12 bytes, 4-aligned (LUID = two 32-bit halves)
    _fields_ = [("Low", wintypes.DWORD), ("High", wintypes.LONG), ("Attributes", wintypes.DWORD)]


def _privileges(tok) -> list:
    n = wintypes.DWORD()
    GetTokenInformation(tok, 3, None, 0, ctypes.byref(n))                         # TokenPrivileges
    buf = ctypes.create_string_buffer(n.value)
    if not GetTokenInformation(tok, 3, buf, n, ctypes.byref(n)):
        raise _err("token privileges")
    cnt = ctypes.cast(buf, ctypes.POINTER(wintypes.DWORD))[0]
    arr = ctypes.cast(ctypes.addressof(buf) + 4, ctypes.POINTER(LUID_AND_ATTRIBUTES * cnt)).contents
    return [LUID_AND_ATTRIBUTES(a.Low, a.High, 0) for a in arr]


def restricted_token(turn: str, extra: list[str]) -> int:
    """The turn token (see above). From the person's token: every privilege deleted but bypass-traverse; Administrators
    and "local account and member of Administrators" made deny-only (an elevated or UAC-off account then behaves like
    a standard one: review W4c-3 M1); restricted to the person's enabled groups (not the user SID, not the logon SID:
    review M5) + Administrators + turn + extra; owner of what it makes = the person; integrity Low. Its default access
    list (what the turn creates without an inherited list: processes, files) names the person, SYSTEM and the turn."""
    tok = H()
    if not OpenProcessToken(winjobs.GetCurrentProcess(), 0x1 | 0x2 | 0x8 | 0x80, ctypes.byref(tok)):
        raise _err("open own token")
    me = user_sid()
    base = [x for x in own_sids() if x not in (me, ADMINISTRATORS, LOCAL_ADMIN)]
    ptrs = _sid_ptrs(list(dict.fromkeys([*base, ADMINISTRATORS, turn, *extra])))
    dis = _sid_ptrs([ADMINISTRATORS, LOCAL_ADMIN])
    try:
        arr = (SID_AND_ATTRIBUTES * len(ptrs))(*[SID_AND_ATTRIBUTES(p.value, 0) for p in ptrs])
        darr = (SID_AND_ATTRIBUTES * max(1, len(dis)))(*[SID_AND_ATTRIBUTES(p.value, 0) for p in dis])
        # every privilege but SeChangeNotify (bypass traverse checking, LUID 23): without it AND with Administrators
        # deny-only (every standard account), opening NUL and starting any child fails (run 52025949895)
        privs = [x for x in _privileges(tok) if (x.Low, x.High) != (23, 0)]
        parr = (LUID_AND_ATTRIBUTES * max(1, len(privs)))(*privs)
        new = H()
        if not CreateRestrictedToken(tok, 0, len(dis), darr if dis else None, len(privs), parr if privs else None,
                                     len(ptrs), arr,
                                     ctypes.byref(new)):
            raise _err("restricted token")
    finally:
        for p in ptrs + dis:
            LocalFree(p)
        winjobs.CloseHandle(tok)
    up = _sid_ptrs([me])
    try:
        own = ctypes.c_void_p(up[0].value)                                 # TOKEN_OWNER {PSID}
        if not SetTokenInformation(new, 4, ctypes.byref(own), ctypes.sizeof(own)):   # TokenOwner
            winjobs.CloseHandle(new)
            raise _err("token owner")
    finally:
        LocalFree(up[0])
    sd = ctypes.c_void_p()
    if not ConvertSDDL(f"D:(A;;GA;;;{me})(A;;GA;;;SY)(A;;GA;;;{turn})", 1, ctypes.byref(sd), None):
        winjobs.CloseHandle(new)
        raise _err("default access list")
    try:
        present, dacl, dflt = wintypes.BOOL(), ctypes.c_void_p(), wintypes.BOOL()
        GetSecurityDescriptorDacl(sd, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(dflt))
        td = ctypes.c_void_p(dacl.value)                                  # TOKEN_DEFAULT_DACL {PACL}
        if not SetTokenInformation(new, 6, ctypes.byref(td), ctypes.sizeof(td)):
            winjobs.CloseHandle(new)
            raise _err("token default access list")
    finally:
        LocalFree(sd)
    if True:                                         # integrity Low
        lp = _sid_ptrs([LOW_IL])
        try:
            tml = SID_AND_ATTRIBUTES(lp[0].value, 0x20)                       # SE_GROUP_INTEGRITY
            if not SetTokenInformation(new, 25, ctypes.byref(tml), ctypes.sizeof(tml)):   # TokenIntegrityLevel
                winjobs.CloseHandle(new)
                raise _err("token integrity low")
        finally:
            LocalFree(lp[0])
    return new.value


class TokenJail(Jail):
    """A turn's confinement on Windows: the turn token (above) + the same Job Object as Jail (kill-on-close, no
    breakaway, UI limits; nested breakaway job for libuv) + a window station and desktop of its own (its programs never
    share the person's desktop, clipboard or atoms; their access lists name only the person, SYSTEM and the turn).
    No bridge: the turn's loopback is the PC's (servers it needs are reached directly).
    sid: the turn SID (turn_sid(org)); extra: more restricting SIDs (turns_sid()); temp: its TEMP folder."""

    def __init__(self, tag: str, sid: str, extra: list[str], temp: str, procs: int = 0, mem_mb: int = 0,
                 job_mem_mb: int = 0, inner_breakaway: bool = True, desktop: bool = True):
        self.name = f"CoherentTurtle.{_short(tag)}.{secrets.token_hex(6)}"
        self.closed = False
        self._psid, self._capsids, self.job, self._desk = None, [], None, None
        self._servers, self._listeners, self._relay, self._record = [], [], None, None
        self._inner, self._token, self._winsta = None, None, None
        self.inner_breakaway = inner_breakaway
        self._idle = queue.Queue()
        self.sid, self.caps, self.lpac = sid, list(extra), False
        self.temp = self.folder = temp
        self._reverse_pipe = None
        try:
            os.makedirs(temp, exist_ok=True)
            self.job = _Job(procs, mem_mb, job_mem_mb)
            if inner_breakaway:                        # see Jail._make: libuv's detached spawn
                self._inner = winjobs.CreateJobObjectW(None, None)
                if not self._inner:
                    raise _err("create inner job")
                eli = winjobs._ELI()
                eli.Basic.LimitFlags = LIMIT_BREAKAWAY_OK | LIMIT_KILL_ON_JOB_CLOSE
                if not winjobs.SetInformationJobObject(self._inner, 9, ctypes.byref(eli), ctypes.sizeof(eli)):
                    raise _err("inner job limits")
            self._token = restricted_token(sid, list(extra))
            self.desktop = None
            if desktop:
                self._make_desktop()
        except BaseException:
            self.close()
            raise

    def _make_desktop(self) -> None:
        user = user_sid()
        wname, dname = f"CoherentTurtle-{secrets.token_hex(6)}", "Turn"

        def sa_for(sddl):
            sd = ctypes.c_void_p()
            if not ConvertSDDL(sddl, 1, ctypes.byref(sd), None):
                raise _err("window station security")
            return sd, SECURITY_ATTRIBUTES(ctypes.sizeof(SECURITY_ATTRIBUTES), sd, False)

        # the window station is the turn's alone (nothing else runs on it): full access for its SID
        wsd, wsa = sa_for(f"D:P(A;;GA;;;SY)(A;;GA;;;{user})(A;;GA;;;{self.sid})S:(ML;;NW;;;LW)")
        dsd, dsa = sa_for(f"D:P(A;;GA;;;SY)(A;;GA;;;{user})(A;;0x{DESKTOP_TASK:x};;;{self.sid})S:(ML;;NW;;;LW)")
        try:
            self._winsta = CreateWindowStationW(wname, 0, 0x37F, ctypes.byref(wsa))      # WINSTA_ALL_ACCESS
            if not self._winsta:
                raise _err("create window station")
            with _WINSTA_LOCK:                         # a desktop is made in the process's current window station
                old = GetProcessWindowStation()
                if not SetProcessWindowStation(self._winsta):
                    raise _err("enter window station")
                try:
                    self._desk = CreateDesktopW(dname, None, None, 0, 0x10000000, ctypes.byref(dsa))
                    err = ctypes.get_last_error()
                finally:
                    SetProcessWindowStation(old)
                if not self._desk:
                    raise OSError(err, f"create desktop: {ctypes.FormatError(err)}", None, err)
        finally:
            LocalFree(wsd)
            LocalFree(dsd)
        self.desktop = f"{wname}\\{dname}"

    def bridge(self, *a, **k):                        # noqa: D401
        raise OSError("a token jail shares the PC's loopback: no bridge")

    def expose(self, inside_port: int) -> int:
        return inside_port

    def close(self) -> None:
        if self.closed:
            return
        try:
            super().close()
        finally:
            if self._token:
                winjobs.CloseHandle(self._token)
                self._token = None
            if self._winsta:
                CloseWindowStation(self._winsta)
                self._winsta = None
