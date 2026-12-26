"""jailrelay.py — the loopback bridge across a Windows AppContainer boundary (W3, plan WINDOWS_PORT_PLAN.md s10).

Measured (W3a): a process inside an AppContainer reaches its own servers on 127.0.0.1, but loopback across the
container's boundary is blocked both ways (task -> Turtle's model server, the person's browser -> the task's website),
and the admin loopback exemption opens only the first. So both directions go through named pipes, which Turtle
creates OUTSIDE with an access list naming only this task's container:

  forward (task -> a server outside, e.g. the model):  task -> 127.0.0.1:<inside port> (this relay, inside)
           -> pipe <name> -> Turtle (outside, winjail.py) -> 127.0.0.1:<outside port>
  reverse (browser -> a server of the task):  browser -> 127.0.0.1:<outside port> (Turtle) -> an idle pipe this relay
           keeps open -> 4-byte port header -> 127.0.0.1:<inside port> (inside; the container reaches only its own)

The outside end is always the pipe server, so the container never creates names outside its own namespace. This file
runs INSIDE the container with Turtle's Python in isolated mode (-I -S): standard library only, no toolkit imports.
Overlapped pipe I/O (_winapi, as asyncio's proactor uses it): a synchronous pipe handle serialises a read and a write
from two threads, which would deadlock a duplex copy.

  python -I -S jailrelay.py SPEC.json     SPEC = {"forward": [{"port": P, "pipe": NAME}], "reverse": {"pipe": NAME,
                                                  "pool": N} | null, "ready": PATH}
"""
from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time

try:
    import _winapi
except ImportError:                                   # imported on other systems only for its docs/tests
    _winapi = None

CHUNK = 65536
DEBUG = bool(os.environ.get("TURTLE_JAIL_DEBUG"))


