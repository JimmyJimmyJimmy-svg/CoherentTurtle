"""winproc.py — the Windows backend of lib/organism_proc.py (what the toolkit asks about processes and the machine).

Same answers as the Linux /proc backend, from Windows' own calls (ctypes, nothing to install):
  procs / ppid          a Toolhelp process snapshot (pid, parent pid, program name)
  pgid                  winjobs.py (the innermost Turtle process group, else the process itself)
  argv / environ / cwd  read from the process's own parameter block (PEB -> RTL_USER_PROCESS_PARAMETERS, 64-bit
                        layout), the record /proc/<pid>/environ gives on Linux: the slot finds a turn's processes by
                        the ORGANISM_TURN marker in it. Same-user processes only (others: None)
  state                 "R" running, "Z" exited while someone still holds it (POSIX: a zombie), None gone
  start_token           creation time (100 ns since 1601) - the same process always gives the same token
  uid                   the owner's SID string (Windows has no uids); "mine" = the same SID as this process
  cpu / rss / memory    GetProcessTimes, working set, GlobalMemoryStatusEx
  boot_id               the kernel's boot time (stable for the whole boot)
  listening ports       GetExtendedTcpTable (IPv4 + IPv6, owning pid)
  fd_holders(path)      Restart Manager: processes holding the file open
Windows only.
"""
from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes

import winjobs

H = wintypes.HANDLE
_fn = winjobs._fn
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_adv = ctypes.WinDLL("advapi32", use_last_error=True)
_nt = ctypes.WinDLL("ntdll")
_ip = ctypes.WinDLL("iphlpapi")
_sh = ctypes.WinDLL("shell32")
_rm = ctypes.WinDLL("rstrtmgr")

QUERY_LIMITED, QUERY, VM_READ = 0x1000, 0x400, 0x10
SYNCHRONIZE = 0x00100000


class PE32(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]


class PBI(ctypes.Structure):
    _fields_ = [("ExitStatus", ctypes.c_long), ("PebBaseAddress", ctypes.c_void_p),
                ("AffinityMask", ctypes.c_size_t), ("BasePriority", ctypes.c_long),
                ("UniqueProcessId", ctypes.c_size_t), ("InheritedFromUniqueProcessId", ctypes.c_size_t)]


class PMC(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t)]


class MSX(ctypes.Structure):
    _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD), ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


FT = wintypes.FILETIME
Snapshot = _fn(_k32, "CreateToolhelp32Snapshot", [wintypes.DWORD, wintypes.DWORD], H)
First = _fn(_k32, "Process32FirstW", [H, ctypes.POINTER(PE32)])
Next = _fn(_k32, "Process32NextW", [H, ctypes.POINTER(PE32)])
OpenProcess = winjobs.OpenProcess
CloseHandle = winjobs.CloseHandle
Wait = winjobs.WaitForSingleObject
GetProcessTimes = _fn(_k32, "GetProcessTimes", [H] + [ctypes.POINTER(FT)] * 4)
ReadProcessMemory = _fn(_k32, "ReadProcessMemory", [H, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
                                                     ctypes.POINTER(ctypes.c_size_t)])
NtQIP = _fn(_nt, "NtQueryInformationProcess", [H, ctypes.c_int, ctypes.c_void_p, wintypes.ULONG,
                                               ctypes.POINTER(wintypes.ULONG)], ctypes.c_long)
NtQSI = _fn(_nt, "NtQuerySystemInformation", [ctypes.c_int, ctypes.c_void_p, wintypes.ULONG,
                                              ctypes.POINTER(wintypes.ULONG)], ctypes.c_long)
