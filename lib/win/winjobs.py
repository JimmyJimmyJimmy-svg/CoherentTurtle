"""winjobs.py — POSIX process groups on Windows, as named Job Objects (plan WINDOWS_PORT_PLAN.md section 10).

The toolkit starts every AI session, model engine and task server "in a new session" (Popen start_new_session=True)
and later ends the whole tree with os.killpg(leader, sig). Windows has no process groups; Python silently ignores
start_new_session there and has no os.killpg. This module gives the same meaning with a Job Object per group:

  group      a Job Object named Local\\seedling-pg-<leader pid>. A process joins it before its first instruction runs
             (it is created suspended, assigned, then resumed), and everything it starts joins too (Windows puts a
             child in its parent's jobs). A new session leaves the caller's groups as on POSIX (the child is created
             with CREATE_BREAKAWAY_FROM_JOB; every seedling group allows it). Where a job made by something else
             refuses breakaway (measured once: breakaway_ok), new groups nest inside the caller's: ending the outer
             group then ends the inner one too (the one difference from POSIX, and only there).
  keeper     a small process (jobkeep.py) holding the job and the leader's process handle until the job's last process
             has exited. As on POSIX, the group outlives its leader while any member runs, and the leader's pid cannot
             be reused while the group exists (Windows never reuses the id of a process someone still holds). The
             keeper starts before anything joins the group and breaks away from the creator's groups where allowed
             (members() leaves keepers out where not); it uses no CPU (it waits on the job's completion port) and
             exits by itself.
  killpg     TerminateJobObject (every member, at once). Windows has no SIGTERM a program can catch: every signal but
             0 ends the group immediately, exit code = the signal number (as Python's os.kill does on Windows).
  getpgid    the innermost group the process is in; a process in no group gets -1 (NO_GROUP), so the callers' rule
             "leads a group -> killpg, else kill" signals it alone, and killpg(-1) is refused. killpg on a pid that
             leads no group is ESRCH, as on POSIX (never a lone process: its pid may have been reused).

Stdlib + ctypes only. Imported on Windows only (seedling_win, organism_proc).
"""
from __future__ import annotations

import ctypes
import errno
import os
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path

PREFIX = "seedling-pg-"
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_nt = ctypes.WinDLL("ntdll")

JOB_ASSIGN, JOB_QUERY, JOB_TERMINATE, JOB_SET = 0x1, 0x4, 0x8, 0x10
JOB_ALL = 0x1F001F
SYNCHRONIZE = 0x00100000
PROCESS_DUP_HANDLE, PROCESS_QUERY_LIMITED = 0x40, 0x1000
ERROR_ALREADY_EXISTS, ERROR_FILE_NOT_FOUND, ERROR_MORE_DATA = 183, 2, 234
CREATE_SUSPENDED, CREATE_NEW_PROCESS_GROUP, CREATE_NO_WINDOW = 0x4, 0x200, 0x08000000
DUPLICATE_SAME_ACCESS = 0x2


def _fn(dll, name, args, res=wintypes.BOOL):
    f = getattr(dll, name)
    f.argtypes, f.restype = args, res
    return f


H = wintypes.HANDLE
CreateJobObjectW = _fn(_k32, "CreateJobObjectW", [wintypes.LPVOID, wintypes.LPCWSTR], H)
OpenJobObjectW = _fn(_k32, "OpenJobObjectW", [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR], H)
AssignProcessToJobObject = _fn(_k32, "AssignProcessToJobObject", [H, H])
TerminateJobObject = _fn(_k32, "TerminateJobObject", [H, wintypes.UINT])
QueryInformationJobObject = _fn(_k32, "QueryInformationJobObject",
                                [H, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)])
IsProcessInJob = _fn(_k32, "IsProcessInJob", [H, H, ctypes.POINTER(wintypes.BOOL)])
OpenProcess = _fn(_k32, "OpenProcess", [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], H)
CloseHandle = _fn(_k32, "CloseHandle", [H])
GetCurrentProcess = _fn(_k32, "GetCurrentProcess", [], H)
TerminateProcess = _fn(_k32, "TerminateProcess", [H, wintypes.UINT])
DuplicateHandle = _fn(_k32, "DuplicateHandle", [H, H, H, ctypes.POINTER(H), wintypes.DWORD, wintypes.BOOL,
                                                wintypes.DWORD])
NtResumeProcess = _fn(_nt, "NtResumeProcess", [H], ctypes.c_long)
ProcessIdToSessionId = _fn(_k32, "ProcessIdToSessionId", [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)])
WaitForSingleObject = _fn(_k32, "WaitForSingleObject", [H, wintypes.DWORD], wintypes.DWORD)


