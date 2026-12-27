"""Windows stand-ins the toolkit's pinned Python loads at start (seedling-win.pth), so call sites stay the same on every OS.

1. Binary descriptors. Python's os.open on Windows returns text-mode descriptors (the C runtime's default): os.write
   turns "\\n" into "\\r\\n", os.read drops "\\r" and stops at Ctrl-Z. The toolkit is written for POSIX, where descriptors
   are bytes (measured on windows-latest, run 51915918060). Every os.open adds O_BINARY unless O_TEXT is asked for.

2. os.O_NOFOLLOW. Windows has no such flag; the toolkit opens shared, received and task-written files with it so a
   link planted by a task or a peer is never followed. Without this module `getattr(os, "O_NOFOLLOW", 0)` is 0 on
   Windows and the protection silently vanishes. Here it is a private bit that os.open honours like POSIX: the last
   path component is opened itself (FILE_FLAG_OPEN_REPARSE_POINT); a link (a name-surrogate reparse point: symbolic
   link, junction, WSL link) fails with ELOOP before anything is truncated. Other reparse points (OneDrive files,
   deduplicated files) are not links: they are opened again normally and accepted only if the second open is the same
   file (volume serial + file index), so a link swapped in between is still refused. Only disk files are accepted
   (a device name such as CON or COM1 fails with ENXIO). Earlier path components are followed, as on POSIX.

3. Atomic append. POSIX O_APPEND writes land at the end atomically across processes; the C runtime only seeks to the
   end before each write, so two processes appending to one log can overwrite each other. Every os.open with O_APPEND
   (without O_TRUNC) is opened with append-only data access (FILE_APPEND_DATA without FILE_WRITE_DATA), which Windows
   makes atomic. FILE_READ_DATA is kept so locks (LockFileEx) still work on such descriptors.

4. os.kill(pid, 0). POSIX code probes "is this process alive" with signal 0. On Windows signal 0 is CTRL_C_EVENT, so
   Python sends a real Ctrl-C to the console group (measured: run 51920646421, the test runner itself was interrupted).
   Here signal 0 is the existence check POSIX means: ProcessLookupError if there is no such live process,
   PermissionError if it exists but may not be queried, else nothing. Every other signal keeps Python's behaviour.

5. Process groups. The toolkit starts sessions, engines and servers in a new session (Popen start_new_session=True or
   process_group=0) and ends the whole tree with os.killpg. Windows ignores start_new_session and has no killpg,
   getpgid or setsid. Here such a Popen child is created suspended, put in its own group (winjobs.py: a named Job
   Object that everything it starts joins too), then resumed, so nothing it runs is ever outside the group; if the group
   cannot be made the child is ended and the Popen raises. Like setsid it leaves the caller's groups (where breakaway
   is allowed, winjobs.breakaway_ok) and gets no share of the caller's console (CREATE_NO_WINDOW: output still goes to
   any redirected handle; with none, it is not shown). process_group=N joins group N. os.killpg ends a group
   (TerminateJobObject; there is no catchable SIGTERM on Windows), os.getpgid gives the innermost group (-1 for a process in
   none; killpg refuses -1 and any pid that leads no group; unlike POSIX, getpgid of a leader that has exited while
   its group still runs answers its own pid, so "leads a group -> killpg" still ends the rest of the group), os.setsid makes the calling process lead a new group, os.getpgrp = os.getpgid(0).

6. Signal names. Windows' signal module has no SIGKILL or SIGHUP; the toolkit names both (21 + 1 sites). SIGKILL is 9
   (os.kill / os.killpg end the process or group, exit code 9); SIGHUP is SIGBREAK (Ctrl-Break and closing the
   console arrive as it: the nearest thing to a hangup), so signal.signal(SIGHUP, h) installs a real handler.
   Popen.send_signal(SIGKILL or SIGHUP) ends the child (Popen.kill), as those signals' default action does on POSIX;
   Python's own send_signal raises ValueError for them.

7. os.O_NONBLOCK = 0. The toolkit adds it when opening files a task or peer could have replaced with a FIFO, so the
   read never blocks. A FIFO cannot exist in a Windows folder (named pipes live only in Windows' pipe namespace), so the flag
   has nothing to do there; without the name, router.py fails at import-free call time (AttributeError).

8. Private files and folders (winacl.py). os.open(..., O_CREAT, mode) with no group/other bits creates the file with
   an owner-only access list in the same CreateFileW call (never wider, even for a moment); os.mkdir with such a mode
   is Python's own private 0o700 folder; os.chmod sets or lifts the list; os.stat / lstat / fstat report 0o600 / 0o700
   for objects only their owner (with SYSTEM and Administrators, POSIX root) can use. Without this, every key and
   state file of the toolkit is readable by whoever the folder lets in, and every privacy check fails.

9. dir_fd (winat.py). Python has no dir_fd on Windows; the toolkit walks trees a task could tamper with one folder at a
   time (open with O_DIRECTORY | O_NOFOLLOW relative to the folder it holds) and acts on names inside it. Here a folder
   opens as a descriptor (POSIX open(dir, O_RDONLY)); os.open / mkdir / stat / lstat / unlink / remove / rmdir /
   rename / replace take dir_fd and resolve the name inside that folder object (NtCreateFile RootDirectory), and
   os.listdir(fd) reads the held folder. os.O_DIRECTORY is a private bit: opening a file with it is ENOTDIR.
   unlink/rename use POSIX semantics (the name goes or is replaced even while the file is open elsewhere). Names
   relative to dir_fd may not contain '..' (EINVAL; NT does not interpret it), and an 8.3 short name (NODE_M~1,
   GIT~1) never opens the long-named entry (ENOENT), so callers' name filters cannot be bypassed that way; case is
   ignored, as on default macOS volumes (filters compare case-folded: runtime.py).
   lstat relative to dir_fd reports a junction as a folder, as Python's own os.lstat does.

10. Delete and rename while open (POSIX). Windows refuses to delete or replace a file another handle has open
   unless that handle shares delete; Python's open() and os.open never share it, so a log being read, a lock file held
   (mesh leave, run 51932405075 WinError 32) or a state file a reader has open could not be removed or atomically
   replaced. Here every os.open (and so open(), io.open, Path.open through an opener) shares read, write and delete,
   and os.rename / os.replace by path use the POSIX rename (an existing target is replaced, even while open; the entry
   moved is the link itself, never its target). os.rename therefore replaces an existing file like POSIX (Python's
   Windows os.rename refuses with FileExistsError).

11. os.waitpid / os.WNOHANG. POSIX callers pass a process id; Python's Windows waitpid takes a process handle and
   ignores WNOHANG (it would block, or wait on whatever handle has that number). Here waitpid takes a pid, honours
   WNOHANG ((0, 0) while it runs), answers only for children of this process (ECHILD otherwise: a reused pid
   belongs to someone else) and returns (pid, exit code << 8) as Python's Windows waitpid does.

12. os.readlink returns an absolute target as written (D:\\x), not as Windows stores it (\\\\?\\D:\\x).

13. os.pwrite / os.pread. Windows' Python has neither; the mesh writes each received piece of a shared item at its own
   offset (core/mesh/share.py; W7 run 52093088816: items stayed "fetching"). Here they write/read at the offset and put
   the descriptor's position back, as POSIX does (not atomic against another thread using the same descriptor; the
   toolkit opens a descriptor per write).

Flags this module does not know are refused (EINVAL) rather than dropped. Every os.open goes through CreateFileW
here (item 10). Limits: O_TRUNC is a separate step after the checks
(not atomic with the open). os.chmod with dir_fd and os.rename with only one of src_dir_fd / dst_dir_fd raise
NotImplementedError (fail closed).
"""
from __future__ import annotations

