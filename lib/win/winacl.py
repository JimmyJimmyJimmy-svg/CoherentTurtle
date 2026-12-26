"""Private files and folders on Windows: the POSIX modes 0o600 / 0o700 as Windows access lists.

POSIX: a file made with mode 0o600 (folder 0o700) can be used only by its owner (and root). The toolkit makes every
key, sealed file, ledger and state folder that way and refuses state folders that others can read
(runtime.py: `st_mode & 0o077`). On Windows, Python ignores the mode of os.open and os.chmod (only the read-only bit
counts) and os.stat always reports 0o666 / 0o777, so without this module every private file would be readable by any
account the folder lets in, and every privacy check would see "readable by others".

Here (wired in by seedling_win.py):
- create private: os.open(..., O_CREAT, mode) with no group/other bits creates the file with a protected access list
  (no inherited entries) granting full access only to SYSTEM, Administrators and the file's owner (OWNER RIGHTS):
  the same list Python itself gives os.mkdir(path, 0o700) on Windows (CPython gh-118486), so files and folders agree.
  The list is part of the CreateFileW call: the file never exists with a wider list. An existing file keeps its list
  (POSIX: the mode applies only on creation).
- chmod: a mode with no group/other bits sets that protected list (folders: inherited by what is made inside later);
  a mode with group/other bits on an object that is private turns protection off again, so it takes its folder's
  inherited entries (what a new file there would get).
- stat: st_mode loses its group/other bits (0o666 -> 0o600, 0o777 -> 0o700) when the object's access list lets no one
  in but SYSTEM, Administrators, its owner and the current user. Otherwise the mode is Python's. If the list cannot be
  read, the mode stays Python's (a privacy check then says "readable by others": fails closed).

What counts as "no one else": every allow entry that applies to the object itself names SYSTEM, Administrators or the
current user, or the owner / OWNER RIGHTS when the owner is one of those (an object another account owns is never
private to us). Administrators are POSIX root here (an elevated administrator can take any file
anyway). An AppContainer (W3 task confinement) is let in only by an entry naming it or ALL APPLICATION PACKAGES, which
a private list never has: private files are out of a confined task's reach. Conditional entries count as "someone else".
The parsing below is plain Python (tested on every OS); the Windows calls are made only on Windows.
"""
from __future__ import annotations

import os
import re

# SDDL entry for an object's own use: (type;flags;rights;object;inherit object;account[;attribute])
_ACE = re.compile(r"\(([^()]*)\)")
_ROOT = {"SY", "BA", "S-1-5-18", "S-1-5-32-544"}          # SYSTEM, Administrators: POSIX root
_OWNER_RIGHTS = {"OW", "S-1-3-4"}
_ALLOW = {"A", "OA"}
_OTHER_ALLOW = {"XA", "ZA"}                       # conditional / callback allow: cannot be judged here -> someone else

def _resource_sid(name: str) -> str:
    """A SID of the resource-manager authority (S-1-9), the same on every PC for the same name; it names no account."""
    import hashlib
    d = hashlib.sha256(name.encode("utf-8")).digest()
    return "S-1-9-" + "-".join(str(int.from_bytes(d[i:i + 4], "little")) for i in range(0, 16, 4))


# Every task turn carries this SID (lib/win/winjail.py TokenJail). A turn's token passes where Administrators pass
# (named pipes need it), and private lists name Administrators, so each private list starts by DENYING this SID.
TURNS_SID = _resource_sid("CoherentTurtle.turns")
PRIVATE_FILE = f"D:P(D;;FA;;;{TURNS_SID})(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;OW)"
PRIVATE_DIR = f"D:P(D;OICI;FA;;;{TURNS_SID})(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FA;;;OW)"


def is_private_mode(mode: int) -> bool:
    return not mode & 0o077


def _parts(sddl: str) -> dict:
    """{'O': owner, 'G': group, 'D': dacl, 'S': sacl} of an SDDL string (tags are read outside parentheses only)."""
    out, tag, start, depth = {}, None, 0, 0
    i = 0
    while i < len(sddl):
        c = sddl[i]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif depth == 0 and c in "OGDS" and sddl[i + 1:i + 2] == ":":   # SIDs and DACL flags hold no ':' 
            if tag is not None:
                out[tag] = sddl[start:i]
            tag, start = c, i + 2
            i += 2
            continue
        i += 1
    if tag is not None:
        out[tag] = sddl[start:]
    return out


