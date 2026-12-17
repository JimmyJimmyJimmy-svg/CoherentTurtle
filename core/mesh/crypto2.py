"""turtle-mesh-2 crypto core: X25519 (RFC 7748), HKDF-SHA256 (RFC 5869), ChaCha20-Poly1305 (RFC 8439), Ed25519.

A vetted library is used wherever one is installed (the `cryptography` package). The Mac's system Python has none,
so each primitive also has a small pure-standard-library version, checked in the tests against the RFC test vectors,
against the library where it is present, and against Apple's CryptoKit on the Mac CI runner (cross-vectors in
tests/runtime/fixtures/mesh2_vectors.json). The pure versions are NOT constant-time. That is acceptable only because
nothing in the mesh answers in real time: messages travel as files, so a remote party cannot time our key operations.
This is stated in docs/mesh/PROTOCOL2.md.

On top of the primitives: sealing a message to several recipients (one random content key, wrapped for each
recipient with a fresh ephemeral X25519 key and HKDF, HPKE-shaped), and signed prekeys.
"""
import hashlib
import hmac
import os
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ed25519  # noqa: E402

try:  # the vetted library, when this Python has it
    if os.environ.get("MESH2_PURE") == "1":
        raise ImportError
    from cryptography.hazmat.primitives.asymmetric import x25519 as _cx
    from cryptography.hazmat.primitives.asymmetric import ed25519 as _ced
    from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305 as _CCP
    from cryptography.exceptions import InvalidSignature as _BadSig, InvalidTag as _BadTag
    LIB = True
except ImportError:  # pragma: no cover - depends on the machine
    LIB = False


class CryptoError(Exception):
    pass


# ---------------------------------------------------------------- X25519 (RFC 7748)

_P = 2 ** 255 - 19
_A24 = 121665


def _clamp(k: bytes) -> int:
    b = bytearray(k)
    b[0] &= 248
    b[31] &= 127
    b[31] |= 64
    return int.from_bytes(b, "little")


def x25519_pure(k: bytes, u: bytes) -> bytes:
    if len(k) != 32 or len(u) != 32:
        raise CryptoError("x25519 needs 32-byte inputs")
    x1 = int.from_bytes(u, "little") & ((1 << 255) - 1)
    k_ = _clamp(k)
    x2, z2, x3, z3, swap = 1, 0, x1, 1, 0
    for t in range(254, -1, -1):
        kt = (k_ >> t) & 1
        swap ^= kt
        if swap:
            x2, x3, z2, z3 = x3, x2, z3, z2
        swap = kt
        a, b = (x2 + z2) % _P, (x2 - z2) % _P
        aa, bb = a * a % _P, b * b % _P
        e = (aa - bb) % _P
        c, d = (x3 + z3) % _P, (x3 - z3) % _P
        da, cb = d * a % _P, c * b % _P
        x3 = (da + cb) ** 2 % _P
        z3 = x1 * (da - cb) ** 2 % _P
        x2 = aa * bb % _P
        z2 = e * (aa + _A24 * e) % _P
    if swap:
        x2, z2 = x3, z3
    return (x2 * pow(z2, _P - 2, _P) % _P).to_bytes(32, "little")


_BASE = (9).to_bytes(32, "little")


def x25519_public(priv: bytes) -> bytes:
    if LIB:
        return _cx.X25519PrivateKey.from_private_bytes(priv).public_key().public_bytes_raw()
    return x25519_pure(priv, _BASE)


def x25519(priv: bytes, pub: bytes) -> bytes:
    if LIB:
        try:
            out = _cx.X25519PrivateKey.from_private_bytes(priv).exchange(_cx.X25519PublicKey.from_public_bytes(pub))
        except ValueError:
            raise CryptoError("bad public key")
    else:
        out = x25519_pure(priv, pub)
    if out == bytes(32):           # low-order point: refuse (RFC 7748 section 6.1)
        raise CryptoError("bad public key")
    return out


# ---------------------------------------------------------------- HKDF-SHA256 (RFC 5869)