def name(pgid: int) -> str:
    return "Local\\" + PREFIX + str(int(pgid))


def _err(what: str, code: int | None = None) -> OSError:
    code = ctypes.get_last_error() if code is None else code
    return OSError(errno.EPERM if code == 5 else errno.EIO, f"{what}: {ctypes.FormatError(code).strip()}", None, code)


def open_job(pgid: int, access: int = JOB_QUERY):
    """Handle to the group's job, or None if no such group exists now."""
    h = OpenJobObjectW(access, False, name(pgid))
    return h or None


def job_pids(h) -> list[int]:
    """Processes in a job now (nested groups included)."""
    n = 64
    while True:
        buf = (ctypes.c_size_t * (n + 2))()           # DWORD assigned, DWORD in_list, then ULONG_PTR ids
        r = QueryInformationJobObject(h, 3, buf, ctypes.sizeof(buf), None)   # JobObjectBasicProcessIdList
        if not r and ctypes.get_last_error() != ERROR_MORE_DATA:
            raise _err("job process list")
        assigned = buf[0] & 0xFFFFFFFF
        in_list = buf[0] >> 32
        if assigned <= n:
            return [int(buf[1 + i]) for i in range(min(in_list, n))]
        n = assigned + 16


def active(h) -> int:
    """Processes still running in a job (JobObjectBasicAccountingInformation.ActiveProcesses)."""
    buf = (ctypes.c_ubyte * 48)()
    if not QueryInformationJobObject(h, 1, buf, 48, None):
        raise _err("job accounting")
    return int.from_bytes(bytes(buf[40:44]), "little")   # 4 LARGE_INTEGER, page faults, total, ACTIVE


def members(pgid: int) -> list[int]:
    """Live processes of group pgid ([] if the group does not exist), keepers left out: where breakaway is refused
    (a foreign job around us) a keeper stays in its creator's groups, but it is bookkeeping, not work."""
    h = open_job(pgid)
    if not h:
        return []
    try:
        ps = job_pids(h)
    finally:
        CloseHandle(h)
    return [p for p in ps if not _is_plumbing(p, ps)]


def exists(pgid: int) -> bool:
    """Does group pgid exist now? (closes what it opens: a handle left open keeps the name alive)"""
    h = open_job(pgid)
    if h:
        CloseHandle(h)
    return bool(h)


def _is_plumbing(pid: int, group: list[int] | None = None) -> bool:
    """Keepers (only inside a group where breakaway was refused) and the console host Windows starts for a console
    program (conhost.exe joins the job; measured run 51928835099): bookkeeping, not work. Strict, so a task cannot hide
    a process from group_members by naming it (review r2 M2): a keeper is exactly this kit's Python running
    [-I -S -B <kit>/lib/win/jobkeep.py <pid>]; conhost only as the system's own System32 image."""
    import winproc
    exe = os.path.normcase(winproc.exe(pid) or "")
    sysroot = os.environ.get("SystemRoot", r"C:\Windows")
    if exe == os.path.normcase(os.path.join(sysroot, "System32", "conhost.exe")):
        # the system's own console host (image path, not a name a task picks) runs no task code: it only hosts the
        # consoles of its clients, which are members themselves. Its parent may already be gone (the leader exited:
        # run 51931516968), so the image path is the whole test.
        return True
    if exe != os.path.normcase(os.path.realpath(sys.executable)):
        return False
    av = winproc.split_cmdline(winproc.cmdline(pid)) or []
    return (len(av) == 6 and av[1:4] == ["-I", "-S", "-B"] and av[5].isdigit()
            and os.path.normcase(av[4]) == os.path.normcase(str(Path(__file__).with_name("jobkeep.py"))))


def in_job(hproc, job) -> bool:
    b = wintypes.BOOL()
    return bool(IsProcessInJob(hproc, job, ctypes.byref(b)) and b.value)


# ---------------------------------------------------------------- the list of groups (object directory)
class _US(ctypes.Structure):
    _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT), ("Buffer", ctypes.c_void_p)]


class _OA(ctypes.Structure):
    _fields_ = [("Length", wintypes.ULONG), ("RootDirectory", H), ("ObjectName", ctypes.POINTER(_US)),
                ("Attributes", wintypes.ULONG), ("SecurityDescriptor", ctypes.c_void_p),
                ("SecurityQualityOfService", ctypes.c_void_p)]


class _ODI(ctypes.Structure):
    _fields_ = [("Name", _US), ("TypeName", _US)]


