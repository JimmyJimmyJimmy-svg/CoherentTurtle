"""fcntl for Windows: the part of the POSIX module the toolkit uses (flock, LOCK_*, F_DUPFD), on Windows' own locks.

Loaded only by the toolkit's pinned Python on Windows: its site-packages holds seedling-win.pth, which appends lib/win to
sys.path (tests/windows/fetch_tools.py writes it). Windows has no fcntl module, so nothing real is shadowed, and the
toolkit's call sites stay the same on every OS (one source; plan WINDOWS_PORT_PLAN.md, stage W1).

flock semantics kept:
  - advisory: the lock is one byte far beyond any real file size, so other readers and writers of the file are never
    blocked (Windows byte-range locks are mandatory for the bytes they cover; these cover no data);
  - per open file: two opens of the same file conflict, also inside one process, like flock(2);
  - LOCK_NB raises BlockingIOError (errno EWOULDBLOCK) when held elsewhere, as fcntl.flock does;
  - changing a held lock (shared <-> exclusive) is unlock then lock, not atomic (flock(2) documents the same);
    LIMIT: repeating the SAME lock on the same open file is also unlock then lock here (flock(2): a no-op), so with
    LOCK_NB another process can take it in between and the caller gets BlockingIOError having lost it. A grep found
    no toolkit call site that repeats a held lock (review 2026-12-26 M7; not proven). A per-handle record was rejected:
    Windows reuses handle values after close, and a stale record would skip a real lock;
  - closing the file releases the lock.
Not provided: lockf (POSIX per-process byte ranges differ), F_GETFL/F_SETFL (no meaning for Windows descriptors), so
code that tests for them takes its non-POSIX path.
"""
from __future__ import annotations

import ctypes
import errno
import msvcrt
import os
from ctypes import wintypes

LOCK_SH = 1
LOCK_EX = 2
LOCK_NB = 4
LOCK_UN = 8
F_DUPFD = 0
F_GETFD = 1
F_SETFD = 2
FD_CLOEXEC = 1

_LOCKFILE_FAIL_IMMEDIATELY = 0x1
_LOCKFILE_EXCLUSIVE_LOCK = 0x2
_ERROR_LOCK_VIOLATION = 33
_ERROR_NOT_LOCKED = 158
_ERROR_IO_PENDING = 997
# the locked byte: offset 2**63 - 2 (signed 64-bit max minus one), far past any file Windows can hold
_OFF_LOW = 0xFFFFFFFE
_OFF_HIGH = 0x7FFFFFFF


class _OVERLAPPED(ctypes.Structure):
    _fields_ = [("Internal", ctypes.c_size_t), ("InternalHigh", ctypes.c_size_t), ("Offset", wintypes.DWORD),
                ("OffsetHigh", wintypes.DWORD), ("hEvent", wintypes.HANDLE)]


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.LockFileEx.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                            ctypes.POINTER(_OVERLAPPED)]
_k32.LockFileEx.restype = wintypes.BOOL
_k32.UnlockFileEx.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                              ctypes.POINTER(_OVERLAPPED)]
_k32.UnlockFileEx.restype = wintypes.BOOL


def _fd(f) -> int:
    if isinstance(f, int):
        return f
    if hasattr(f, "fileno"):
        return f.fileno()
    raise TypeError("argument must be an int, or have a fileno() method.")


def _ov() -> _OVERLAPPED:
    o = _OVERLAPPED()
    o.Offset, o.OffsetHigh = _OFF_LOW, _OFF_HIGH
    return o


def _unlock(h: int) -> None:
    if not _k32.UnlockFileEx(h, 0, 1, 0, ctypes.byref(_ov())):
        e = ctypes.get_last_error()
        if e != _ERROR_NOT_LOCKED:
            raise ctypes.WinError(e)


def flock(f, operation: int) -> None:
    h = msvcrt.get_osfhandle(_fd(f))
    if operation & LOCK_UN:
        _unlock(h)
        return
    if not operation & (LOCK_SH | LOCK_EX):
        raise OSError(errno.EINVAL, "flock: LOCK_SH, LOCK_EX or LOCK_UN required")
    _unlock(h)                                   # a conversion, or a repeat on the same open file: never self-deadlock
    flags = _LOCKFILE_EXCLUSIVE_LOCK if operation & LOCK_EX else 0
    if operation & LOCK_NB:
        flags |= _LOCKFILE_FAIL_IMMEDIATELY
    if not _k32.LockFileEx(h, flags, 0, 1, 0, ctypes.byref(_ov())):
        e = ctypes.get_last_error()
        if e in (_ERROR_LOCK_VIOLATION, _ERROR_IO_PENDING):
            raise BlockingIOError(errno.EWOULDBLOCK, "Resource temporarily unavailable")
        raise ctypes.WinError(e)


def fcntl(f, cmd: int, arg: int = 0):
    fd = _fd(f)
    if cmd == F_DUPFD:                           # lowest free descriptor >= arg, like fcntl(2)
        held, new = [], os.dup(fd)
        try:
            while new < arg:
                held.append(new)
                new = os.dup(fd)
        finally:
            for x in held:
                os.close(x)
        return new
    if cmd == F_GETFD:
        return 0 if os.get_inheritable(fd) else FD_CLOEXEC
    if cmd == F_SETFD:
        os.set_inheritable(fd, not (arg & FD_CLOEXEC))
        return 0
    raise OSError(errno.EINVAL, f"fcntl command {cmd} is not available on Windows")