def hkdf(ikm: bytes, salt: bytes, info: bytes, n: int = 32) -> bytes:
    if n > 255 * 32:
        raise CryptoError("hkdf length")
    prk = hmac.new(salt or bytes(32), ikm, hashlib.sha256).digest()
    out, t, i = b"", b"", 1
    while len(out) < n:
        t = hmac.new(prk, t + info + bytes([i]), hashlib.sha256).digest()
        out += t
        i += 1
    return out[:n]


# ---------------------------------------------------------------- ChaCha20-Poly1305 (RFC 8439)

def _rotl(v, c):
    return ((v << c) & 0xFFFFFFFF) | (v >> (32 - c))


def _qr(s, a, b, c, d):
    s[a] = (s[a] + s[b]) & 0xFFFFFFFF; s[d] = _rotl(s[d] ^ s[a], 16)  # noqa: E702
    s[c] = (s[c] + s[d]) & 0xFFFFFFFF; s[b] = _rotl(s[b] ^ s[c], 12)  # noqa: E702
    s[a] = (s[a] + s[b]) & 0xFFFFFFFF; s[d] = _rotl(s[d] ^ s[a], 8)   # noqa: E702
    s[c] = (s[c] + s[d]) & 0xFFFFFFFF; s[b] = _rotl(s[b] ^ s[c], 7)   # noqa: E702


def chacha20_block(key: bytes, counter: int, nonce: bytes) -> bytes:
    st = [0x61707865, 0x3320646E, 0x79622D32, 0x6B206574, *struct.unpack("<8I", key), counter & 0xFFFFFFFF,
          *struct.unpack("<3I", nonce)]
    w = st[:]
    for _ in range(10):
        _qr(w, 0, 4, 8, 12); _qr(w, 1, 5, 9, 13); _qr(w, 2, 6, 10, 14); _qr(w, 3, 7, 11, 15)  # noqa: E702
        _qr(w, 0, 5, 10, 15); _qr(w, 1, 6, 11, 12); _qr(w, 2, 7, 8, 13); _qr(w, 3, 4, 9, 14)  # noqa: E702
    return struct.pack("<16I", *((w[i] + st[i]) & 0xFFFFFFFF for i in range(16)))