GetPMI = _fn(_k32, "K32GetProcessMemoryInfo", [H, ctypes.POINTER(PMC), wintypes.DWORD])
GlobalMemoryStatusEx = _fn(_k32, "GlobalMemoryStatusEx", [ctypes.POINTER(MSX)])
OpenProcessToken = _fn(_adv, "OpenProcessToken", [H, wintypes.DWORD, ctypes.POINTER(H)])
GetTokenInformation = _fn(_adv, "GetTokenInformation", [H, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                                        ctypes.POINTER(wintypes.DWORD)])
ConvertSidToStringSidW = _fn(_adv, "ConvertSidToStringSidW", [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)])
LocalFree = _fn(_k32, "LocalFree", [ctypes.c_void_p], ctypes.c_void_p)
CommandLineToArgvW = _fn(_sh, "CommandLineToArgvW", [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)],
                         ctypes.POINTER(wintypes.LPWSTR))
GetExtendedTcpTable = _fn(_ip, "GetExtendedTcpTable", [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD),
                                                       wintypes.BOOL, wintypes.ULONG, ctypes.c_int, wintypes.ULONG],
                          wintypes.DWORD)


def _open(pid: int, access: int):
    return OpenProcess(access, False, int(pid)) or None


def snapshot() -> dict[int, tuple[int, str]]:
    """{pid: (ppid, program name)} of every process now."""
    out = {}
    h = Snapshot(0x2, 0)                               # TH32CS_SNAPPROCESS
    if not h or h == H(-1).value:
        return out
    try:
        e = PE32()
        e.dwSize = ctypes.sizeof(PE32)
        ok = First(h, ctypes.byref(e))
        while ok:
            out[int(e.th32ProcessID)] = (int(e.th32ParentProcessID), e.szExeFile)
            ok = Next(h, ctypes.byref(e))
    finally:
        CloseHandle(h)
    return out


def sid(pid: int | None = None) -> str | None:
    """Owner SID of a process (this one if pid is None)."""
    hp = winjobs.GetCurrentProcess() if pid is None else _open(pid, QUERY_LIMITED)
    if not hp:
        return None
    tok = H()
    try:
        if not OpenProcessToken(hp, 0x8, ctypes.byref(tok)):     # TOKEN_QUERY
            return None
        try:
            buf = ctypes.create_string_buffer(256)
            n = wintypes.DWORD()
            if not GetTokenInformation(tok, 1, buf, 256, ctypes.byref(n)):      # TokenUser
                return None
            psid = ctypes.c_void_p.from_buffer(buf, 0).value
            s = wintypes.LPWSTR()
            if not ConvertSidToStringSidW(psid, ctypes.byref(s)):
                return None
            try:
                return s.value
            finally:
                LocalFree(s)
        finally:
            CloseHandle(tok)
    finally:
        if pid is not None:
            CloseHandle(hp)


ME = sid()


def _read(hp, addr: int, n: int, partial: bool = False) -> bytes | None:
    if not addr or n <= 0:
        return None
    buf = ctypes.create_string_buffer(n)
    got = ctypes.c_size_t()
    ok = ReadProcessMemory(hp, ctypes.c_void_p(addr), buf, n, ctypes.byref(got))
    if ok and got.value == n:
        return buf.raw
    return buf.raw[: got.value] if partial and got.value else None


def _ptr(hp, addr: int) -> int | None:
    b = _read(hp, addr, 8)
    return int.from_bytes(b, "little") if b else None


def _ustr(hp, addr: int) -> str | None:
    """A UNICODE_STRING at addr in the other process."""
    b = _read(hp, addr, 16)
    if not b:
        return None
    ln = int.from_bytes(b[0:2], "little")
    data = _read(hp, int.from_bytes(b[8:16], "little"), ln) if ln else b""
    return None if data is None else data.decode("utf-16-le", "replace")


def cmdline(pid: int) -> str | None:
    """Only the command line (no environment read)."""
    pr = params(pid, env=False)
    return pr["cmdline"] if pr else None


FAILS: list = []          # W1-env diagnosis: why params() answered without an environment (last 50; read by tests)


def _note(step: str, detail) -> None:
    FAILS.append((time.monotonic(), step, detail))
    del FAILS[:-50]


