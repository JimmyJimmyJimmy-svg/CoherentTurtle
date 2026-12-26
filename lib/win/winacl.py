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

What counts as "no one else": every allow entry that applies to the object itself names SYSTEM, Administrators, OWNER
RIGHTS, the owner or the current user. Administrators are POSIX root here (an elevated administrator can take any file
anyway). An AppContainer (W3 task confinement) is let in only by an entry naming it or ALL APPLICATION PACKAGES, which
a private list never has: private files are out of a confined task's reach. Conditional entries count as "someone else".
The parsing below is plain Python (tested on every OS); the Windows calls are made only on Windows.
"""
from __future__ import annotations

import os
import re

# SDDL entry for an object's own use: (type;flags;rights;object;inherit object;account[;attribute])
_ACE = re.compile(r"\(([^()]*)\)")
_SELF_ALIASES = {"SY", "BA", "OW", "S-1-5-18", "S-1-5-32-544", "S-1-3-4"}
_ALLOW = {"A", "OA"}
_OTHER_ALLOW = {"XA", "ZA"}                       # conditional / callback allow: cannot be judged here -> someone else

PRIVATE_FILE = "D:P(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;OW)"
PRIVATE_DIR = "D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FA;;;OW)"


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
    selves = set(_SELF_ALIASES)
    if owner:
        selves.add(owner)
    if me:
        selves.add(me)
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

    def is_private_path(path) -> bool:
        s = sddl_of_path(path)
        return bool(s) and private_sddl(s, ME)

    def is_private_handle(h) -> bool:
        s = sddl_of_handle(h)
        return bool(s) and private_sddl(s, ME)

    def make_private(path, is_dir: bool) -> None:
        p = os.fsdecode(os.fspath(path))
        if not _SetFileSecurityW(p, _DACL | _PROTECTED, _SD_DIR if is_dir else _SD_FILE):
            e = ctypes.get_last_error()
            raise OSError(None, ctypes.FormatError(e).strip(), p, e)

    _EMPTY = _sd("D:")

    def make_inherited(path) -> None:
        """Protection off, own entries dropped: the object gets what its folder passes down."""
        p = os.fsdecode(os.fspath(path))
        present, defaulted = wintypes.BOOL(), wintypes.BOOL()
        acl = ctypes.c_void_p()
        if not _GetSDDacl(_EMPTY, ctypes.byref(present), ctypes.byref(acl), ctypes.byref(defaulted)):
            raise ctypes.WinError(ctypes.get_last_error())
        e = _SetNamedSecurityInfoW(p, _SE_FILE_OBJECT, _DACL | _UNPROTECTED, None, None, acl, None)
        if e:
            raise OSError(None, ctypes.FormatError(e).strip(), p, e)