def chacha20_xor(key: bytes, counter: int, nonce: bytes, data: bytes) -> bytes:
    out = bytearray()
    for i in range(0, len(data), 64):
        ks = chacha20_block(key, counter + i // 64, nonce)
        chunk = data[i:i + 64]
        out += bytes(a ^ b for a, b in zip(chunk, ks))
    return bytes(out)


def poly1305(key: bytes, msg: bytes) -> bytes:
    r = int.from_bytes(key[:16], "little") & 0x0FFFFFFC0FFFFFFC0FFFFFFC0FFFFFFF
    s = int.from_bytes(key[16:], "little")
    p, acc = (1 << 130) - 5, 0
    for i in range(0, len(msg), 16):
        n = int.from_bytes(msg[i:i + 16] + b"\x01", "little")
        acc = (acc + n) * r % p
    return ((acc + s) & ((1 << 128) - 1)).to_bytes(16, "little")


def _pad16(b: bytes) -> bytes:
    return b"\x00" * (-len(b) % 16)


def _mac_data(aad: bytes, ct: bytes) -> bytes:
    return aad + _pad16(aad) + ct + _pad16(ct) + struct.pack("<QQ", len(aad), len(ct))


def aead_seal_pure(key: bytes, nonce: bytes, plain: bytes, aad: bytes) -> bytes:
    otk = chacha20_block(key, 0, nonce)[:32]
    ct = chacha20_xor(key, 1, nonce, plain)
    return ct + poly1305(otk, _mac_data(aad, ct))


def aead_open_pure(key: bytes, nonce: bytes, sealed: bytes, aad: bytes) -> bytes:
    if len(sealed) < 16:
        raise CryptoError("does not check out")
    ct, tag = sealed[:-16], sealed[-16:]
    otk = chacha20_block(key, 0, nonce)[:32]
    if not hmac.compare_digest(poly1305(otk, _mac_data(aad, ct)), tag):
        raise CryptoError("does not check out")
    return chacha20_xor(key, 1, nonce, ct)


def aead_seal(key: bytes, nonce: bytes, plain: bytes, aad: bytes) -> bytes:
    if len(key) != 32 or len(nonce) != 12:
        raise CryptoError("aead key/nonce size")
    if LIB:
        return _CCP(key).encrypt(nonce, plain, aad)
    return aead_seal_pure(key, nonce, plain, aad)


def aead_open(key: bytes, nonce: bytes, sealed: bytes, aad: bytes) -> bytes:
    if len(key) != 32 or len(nonce) != 12:
        raise CryptoError("aead key/nonce size")
    if LIB:
        try:
            return _CCP(key).decrypt(nonce, sealed, aad)
        except _BadTag:
            raise CryptoError("does not check out")
    return aead_open_pure(key, nonce, sealed, aad)


# ---------------------------------------------------------------- Ed25519

def ed_public(seed: bytes) -> bytes:
    if LIB:
        return _ced.Ed25519PrivateKey.from_private_bytes(seed).public_key().public_bytes_raw()
    return ed25519.public_key(seed)


def ed_sign(seed: bytes, msg: bytes) -> bytes:
    if LIB:
        return _ced.Ed25519PrivateKey.from_private_bytes(seed).sign(msg)
    return ed25519.sign(seed, msg)


def ed_verify(pub: bytes, msg: bytes, sig: bytes) -> bool:
    if len(pub) != 32 or len(sig) != 64:
        return False
    if LIB:
        try:
            _ced.Ed25519PublicKey.from_public_bytes(pub).verify(sig, msg)
            return True
        except (_BadSig, ValueError):
            return False
    return ed25519.verify(pub, msg, sig)


# ---------------------------------------------------------------- sealing to several recipients

WRAP_SALT = b"turtle-mesh-2 wrap v1"
NONCE0 = bytes(12)          # every wrap key and every content key is fresh and used once, so a zero nonce is safe


def wrap_key(eph_priv: bytes, eph_pub: bytes, recip_pub: bytes, context: bytes) -> bytes:
    """The key that wraps the content key for one recipient (HPKE-shaped base mode, RFC 9180 structure)."""
    shared = x25519(eph_priv, recip_pub)
    return hkdf(shared, WRAP_SALT, eph_pub + recip_pub + hashlib.sha256(context).digest(), 32)


def seal_many(plain: bytes, recips: dict, context: bytes):
    """recips: {recipient id: X25519 prekey public}. Returns (eph_pub, {id: wrapped content key}, ciphertext).
    `context` (the signed header) is bound into every wrap and is the content's associated data."""
    cek = os.urandom(32)
    eph = os.urandom(32)
    eph_pub = x25519_public(eph)
    wraps = {rid: aead_seal(wrap_key(eph, eph_pub, pub, context), NONCE0, cek, context)
             for rid, pub in recips.items()}
    return eph_pub, wraps, aead_seal(cek, NONCE0, plain, context)


def open_many(ct: bytes, eph_pub: bytes, wrapped: bytes, my_priv: bytes, context: bytes) -> bytes:
    my_pub = x25519_public(my_priv)
    shared = x25519(my_priv, eph_pub)
    k = hkdf(shared, WRAP_SALT, eph_pub + my_pub + hashlib.sha256(context).digest(), 32)
    cek = aead_open(k, NONCE0, wrapped, context)
    return aead_open(cek, NONCE0, ct, context)


def secret_box(secret: bytes, label: bytes, plain: bytes, aad: bytes) -> bytes:
    """Seal with a key derived from a shared secret (invite codes). Fresh random nonce per message."""
    nonce = os.urandom(12)
    return nonce + aead_seal(hkdf(secret, b"turtle-mesh-2 secret", label, 32), nonce, plain, aad)


def secret_open(secret: bytes, label: bytes, blob: bytes, aad: bytes) -> bytes:
    if len(blob) < 28:
        raise CryptoError("does not check out")
    return aead_open(hkdf(secret, b"turtle-mesh-2 secret", label, 32), blob[:12], blob[12:], aad)
