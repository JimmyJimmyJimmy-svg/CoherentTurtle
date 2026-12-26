"""openat() and friends on Windows: names opened, made, removed and renamed relative to an open folder handle.

POSIX code that must not be fooled by a folder swapped for a link walks a tree one component at a time with directory
descriptors (os.open(name, O_DIRECTORY | O_NOFOLLOW, dir_fd=parent)) and then acts on names inside the folder it holds
(open/stat/unlink/rename/mkdir/rmdir with dir_fd, os.listdir(fd)). Python on Windows has no dir_fd at all. Windows'
own call for this is NtCreateFile with OBJECT_ATTRIBUTES.RootDirectory = the held folder handle: the name is looked up
in that folder object, whatever path it now has, exactly like openat. Removing and renaming go through the handle of
the entry itself (NtSetInformationFile), so the entry acted on is the one that was opened.

Names are single relative paths without '..' (NT does not interpret '..'; a POSIX caller that needs it gets EINVAL,
never a different file); '/' separates components as on POSIX. Used by seedling_win.py; nothing here is imported off
Windows.
"""
from __future__ import annotations

import ctypes
import errno
import os
from ctypes import wintypes

_nt = ctypes.WinDLL("ntdll")
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)


class UNICODE_STRING(ctypes.Structure):
    _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT), ("Buffer", ctypes.c_void_p)]


class OBJECT_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Length", wintypes.ULONG), ("RootDirectory", wintypes.HANDLE),
                ("ObjectName", ctypes.POINTER(UNICODE_STRING)), ("Attributes", wintypes.ULONG),
                ("SecurityDescriptor", ctypes.c_void_p), ("SecurityQualityOfService", ctypes.c_void_p)]


class IO_STATUS_BLOCK(ctypes.Structure):
    _fields_ = [("Status", ctypes.c_void_p), ("Information", ctypes.c_size_t)]


_NtCreateFile = _nt.NtCreateFile
_NtCreateFile.argtypes = [ctypes.POINTER(wintypes.HANDLE), wintypes.DWORD, ctypes.POINTER(OBJECT_ATTRIBUTES),
                          ctypes.POINTER(IO_STATUS_BLOCK), ctypes.c_void_p, wintypes.ULONG, wintypes.ULONG,
                          wintypes.ULONG, wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG]
_NtCreateFile.restype = ctypes.c_long
_NtSetInformationFile = _nt.NtSetInformationFile
_NtSetInformationFile.argtypes = [wintypes.HANDLE, ctypes.POINTER(IO_STATUS_BLOCK), ctypes.c_void_p, wintypes.ULONG,
                                  ctypes.c_int]
_NtSetInformationFile.restype = ctypes.c_long
_NtQueryDirectoryFile = _nt.NtQueryDirectoryFile
_NtQueryDirectoryFile.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                  ctypes.POINTER(IO_STATUS_BLOCK), ctypes.c_void_p, wintypes.ULONG, ctypes.c_int,
                                  wintypes.BOOLEAN, ctypes.POINTER(UNICODE_STRING), wintypes.BOOLEAN]
_NtQueryDirectoryFile.restype = ctypes.c_long
_NtQueryInformationFile = _nt.NtQueryInformationFile
_NtQueryInformationFile.argtypes = [wintypes.HANDLE, ctypes.POINTER(IO_STATUS_BLOCK), ctypes.c_void_p, wintypes.ULONG,
                                    ctypes.c_int]
_NtQueryInformationFile.restype = ctypes.c_long
_RtlNtStatusToDosError = _nt.RtlNtStatusToDosError
_RtlNtStatusToDosError.argtypes = [ctypes.c_long]
_RtlNtStatusToDosError.restype = wintypes.ULONG
CloseHandle = _k32.CloseHandle
CloseHandle.argtypes = [wintypes.HANDLE]

