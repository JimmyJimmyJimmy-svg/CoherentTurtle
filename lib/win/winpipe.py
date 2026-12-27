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


# ------------------------------------------------------------------ private pipes for Turtle's own links (W7, W8)

def private_sddl() -> str:
    """Who may open a private Turtle pipe: Turtle's task turns are refused first (their token carries TURNS_SID), then
    SYSTEM and this Windows account only; Medium no-read-up/no-write-up, so no Low-integrity process opens it at all.
    turtle-net's control pipe (core/mesh/net.py) and the own-browser link (core/browser_own) use it."""
    import winacl
    import winjail
    return f"D:P(D;;GA;;;{winacl.TURNS_SID})(A;;GA;;;SY)(A;;GA;;;{winjail.user_sid()})S:(ML;;NWNR;;;ME)"


class Stream:
    """A connected pipe end (jailrelay.PipeEnd: overlapped, so one thread can read while another writes) with the socket
    calls the own-browser link uses: recv, sendall, close, settimeout."""

    def __init__(self, end):
        self.end = end

    def recv(self, n: int) -> bytes:
        return self.end.read(n)

    def sendall(self, data: bytes) -> None:
        if not self.end.write_all(bytes(data)):
            raise OSError(32, "the pipe is closed")

    def close(self) -> None:
        self.end.close()

    def settimeout(self, _t) -> None:
        """No read timeout on a pipe; only this account's own programs can connect (private_sddl)."""


def serve(name: str, on_conn, sddl: str | None = None):
    """Serve `name` (claimed now: first instance) with private_sddl(); each connection -> on_conn(Stream) in a thread.
    Returns the server (close() to stop)."""
    import winjail
    if not local_name(name):
        raise OSError(22, "not a local pipe name")
    return winjail._PipeServer(name, "", lambda end: on_conn(Stream(end)), sddl=sddl or private_sddl())


def connect(name: str, server_pid: int, timeout: float = 10.0) -> Stream:
    """Open `name` for a lasting duplex link; the serving process must be server_pid (read from Turtle's private
    folder), else refused."""
    import _winapi
    import time
    import jailrelay
    if not local_name(name):
        raise OSError(22, "not a local pipe name")
    end = time.time() + timeout
    while True:
        try:
            h = _winapi.CreateFile(name, jailrelay.PIPE_CLIENT_ACCESS, 0, 0, OPEN_EXISTING,
                                   jailrelay.FILE_FLAG_OVERLAPPED | SECURITY_SQOS_PRESENT | SECURITY_IDENTIFICATION, 0)
        except OSError as e:
            if getattr(e, "winerror", None) not in (ERROR_PIPE_BUSY, 2) or time.time() > end:
                raise
            time.sleep(0.05)
            continue
        pid = wintypes.ULONG()
        if not GetNamedPipeServerProcessId(h, ctypes.byref(pid)) or pid.value != server_pid:
            _winapi.CloseHandle(h)
            raise OSError(13, "the pipe is served by another process")
        return Stream(jailrelay.PipeEnd(h))
