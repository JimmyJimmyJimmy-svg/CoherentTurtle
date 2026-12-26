"""Model-size stand-in files for tests (GGUF headers followed by many GB of nothing).

  sparse(f)            mark an open file sparse (no effect off Windows)
  truncate(f, size)    sparse(f), then set its length to size; same as f.truncate(size) off Windows

Linux and macOS file systems keep such files sparse by themselves. On Windows two things allocate every byte: NTFS
does unless the file is marked sparse, and Python's truncate()/os.ftruncate() lengthen a file through the C runtime's
_chsize_s, which writes zeros (measured: runs 51917869700 and 51922439265 filled the runner's disk, 10-43 GB per
suite). truncate() here lengthens with SetEndOfFile, which writes nothing.
"""
from __future__ import annotations

import sys


def _handle(f):
    import msvcrt
    return msvcrt.get_osfhandle(f.fileno() if hasattr(f, "fileno") else f)


def sparse(f) -> None:
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes
    if hasattr(f, "flush"):
        f.flush()
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.LPVOID,
                                  wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
    got = wintypes.DWORD(0)
    if not k.DeviceIoControl(_handle(f), 0x000900C4, None, 0, None, 0, ctypes.byref(got), None):   # FSCTL_SET_SPARSE
        raise ctypes.WinError(ctypes.get_last_error())


def truncate(f, size: int) -> None:
    if sys.platform != "win32":
        f.truncate(size)
        return
    import ctypes
    from ctypes import wintypes
    sparse(f)
    pos = f.tell() if hasattr(f, "tell") else None
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.SetFilePointerEx.argtypes = [wintypes.HANDLE, ctypes.c_longlong, ctypes.c_void_p, wintypes.DWORD]
    k.SetEndOfFile.argtypes = [wintypes.HANDLE]
    h = _handle(f)
    if not k.SetFilePointerEx(h, size, None, 0) or not k.SetEndOfFile(h):
        raise ctypes.WinError(ctypes.get_last_error())
    if pos is not None:
        f.seek(pos)