import ctypes
import errno
import msvcrt
import os
import stat
import sys
from ctypes import wintypes

if os.name == "nt":
    import winacl
    import winat

_NOFOLLOW = 0x10000000          # unused by the C runtime's _O_* flags (highest of those is _O_OBTAIN_DIR 0x2000)
_DIRECTORY = 0x20000000         # os.O_DIRECTORY here (item 9); also unused by the C runtime

if not hasattr(os, "O_NOFOLLOW"):
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _CreateFileW = _k32.CreateFileW
    _CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                             wintypes.DWORD, wintypes.HANDLE]
    _CreateFileW.restype = wintypes.HANDLE
    _CloseHandle = _k32.CloseHandle
    _CloseHandle.argtypes = [wintypes.HANDLE]
    _GetFileType = _k32.GetFileType
    _GetFileType.argtypes = [wintypes.HANDLE]
    _GetFileType.restype = wintypes.DWORD

    class _ATTR_TAG(ctypes.Structure):
        _fields_ = [("FileAttributes", wintypes.DWORD), ("ReparseTag", wintypes.DWORD)]

    class _BHFI(ctypes.Structure):
        _fields_ = [("dwFileAttributes", wintypes.DWORD), ("ftCreationTime", wintypes.FILETIME),
                    ("ftLastAccessTime", wintypes.FILETIME), ("ftLastWriteTime", wintypes.FILETIME),
                    ("dwVolumeSerialNumber", wintypes.DWORD), ("nFileSizeHigh", wintypes.DWORD),
                    ("nFileSizeLow", wintypes.DWORD), ("nNumberOfLinks", wintypes.DWORD),
                    ("nFileIndexHigh", wintypes.DWORD), ("nFileIndexLow", wintypes.DWORD)]

    _GetInfoEx = _k32.GetFileInformationByHandleEx
    _GetInfoEx.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    _GetInfoEx.restype = wintypes.BOOL
    _GetInfo = _k32.GetFileInformationByHandle
    _GetInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(_BHFI)]
    _GetInfo.restype = wintypes.BOOL

    _GENERIC_READ, _GENERIC_WRITE = 0x80000000, 0x40000000
    _FILE_READ_DATA, _FILE_APPEND_DATA = 0x1, 0x4
    _FILE_READ_EA, _FILE_WRITE_EA = 0x8, 0x10
    _FILE_READ_ATTRIBUTES, _FILE_WRITE_ATTRIBUTES = 0x80, 0x100
    _READ_CONTROL, _SYNCHRONIZE, _DELETE = 0x20000, 0x100000, 0x10000
    _SHARE_ALL = 0x1 | 0x2 | 0x4
    _CREATE_NEW, _OPEN_EXISTING, _OPEN_ALWAYS = 1, 3, 4
    _FLAG_OPEN_REPARSE_POINT, _FLAG_BACKUP_SEMANTICS = 0x00200000, 0x02000000
    _FLAG_DELETE_ON_CLOSE, _FLAG_SEQUENTIAL_SCAN, _FLAG_RANDOM_ACCESS = 0x04000000, 0x08000000, 0x10000000
    _ATTR_NORMAL, _ATTR_READONLY, _ATTR_TEMPORARY = 0x80, 0x1, 0x100
    _ATTR_DIRECTORY, _ATTR_REPARSE_POINT = 0x10, 0x400
    _TAG_SYMLINK = 0xA000000C
    _NAME_SURROGATE = 0x20000000                 # IsReparseTagNameSurrogate: symlink, junction, WSL link
    _FileAttributeTagInfo = 9
    _FILE_TYPE_DISK = 1
    _INVALID = wintypes.HANDLE(-1).value
    _orig_open = os.open

    _TEXT = getattr(os, "O_TEXT", 0x4000)
    _BINARY = getattr(os, "O_BINARY", 0x8000)
    _ACC = os.O_RDONLY | os.O_WRONLY | os.O_RDWR
    _KNOWN = (_ACC | os.O_APPEND | os.O_CREAT | os.O_EXCL | os.O_TRUNC | _TEXT | _BINARY | _NOFOLLOW | _DIRECTORY
              | getattr(os, "O_NOINHERIT", 0) | getattr(os, "O_TEMPORARY", 0) | getattr(os, "O_SHORT_LIVED", 0)
              | getattr(os, "O_SEQUENTIAL", 0) | getattr(os, "O_RANDOM", 0))

    def _err(p: str, e: int) -> OSError:
        return OSError(None, ctypes.FormatError(e).strip(), p, e)

    def _identity(h):
        i = _BHFI()
        if not _GetInfo(h, ctypes.byref(i)):
            return None
        return i.dwVolumeSerialNumber, i.nFileIndexHigh, i.nFileIndexLow

    def _win_open(path, flags: int, mode: int, private: bool = False, root=None) -> int:
        nofollow = bool(flags & _NOFOLLOW)
        if flags & ~_KNOWN:
            raise OSError(errno.EINVAL, f"open flags 0x{flags & ~_KNOWN:x} are not supported here", path)
        acc = flags & _ACC
        c, x, t, ap = flags & os.O_CREAT, flags & os.O_EXCL, flags & os.O_TRUNC, flags & os.O_APPEND
        if ap and not t and acc != os.O_RDONLY:
            # append-only data access: Windows writes every WriteFile at the end atomically
            access = (_FILE_APPEND_DATA | _FILE_READ_DATA | _FILE_READ_ATTRIBUTES | _FILE_WRITE_ATTRIBUTES
                      | _FILE_READ_EA | _FILE_WRITE_EA | _READ_CONTROL | _SYNCHRONIZE)
        else:
            access = {os.O_RDONLY: _GENERIC_READ, os.O_WRONLY: _GENERIC_WRITE,
                      os.O_RDWR: _GENERIC_READ | _GENERIC_WRITE}.get(acc, _GENERIC_READ)
        disp = _CREATE_NEW if (c and x) else (_OPEN_ALWAYS if c else _OPEN_EXISTING)   # truncate after the checks
        attrs = _ATTR_READONLY if (c and not (mode & stat.S_IWRITE)) else _ATTR_NORMAL
        fl = _FLAG_BACKUP_SEMANTICS
        if nofollow:
            fl |= _FLAG_OPEN_REPARSE_POINT
        if flags & getattr(os, "O_TEMPORARY", 0):
            fl |= _FLAG_DELETE_ON_CLOSE
            access |= _DELETE
        if flags & getattr(os, "O_SHORT_LIVED", 0):
            attrs = (attrs & ~_ATTR_NORMAL) | _ATTR_TEMPORARY
        if flags & getattr(os, "O_SEQUENTIAL", 0):
            fl |= _FLAG_SEQUENTIAL_SCAN
        if flags & getattr(os, "O_RANDOM", 0):
            fl |= _FLAG_RANDOM_ACCESS
        p = os.fspath(path)
        if isinstance(p, bytes):
            p = os.fsdecode(p)

        def create(extra: int):
            if root is not None:                          # item 9: relative to an open folder (openat)
                return winat.open_win32(root, p, access, disp, attrs, extra,
                                        winacl.private_sd(False) if private else None, bool(flags & _DIRECTORY))
            sa = ctypes.byref(winacl.private_file_attributes()) if private else None   # list set as it is created
            hh = _CreateFileW(p, access, _SHARE_ALL, sa, disp, attrs | extra, None)
            if hh == _INVALID or hh is None:
                e = ctypes.get_last_error()
                if e == 5 and os.path.isdir(p):           # ERROR_ACCESS_DENIED on a folder: POSIX says EISDIR
                    raise IsADirectoryError(errno.EISDIR, "Is a directory", p)
                raise _err(p, e)
            return hh

        h = create(fl)
        fd = None
        try:
            info = _ATTR_TAG()
            if _GetFileType(h) != _FILE_TYPE_DISK:
                if nofollow or flags & _DIRECTORY:       # a protected open accepts only files on disk
                    raise OSError(errno.ENXIO, "Not a file on disk (device or pipe name)", p)
                t = 0                                    # NUL, CON, pipes: opened as Python's os.open does
            elif not _GetInfoEx(h, _FileAttributeTagInfo, ctypes.byref(info), ctypes.sizeof(info)):
                raise _err(p, ctypes.get_last_error())
            if nofollow and info.FileAttributes & _ATTR_REPARSE_POINT:
                if info.ReparseTag & _NAME_SURROGATE:
                    raise OSError(errno.ELOOP, "Too many levels of symbolic links", p)
                # not a link (OneDrive placeholder, deduplicated file): open it normally, keep it only if it is the
                # same file the first open saw (a link swapped in between would make it another file)
                first = _identity(h)
                h2 = create(fl & ~_FLAG_OPEN_REPARSE_POINT)
                if first is None or _identity(h2) != first:
                    _CloseHandle(h2)
                    raise OSError(errno.ELOOP, "The file changed while it was opened", p)
                _CloseHandle(h)
                h = h2
            if info.FileAttributes & _ATTR_DIRECTORY:
                if acc != os.O_RDONLY or c:
                    raise IsADirectoryError(errno.EISDIR, "Is a directory", p)
                # a folder descriptor (POSIX open(dir, O_RDONLY)): usable as dir_fd, by os.listdir and os.fstat
            elif flags & _DIRECTORY:
                raise NotADirectoryError(errno.ENOTDIR, "Not a directory", p)
            fd = msvcrt.open_osfhandle(h, flags & (_ACC | os.O_APPEND | _TEXT))
            h = None                                     # owned by fd from here
            msvcrt.setmode(fd, _TEXT if flags & _TEXT else _BINARY)
            if t and acc != os.O_RDONLY:
                os.ftruncate(fd, 0)
            return fd
        except BaseException:
            if fd is not None:
                os.close(fd)
            elif h is not None:
                _CloseHandle(h)
            raise

    def _open(path, flags, mode=0o777, *, dir_fd=None):
        if not flags & _TEXT:
            flags |= _BINARY
        private = bool(flags & os.O_CREAT) and winacl.is_private_mode(mode)
        if dir_fd is not None:
            return _win_open(path, flags, mode, private, winat.handle_of(dir_fd))
        return _win_open(path, flags, mode, private)       # every open shares delete (item 10)

    # 8. private files and folders (winacl.py): modes without group/other bits are Windows access lists
    _orig_mkdir, _orig_chmod = os.mkdir, os.chmod
    _orig_stat, _orig_lstat, _orig_fstat = os.stat, os.lstat, os.fstat
    _STAT_FIELDS = [k for k, v in vars(os.stat_result).items() if type(v).__name__ == "member_descriptor"
                    and not k.startswith("n_")]

    def _with_mode(st, mode):
        seq = (mode,) + tuple(st)[1:]
        extra = {k: getattr(st, k) for k in _STAT_FIELDS if k not in ("st_mode", "st_ino", "st_dev", "st_nlink",
                 "st_uid", "st_gid", "st_size") and hasattr(st, k)}
        return os.stat_result(seq, extra)

    def _narrow(st, private_of):
        m = st.st_mode
        if not (stat.S_ISREG(m) or stat.S_ISDIR(m)) or not m & 0o077:
            return st
        try:
            priv = private_of()
        except OSError:
            priv = False                                 # unreadable list: Python's mode (a privacy check fails closed)
        return _with_mode(st, m & ~0o077) if priv else st

    def _stat(path, *, dir_fd=None, follow_symlinks=True):
        if dir_fd is not None and not isinstance(path, int):
            root = winat.handle_of(dir_fd)
            try:
                h = winat.open_entry(root, path, winat.FILE_READ_ATTRIBUTES | winat.READ_CONTROL, follow_symlinks)
            except PermissionError:                      # may read attributes but not the list: mode unnarrowed
                h = winat.open_entry(root, path, winat.FILE_READ_ATTRIBUTES, follow_symlinks)
            try:
                fd = msvcrt.open_osfhandle(h, os.O_RDONLY)
            except BaseException:
                winat.CloseHandle(h)
                raise
            try:
                st = _orig_fstat(fd)
                info = _ATTR_TAG()
                if (not follow_symlinks and _GetInfoEx(h, _FileAttributeTagInfo, ctypes.byref(info),
                                                       ctypes.sizeof(info))
                        and info.FileAttributes & _ATTR_REPARSE_POINT and info.ReparseTag == _TAG_SYMLINK):
                    st = _with_mode(st, (st.st_mode & ~stat.S_IFMT(st.st_mode)) | stat.S_IFLNK)   # as os.lstat does
                return _narrow(st, lambda: winacl.is_private_handle(h))
            finally:
                os.close(fd)
        st = _orig_stat(path, follow_symlinks=follow_symlinks)
        if isinstance(path, int):
            return _narrow(st, lambda: winacl.is_private_handle(msvcrt.get_osfhandle(path)))
        return _narrow(st, lambda: winacl.is_private_path(path, follow_symlinks))

    def _lstat(path, *, dir_fd=None):
        return _stat(path, dir_fd=dir_fd, follow_symlinks=False)

    def _fstat(fd):
        st = _orig_fstat(fd)
        return _narrow(st, lambda: winacl.is_private_handle(msvcrt.get_osfhandle(fd)))

    def _mkdir(path, mode=0o777, *, dir_fd=None):
        if dir_fd is not None:
            return winat.mkdir_at(winat.handle_of(dir_fd), path,
                                  winacl.private_sd(True) if winacl.is_private_mode(mode) else None)
        # every mode without group/other bits means private here. Python's own 0o700 list (SYSTEM, Administrators,
        # owner) lacks the deny of task turns (winacl.TURNS_SID: a turn token passes where Administrators pass), so the
        # new, still empty folder gets winacl.PRIVATE_DIR at once
        if not winacl.is_private_mode(mode):
            return _orig_mkdir(path, mode)
        _orig_mkdir(path, 0o700)
        winacl.make_private(path, True)
        return None

    # 9. names relative to an open folder (winat.py: NtCreateFile with RootDirectory = the folder handle)
    _orig_unlink, _orig_rmdir = os.unlink, os.rmdir
    _orig_rename, _orig_replace, _orig_listdir = os.rename, os.replace, os.listdir

    def _unlink(path, *, dir_fd=None):
        if dir_fd is None:
            return _orig_unlink(path)
        return winat.remove_at(winat.handle_of(dir_fd), path, directory=False)

    def _rmdir(path, *, dir_fd=None):
        if dir_fd is None:
            return _orig_rmdir(path)
        return winat.remove_at(winat.handle_of(dir_fd), path, directory=True)

    def _renamer(orig):
        def _rename(src, dst, *, src_dir_fd=None, dst_dir_fd=None):
            if src_dir_fd is None and dst_dir_fd is None:
                if isinstance(src, int) or isinstance(dst, int):
                    return orig(src, dst)
                winat.rename_path(src, dst)              # item 10: POSIX rename, replaces even an open target
                if os.path.dirname(os.path.abspath(src)) != os.path.dirname(os.path.abspath(dst)):
                    winacl.after_move(dst)               # into a private folder: takes its list (item 8)
                return None
            if src_dir_fd is None or dst_dir_fd is None:
                raise NotImplementedError("rename here needs both src_dir_fd and dst_dir_fd, or neither")
            winat.rename_at(winat.handle_of(src_dir_fd), src, winat.handle_of(dst_dir_fd), dst)
            if src_dir_fd != dst_dir_fd:
                folder = winat.final_path(winat.handle_of(dst_dir_fd))
                if folder:
                    winacl.after_move(os.path.join(folder, os.fsdecode(dst)))
            return None
        _rename.__name__ = orig.__name__
        return _rename

    def _listdir(path=None):
        if isinstance(path, int):
            return winat.listdir_handle(winat.handle_of(path))
        return _orig_listdir(path) if path is not None else _orig_listdir()

    def _chmod(path, mode, *, dir_fd=None, follow_symlinks=True):
        _orig_chmod(path, mode, dir_fd=dir_fd, follow_symlinks=follow_symlinks)    # the read-only bit
        if dir_fd is not None or isinstance(path, int):
            return
        st = _orig_stat(path, follow_symlinks=follow_symlinks)
        if not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)):
            return                                       # a link itself (follow_symlinks=False): no list of its own
        if winacl.is_private_mode(mode):
            if not winacl.is_private_path(path):        # already private: no rewrite (review r2 M2: chmod on every
                winacl.make_private(path, stat.S_ISDIR(st.st_mode))   # open of a store would walk the whole tree)
        elif winacl.is_private_path(path):
            winacl.make_inherited(path)

    _OpenProcess = _k32.OpenProcess
    _OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _OpenProcess.restype = wintypes.HANDLE
    _WaitForSingleObject = _k32.WaitForSingleObject
    _WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _WaitForSingleObject.restype = wintypes.DWORD
    _QUERY_LIMITED, _PSYNC = 0x1000, 0x00100000
    _WAIT_TIMEOUT = 0x102
    _orig_kill = os.kill

    def _kill(pid, sig):
        if sig != 0:
            return _orig_kill(pid, sig)
        if pid <= 0:
            raise OSError(errno.EINVAL, "process groups are not signalled on Windows", pid)
        h = _OpenProcess(_QUERY_LIMITED | _PSYNC, False, pid)
        if not h:
            e = ctypes.get_last_error()
            if e == 5:                                   # exists, but not ours to query
                raise PermissionError(errno.EPERM, "Operation not permitted", pid)
            raise ProcessLookupError(errno.ESRCH, "No such process", pid)
        try:
            if _WaitForSingleObject(h, 0) != _WAIT_TIMEOUT:   # signalled = exited (handle kept by someone)
                raise ProcessLookupError(errno.ESRCH, "No such process", pid)
        finally:
            _CloseHandle(h)
        return None

    _GetExitCodeProcess = _k32.GetExitCodeProcess
    _GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    _GetExitCodeProcess.restype = wintypes.BOOL

    def _waitpid(pid, options):
        """Item 11: POSIX waitpid by process id (Python's Windows waitpid takes a process handle and ignores options,
        so a POSIX caller's pid could block on, or name, an unrelated handle). Windows keeps no zombies: an exited
        process is reported while someone still holds it, else ChildProcessError."""
        if pid <= 0:
            raise ChildProcessError(errno.ECHILD, "No child processes (process groups are not waited on here)")
        h = _OpenProcess(_QUERY_LIMITED | _PSYNC, False, pid)
        if not h:
            raise ChildProcessError(errno.ECHILD, "No child processes", pid)
        try:
            import winproc                               # only a child of ours (a reused pid has another parent)
            pbi = winproc.PBI()
            if (winproc.NtQIP(h, 0, ctypes.byref(pbi), ctypes.sizeof(pbi), None) < 0
                    or pbi.InheritedFromUniqueProcessId != os.getpid()):
                raise ChildProcessError(errno.ECHILD, "No child processes (not a child of this process)", pid)
            w = _WaitForSingleObject(h, 0 if options & os.WNOHANG else 0xFFFFFFFF)
            if w == _WAIT_TIMEOUT:
                return 0, 0
            if w != 0:
                raise ctypes.WinError(ctypes.get_last_error())
            code = wintypes.DWORD()
            if not _GetExitCodeProcess(h, ctypes.byref(code)):
                raise ctypes.WinError(ctypes.get_last_error())
            return pid, code.value << 8                  # Python's Windows convention: the whole exit code
        finally:
            _CloseHandle(h)

    _orig_readlink = os.readlink

    def _readlink(path, *, dir_fd=None):
        """Item 12: the target as the link's maker wrote it. Windows stores an absolute target as an NT path and
        Python returns it as \\\\?\\D:\\... (run 51935011246: immune's link records differed); a drive or UNC path
        behind that prefix is returned plainly, as Python's own realpath does."""
        if dir_fd is not None:
            raise NotImplementedError("readlink with dir_fd is not available here")
        r = _orig_readlink(path)
        b = isinstance(r, bytes)
        t = os.fsdecode(r) if b else r
        if t.startswith("\\\\?\\UNC\\"):
            plain = "\\\\" + t[8:]
        elif t.startswith("\\\\?\\") and len(t) >= 7 and t[5] == ":" and t[6] == "\\":
            plain = t[4:]
        else:
            plain = None
        if plain is not None and _plain_ok(plain):     # only where the plain form names the same thing (review r2 m7)
            t = plain
        return os.fsencode(t) if b else t

    _RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {f"{d}{i}" for d in ("COM", "LPT")
                                                                        for i in "123456789\u00b9\u00b2\u00b3"}

    def _plain_ok(p: str) -> bool:
        if len(p) >= 260:
            return False
        for c in p.split("\\")[1:]:
            if c and (c[-1] in ". " or c.split(".")[0].rstrip(" ").upper() in _RESERVED):
                return False
        return True

    def _pwrite(fd, data, offset):
        if offset < 0:
            raise OSError(errno.EINVAL, "negative offset")
        cur = os.lseek(fd, 0, os.SEEK_CUR)
        try:
            os.lseek(fd, offset, os.SEEK_SET)
            return os.write(fd, data)
        finally:
            os.lseek(fd, cur, os.SEEK_SET)

    def _pread(fd, n, offset):
        if offset < 0:
            raise OSError(errno.EINVAL, "negative offset")
        cur = os.lseek(fd, 0, os.SEEK_CUR)
        try:
            os.lseek(fd, offset, os.SEEK_SET)
            return os.read(fd, n)
        finally:
            os.lseek(fd, cur, os.SEEK_SET)

    if not hasattr(os, "pwrite"):
        os.pwrite, os.pread = _pwrite, _pread
    os.readlink = _readlink
    os.WNOHANG = 1
    os.waitpid = _waitpid
    os.O_NOFOLLOW = _NOFOLLOW
    os.O_NONBLOCK = 0
    os.open = _open
    os.mkdir, os.chmod = _mkdir, _chmod
    os.O_DIRECTORY = _DIRECTORY
    os.unlink = os.remove = _unlink
    os.rmdir, os.listdir = _rmdir, _listdir
    os.rename, os.replace = _renamer(_orig_rename), _renamer(_orig_replace)

    import builtins
    import io
    _orig_io_open = io.open

    def _share_opener(p, f):
        return os.open(p, f, 0o666)

    def _io_open(file, mode="r", buffering=-1, encoding=None, errors=None, newline=None, closefd=True, opener=None):
        if opener is None and not isinstance(file, int):
            opener = _share_opener
        return _orig_io_open(file, mode, buffering, encoding, errors, newline, closefd, opener)

    _io_open.__doc__ = _orig_io_open.__doc__
    io.open = builtins.open = _io_open
    os.stat, os.lstat, os.fstat = _stat, _lstat, _fstat
    os.kill = _kill

    import subprocess
    import winjobs

    _orig_exec = subprocess.Popen._execute_child
    _co = _orig_exec.__code__
    _names = list(_co.co_varnames[1:_co.co_argcount])                          # parameter names without self
    try:
        _I_FLAGS = _names.index("creationflags")
        _I_NEWSESS = _names.index("unused_start_new_session")
        _I_PGROUP = _names.index("unused_process_group")
    except ValueError:                       # another Python's layout: not patched, and check() refuses to start
        _I_FLAGS = None

    def _execute_child(self, *a):
        a = list(a)
        pg = a[_I_PGROUP]                         # Popen passes -1 for "not given"
        if not a[_I_NEWSESS] and (pg is None or pg == -1):
            return _orig_exec(self, *a)
        join = None
        if pg not in (None, -1, 0):
            if pg < 0:
                raise ValueError(f"process_group must be >= 0 (got {pg})")
            join = winjobs.open_job(pg, winjobs.JOB_ASSIGN)
            if not join:
                raise ProcessLookupError(errno.ESRCH, "No such process group", pg)
        # suspended until it is in its group; out of the caller's groups (POSIX setsid/setpgid leave them); no console
        # of the caller's (setsid drops the controlling terminal: closing the console window must not end it)
        a[_I_FLAGS] = ((a[_I_FLAGS] or 0) | winjobs.CREATE_SUSPENDED | winjobs.CREATE_NEW_PROCESS_GROUP
                       | winjobs.CREATE_NO_WINDOW | winjobs.detach_flags())
        try:
            try:
                _orig_exec(self, *a)
            except OSError:
                winjobs._breakaway = None      # e.g. now inside a job that refuses breakaway: measure again next time
                raise
            try:
                if join:
                    if not winjobs.AssignProcessToJobObject(join, int(self._handle)):
                        raise winjobs._err("join the process group")
                else:
                    winjobs.make_group(int(self._handle), self.pid)
                winjobs.resume(int(self._handle))
            except BaseException:
                winjobs.TerminateProcess(int(self._handle), 1)       # never left running outside its group
                raise
        finally:
            if join:
                winjobs.CloseHandle(join)

    def _getpgid(pid):
        if pid > 0 and (h := winjobs.open_job(pid)):     # leads a group (also after exiting, while still held)
            winjobs.CloseHandle(h)
            return pid
        if pid != 0:
            try:
                _kill(pid, 0)
            except PermissionError:
                pass
        return winjobs.pgid_of(pid)

    def _setsid():
        winjobs.setsid()


    import signal as _signal
    if not hasattr(_signal, "SIGKILL"):
        _signal.SIGKILL = 9
    if not hasattr(_signal, "SIGHUP"):
        _signal.SIGHUP = _signal.SIGBREAK
    _orig_send = subprocess.Popen.send_signal

    def _send_signal(self, sig):
        if sig in (_signal.SIGKILL, _signal.SIGHUP):
            self.kill()
            return
        _orig_send(self, sig)

    subprocess.Popen.send_signal = _send_signal
    if _I_FLAGS is not None:
        subprocess.Popen._execute_child = _execute_child
    os.killpg = winjobs.killpg
    os.getpgid = _getpgid
    os.getpgrp = lambda: winjobs.pgid_of(0)
    os.setsid = _setsid