def _say(what: str, e: BaseException) -> None:
    if DEBUG:
        print(f"jailrelay: {what}: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
ERROR_PIPE_BUSY = 231
FILE_FLAG_OVERLAPPED = 0x40000000
# read data, write data, read attributes, synchronize: never GENERIC_WRITE (on a pipe that includes creating instances
# of the name, review W3 r1 m1); the pipes' access list grants exactly this to the container
PIPE_CLIENT_ACCESS = 0x00100083
OPEN_EXISTING = 3


class PipeEnd:
    """One connected pipe instance with overlapped reads and writes; close() cancels whatever is pending.

    An operation is started only under the lock and only while the end is open, and the handle is closed only once
    no operation is in flight (review W3 r1 M4): a closed handle's number can be reused by Turtle for something else,
    so no ReadFile/WriteFile may ever reach a closed number. If an operation does not finish after cancel, the
    handle is kept (a leak) rather than closed under it."""

    def __init__(self, handle: int):
        self.h = handle
        self._lock = threading.Lock()
        self._pending: set = set()
        self._busy = 0
        self.closed = False

    def _io(self, start):
        with self._lock:
            if self.closed:
                return None, None
            self._busy += 1
            try:
                ov, _ = start()
            except OSError:
                self._busy -= 1
                raise
            self._pending.add(ov)
        try:
            n, err = ov.GetOverlappedResult(True)
        finally:
            with self._lock:
                self._pending.discard(ov)
                self._busy -= 1
        return ov, (n, err)

    def read(self, n: int = CHUNK) -> bytes:
        """Up to n bytes; b'' at the end (the other side closed, or this end was closed)."""
        try:
            ov, res = self._io(lambda: _winapi.ReadFile(self.h, n, overlapped=True))
        except OSError as e:
            _say("pipe read", e)
            return b""
        if ov is None or res[1] not in (0, 234):       # 234 ERROR_MORE_DATA (message mode only)
            return b""
        return ov.getbuffer() or b""

    def write_all(self, data: bytes) -> bool:
        view = memoryview(data)
        while view:
            chunk = bytes(view)
            try:
                ov, res = self._io(lambda: _winapi.WriteFile(self.h, chunk, overlapped=True))
            except OSError as e:
                _say("pipe write", e)
                return False
            if ov is None or res[1] or not res[0]:
                return False
            view = view[res[0]:]
        return True

    def close(self) -> None:
        with self._lock:
            if self.closed:
                return
            self.closed = True
            for ov in list(self._pending):
                try:
                    ov.cancel()
                except OSError:
                    pass
        deadline = time.time() + 5
        while time.time() < deadline:
            with self._lock:
                if not self._busy:
                    break
            time.sleep(0.005)
        with self._lock:
            if self._busy:
                return                                # still in flight: keep the handle (never close under I/O)
        try:
            _winapi.CloseHandle(self.h)
        except OSError:
            pass


SERVER_PID = None                                     # Turtle's pid (spec): the only process whose pipe instances we use


def _server_ok(h: int) -> bool:
    if SERVER_PID is None:
        return True
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    pid = wintypes.ULONG()
    if not k.GetNamedPipeServerProcessId(wintypes.HANDLE(h), ctypes.byref(pid)):
        return False
    return pid.value == SERVER_PID


def open_client(name: str, timeout: float = 10.0) -> PipeEnd:
    """Connect to a pipe served outside; waits while every instance is busy. An instance made by any process other
    than Turtle (a same-user program can make instances of the name) is dropped (review W3 r2 m-D)."""
    end = time.time() + timeout
    while True:
        try:
            h = _winapi.CreateFile(name, PIPE_CLIENT_ACCESS, 0, 0, OPEN_EXISTING, FILE_FLAG_OVERLAPPED, 0)
            if not _server_ok(h):
                _winapi.CloseHandle(h)
                if time.time() > end:
                    raise PermissionError("pipe instance not made by Turtle")
                time.sleep(0.05)
                continue
            return PipeEnd(h)
        except OSError as e:
            if getattr(e, "winerror", None) not in (ERROR_PIPE_BUSY, 2) or time.time() > end:
                raise
            if e.winerror == ERROR_PIPE_BUSY:
                try:
                    _winapi.WaitNamedPipe(name, 500)
                except OSError:
                    time.sleep(0.02)
            else:
                time.sleep(0.02)                      # the server is between instances


def pump(sock: socket.socket, pipe: PipeEnd) -> None:
    """Copy both ways until either side ends, then close both."""
    done = threading.Event()

    def s2p():
        try:
            while True:
                d = sock.recv(CHUNK)
                if not d or not pipe.write_all(d):
                    break
        except OSError:
            pass
        done.set()

    def p2s():
        try:
            while True:
                d = pipe.read()
                if not d:
                    break
                sock.sendall(d)
        except OSError:
            pass
        done.set()

    a = threading.Thread(target=s2p, daemon=True)
    b = threading.Thread(target=p2s, daemon=True)
    a.start()
    b.start()
    done.wait()
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    sock.close()
    pipe.close()
    a.join(5)
    b.join(5)


def nodelay(s: socket.socket) -> socket.socket:
    try:
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError:
        pass
    return s


def serve_forward(port: int, pipe_name: str) -> socket.socket:
    srv = socket.socket()
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    srv.bind(("127.0.0.1", port))
    srv.listen(64)

    def accept_loop():
        while True:
            try:
                c, _ = srv.accept()
            except OSError:
                return
            threading.Thread(target=_forward_one, args=(nodelay(c), pipe_name), daemon=True).start()

    threading.Thread(target=accept_loop, daemon=True).start()
    return srv


def _forward_one(c: socket.socket, pipe_name: str) -> None:
    try:
        p = open_client(pipe_name)
    except OSError as e:
        _say("open forward pipe", e)
        c.close()
        return
    pump(c, p)


def reverse_worker(pipe_name: str, stop: threading.Event) -> None:
    """Keep one idle connection to Turtle's reverse pipe; when Turtle sends a port, connect inside and copy."""
    while not stop.is_set():
        try:
            p = open_client(pipe_name, timeout=3600)
        except OSError as e:
            _say("open reverse pipe", e)
            time.sleep(0.5)
            continue
        head = b""
        while len(head) < 4:
            d = p.read(4 - len(head))
            if not d:
                break
            head += d
        if len(head) < 4:
            p.close()
            continue
        port = int.from_bytes(head, "big")
        threading.Thread(target=_reverse_one, args=(p, port), daemon=True).start()


def _reverse_one(p: PipeEnd, port: int) -> None:
    try:
        c = nodelay(socket.create_connection(("127.0.0.1", port), timeout=10))
        c.settimeout(None)
    except OSError:
        p.close()
        return
    pump(c, p)


def main(spec_path: str) -> int:
    global SERVER_PID
    with open(spec_path, encoding="utf-8") as f:
        spec = json.load(f)
    SERVER_PID = spec.get("server_pid")
    servers = [serve_forward(int(f["port"]), f["pipe"]) for f in spec.get("forward") or []]
    stop = threading.Event()
    rev = spec.get("reverse")
    if rev:
        for _ in range(max(1, int(rev.get("pool", 4)))):
            threading.Thread(target=reverse_worker, args=(rev["pipe"], stop), daemon=True).start()
    with open(spec["ready"], "w", encoding="utf-8") as f:
        f.write(json.dumps({"forward": [s.getsockname()[1] for s in servers]}))
    while True:                                       # ends with the job (TerminateJobObject)
        time.sleep(3600)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