OBJ_CASE_INSENSITIVE = 0x40
FILE_OPEN, FILE_CREATE, FILE_OPEN_IF = 1, 2, 3
FILE_DIRECTORY_FILE, FILE_NON_DIRECTORY_FILE = 0x1, 0x40
FILE_SEQUENTIAL_ONLY, FILE_RANDOM_ACCESS = 0x4, 0x800
FILE_SYNCHRONOUS_IO_NONALERT, FILE_DELETE_ON_CLOSE = 0x20, 0x1000
FILE_OPEN_FOR_BACKUP_INTENT, FILE_OPEN_REPARSE_POINT = 0x4000, 0x200000
SYNCHRONIZE, DELETE, READ_CONTROL = 0x100000, 0x10000, 0x20000
FILE_READ_ATTRIBUTES, FILE_LIST_DIRECTORY, FILE_ADD_SUBDIRECTORY = 0x80, 0x1, 0x4
SHARE_ALL = 0x7
STATUS_NO_MORE_FILES = 0x80000006 - (1 << 32)
STATUS_BUFFER_OVERFLOW = 0x80000005 - (1 << 32)
STATUS_INVALID_INFO_CLASS = 0xC0000003 - (1 << 32)
STATUS_INVALID_PARAMETER = 0xC000000D - (1 << 32)
STATUS_NOT_SUPPORTED = 0xC00000BB - (1 << 32)
STATUS_NO_SUCH_FILE = 0xC000000F - (1 << 32)
STATUS_DELETE_PENDING = 0xC0000056 - (1 << 32)
_FileNameInformation, _FileNormalizedNameInformation, _FileAttributeTagInformation = 9, 48, 35
_ATTR_DIRECTORY, _ATTR_REPARSE_POINT, _NAME_SURROGATE = 0x10, 0x400, 0x20000000
_FileRenameInformation, _FileRenameInformationEx = 10, 65
_FileDispositionInformation, _FileDispositionInformationEx = 13, 64
_FileNamesInformation = 12
_RENAME_REPLACE, _RENAME_POSIX, _RENAME_IGNORE_RO = 0x1, 0x2, 0x40
_DISP_DELETE, _DISP_POSIX, _DISP_IGNORE_RO = 0x1, 0x2, 0x10

# Win32 CreateFileW values (as seedling_win passes them) -> NtCreateFile values
_DISP = {1: FILE_CREATE, 3: FILE_OPEN, 4: FILE_OPEN_IF}
_FLAG_MAP = {0x00200000: FILE_OPEN_REPARSE_POINT, 0x02000000: FILE_OPEN_FOR_BACKUP_INTENT,
             0x04000000: FILE_DELETE_ON_CLOSE, 0x08000000: FILE_SEQUENTIAL_ONLY, 0x10000000: FILE_RANDOM_ACCESS}


def _error(status: int, name) -> OSError:
    w = _RtlNtStatusToDosError(status)
    if w == 267:                                          # ERROR_DIRECTORY: a file where a folder was asked for
        return NotADirectoryError(errno.ENOTDIR, "Not a directory", name)
    return OSError(None, ctypes.FormatError(w).strip(), name, w)


def check_name(name) -> str:
    n = os.fsdecode(os.fspath(name))
    if not n or n.startswith(("/", "\\")) or (len(n) > 1 and n[1] == ":"):
        raise OSError(errno.EINVAL, "a name relative to dir_fd is required here", n)
    parts = n.replace("\\", "/").split("/")
    if any(p in ("", ".", "..") or ":" in p or "\x00" in p for p in parts):
        raise OSError(errno.EINVAL, "'.', '..', empty parts and stream names are not used relative to dir_fd", n)
    return "\\".join(parts)


def handle_of(fd: int):
    import msvcrt
    return msvcrt.get_osfhandle(fd)


def _wide(s: str):
    """(buffer, byte length) of s in UTF-16 (a character outside the basic plane takes two units)."""
    b = s.encode("utf-16-le", "surrogatepass")
    return ctypes.create_string_buffer(b + b"\0\0", len(b) + 2), len(b)


def true_name(h) -> str | None:
    """The opened entry's path on its volume with its real case and long names (8.3 short names expanded), or None
    where the file system cannot say (FileNameInformation would echo the name as opened, 8.3 included: not used)."""
    buf = ctypes.create_string_buffer(64 * 1024)
    iosb = IO_STATUS_BLOCK()
    if _NtQueryInformationFile(h, ctypes.byref(iosb), buf, len(buf), _FileNormalizedNameInformation) >= 0:
        n = ctypes.c_ulong.from_buffer(buf, 0).value
        return buf.raw[4:4 + n].decode("utf-16-le", "surrogatepass")
    return None


