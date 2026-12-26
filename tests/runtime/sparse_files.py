"""sparse(f): mark an open file sparse before a test truncates it up to a model's size (GGUF stand-ins of many GB).

Linux and macOS file systems make such files sparse by themselves (no disk used); NTFS allocates every byte unless the
file is marked sparse first (Windows CI ran out of disk without this). No effect off Windows.
"""
from __future__ import annotations

import sys


def sparse(f) -> None:
    if sys.platform != "win32":
        return
    import ctypes
    import msvcrt
    from ctypes import wintypes
    f.flush() if hasattr(f, "flush") else None
    h = msvcrt.get_osfhandle(f.fileno() if hasattr(f, "fileno") else f)
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.LPVOID,
                                  wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
    got = wintypes.DWORD(0)
    if not k.DeviceIoControl(h, 0x000900C4, None, 0, None, 0, ctypes.byref(got), None):   # FSCTL_SET_SPARSE
        raise ctypes.WinError(ctypes.get_last_error())