def check() -> None:
    """Toolkit entry gate (SW-11): on Windows the stand-ins must be loaded, or link and byte protections are off."""
    if os.name == "nt" and (getattr(os, "O_NOFOLLOW", 0) != _NOFOLLOW or os.open.__module__ != __name__
                            or os.kill.__module__ != __name__ or os.getpgid.__module__ != __name__
                            or os.stat.__module__ != __name__ or os.chmod.__module__ != __name__
                            or os.mkdir.__module__ != __name__ or getattr(os, "O_DIRECTORY", 0) != _DIRECTORY
                            or os.unlink.__module__ != __name__ or os.listdir.__module__ != __name__
                            or not hasattr(os, "pwrite") or not hasattr(os, "pread")
                            or getattr(__import__("builtins").open, "__module__", "") != __name__
                            or getattr(getattr(os, "killpg", None), "__module__", "") != "winjobs"
                            or getattr(__import__("signal"), "SIGKILL", None) != 9
                            or __import__("subprocess").Popen._execute_child.__module__ != __name__):
        raise SystemExit("the toolkit's Windows layer (lib/win/seedling_win.py) is not loaded: run the toolkit with its "
                         "own Python (.tools/python), which loads it at start")
    if os.name == "nt" and not sys.flags.utf8_mode:
        # text in the PC's code page (cp1252) cannot hold every character a charter, a file name or a model's answer
        # has; writes failed half way (W4b run 51981292864). Started through bin/organism.py or lib/launch.py it is on
        raise SystemExit("the toolkit needs Python's UTF-8 mode on Windows: start it through bin/organism.py, or set "
                         "PYTHONUTF8=1 / run python -X utf8")