def attr_tag(h) -> tuple[int, int] | None:
    """(file attributes, reparse tag) of a handle."""
    class _T(ctypes.Structure):
        _fields_ = [("FileAttributes", wintypes.ULONG), ("ReparseTag", wintypes.ULONG)]
    t = _T()
    iosb = IO_STATUS_BLOCK()
    if _NtQueryInformationFile(h, ctypes.byref(iosb), ctypes.byref(t), ctypes.sizeof(t),
                               _FileAttributeTagInformation) < 0:
        return None
    return t.FileAttributes, t.ReparseTag


def nt_open(root, name, access: int, disposition: int, attrs: int = 0, options: int = 0, sd=None,
            share: int = SHARE_ALL):
    """A new handle for `name` inside the folder handle `root` (NtCreateFile values). Raises OSError.

    An 8.3 short name never stands for a long one (see _same_names): ENOENT."""
    rel = check_name(name)
    buf, nb = _wide(rel)
    us = UNICODE_STRING(nb, nb + 2, ctypes.cast(buf, ctypes.c_void_p))
    oa = OBJECT_ATTRIBUTES(ctypes.sizeof(OBJECT_ATTRIBUTES), root, ctypes.pointer(us), OBJ_CASE_INSENSITIVE,
                           sd, None)
    iosb = IO_STATUS_BLOCK()
    h = wintypes.HANDLE()
    st = _NtCreateFile(ctypes.byref(h), access | SYNCHRONIZE, ctypes.byref(oa), ctypes.byref(iosb), None, attrs,
                       share, disposition, options | FILE_SYNCHRONOUS_IO_NONALERT, None, 0)
    if st < 0:
        raise _error(st, os.fsdecode(os.fspath(name)))
    same = _same_names(h.value, rel)
    if same is None:
        # no normalized names on this volume (some network/FAT volumes): generated 8.3 aliases always hold '~', so a
        # name without one cannot be an alias of a differently named entry; a name with one is refused (fails closed;
        # a folder query on the held handle would fix its search pattern for later listings)
        same = "~" not in rel
    if not same:
        ok = False
        if not options & FILE_OPEN_REPARSE_POINT:
            # followed: a link as the last part legitimately ends at a differently named target; the entry itself
            # must still carry the asked-for name
            try:
                e = nt_open(root, name, FILE_READ_ATTRIBUTES, FILE_OPEN, 0,
                            FILE_OPEN_REPARSE_POINT | FILE_OPEN_FOR_BACKUP_INTENT)
            except OSError:
                e = None
            if e is not None:
                at = attr_tag(e)
                CloseHandle(e)
                ok = bool(at and at[0] & _ATTR_REPARSE_POINT)
        if not ok:
            CloseHandle(h.value)
            raise FileNotFoundError(errno.ENOENT, "No such file or directory (8.3 short names are not used)",
                                    os.fsdecode(os.fspath(name)))
    return h.value


def _same_names(h, rel: str) -> bool:
    """The opened entry's real path ends with the asked-for parts, compared without case (the volume ignores case,
    as default macOS volumes do) but never accepting an 8.3 short name for a long one (NODE_M~1 for node_modules,
    GIT~1 for .git), which would slip past callers' name filters."""
    want = rel.split("\\")
    real = true_name(h)
    if real is not None:
        return [c.casefold() for c in real.split("\\")[-len(want):]] == [c.casefold() for c in want]
    return None                                          # the caller decides from the folder listing


_GetLongPathNameW = _k32.GetLongPathNameW
_GetLongPathNameW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
_GetLongPathNameW.restype = wintypes.DWORD


def long_path(p: str) -> str:
    """p with 8.3 short names expanded (the longest existing prefix; the rest unchanged). Links are not resolved."""
    head, tail = p, []
    while True:
        buf = ctypes.create_unicode_buffer(32768)
        n = _GetLongPathNameW(head, buf, len(buf))
        if 0 < n < len(buf):
            return os.path.join(buf.value, *reversed(tail)) if tail else buf.value
        parent, last = os.path.split(head)
        if not last or parent == head:
            return p
        tail.append(last)
        head = parent


