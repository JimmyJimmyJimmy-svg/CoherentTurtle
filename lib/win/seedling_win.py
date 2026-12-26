"""Windows stand-ins the toolkit's pinned Python loads at start (seedling-win.pth), so call sites stay the same on every OS.

os.O_NOFOLLOW: Windows has no such flag, and the toolkit opens shared, received and task-written files with it so a
link planted by a task or a peer is never followed. Without this module `getattr(os, "O_NOFOLLOW", 0)` would be 0 on
Windows and the protection would silently vanish. Here os.O_NOFOLLOW is a private bit that os.open honours like POSIX:
the last path component is opened itself (CreateFileW with FILE_FLAG_OPEN_REPARSE_POINT) and, if it is a reparse point
(symbolic link, junction, mount point, any other), the open fails with ELOOP before anything is truncated. Earlier path components are followed, as with O_NOFOLLOW on POSIX.

Binary by default: Python's os.open on Windows returns text-mode descriptors (the C runtime's default), so os.write
turns "\n" into "\r\n" and os.read drops "\r" and stops at Ctrl-Z. The toolkit is written for POSIX, where descriptors
are bytes; measured on windows-latest (run 51915918060). So every os.open here adds O_BINARY unless O_TEXT is asked for.
Otherwise opens without O_NOFOLLOW go to Python's own os.open.
"""
from __future__ import annotations

import ctypes
import errno
import msvcrt
import os
import stat
from ctypes import wintypes

_NOFOLLOW = 0x10000000          # unused by the C runtime's _O_* flags (highest of those is _O_OBTAIN_DIR 0x2000)

if not hasattr(os, "O_NOFOLLOW"):
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _CreateFileW = _k32.CreateFileW
    _CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                             wintypes.DWORD, wintypes.HANDLE]
    _CreateFileW.restype = wintypes.HANDLE
    _CloseHandle = _k32.CloseHandle
    _CloseHandle.argtypes = [wintypes.HANDLE]

    class _ATTR_TAG(ctypes.Structure):
        _fields_ = [("FileAttributes", wintypes.DWORD), ("ReparseTag", wintypes.DWORD)]

    _GetInfo = _k32.GetFileInformationByHandleEx
    _GetInfo.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    _GetInfo.restype = wintypes.BOOL

    _GENERIC_READ, _GENERIC_WRITE = 0x80000000, 0x40000000
    _SHARE_ALL = 0x1 | 0x2 | 0x4
    _CREATE_NEW, _CREATE_ALWAYS, _OPEN_EXISTING, _OPEN_ALWAYS, _TRUNCATE_EXISTING = 1, 2, 3, 4, 5
    _FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
    _FILE_FLAG_BACKUP_SEMANTICS = 0x02000000      # lets a directory be opened (and then refused below)
    _FILE_ATTRIBUTE_NORMAL, _FILE_ATTRIBUTE_READONLY = 0x80, 0x1
    _FILE_ATTRIBUTE_DIRECTORY, _FILE_ATTRIBUTE_REPARSE_POINT = 0x10, 0x400
    _FileAttributeTagInfo = 9
    _INVALID = wintypes.HANDLE(-1).value
    _orig_open = os.open

    _TEXT = getattr(os, "O_TEXT", 0x4000)
    _BINARY = getattr(os, "O_BINARY", 0x8000)

    def _open(path, flags, mode=0o777, *, dir_fd=None):
        if not flags & _TEXT:
            flags |= _BINARY
        if not flags & _NOFOLLOW:
            return _orig_open(path, flags, mode, dir_fd=dir_fd)
        if dir_fd is not None:
            raise NotImplementedError("dir_fd unavailable on this platform")
        flags &= ~_NOFOLLOW
        acc = flags & (os.O_RDONLY | os.O_WRONLY | os.O_RDWR)
        access = {os.O_RDONLY: _GENERIC_READ, os.O_WRONLY: _GENERIC_WRITE,
                  os.O_RDWR: _GENERIC_READ | _GENERIC_WRITE}.get(acc, _GENERIC_READ)
        c, x, t = flags & os.O_CREAT, flags & os.O_EXCL, flags & os.O_TRUNC
        if c and x:
            disp = _CREATE_NEW
        elif c and t:
            disp = _OPEN_ALWAYS          # truncated below, only after the reparse check (CREATE_ALWAYS would act first)
        elif c:
            disp = _OPEN_ALWAYS
        elif t:
            disp = _OPEN_EXISTING        # same: truncate after the check
        else:
            disp = _OPEN_EXISTING
        attrs = _FILE_ATTRIBUTE_NORMAL
        if c and not (mode & stat.S_IWRITE):
            attrs = _FILE_ATTRIBUTE_READONLY
        p = os.fspath(path)
        if isinstance(p, bytes):
            p = os.fsdecode(p)
        h = _CreateFileW(p, access, _SHARE_ALL, None, disp,
                         attrs | _FILE_FLAG_OPEN_REPARSE_POINT | _FILE_FLAG_BACKUP_SEMANTICS, None)
        if h == _INVALID or h is None:
            e = ctypes.get_last_error()
            if e == 5 and os.path.isdir(p):           # ERROR_ACCESS_DENIED on a folder: POSIX says EISDIR
                raise IsADirectoryError(errno.EISDIR, "Is a directory", p)
            raise OSError(None, ctypes.FormatError(e).strip(), p, e)
        # (a file this call created cannot be a reparse point: OPEN_REPARSE_POINT opens an existing link itself)
        info = _ATTR_TAG()
        if not _GetInfo(h, _FileAttributeTagInfo, ctypes.byref(info), ctypes.sizeof(info)):
            e = ctypes.get_last_error()
            _CloseHandle(h)
            raise OSError(None, ctypes.FormatError(e).strip(), p, e)
        if info.FileAttributes & _FILE_ATTRIBUTE_REPARSE_POINT:
            _CloseHandle(h)
            raise OSError(errno.ELOOP, "Too many levels of symbolic links", p)
        if info.FileAttributes & _FILE_ATTRIBUTE_DIRECTORY:
            _CloseHandle(h)
            if acc != os.O_RDONLY:
                raise IsADirectoryError(errno.EISDIR, "Is a directory", p)
            raise PermissionError(errno.EACCES, "Permission denied", p)   # what os.open does on a folder here
        crt = flags & (os.O_RDONLY | os.O_WRONLY | os.O_RDWR | os.O_APPEND | _TEXT)
        fd = msvcrt.open_osfhandle(h, crt)
        msvcrt.setmode(fd, _TEXT if flags & _TEXT else _BINARY)
        if t and acc != os.O_RDONLY:
            os.ftruncate(fd, 0)
        return fd

    os.O_NOFOLLOW = _NOFOLLOW
    os.open = _open