def params(pid: int, env: bool = True) -> dict | None:
    """{cmdline, cwd, env(bytes)} from the process's parameter block, or None (gone, other user, protected)."""
    hp = _open(pid, QUERY | VM_READ)
    if not hp:
        _note("open", ctypes.get_last_error())
        return None
    try:
        pbi = PBI()
        st = NtQIP(hp, 0, ctypes.byref(pbi), ctypes.sizeof(pbi), None)
        if st < 0 or not pbi.PebBaseAddress:
            _note("pbi", st & 0xFFFFFFFF)
            return None
        # The whole parameter block can be replaced while the process starts (W1-env, run 51966880540: reads at the
        # first block's address gave ERROR_PARTIAL_COPY, then zeros, for 12 tries, while a fresh read from the PEB
        # was fine); the environment inside it moves too (runs 51929604444, 51934725327). So every try starts again
        # from PEB.ProcessParameters, and cwd, command line and environment are taken from the same try. A partial
        # copy that already holds the terminating double NUL is accepted. Up to 12 tries, the later ones spaced by a
        # few milliseconds (~0.1 s at most).
        out, why, empty_once = None, [], None
        # command line only (argv, the process list): a few quick tries (~6 ms), since a starting process replaces
        # its block then too (run 51970570937: argv() None right after the environment read); unreadable processes
        # are not waited on longer
        for i in range(12 if env else 5):
            if i >= 3:
                time.sleep(0.002 * (i - 2))
            pp = _ptr(hp, pbi.PebBaseAddress + 0x20)              # PEB.ProcessParameters
            if not pp:
                why.append(("params-ptr", pp, None, ctypes.get_last_error()))
                continue
            cwd = _ustr(hp, pp + 0x38)                             # CurrentDirectory.DosPath
            cmd = _ustr(hp, pp + 0x70)                             # CommandLine
            out = {"cmdline": cmd, "cwd": cwd.rstrip("\\") if cwd and len(cwd) > 3 else cwd, "env": None}
            if not env:
                if cmd is not None:
                    return out
                why.append(("cmdline", pp, None, ctypes.get_last_error()))
                continue
            envp, envn = _ptr(hp, pp + 0x80), _ptr(hp, pp + 0x3F0)     # Environment, EnvironmentSize
            if not (envp and envn):
                empty_once = None
                why.append(("env-ptr" if not envp else "env-size-0", envp, envn, ctypes.get_last_error()))
                continue
            raw = _read(hp, envp, min(envn, 1 << 22), partial=True)
            if raw is not None and "\0\0" in raw[: len(raw) - len(raw) % 2].decode("utf-16-le", "replace"):
                txt = raw.decode("utf-16-le", "replace").split("\0\0", 1)[0]
                # an empty block is also what memory being replaced reads as (zeros), so an empty read is accepted at
                # once only when the recorded size says empty (a real empty block is 4 bytes), else only when a second
                # read 5 ms later of the same block agrees (review W6b-1 M4, r2 N3)
                if not txt.strip("\0") and envn > 4 and empty_once != (envp, envn):
                    empty_once = (envp, envn)
                    why.append(("empty", envp, envn, 0))
                    time.sleep(0.005)                              # the confirming read comes a moment later
                    continue
                out["env"] = b"\0".join(v.encode("utf-8", "replace") for v in txt.split("\0") if v) + b"\0"
                return out
            empty_once = None
            why.append(("read-none" if raw is None else f"no-end:{len(raw)}", envp, envn, ctypes.get_last_error()))
        _note("params" if out is None else "env", why)
        return out
    finally:
        CloseHandle(hp)


def split_cmdline(cmd: str | None) -> list[str] | None:
    if cmd is None:
        return None
    if not cmd.strip():
        return []
    n = ctypes.c_int()
    av = CommandLineToArgvW(cmd, ctypes.byref(n))
    if not av:
        return [cmd]
    try:
        return [av[i] for i in range(n.value)]
    finally:
        LocalFree(av)