def private_sddl(sddl: str, me: str | None = None) -> bool:
    """True if the DACL in `sddl` lets no one but SYSTEM, Administrators, the owner (or `me`) use the object."""
    parts = _parts(sddl)
    dacl = parts.get("D")
    if dacl is None or "NO_ACCESS_CONTROL" in dacl:
        return False                                   # no list = everyone
    owner = parts.get("O", "").strip()
    selves = set(_ROOT)
    if me:
        selves.add(me)
        if me.startswith("S-1-5-21-") and me.endswith("-500"):
            selves.add("LA")                     # SDDL writes the built-in Administrator account as LA
    if owner in selves:
        # the owner (and OWNER RIGHTS, which names it) is "self" only when it is this account or root: an object
        # another account owns and can use is not private to us, whatever its list says (review r1 M3)
        selves |= _OWNER_RIGHTS | {owner}
    flags_end = dacl.find("(")
    body = dacl if flags_end < 0 else dacl[flags_end:]
    if any(f"({t};" in body for t in _OTHER_ALLOW):
        return False
    for ace in _ACE.findall(body):
        f = ace.split(";")
        if len(f) < 6:
            return False                               # unreadable entry: not provably private
        typ, aflags, rights, sid = f[0], f[1], f[2], f[5]
        if typ not in _ALLOW:
            continue                                   # deny entries narrow, never widen
        if "IO" in re.findall(r"..", aflags):          # inherit-only: applies to children, not this object
            continue
        if not rights or rights in ("0x0", "0"):
            continue
        if sid not in selves:
            return False
    return True