NtOpenDirectoryObject = _fn(_nt, "NtOpenDirectoryObject", [ctypes.POINTER(H), wintypes.DWORD, ctypes.POINTER(_OA)],
                            ctypes.c_long)
NtQueryDirectoryObject = _fn(_nt, "NtQueryDirectoryObject",
                             [H, ctypes.c_void_p, wintypes.ULONG, wintypes.BOOLEAN, wintypes.BOOLEAN,
                              ctypes.POINTER(wintypes.ULONG), ctypes.POINTER(wintypes.ULONG)], ctypes.c_long)


def _us(s: str):
    b = ctypes.create_unicode_buffer(s)
    u = _US(len(s) * 2, len(s) * 2 + 2, ctypes.cast(b, ctypes.c_void_p).value)
    return u, b


def _str(u: _US) -> str:
    return ctypes.wstring_at(u.Buffer, u.Length // 2) if u.Buffer else ""


def groups() -> set[int]:
    """Leader pids of every group of this logon session (names in its object directory), live or emptying."""
    sid = wintypes.DWORD()
    if not ProcessIdToSessionId(os.getpid(), ctypes.byref(sid)):
        return set()
    path = "\\BaseNamedObjects" if sid.value == 0 else f"\\Sessions\\{sid.value}\\BaseNamedObjects"
    u, keep = _us(path)
    oa = _OA(ctypes.sizeof(_OA), None, ctypes.pointer(u), 0x40, None, None)     # OBJ_CASE_INSENSITIVE
    d = H()
    if NtOpenDirectoryObject(ctypes.byref(d), 0x1, ctypes.byref(oa)) < 0:       # DIRECTORY_QUERY
        return set()
    out, ctx, buf = set(), wintypes.ULONG(0), ctypes.create_string_buffer(64 * 1024)
    try:
        first = True
        while True:
            st = NtQueryDirectoryObject(d, buf, len(buf), False, first, ctypes.byref(ctx), None)
            first = False
            if st < 0:                                    # STATUS_NO_MORE_ENTRIES is 0x8000001A (negative)
                break
            n = 0
            while True:
                e = _ODI.from_buffer(buf, n * ctypes.sizeof(_ODI))
                if not e.Name.Buffer:
                    break
                nm = _str(e.Name)
                if nm.startswith(PREFIX) and _str(e.TypeName) == "Job" and nm[len(PREFIX):].isdigit():
                    out.add(int(nm[len(PREFIX):]))
                n += 1
            if st != 0x105:                               # STATUS_MORE_ENTRIES
                break
    finally:
        CloseHandle(d)
    del keep
    return out


def table(candidates=None) -> dict[int, int]:
    """{pid: its innermost group} for every process in any group now. Innermost = the group with the fewest members
    among those holding the process (a nested group's members are a subset of its outer group's)."""
    best: dict[int, tuple[int, int]] = {}
    for g in (groups() | set(candidates or ())):
        ps = members(g)
        for p in ps:
            if p not in best or len(ps) < best[p][0]:
                best[p] = (len(ps), g)
    return {p: g for p, (_, g) in best.items()}


NO_GROUP = -1


def pgid_of(pid: int) -> int:
    """POSIX getpgid on Windows: the innermost group holding pid, else NO_GROUP (-1). Callers' rule "leads a group ->
    killpg, else kill" then signals such a process alone, and killpg(-1) is refused (EINVAL), never the caller's."""
    if pid == 0:
        pid = os.getpid()
    return table([pid]).get(pid, NO_GROUP)


# ---------------------------------------------------------------- making a group
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
LIMIT_BREAKAWAY_OK = 0x800
SetInformationJobObject = _fn(_k32, "SetInformationJobObject", [H, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD])
_breakaway: "bool | None" = None


class _BLI(ctypes.Structure):                           # JOBOBJECT_BASIC_LIMIT_INFORMATION (64 bytes on x64)
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]


class _ELI(ctypes.Structure):                           # JOBOBJECT_EXTENDED_LIMIT_INFORMATION (144 bytes on x64)
    _fields_ = [("Basic", _BLI), ("IoInfo", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t)]


def breakaway_ok() -> bool:
    """Can a process started from here leave this process's jobs (CREATE_BREAKAWAY_FROM_JOB)? Every seedling group
    allows it (POSIX: setsid leaves the caller's group); a job made by something else (a CI runner, W3 confinement)
    may not, and then new sessions stay inside it. Measured once per process with a suspended child that is ended
    at once; setsid() measures again."""
    global _breakaway
    if _breakaway is None:
        import _winapi
        try:
            hp, ht, _pid, _tid = _winapi.CreateProcess(sys.executable, None, None, None, False,
                                                     CREATE_SUSPENDED | CREATE_BREAKAWAY_FROM_JOB | CREATE_NO_WINDOW,
                                                     None, None, subprocess.STARTUPINFO())
        except OSError:
            _breakaway = False
        else:
            TerminateProcess(hp, 0)
            _winapi.CloseHandle(ht)
            _winapi.CloseHandle(hp)
            _breakaway = True
    return _breakaway