def _ft(f: FT) -> int:
    return (f.dwHighDateTime << 32) | f.dwLowDateTime


def times(pid: int):
    """(creation, exit, kernel, user) in 100 ns units, or None."""
    hp = _open(pid, QUERY_LIMITED)
    if not hp:
        return None
    try:
        t = [FT() for _ in range(4)]
        if not GetProcessTimes(hp, *[ctypes.byref(x) for x in t]):
            return None
        return tuple(_ft(x) for x in t)
    finally:
        CloseHandle(hp)


def state(pid: int) -> str | None:
    hp = _open(pid, QUERY_LIMITED | SYNCHRONIZE)
    if not hp:
        return None
    try:
        return "Z" if Wait(hp, 0) == 0 else "R"
    finally:
        CloseHandle(hp)


def rss_kb(pid: int):
    hp = _open(pid, QUERY_LIMITED)
    if not hp:
        return None
    try:
        m = PMC()
        m.cb = ctypes.sizeof(PMC)
        return int(m.WorkingSetSize // 1024) if GetPMI(hp, ctypes.byref(m), m.cb) else None
    finally:
        CloseHandle(hp)


CreateMemNote = _fn(_k32, "CreateMemoryResourceNotification", [ctypes.c_int], H)
QueryMemNote = _fn(_k32, "QueryMemoryResourceNotification", [H, ctypes.POINTER(wintypes.BOOL)])
_LOW_NOTE: list = []                 # the system's low-memory notification handle, made once per process
WARN_LOAD = 90                       # CONVENTIONAL (unmeasured on real Windows PCs): memory load % read as "warn"


def pressure_level(load: int | None, low: bool | None) -> str | None:
    """The macOS-style level the memory guard reads (core/turtle/turtle.py memory_guard), from what Windows says:
    'critical' when Windows itself signals low memory (LowMemoryResourceNotification, the system's own threshold),
    'warn' at a memory load of WARN_LOAD % or more, else 'normal'; None when nothing could be read."""
    if low:
        return "critical"
    if load is None:
        return None if low is None else "normal"
    return "warn" if load >= WARN_LOAD else "normal"


def paged_mb(total_phys: int, avail_phys: int, total_commit: int, avail_commit: int) -> float:
    """What the guard compares as 'swap in use' (macOS vm.swapusage): the committed memory that does not fit in
    physical memory in use, i.e. what can only live in the page file. An estimate (standby pages count as available);
    the guard only reads its growth during one turn."""
    return max(0.0, ((total_commit - avail_commit) - (total_phys - avail_phys)) / 2**20)


def _low_memory() -> bool | None:
    if not _LOW_NOTE:
        h = CreateMemNote(0)                                    # LowMemoryResourceNotification
        _LOW_NOTE.append(h or None)
    h = _LOW_NOTE[0]
    if not h:
        return None
    b = wintypes.BOOL(0)
    return bool(b.value) if QueryMemNote(h, ctypes.byref(b)) else None


def memory() -> dict:
    m = MSX()
    m.dwLength = ctypes.sizeof(MSX)
    if not GlobalMemoryStatusEx(ctypes.byref(m)):
        return {"total_mb": None, "available_mb": None}
    low = _low_memory()
    return {"total_mb": int(m.ullTotalPhys // 2**20), "available_mb": int(m.ullAvailPhys // 2**20),
            "load_pct": int(m.dwMemoryLoad), "pressure": pressure_level(int(m.dwMemoryLoad), low),
            "swap_used_mb": round(paged_mb(m.ullTotalPhys, m.ullAvailPhys, m.ullTotalPageFile, m.ullAvailPageFile), 1)}


def boot_id() -> str:
    """The boot's start in seconds: SystemTimeOfDayInformation BootTime minus BootTimeBias (the kernel moves BootTime
    when the clock is set; the bias undoes that). Limit: Fast Startup resumes the same boot after every process ended."""
    b = (ctypes.c_ubyte * 48)()
    if NtQSI(3, b, 48, None) < 0:                              # BootTime @0, BootTimeBias @32 (ULONGLONG)
        return ""
    raw = bytes(b)
    t = int.from_bytes(raw[0:8], "little", signed=True) - int.from_bytes(raw[32:40], "little")
    return "win-" + str(t // 10_000_000)


def tcp_listeners() -> list[tuple[int, bool, int]]:
    """(port, bound to loopback or any, owning pid) of every listening TCP socket."""
    out = []
    for af, rowlen in ((2, 24), (23, 56)):                     # MIB_TCPROW_OWNER_PID / MIB_TCP6ROW_OWNER_PID
        n = wintypes.DWORD(0)
        GetExtendedTcpTable(None, ctypes.byref(n), False, af, 3, 0)      # TCP_TABLE_OWNER_PID_LISTENER
        if not n.value:
            continue
        buf = ctypes.create_string_buffer(n.value + 4096)
        n = wintypes.DWORD(len(buf))
        if GetExtendedTcpTable(buf, ctypes.byref(n), False, af, 3, 0) != 0:
            continue
        raw = buf.raw
        cnt = int.from_bytes(raw[0:4], "little")
        for i in range(cnt):
            r = raw[4 + i * rowlen: 4 + (i + 1) * rowlen]
            if af == 2:
                addr, port, pid = r[4:8], r[8:10], int.from_bytes(r[20:24], "little")
                ok = addr in (b"\x7f\x00\x00\x01", b"\x00\x00\x00\x00")
            else:
                addr, port, pid = r[0:16], r[20:22], int.from_bytes(r[52:56], "little")
                ok = addr in (bytes(16), bytes(15) + b"\x01")
            out.append((int.from_bytes(port, "big"), ok, pid))
    return out


class _RMPI(ctypes.Structure):
    _fields_ = [("dwProcessId", wintypes.DWORD), ("ProcessStartTime", FT), ("strAppName", wintypes.WCHAR * 256),
                ("strServiceShortName", wintypes.WCHAR * 64), ("ApplicationType", ctypes.c_int),
                ("AppStatus", wintypes.ULONG), ("TSSessionId", wintypes.DWORD), ("bRestartable", wintypes.BOOL)]


def fd_holders(path) -> list[int]:
    """Processes (other than this one) holding the file open (Restart Manager)."""
    sess = wintypes.DWORD()
    key = ctypes.create_unicode_buffer(64)
    if _rm.RmStartSession(ctypes.byref(sess), 0, key) != 0:
        return []
    try:
        files = (wintypes.LPCWSTR * 1)(os.fspath(path))
        if _rm.RmRegisterResources(sess, 1, files, 0, None, 0, None) != 0:
            return []
        need, n, reason = wintypes.UINT(0), wintypes.UINT(0), wintypes.DWORD()
        for _ in range(4):
            arr = (_RMPI * max(n.value, need.value, 1))()
            n = wintypes.UINT(len(arr))
            r = _rm.RmGetList(sess, ctypes.byref(need), ctypes.byref(n), arr, ctypes.byref(reason))
            if r == 0:
                me = os.getpid()
                return sorted({int(arr[i].dwProcessId) for i in range(n.value)} - {me})
            if r != 234:                                       # ERROR_MORE_DATA
                return []
        return []
    finally:
        _rm.RmEndSession(sess)


QueryFullProcessImageNameW = _fn(_k32, "QueryFullProcessImageNameW", [H, wintypes.DWORD, wintypes.LPWSTR,
                                                                      ctypes.POINTER(wintypes.DWORD)])


def exe(pid: int) -> str | None:
    """The program file a process runs, as Windows records it."""
    hp = _open(pid, QUERY_LIMITED)
    if not hp:
        return None
    try:
        buf = ctypes.create_unicode_buffer(32768)
        n = wintypes.DWORD(len(buf))
        return buf.value if QueryFullProcessImageNameW(hp, 0, buf, ctypes.byref(n)) else None
    finally:
        CloseHandle(hp)