if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _adv = ctypes.WinDLL("advapi32", use_last_error=True)
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _LocalFree = _k32.LocalFree
    _LocalFree.argtypes = [ctypes.c_void_p]
    _LocalFree.restype = ctypes.c_void_p

    _S2SD = _adv.ConvertStringSecurityDescriptorToSecurityDescriptorW
    _S2SD.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.ULONG)]
    _S2SD.restype = wintypes.BOOL
    _SD2S = _adv.ConvertSecurityDescriptorToStringSecurityDescriptorW
    _SD2S.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(wintypes.LPWSTR),
                      ctypes.POINTER(wintypes.ULONG)]
    _SD2S.restype = wintypes.BOOL
    _GetFileSecurityW = _adv.GetFileSecurityW
    _GetFileSecurityW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                  ctypes.POINTER(wintypes.DWORD)]
    _GetFileSecurityW.restype = wintypes.BOOL
    _SetFileSecurityW = _adv.SetFileSecurityW
    _SetFileSecurityW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p]
    _SetFileSecurityW.restype = wintypes.BOOL
    _GetSecurityInfo = _adv.GetSecurityInfo
    _GetSecurityInfo.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.DWORD] + [ctypes.POINTER(ctypes.c_void_p)] * 5
    _GetSecurityInfo.restype = wintypes.DWORD
    _SetNamedSecurityInfoW = _adv.SetNamedSecurityInfoW
    _SetNamedSecurityInfoW.argtypes = [wintypes.LPWSTR, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p,
                                       ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    _SetNamedSecurityInfoW.restype = wintypes.DWORD
    _GetSDDacl = _adv.GetSecurityDescriptorDacl
    _GetSDDacl.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL), ctypes.POINTER(ctypes.c_void_p),
                           ctypes.POINTER(wintypes.BOOL)]
    _GetSDDacl.restype = wintypes.BOOL
    _OpenProcessToken = _adv.OpenProcessToken
    _OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    _OpenProcessToken.restype = wintypes.BOOL
    _GetTokenInformation = _adv.GetTokenInformation
    _GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                     ctypes.POINTER(wintypes.DWORD)]
    _GetTokenInformation.restype = wintypes.BOOL
    _SidToStr = _adv.ConvertSidToStringSidW
    _SidToStr.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    _SidToStr.restype = wintypes.BOOL
    _GetCurrentProcess = _k32.GetCurrentProcess
    _GetCurrentProcess.restype = wintypes.HANDLE
    _CloseHandle = _k32.CloseHandle
    _CloseHandle.argtypes = [wintypes.HANDLE]

    _OWNER, _DACL = 0x1, 0x4
    _PROTECTED, _UNPROTECTED = 0x80000000, 0x20000000
    _SE_FILE_OBJECT = 1
    _TOKEN_QUERY, _TokenUser = 0x8, 1

    class SECURITY_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("nLength", wintypes.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p),
                    ("bInheritHandle", wintypes.BOOL)]

    def _sd(sddl: str):
        """A self-relative security descriptor kept for the life of the process (two are ever made)."""
        p = ctypes.c_void_p()
        if not _S2SD(sddl, 1, ctypes.byref(p), None):
            raise ctypes.WinError(ctypes.get_last_error())
        return p

    _SD_FILE = _sd(PRIVATE_FILE)
    _SD_DIR = _sd(PRIVATE_DIR)
    _SA_FILE = SECURITY_ATTRIBUTES(ctypes.sizeof(SECURITY_ATTRIBUTES), _SD_FILE, False)

    def private_sd(is_dir: bool):
        """The private list as a security descriptor pointer (NtCreateFile's OBJECT_ATTRIBUTES)."""
        return (_SD_DIR if is_dir else _SD_FILE).value

    def private_file_attributes() -> "SECURITY_ATTRIBUTES":
        """For CreateFileW: a new file gets the private list as it is created."""
        return _SA_FILE

    def _me() -> str | None:
        tok = wintypes.HANDLE()
        if not _OpenProcessToken(_GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(tok)):
            return None
        try:
            n = wintypes.DWORD()
            _GetTokenInformation(tok, _TokenUser, None, 0, ctypes.byref(n))
            buf = ctypes.create_string_buffer(n.value)
            if not _GetTokenInformation(tok, _TokenUser, buf, n, ctypes.byref(n)):
                return None
            psid = ctypes.c_void_p.from_buffer(buf).value          # TOKEN_USER.User.Sid
            s = wintypes.LPWSTR()
            if not _SidToStr(psid, ctypes.byref(s)):
                return None
            try:
                return s.value
            finally:
                _LocalFree(s)
        finally:
            _CloseHandle(tok)

    ME = _me()

    def _to_sddl(psd) -> str | None:
        s = wintypes.LPWSTR()
        if not _SD2S(psd, 1, _OWNER | _DACL, ctypes.byref(s), None):
            return None
        try:
            return s.value
        finally:
            _LocalFree(s)

    def sddl_of_path(path) -> str | None:
        p = os.fsdecode(os.fspath(path))
        n = wintypes.DWORD(0)
        _GetFileSecurityW(p, _OWNER | _DACL, None, 0, ctypes.byref(n))
        if not n.value:
            return None
        buf = ctypes.create_string_buffer(n.value)
        if not _GetFileSecurityW(p, _OWNER | _DACL, buf, n.value, ctypes.byref(n)):
            return None
        return _to_sddl(buf)

    def sddl_of_handle(h) -> str | None:
        psd = ctypes.c_void_p()
        nul = ctypes.c_void_p()
        if _GetSecurityInfo(h, _SE_FILE_OBJECT, _OWNER | _DACL, ctypes.byref(nul), ctypes.byref(nul),
                            ctypes.byref(nul), ctypes.byref(nul), ctypes.byref(psd)):
            return None
        try:
            return _to_sddl(psd)
        finally:
            _LocalFree(psd)

    _CreateFileW = _k32.CreateFileW
    _CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                             wintypes.DWORD, wintypes.HANDLE]
    _CreateFileW.restype = wintypes.HANDLE
    _INVALID = wintypes.HANDLE(-1).value

    def is_private_path(path, follow: bool = True) -> bool:
        """Privacy of the object at path (the link itself when not follow); False if its list cannot be read."""
        p = os.fsdecode(os.fspath(path))
        h = _CreateFileW(p, 0x20000 | 0x80, 0x7, None, 3, 0x02000000 | (0 if follow else 0x00200000), None)
        if h == _INVALID or h is None:
            return False
        try:
            return is_private_handle(h)
        finally:
            _CloseHandle(h)

    def is_private_handle(h) -> bool:
        s = sddl_of_handle(h)
        return bool(s) and private_sddl(s, ME)

    def _dacl_of(sd):
        present, defaulted = wintypes.BOOL(), wintypes.BOOL()
        acl = ctypes.c_void_p()
        if not _GetSDDacl(sd, ctypes.byref(present), ctypes.byref(acl), ctypes.byref(defaulted)):
            raise ctypes.WinError(ctypes.get_last_error())
        return acl

    def make_private(path, is_dir: bool) -> None:
        """Protected owner-only list. On a folder it also reaches what is already inside (entries those inherit are
        recomputed, review r1 M2): Windows lets anyone open a file by its full path past folders they cannot list
        ("bypass traverse checking"), so unlike POSIX a private folder does not by itself hide its contents. Entries
        inside with their own protected list, or with explicit entries of their own (icacls, some archive tools),
        keep those: a known limit (review r2 m3); the toolkit's own files are made with no explicit entries."""
        p = os.fsdecode(os.fspath(path))
        if not is_dir:
            if not _SetFileSecurityW(p, _DACL | _PROTECTED, _SD_FILE):
                e = ctypes.get_last_error()
                raise OSError(None, ctypes.FormatError(e).strip(), p, e)
            return
        e = _SetNamedSecurityInfoW(p, _SE_FILE_OBJECT, _DACL | _PROTECTED, None, None, _dacl_of(_SD_DIR), None)
        if e:
            raise OSError(None, ctypes.FormatError(e).strip(), p, e)

    _SetSecurityInfo = _adv.SetSecurityInfo
    _SetSecurityInfo.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p,
                                 ctypes.c_void_p, ctypes.c_void_p]
    _SetSecurityInfo.restype = wintypes.DWORD
    _GetInfoEx = _k32.GetFileInformationByHandleEx
    _GetInfoEx.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    _GetInfoEx.restype = wintypes.BOOL

    def after_move(dst) -> None:
        """A file or folder moved into a private folder is made private (a move keeps the old list on Windows; on
        POSIX the private folder alone protects it). Only when the new folder is private and the moved object is not.
        Everything is done through one handle of the moved entry itself (review r2 M1: a link is never followed, so
        a planted link cannot get its target's list changed); a link is left as it is. Errors are left to the
        caller's next privacy check."""
        p = os.path.abspath(os.fsdecode(os.fspath(dst)))
        try:
            if not is_private_path(os.path.dirname(p)):
                return
        except OSError:
            return
        h = _CreateFileW(p, 0x20000 | 0x40000 | 0x80, 0x7, None, 3, 0x02000000 | 0x00200000, None)  # READ_CONTROL|WRITE_DAC
        if h == _INVALID or h is None:
            return
        try:
            class _T(ctypes.Structure):
                _fields_ = [("a", wintypes.DWORD), ("tag", wintypes.DWORD)]
            t = _T()
            if not _GetInfoEx(h, 9, ctypes.byref(t), ctypes.sizeof(t)) or t.a & 0x400:   # reparse point: a link
                return
            if is_private_handle(h):
                return
            _SetSecurityInfo(h, _SE_FILE_OBJECT, _DACL | _PROTECTED, None, None,
                             _dacl_of(_SD_DIR if t.a & 0x10 else _SD_FILE), None)
        finally:
            _CloseHandle(h)

    _EMPTY = _sd("D:")

    def make_inherited(path) -> None:
        """Protection off, own entries dropped: the object gets what its folder passes down."""
        p = os.fsdecode(os.fspath(path))
        e = _SetNamedSecurityInfoW(p, _SE_FILE_OBJECT, _DACL | _UNPROTECTED, None, None, _dacl_of(_EMPTY), None)
        if e:
            raise OSError(None, ctypes.FormatError(e).strip(), p, e)
