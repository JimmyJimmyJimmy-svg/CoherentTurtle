"""winpipe.py — a client for a private named pipe that speaks one JSON line per request (W7: turtle-net's control
channel on Windows; on macOS/Linux the same requests go over the Unix socket ctl.sock).

ask(name, line, timeout, server_pid) connects to \\\\.\\pipe\\<name> (remote pipes refused: the name must be local),
checks that the process serving it is `server_pid` (the pid turtle-net wrote to its private folder: something else
sitting on the name is refused), sends the line and reads one answer line. Identification-level only: the server
cannot act as us. The blocking calls run in a helper thread; on timeout the pending call is cancelled (CancelIoEx)
and the handle closed. Errors are OSError, as a socket's would be.

Stdlib + ctypes only. Windows only.
"""
from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
H = wintypes.HANDLE
INVALID = H(-1).value
GENERIC_READ, GENERIC_WRITE = 0x80000000, 0x40000000
OPEN_EXISTING = 3
SECURITY_SQOS_PRESENT, SECURITY_IDENTIFICATION = 0x00100000, 0x00010000
ERROR_PIPE_BUSY = 231
MAX_ANSWER = 8 << 20
PREFIX = "\\\\.\\pipe\\"


def _fn(name, args, res=wintypes.BOOL):
    f = getattr(_k32, name)
    f.argtypes, f.restype = args, res
    return f


CreateFileW = _fn("CreateFileW", [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                                  wintypes.DWORD, H], H)
WaitNamedPipeW = _fn("WaitNamedPipeW", [wintypes.LPCWSTR, wintypes.DWORD])
GetNamedPipeServerProcessId = _fn("GetNamedPipeServerProcessId", [H, ctypes.POINTER(wintypes.ULONG)])
ReadFile = _fn("ReadFile", [H, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID])
WriteFile = _fn("WriteFile", [H, wintypes.LPCVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID])
CancelIoEx = _fn("CancelIoEx", [H, wintypes.LPVOID])
CloseHandle = _fn("CloseHandle", [H])


def _err(what: str) -> OSError:
    e = ctypes.get_last_error()
    return OSError(e, f"{what}: {ctypes.FormatError(e).strip()}")


def local_name(name: str) -> bool:
    """A pipe on this PC only: \\\\.\\pipe\\<plain name> (no server name, no path tricks)."""
    if not name.startswith(PREFIX):
        return False
    rest = name[len(PREFIX):]
    return bool(rest) and len(rest) <= 200 and all(c.isalnum() or c in "-_." for c in rest)


def _open(name: str, wait_ms: int):
    if not local_name(name):
        raise OSError(22, "not a local pipe name")
    for _ in range(2):
        h = CreateFileW(name, GENERIC_READ | GENERIC_WRITE, 0, None, OPEN_EXISTING,
                        SECURITY_SQOS_PRESENT | SECURITY_IDENTIFICATION, None)
        if h and h != INVALID:
            return h
        if ctypes.get_last_error() != ERROR_PIPE_BUSY or not WaitNamedPipeW(name, max(1, wait_ms)):
            raise _err("open pipe")
    raise _err("open pipe")


def _exchange(h, data: bytes) -> bytes:
    n = wintypes.DWORD()
    off = 0
    while off < len(data):
        chunk = data[off:off + 65536]
        if not WriteFile(h, chunk, len(chunk), ctypes.byref(n), None):
            raise _err("write pipe")
        off += n.value
    buf = ctypes.create_string_buffer(65536)
    out = b""
    while not out.endswith(b"\n"):
        if not ReadFile(h, buf, len(buf), ctypes.byref(n), None):
            e = ctypes.get_last_error()
            if e == 234:                      # ERROR_MORE_DATA (message pipes): keep reading
                out += buf.raw[:n.value]
                continue
            if e == 109 and out:              # ERROR_BROKEN_PIPE after a partial answer: give what came
                break
            raise _err("read pipe")
        if n.value == 0:
            break
        out += buf.raw[:n.value]
        if len(out) > MAX_ANSWER:
            raise OSError(27, "answer too large")
    return out


def ask(name: str, line: bytes, timeout: float, server_pid: int | None) -> bytes:
    h = _open(name, int(min(timeout, 5) * 1000))
    try:
        if server_pid is not None:
            pid = wintypes.ULONG()
            if not GetNamedPipeServerProcessId(h, ctypes.byref(pid)):
                raise _err("pipe server")
            if pid.value != server_pid:
                raise OSError(13, "the pipe is served by another process")
        box: dict = {}

        def run():
            try:
                box["out"] = _exchange(h, line)
            except OSError as e:
                box["err"] = e

        t = threading.Thread(target=run, daemon=True)
        t.start()
        t.join(timeout)
        if t.is_alive():
            CancelIoEx(h, None)
            t.join(5)
            raise OSError(110, "timed out")
        if "err" in box:
            raise box["err"]
        return box["out"]
    finally:
        CloseHandle(h)