def open_win32(root, name, access: int, win32_disposition: int, attrs: int, win32_flags: int, sd=None,
               directory: bool = False):
    """nt_open with the CreateFileW values seedling_win's open uses (CreateFileW always adds FILE_READ_ATTRIBUTES;
    the open's own checks read attributes, so it is added here too)."""
    access |= FILE_READ_ATTRIBUTES
    opts = FILE_DIRECTORY_FILE if directory else 0
    for w, n in _FLAG_MAP.items():
        if win32_flags & w:
            opts |= n
    if opts & FILE_DELETE_ON_CLOSE:
        access |= DELETE
    return nt_open(root, name, access, _DISP[win32_disposition], attrs, opts, sd)


def mkdir_at(root, name, sd=None) -> None:
    h = nt_open(root, name, FILE_LIST_DIRECTORY | FILE_READ_ATTRIBUTES, FILE_CREATE, 0x10,
                FILE_DIRECTORY_FILE | FILE_OPEN_REPARSE_POINT, sd)
    CloseHandle(h)


def open_entry(root, name, access: int, follow: bool, kind: str | None = None):
    """The entry itself (a link is the link unless follow): kind 'dir' / 'file' / None."""
    opts = FILE_OPEN_FOR_BACKUP_INTENT | (0 if follow else FILE_OPEN_REPARSE_POINT)
    if kind == "dir":
        opts |= FILE_DIRECTORY_FILE
    elif kind == "file":
        opts |= FILE_NON_DIRECTORY_FILE
    return nt_open(root, name, access, FILE_OPEN, 0, opts)


def _set(h, cls: int, buf) -> int:
    iosb = IO_STATUS_BLOCK()
    return _NtSetInformationFile(h, ctypes.byref(iosb), ctypes.addressof(buf), ctypes.sizeof(buf), cls)


def remove_at(root, name, directory: bool) -> None:
    """unlink / rmdir: POSIX semantics (the name goes now even if someone has the file open; read-only ignored).
    unlink removes a link of any kind (also one to a folder, or a junction), never a real folder (EISDIR)."""
    h = open_entry(root, name, DELETE | FILE_READ_ATTRIBUTES, follow=False, kind="dir" if directory else None)
    try:
        if not directory:
            at = attr_tag(h)
            if at is None:
                raise OSError(errno.EIO, "could not read what the entry is", os.fsdecode(os.fspath(name)))
            link = at[0] & _ATTR_REPARSE_POINT and at[1] & _NAME_SURROGATE
            if at[0] & _ATTR_DIRECTORY and not link:
                raise IsADirectoryError(errno.EISDIR, "Is a directory", os.fsdecode(os.fspath(name)))
        st = _set(h, _FileDispositionInformationEx, wintypes.ULONG(_DISP_DELETE | _DISP_POSIX | _DISP_IGNORE_RO))
        if st in (STATUS_INVALID_INFO_CLASS, STATUS_INVALID_PARAMETER, STATUS_NOT_SUPPORTED):
            st = _set(h, _FileDispositionInformation, wintypes.BOOLEAN(True))       # FAT, older systems
        if st < 0:
            raise _error(st, os.fsdecode(os.fspath(name)))
    finally:
        CloseHandle(h)


def _rename_handle(h, root, target: str, name_for_errors) -> None:
    b = target.encode("utf-16-le", "surrogatepass")          # length in UTF-16 units, not characters

    class _RENAME(ctypes.Structure):
        _fields_ = [("Flags", wintypes.ULONG), ("RootDirectory", wintypes.HANDLE),
                    ("FileNameLength", wintypes.ULONG), ("FileName", ctypes.c_ubyte * (len(b) + 2))]

    # raw bytes (a c_char field would stop at the first NUL, and UTF-16 of ASCII is half NULs: run 51936081600)
    info = _RENAME(_RENAME_REPLACE | _RENAME_POSIX | _RENAME_IGNORE_RO, root, len(b),
                   (ctypes.c_ubyte * (len(b) + 2)).from_buffer_copy(b + b"\0\0"))
    st = _set(h, _FileRenameInformationEx, info)
    if st in (STATUS_INVALID_INFO_CLASS, STATUS_INVALID_PARAMETER, STATUS_NOT_SUPPORTED):
        info.Flags = 1                                     # ReplaceIfExists (BOOLEAN in the first byte)
        st = _set(h, _FileRenameInformation, info)
    if st < 0:
        raise _error(st, name_for_errors)