def detach_flags() -> int:
    """creationflags for a child that must not stay in this process's groups (new session, keeper)."""
    return CREATE_BREAKAWAY_FROM_JOB if breakaway_ok() else 0


def _start_keeper(leader_pid: int):
    """jobkeep.py, outside the new group (started before anything joins it) and out of the creator's own groups where
    breakaway is allowed. It waits for the handles line (_hand_over) before it looks at the job."""
    kp = Path(__file__).with_name("jobkeep.py")
    env = {k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATH")}
    return subprocess.Popen([sys.executable, "-I", "-S", "-B", str(kp), str(leader_pid)], stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, close_fds=True,
                            creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP | detach_flags(),
                            cwd=os.path.dirname(str(kp)))


def _hand_over(p, job, leader_h) -> None:
    hs = []
    for src in (job, leader_h):
        t = H()
        if not DuplicateHandle(GetCurrentProcess(), src, int(p._handle), ctypes.byref(t), 0, False,
                               DUPLICATE_SAME_ACCESS):
            raise _err("hand the group to its keeper")
        hs.append(t.value or 0)
    p.stdin.write(f"{hs[0]} {hs[1]}\n".encode())
    p.stdin.close()
    p.returncode = 0          # never waited for: it ends by itself when the group is empty (no ResourceWarning)


def make_group(hproc, pid: int) -> None:
    """Put a (suspended or own) process in a new group led by pid, with its keeper. Raises OSError; the caller decides
    what happens to the process (Popen ends it: a process outside its group could not be stopped)."""
    ctypes.set_last_error(0)
    job = CreateJobObjectW(None, name(pid))
    if not job:
        raise _err("create the process group")
    keeper = None
    try:
        if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
            if in_job(hproc, job):     # already leads it (setsid twice): POSIX EPERM
                raise PermissionError(errno.EPERM, "already a process group leader", None)
            raise OSError(errno.EEXIST, f"a process group {pid} already exists", None)
        # BREAKAWAY_OK is an extended limit: the basic class (2) refuses it with WinError 87 (runs 51927234269,
        # 51928016320); JobObjectExtendedLimitInformation (9) takes it
        lim = _ELI()
        lim.Basic.LimitFlags = LIMIT_BREAKAWAY_OK
        if not SetInformationJobObject(job, 9, ctypes.byref(lim), ctypes.sizeof(lim)):
            raise _err("set up the process group")
        keeper = _start_keeper(pid)                         # before anything joins: never a member of this group
        if not AssignProcessToJobObject(job, hproc):
            raise _err("join the process group")
        _hand_over(keeper, job, hproc)
        keeper = None
    finally:
        if keeper is not None:
            keeper.kill()
            keeper.returncode = 0
        CloseHandle(job)


def resume(hproc) -> None:
    st = NtResumeProcess(hproc)
    if st < 0:
        raise OSError(errno.EIO, f"resume the process (NTSTATUS {st & 0xFFFFFFFF:#x})")


def setsid() -> int:
    """os.setsid on Windows: this process leads a new group (processes it already started stay where they are)."""
    global _breakaway
    me = os.getpid()
    make_group(GetCurrentProcess(), me)
    _breakaway = None                  # now inside one more job: measure again
    return me


def killpg(pgid: int, sig: int) -> None:
    """os.killpg: only a real group is signalled (POSIX ESRCH otherwise; never a lone pid, which may be reused)."""
    if pgid == 0:
        pgid = pgid_of(0)
        if pgid < 0:
            raise ProcessLookupError(errno.ESRCH, "this process is in no process group", 0)
    if pgid < 0:
        raise OSError(errno.EINVAL, "Invalid argument", pgid)
    h = open_job(pgid, JOB_QUERY | JOB_TERMINATE)
    if not h:
        if ctypes.get_last_error() == 5:
            raise PermissionError(errno.EPERM, "Operation not permitted", pgid)
        raise ProcessLookupError(errno.ESRCH, "No such process", pgid)
    try:
        if sig == 0:
            if not active(h):
                raise ProcessLookupError(errno.ESRCH, "No such process", pgid)
            return
        if not TerminateJobObject(h, sig):
            raise _err("end the process group")
    finally:
        CloseHandle(h)
