"""winsecret.py — secrets in Windows' own protected stores (W5, plan WINDOWS_PORT_PLAN.md): the counterpart of the macOS
Keychain items the toolkit keeps when it runs without the app (core/router/router.py; the Windows app keeps its own
items and hands keys on stdin, as the Mac app does).

  Credential Manager  generic credentials of the signed-in user, this PC only (CRED_PERSIST_LOCAL_MACHINE: never
                      roamed to other PCs), read without any prompt. Target names start with "Coherent Turtle".
  DPAPI               CryptProtectData for the user, UI forbidden (never a prompt); optional entropy: a second secret
                      the caller keeps elsewhere (a private file), so the blob alone opens for nobody, even a program
                      running as the same user (W5 measures what a jailed task can do with a blob alone).

Stdlib + ctypes. Imported on Windows only.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

_adv = ctypes.WinDLL("advapi32", use_last_error=True)
_crypt = ctypes.WinDLL("crypt32", use_last_error=True)
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)

CRED_TYPE_GENERIC, CRED_PERSIST_LOCAL_MACHINE = 1, 2
ERROR_NOT_FOUND = 1168
CRYPTPROTECT_UI_FORBIDDEN = 0x1
CRED_MAX_BLOB = 5 * 512                                  # CRED_MAX_CREDENTIAL_BLOB_SIZE (bytes)


class FILETIME(ctypes.Structure):
    _fields_ = [("lo", wintypes.DWORD), ("hi", wintypes.DWORD)]


class CREDENTIALW(ctypes.Structure):
    _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
                ("Comment", wintypes.LPWSTR), ("LastWritten", FILETIME), ("CredentialBlobSize", wintypes.DWORD),
                ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", wintypes.DWORD),
                ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
                ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR)]


class DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def _fn(dll, name, args, res=wintypes.BOOL):
    f = getattr(dll, name)
    f.argtypes, f.restype = args, res
    return f


CredWriteW = _fn(_adv, "CredWriteW", [ctypes.POINTER(CREDENTIALW), wintypes.DWORD])
CredReadW = _fn(_adv, "CredReadW", [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                    ctypes.POINTER(ctypes.POINTER(CREDENTIALW))])
CredDeleteW = _fn(_adv, "CredDeleteW", [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD])
CredFree = _fn(_adv, "CredFree", [ctypes.c_void_p], None)
CryptProtectData = _fn(_crypt, "CryptProtectData",
                       [ctypes.POINTER(DATA_BLOB), wintypes.LPCWSTR, ctypes.POINTER(DATA_BLOB), ctypes.c_void_p,
                        ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DATA_BLOB)])
CryptUnprotectData = _fn(_crypt, "CryptUnprotectData",
                         [ctypes.POINTER(DATA_BLOB), ctypes.c_void_p, ctypes.POINTER(DATA_BLOB), ctypes.c_void_p,
                          ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DATA_BLOB)])
LocalFree = _fn(_k32, "LocalFree", [ctypes.c_void_p], ctypes.c_void_p)


def _err(what: str) -> OSError:
    code = ctypes.get_last_error()
    e = ctypes.WinError(code)
    return OSError(e.errno, f"{what}: {e.strerror}", None, code)


def cred_put(target: str, secret: bytes, user: str = "Coherent Turtle") -> None:
    """Create or replace a generic credential of the signed-in user on this PC."""
    if not target.startswith("Coherent Turtle"):
        raise ValueError("Turtle's credentials are named 'Coherent Turtle...'")
    if len(secret) > CRED_MAX_BLOB:
        raise ValueError("secret too long for Credential Manager")
    buf = (ctypes.c_ubyte * max(1, len(secret))).from_buffer_copy(secret or b"\0")
    c = CREDENTIALW()
    c.Type, c.TargetName, c.UserName, c.Persist = CRED_TYPE_GENERIC, target, user, CRED_PERSIST_LOCAL_MACHINE
    c.CredentialBlobSize, c.CredentialBlob = len(secret), buf
    try:
        if not CredWriteW(ctypes.byref(c), 0):
            raise _err("store credential")
    finally:
        ctypes.memset(buf, 0, len(buf))


def cred_get(target: str) -> bytes | None:
    """The secret, or None if there is no such credential."""
    p = ctypes.POINTER(CREDENTIALW)()
    if not CredReadW(target, CRED_TYPE_GENERIC, 0, ctypes.byref(p)):
        if ctypes.get_last_error() == ERROR_NOT_FOUND:
            return None
        raise _err("read credential")
    try:
        c = p.contents
        return ctypes.string_at(c.CredentialBlob, c.CredentialBlobSize) if c.CredentialBlobSize else b""
    finally:
        CredFree(p)


def cred_delete(target: str) -> bool:
    if CredDeleteW(target, CRED_TYPE_GENERIC, 0):
        return True
    if ctypes.get_last_error() == ERROR_NOT_FOUND:
        return False
    raise _err("delete credential")


def _blob(b: bytes):
    buf = (ctypes.c_ubyte * max(1, len(b))).from_buffer_copy(b or b"\0")
    return DATA_BLOB(len(b), buf), buf


def protect(data: bytes, entropy: bytes | None = None, description: str = "Coherent Turtle") -> bytes:
    """Seal data for the signed-in user (DPAPI). entropy: a second secret needed to open it."""
    din, keep = _blob(data)
    ent, keep2 = _blob(entropy) if entropy else (None, None)
    out = DATA_BLOB()
    if not CryptProtectData(ctypes.byref(din), description, ctypes.byref(ent) if ent else None, None, None,
                            CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out)):
        raise _err("seal (DPAPI)")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        LocalFree(out.pbData)


def unprotect(blob: bytes, entropy: bytes | None = None) -> bytes:
    din, keep = _blob(blob)
    ent, keep2 = _blob(entropy) if entropy else (None, None)
    out = DATA_BLOB()
    if not CryptUnprotectData(ctypes.byref(din), None, ctypes.byref(ent) if ent else None, None, None,
                              CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out)):
        raise _err("open sealed data (DPAPI)")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.memset(out.pbData, 0, out.cbData)
        LocalFree(out.pbData)