def rename_at(src_root, src, dst_root, dst) -> None:
    """os.rename / os.replace with both dir fds: replaces an existing dst (POSIX rename); the entry moved is the one
    opened (a link is moved, never followed)."""
    target = check_name(dst)
    try:                                                 # an existing target must carry that very name: renaming
        CloseHandle(open_entry(dst_root, dst, FILE_READ_ATTRIBUTES, follow=False))   # onto an 8.3 alias would
    except OSError as e:                                                               # replace the long-named entry
        if isinstance(e, FileNotFoundError) and "8.3" in str(e):
            raise
    h = open_entry(src_root, src, DELETE | FILE_READ_ATTRIBUTES, follow=False)
    try:
        _rename_handle(h, dst_root, target, os.fsdecode(os.fspath(src)))
    finally:
        CloseHandle(h)


def nt_path(p) -> str:
    """An absolute NT path (\\??\\C:\\x, \\??\\UNC\\server\\share\\x) for a Win32 path."""
    a = os.path.abspath(os.fsdecode(os.fspath(p)))
    if a.startswith("\\\\?\\") or a.startswith("\\\\.\\"):
        return "\\??\\" + a[4:]
    if a.startswith("\\\\"):
        return "\\??\\UNC\\" + a[2:]
    return "\\??\\" + a


_CreateFileW = _k32.CreateFileW
_CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                         wintypes.DWORD, wintypes.HANDLE]
_CreateFileW.restype = wintypes.HANDLE
_INVALID = wintypes.HANDLE(-1).value


def rename_path(src, dst) -> None:
    """POSIX rename(2) by path: dst is replaced even while someone has it open (with delete sharing), the entry
    moved is src itself (a link is moved, not followed). File systems without the POSIX form use the classic
    replace (an open dst then refuses, as Python's own os.replace does). Raises OSError."""
    s = os.fsdecode(os.fspath(src))
    h = _CreateFileW(s, DELETE | SYNCHRONIZE | FILE_READ_ATTRIBUTES, SHARE_ALL, None, 3, 0x02000000 | 0x00200000,
                     None)
    if h == _INVALID or h is None:
        e = ctypes.get_last_error()
        raise OSError(None, ctypes.FormatError(e).strip(), s, e, os.fsdecode(os.fspath(dst)))
    try:
        _rename_handle(h, None, nt_path(dst), s)
    finally:
        CloseHandle(h)


_GetFinalPathNameByHandleW = _k32.GetFinalPathNameByHandleW
_GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
_GetFinalPathNameByHandleW.restype = wintypes.DWORD


def final_path(h) -> str | None:
    buf = ctypes.create_unicode_buffer(32768)
    n = _GetFinalPathNameByHandleW(h, buf, len(buf), 0)
    return buf.value if 0 < n < len(buf) else None


def listdir_handle(h) -> list[str]:
    """Names in the folder handle (not '.' or '..'), read from the handle itself, never through its path."""
    out: list[str] = []
    buf = ctypes.create_string_buffer(64 * 1024)
    restart = True
    while True:
        iosb = IO_STATUS_BLOCK()
        st = _NtQueryDirectoryFile(h, None, None, None, ctypes.byref(iosb), buf, len(buf), _FileNamesInformation,
                                   False, None, restart)
        first, restart = restart, False
        if st == STATUS_NO_MORE_FILES or (first and st in (STATUS_NO_SUCH_FILE, STATUS_DELETE_PENDING)):
            return out                                     # empty root of a FAT volume, or a folder deleted while held
        if st < 0:
            raise _error(st, None)
        off = 0
        while True:
            nxt = ctypes.c_ulong.from_buffer(buf, off).value
            ln = ctypes.c_ulong.from_buffer(buf, off + 8).value
            name = ctypes.wstring_at(ctypes.addressof(buf) + off + 12, ln // 2)
            if name not in (".", ".."):
                out.append(name)
            if not nxt:
                break
            off += nxt
