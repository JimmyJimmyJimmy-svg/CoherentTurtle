"""winjobs.py — POSIX process groups on Windows, as named Job Objects (plan WINDOWS_PORT_PLAN.md section 10).

The toolkit starts every AI session, model engine and task server "in a new session" (Popen start_new_session=True)
and later ends the whole tree with os.killpg(leader, sig). Windows has no process groups; Python silently ignores
start_new_session there and has no os.killpg. This module gives the same meaning with a Job Object per group:

  group      a Job Object named Local\\seedling-pg-<leader pid>. A process joins it before its first instruction runs
             (it is created suspended, assigned, then resumed), and everything it starts joins too (Windows puts a
             child in its parent's jobs; no limit allows breaking away). Groups nest: a group started inside another
             group is also inside the outer one, so ending the outer group ends both.
  keeper     a small process (jobkeep.py) holding the job and the leader's process handle until the job's last process
             has exited. As on POSIX, the group outlives its leader while any member runs, and the leader's pid cannot
             be reused while the group exists (Windows never reuses the id of a process someone still holds). The
             keeper is started by the creator, so it is inside the creator's own groups (never inside the new group);
             it uses no CPU (it waits on the job's completion port) and exits by itself.
  killpg     TerminateJobObject (every member, at once). Windows has no SIGTERM a program can catch: every signal but
             0 ends the group immediately, exit code = the signal number (as Python's os.kill does on Windows).
  getpgid    the innermost group the process is in; a process in no group is a group of one (its own pid), so the
             callers' rule "leads a group -> killpg, else kill" never reaches beyond the process itself.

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
    """Live processes of group pgid ([] if the group does not exist)."""
    h = open_job(pgid)
    if not h:
        return []
    try:
        return job_pids(h)
    finally:
        CloseHandle(h)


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


def pgid_of(pid: int) -> int:
    """POSIX getpgid on Windows: the innermost group holding pid, else pid itself (a group of one)."""
    if pid == 0:
        pid = os.getpid()
    return table([pid]).get(pid, pid)


# ---------------------------------------------------------------- making a group
def _keeper(job, leader_h, leader_pid: int) -> None:
    """Start jobkeep.py holding duplicates of the job and the leader's handle (the creator closes its own)."""
    kp = Path(__file__).with_name("jobkeep.py")
    env = {k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATH")}
    p = subprocess.Popen([sys.executable, "-I", "-S", "-B", str(kp), str(leader_pid)], stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, close_fds=True,
                    creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP, cwd=os.path.dirname(str(kp)))
    try:
        hs = []
        for src in (job, leader_h):
            t = H()
            if not DuplicateHandle(GetCurrentProcess(), src, int(p._handle), ctypes.byref(t), 0, False,
                                   DUPLICATE_SAME_ACCESS):
                raise _err("hand the group to its keeper")
            hs.append(t.value or 0)
        p.stdin.write(f"{hs[0]} {hs[1]}\n".encode())
        p.stdin.close()
    except BaseException:
        p.kill()
        raise
    p.returncode = 0          # never waited for: it ends by itself when the group is empty (no ResourceWarning)


def make_group(hproc, pid: int) -> None:
    """Put a (suspended or own) process in a new group led by pid and start its keeper. Raises OSError; the caller
    decides what happens to the process (Popen ends it: a process outside its group could not be stopped)."""
    ctypes.set_last_error(0)
    job = CreateJobObjectW(None, name(pid))
    if not job:
        raise _err("create the process group")
    try:
        if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
            if in_job(hproc, job):     # already leads it (setsid twice): POSIX EPERM
                raise PermissionError(errno.EPERM, "already a process group leader", None)
            raise OSError(errno.EEXIST, f"a process group {pid} already exists", None)
        if not AssignProcessToJobObject(job, hproc):
            raise _err("join the process group")
        _keeper(job, hproc, pid)
    finally:
        CloseHandle(job)


def resume(hproc) -> None:
    st = NtResumeProcess(hproc)
    if st < 0:
        raise OSError(errno.EIO, f"resume the process (NTSTATUS {st & 0xFFFFFFFF:#x})")


def setsid() -> int:
    """os.setsid on Windows: this process leads a new group (processes it already started stay where they are)."""
    me = os.getpid()
    make_group(GetCurrentProcess(), me)
    return me


def killpg(pgid: int, sig: int) -> None:
    if pgid <= 0:
        if pgid == 0:
            pgid = pgid_of(0)
        else:
            raise OSError(errno.EINVAL, "Invalid argument", pgid)
    h = open_job(pgid, JOB_QUERY | JOB_TERMINATE)
    if not h:
        e = ctypes.get_last_error()
        if e == 5:
            raise PermissionError(errno.EPERM, "Operation not permitted", pgid)
        # no such group: a live process that leads none is a group of one (pgid_of says so), anything else ESRCH
        hp = OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED | 0x1, False, pgid)    # PROCESS_TERMINATE
        if not hp:
            raise ProcessLookupError(errno.ESRCH, "No such process", pgid)
        try:
            if WaitForSingleObject(hp, 0) == 0:
                raise ProcessLookupError(errno.ESRCH, "No such process", pgid)
            if sig != 0 and not TerminateProcess(hp, sig):
                raise _err("end the process")
        finally:
            CloseHandle(hp)
        return
    try:
        if sig == 0:
            if not active(h):
                raise ProcessLookupError(errno.ESRCH, "No such process", pgid)
            return
        if not TerminateJobObject(h, sig):
            raise _err("end the process group")
    finally:
        CloseHandle(h)
