"""jobkeep.py — keeps one process group (winjobs.py) in existence until its last process has exited. Windows only.

Started by the group's creator with -I -S (nothing of the toolkit is imported; ctypes only). Reads from stdin the two
handle values the creator duplicated into this process: the group's job and its leader process. Holding the job keeps
the group's name (so killpg / getpgid / the slot find it after the leader exits); holding the leader keeps its pid
from being reused while the group exists (POSIX: a group id is never reused while the group has members).
Waits on the job's completion port for "no active process", with a once-a-minute recount as a backstop, then exits.
"""
import ctypes
import sys
from ctypes import wintypes

k = ctypes.WinDLL("kernel32", use_last_error=True)
H = wintypes.HANDLE
k.CreateIoCompletionPort.argtypes = [H, H, ctypes.c_size_t, wintypes.DWORD]
k.CreateIoCompletionPort.restype = H
k.SetInformationJobObject.argtypes = [H, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
k.QueryInformationJobObject.argtypes = [H, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
k.GetQueuedCompletionStatus.argtypes = [H, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(ctypes.c_size_t),
                                        ctypes.POINTER(ctypes.c_void_p), wintypes.DWORD]


class Port(ctypes.Structure):
    _fields_ = [("CompletionKey", ctypes.c_void_p), ("CompletionPort", H)]


def active(job) -> int:
    buf = (ctypes.c_ubyte * 48)()
    if not k.QueryInformationJobObject(job, 1, buf, 48, None):
        return 0                      # cannot read it any more: nothing left to keep
    return int.from_bytes(bytes(buf[40:44]), "little")


def main() -> int:
    try:
        job, leader = (int(x) for x in sys.stdin.readline().split()[:2])
    except ValueError:
        return 2
    port = k.CreateIoCompletionPort(H(-1), None, 0, 1)
    if port:
        k.SetInformationJobObject(job, 7, ctypes.byref(Port(None, port)), ctypes.sizeof(Port))   # may fail if set
    msg, key, ov = wintypes.DWORD(), ctypes.c_size_t(), ctypes.c_void_p()
    while active(job):                # counted after the port is attached: an empty job sends no message
        if port:
            k.GetQueuedCompletionStatus(port, ctypes.byref(msg), ctypes.byref(key), ctypes.byref(ov), 60000)
        else:
            k.Sleep(1000)
    return 0                          # handles close with the process: name and leader pid are released


if __name__ == "__main__":
    sys.exit(main())
