"""dna.py — Turtle's DNA: signed snapshots of what makes this turtle itself, restore, move to another Mac, password.
0.2 M5 (plans/MESH_IMMUNE_PLAN.md "M5" + red-team M5 revisions; owner decisions 5 and 6, 2026-12-24). Stdlib only.

DNA (small; what the turtle IS, never its work):
  turtle folder: the organism settings (roster, organism.json, endpoints, rules source + generated), every charter and
    agent setting the safety checks watch (core/turtle/immune.dna_files: CLAUDE.md, AGENTS.md link, .claude/...),
    every CANON.md, the router's provider list (no API keys: they stay in the app's Keychain items) and the walls /
    surprises / archive dashboards (state.json; not the payloads).
  private state (~/.local/state/organism/<id>/): the person's settings (control, capabilities, folders, loops, owner
    wall ledger and grants, own-browser settings), the artifacts ledger (not the files), the mesh identity, link
    secrets and project keys (mesh/: small .json/.jsonl/.key files; never mailboxes, pieces, received copies).
  Left out: work files, logs, models, caches, quarantine, alerts. Files over FILE_MAX, or beyond TOTAL_MAX, are
  listed as skipped in the snapshot.

A .turtledna file: MAGIC | header (one JSON line) | "\n" | body | Ed25519 signature (64 bytes) over everything before.
  body = the payload (a gzip tar: manifest.json + tree/<path> + private/<path> [+ keys.json in an export]) encrypted
  with a fresh content key DK: SHAKE-256 keystream + HMAC-SHA256 tag over header + ciphertext (encrypt-then-MAC, the
  construction core/mesh/share.py uses for pieces; fast without third-party libraries). DK travels in header.wrap:
    keychain  DK sealed (ChaCha20-Poly1305) with a key from the turtle's box key; the box key and the signing key are
              the Mac app's own Keychain items (TURTLE_KEYS=app: the app hands them on stdin, `--keys-stdin`); without
              the app (Linux, a terminal) they sit in dna.noindex/keys.json, mode 600.
    password  DK sealed to an X25519 key derived from the password (scrypt N=2^17 r=8 p=1, 16-byte salt; parameters
              bound into the wrap and the header): new snapshots need no password, opening one does. No recovery.
    code      exports without a password: a one-time 105-bit transfer code shown once (typed on the other Mac).
  header.seq: signed sequence number; the highest seen is kept here and by the app (Keychain), so an older snapshot
  is never taken for the newest one without a warning (rollback).

Where: <private state>/<organism id>/dna.noindex/ (no Spotlight); every task is denied reading and writing it
(core/turtle/access.py SEALED). Only the person runs these commands (refused inside a task or member session).

  organism turtle dna app-state                          JSON for the app (snapshots, password, moved, keys mode)
  organism turtle dna snapshot [--reason R]              take one now
  organism turtle dna auto                               take one if the DNA changed (at most hourly; not while a
                                                         safety alert about the DNA is open)
  organism turtle dna list | verify <id>
  organism turtle dna restore <id> [--older-ok]          put the turtle back as it was (a snapshot of now first)
  organism turtle dna export --out FILE [--for-move]     always encrypted: password, else a transfer code
  organism turtle dna import FILE --into DIR             another Mac: a turtle from an export (empty DIR)
  organism turtle dna password set|change|remove         stdin JSON {password, confirm, old, sentence}
  organism turtle dna held [--put-back]                  after an import: what was held back | put it back (checked)
  organism turtle dna moved --undo                       this turtle did not move after all (stdin JSON {sentence})
Secrets (passwords, codes) come on stdin as one JSON line (--secret-stdin), never as arguments.
"""
from __future__ import annotations

import base64
import contextlib
import fcntl
import gzip
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import stat
import sys
import tarfile
import zlib
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(KIT / "lib"))
import launch  # noqa: E402 - how to start the organism command on this OS (lib/launch.py)
sys.path.insert(0, str(KIT / "core" / "mesh"))

DIR = "dna.noindex"
MAGIC = b"TURTLEDNA1\n"
VERSION = 1
SUFFIX = ".turtledna"
KEEP = 10                         # newest snapshots kept, besides one per day / week (_prune)
FILE_MAX = 2 * 1024 * 1024        # one DNA file; larger ones are listed as skipped (starting values, one place)
TOTAL_MAX = 64 * 1024 * 1024
HEADER_MAX = 64 * 1024
AUTO_EVERY = 3600                 # `dna auto` at most hourly
SCRYPT = {"n": 2 ** 17, "r": 8, "p": 1}
SCRYPT_MAXMEM = 256 * 1024 * 1024
CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"     # 32 symbols (no 0/O, 1/I): 5 bits each
CODE_LEN = 21                                       # 105 bits (red-team M5: >= 100)
PASSWORD_MIN = 12
SENTENCE = "I understand that if I lose this password my turtle cannot be recovered"
WARNING = ("If you lose this password, nobody can open your turtle's snapshots or exports: not you, not us, not "
           "anyone. There is no reset and no back door. Your turtle on this Mac keeps working; its saved copies "
           "become useless.")

TREE_EXTRA = (".organism/router/providers.json", "walls/state.json", "surprises/state.json", "archive/state.json")
VOLATILE = ("walls/state.json", "surprises/state.json", "archive/state.json")   # change in normal work: kept in a
#   snapshot, never a reason for a new automatic one (red-team M5 M5)
PRIVATE_TURTLE = ("control.json", "capabilities.json", "folders.json", "loops.json", "owner_private_v1.json",
                  "own_browser.json", "caps.json", "artifact_ledger.jsonl", "artifacts.jsonl")
PRIVATE_BASE = ("owner_walls.json",)     # owner_seal.py keeps the owner-wall seal ledger in the private base
# what restore and import may write: only paths `collect` could have produced (red-team M5 B1); records (.jsonl,
# append-only) are written on import but a restore keeps the current ones (minor 9)
MESH_SUFFIXES = (".json", ".jsonl", ".key")
MESH_SKIP_DIRS = {"x", "copy", "in", "out", "logs", "log", "tmp", "pieces", "received", "inbox", "outbox"}
MESH_SKIP_NAMES = {"moved_skipped.json"}
# A restore never loosens a closing decision the person (or a safety check) made since the snapshot (CHECK_020_RC
# C-B1). Kept as they are now: the mesh (links, blocked and removed turtles, a mesh left, sharing pauses, ask-first,
# used offer ids, project keys) and the owner-wall seals. Merged to the closed side: these three (own-browser Stop and
# "never" sites, switched-off abilities, helper holds, the sandbox, a paused turtle).
RESTORE_MERGED = ("turtle/own_browser.json", "turtle/capabilities.json", "turtle/control.json")
RESTORE_NOTE = ("Charters, helper settings, rules, CANON, shared folders, loops and the AI tools' settings went back to "
                "that moment; files made since were moved aside, not deleted. Kept as they are now: connections to "
                "other turtles (links, blocked or removed turtles, leaving the mesh, sharing pauses), owner-wall "
                "records, safe mode and the records of what happened. Never loosened: a browser Stop or a site set to "
                "never, abilities you switched off, helper holds, the sandbox, a paused turtle.")


class Refused(Exception):
    """Said to the person as it is."""


class WrongSecret(Refused):
    pass


# ------------------------------------------------------------------ small helpers
def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _session() -> bool:
    import owner_seal
    return owner_seal.in_session()


def private_base(root: Path) -> Path:
    import owner_seal
    return owner_seal.private_base(Path(root))


def base(root: Path) -> Path:
    d = private_base(root) / DIR
    if d.is_symlink():
        raise Refused(f"{d} is a link")
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    (d / "snapshots").mkdir(exist_ok=True, mode=0o700)
    return d


@contextlib.contextmanager
def _locked(b: Path):
    fd = os.open(b / ".lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _rj(p: Path, default):
    try:
        v = json.loads(p.read_text())
        return v if isinstance(v, type(default)) else default
    except (OSError, ValueError):
        return default


def _write_private(p: Path, data: bytes, mode: int = 0o600) -> None:
    """Atomic, never through a link, fsynced."""
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.tmp.{os.getpid()}.{secrets.token_hex(3)}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, p)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _wj(p: Path, obj) -> None:
    _write_private(p, (json.dumps(obj, indent=1, sort_keys=True) + "\n").encode())


def _state(b: Path) -> dict:
    return _rj(b / "state.json", {})


# ------------------------------------------------------------------ keys
def _app_mode() -> bool:
    return os.environ.get("TURTLE_KEYS") == "app"


def _hex32(v) -> bytes | None:
    if isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v):
        return bytes.fromhex(v)
    return None


class Keys:
    """box: wraps DK in keychain mode; sign: Ed25519 seed; seq: the highest sequence number the keeper has seen."""

    def __init__(self, box: bytes, sign: bytes, seq: int = 0, source: str = "file"):
        self.box, self.sign, self.seq, self.source = box, sign, int(seq or 0), source

    @property
    def sign_pub(self) -> bytes:
        import crypto2
        return crypto2.ed_public(self.sign)

    def as_json(self) -> dict:
        return {"box": self.box.hex(), "sign": self.sign.hex(), "seq": self.seq}


def keys_from_line(line: str) -> Keys | None:
    """The app's stdin line {"dna": {"box", "sign", "seq"}} (more keys may sit next to "dna")."""
    try:
        d = json.loads(line or "{}").get("dna")
    except (ValueError, AttributeError):
        return None
    if not isinstance(d, dict):
        return None
    box, sign = _hex32(d.get("box")), _hex32(d.get("sign"))
    if not box or not sign:
        return None
    try:
        seq = max(0, int(d.get("seq") or 0))
    except (TypeError, ValueError):
        seq = 0
    return Keys(box, sign, seq, "app")


def file_keys(b: Path, create: bool = True) -> Keys | None:
    """Without the app (Linux, a terminal): keys.json in dna.noindex, mode 600 (said in docs/TURTLE.md)."""
    p = b / "keys.json"
    d = _rj(p, {})
    box, sign = _hex32(d.get("box")), _hex32(d.get("sign"))
    if box and sign:
        return Keys(box, sign, int(d.get("seq") or 0), "file")
    if not create:
        return None
    k = Keys(secrets.token_bytes(32), secrets.token_bytes(32), 0, "file")
    _wj(p, k.as_json())
    return k


def get_keys(b: Path, line: str | None) -> Keys:
    if line is not None:
        k = keys_from_line(line)
        if k:
            return k
        raise Refused("the app did not hand over the snapshot keys (Keychain locked or declined?)")
    if _app_mode():
        raise Refused("the app holds the snapshot keys: run this from the app")
    return file_keys(b)


# ------------------------------------------------------------------ crypto (stdlib)
def _xor(a: bytes, k: bytes) -> bytes:
    return (int.from_bytes(a, "big") ^ int.from_bytes(k, "big")).to_bytes(len(a), "big") if a else b""


def _ks(dk: bytes) -> tuple[bytes, bytes]:
    return (hmac.new(dk, b"turtle-dna enc", hashlib.sha256).digest(),
            hmac.new(dk, b"turtle-dna mac", hashlib.sha256).digest())


def _enc(dk: bytes, nonce: bytes, header: bytes, plain: bytes) -> bytes:
    ek, mk = _ks(dk)
    ct = _xor(plain, hashlib.shake_256(ek + nonce).digest(len(plain))) if plain else b""
    return ct + hmac.new(mk, header + ct, hashlib.sha256).digest()


def _dec(dk: bytes, nonce: bytes, header: bytes, body: bytes) -> bytes:
    if len(body) < 32:
        raise Refused("the snapshot is damaged")
    ek, mk = _ks(dk)
    ct, tag = body[:-32], body[-32:]
    if not hmac.compare_digest(tag, hmac.new(mk, header + ct, hashlib.sha256).digest()):
        raise Refused("the snapshot is damaged or was changed")
    return _xor(ct, hashlib.shake_256(ek + nonce).digest(len(ct))) if ct else b""


def _wrap_ctx(h: dict, wrap_public: dict) -> bytes:
    """Bound into every wrap: who, which, what kind, and the wrap's own parameters (KDF, public keys)."""
    core = {k: h.get(k) for k in ("v", "kind", "org_id", "seq", "created_at", "sign_pub")}
    return b"turtle-dna wrap v1|" + json.dumps([core, wrap_public], sort_keys=True).encode()


def scrypt_key(password: str, salt: bytes, params: dict) -> bytes:
    if params != SCRYPT:
        raise Refused("unknown password settings in this file")
    return hashlib.scrypt(norm_pw(password).encode("utf-8"), salt=salt, n=params["n"], r=params["r"], p=params["p"],
                          maxmem=SCRYPT_MAXMEM, dklen=32)


def password_priv(password: str, salt: bytes, params: dict) -> bytes:
    import crypto2
    return crypto2.hkdf(scrypt_key(password, salt, params), b"turtle-dna password v1", b"x25519", 32)


def _wrap(h: dict, dk: bytes, how: dict) -> dict:
    """how: {"mode": "keychain", "box"} | {"mode": "password", "pub", "salt"} | {"mode": "code", "code"}."""
    import crypto2
    mode = how["mode"]
    if mode == "keychain":
        pub = {"mode": "keychain"}
        k = crypto2.hkdf(how["box"], b"turtle-dna keychain v1", b"wrap", 32)
        nonce = secrets.token_bytes(12)
        return {**pub, "nonce": nonce.hex(), "wrapped": crypto2.aead_seal(k, nonce, dk, _wrap_ctx(h, pub)).hex()}
    if mode == "password":
        eph = secrets.token_bytes(32)
        eph_pub = crypto2.x25519_public(eph)
        pub = {"mode": "password", "kdf": {"name": "scrypt", **SCRYPT, "salt": how["salt"].hex()},
               "pub": how["pub"].hex(), "eph": eph_pub.hex()}
        k = crypto2.wrap_key(eph, eph_pub, how["pub"], _wrap_ctx(h, pub))
        return {**pub, "wrapped": crypto2.aead_seal(k, crypto2.NONCE0, dk, _wrap_ctx(h, pub)).hex()}
    if mode == "code":
        salt = secrets.token_bytes(16)
        pub = {"mode": "code", "kdf": {"name": "hkdf-sha256", "salt": salt.hex()}}
        k = crypto2.hkdf(_code_bytes(how["code"]), salt, b"turtle-dna code v1", 32)
        return {**pub, "wrapped": crypto2.aead_seal(k, crypto2.NONCE0, dk, _wrap_ctx(h, pub)).hex()}
    raise ValueError(mode)


def _unwrap(h: dict, secret: dict) -> bytes:
    """secret: {"box": bytes} for keychain, {"password": str} | {"priv": bytes}, {"code": str}."""
    import crypto2
    w = h.get("wrap") or {}
    mode = w.get("mode")
    pub = {k: v for k, v in w.items() if k not in ("wrapped", "nonce")}
    try:
        wrapped = bytes.fromhex(w.get("wrapped") or "")
        if mode == "keychain":
            if not secret.get("box"):
                raise WrongSecret("this snapshot needs this turtle's keys")
            k = crypto2.hkdf(secret["box"], b"turtle-dna keychain v1", b"wrap", 32)
            return crypto2.aead_open(k, bytes.fromhex(w["nonce"]), wrapped, _wrap_ctx(h, pub))
        if mode == "password":
            kdf = w.get("kdf") or {}
            params = {"n": kdf.get("n"), "r": kdf.get("r"), "p": kdf.get("p")}
            priv = secret.get("priv")
            if priv is None:
                if not isinstance(secret.get("password"), str):
                    raise WrongSecret("this file is locked with your password")
                priv = password_priv(secret["password"], bytes.fromhex(kdf["salt"]), params)
            if crypto2.x25519_public(priv) != bytes.fromhex(w["pub"]):
                raise WrongSecret("that is not the password this file was locked with")
            eph = bytes.fromhex(w["eph"])
            k = crypto2.hkdf(crypto2.x25519(priv, eph), crypto2.WRAP_SALT,      # = crypto2.wrap_key, other side
                             eph + crypto2.x25519_public(priv) + hashlib.sha256(_wrap_ctx(h, pub)).digest(), 32)
            return crypto2.aead_open(k, crypto2.NONCE0, wrapped, _wrap_ctx(h, pub))
        if mode == "code":
            if not isinstance(secret.get("code"), str):
                raise WrongSecret("this export is locked with a transfer code")
            k = crypto2.hkdf(_code_bytes(secret["code"]), bytes.fromhex(w["kdf"]["salt"]), b"turtle-dna code v1", 32)
            return crypto2.aead_open(k, crypto2.NONCE0, wrapped, _wrap_ctx(h, pub))
    except WrongSecret:
        raise
    except crypto2.CryptoError:
        raise WrongSecret("that code or key does not open this file" if mode != "keychain"
                          else "this snapshot was not made with this turtle's keys")
    except (KeyError, ValueError, TypeError):
        raise Refused("the file's lock information is damaged")
    raise Refused(f"unknown lock kind {mode!r}")


def new_code() -> str:
    raw = "".join(secrets.choice(CODE_CHARS) for _ in range(CODE_LEN))
    return "-".join(raw[i:i + 3] for i in range(0, CODE_LEN, 3))


def _code_bytes(code: str) -> bytes:
    c = re.sub(r"[\s-]", "", str(code).upper())
    if len(c) != CODE_LEN or any(ch not in CODE_CHARS for ch in c):
        raise WrongSecret(f"a transfer code has {CODE_LEN} letters and digits (groups of 3)")
    return c.encode()


COMMON = ("password", "passw0rd", "iloveyou", "letmein", "welcome", "monkey", "dragon", "sunshine", "princess",
          "football", "baseball", "superman", "trustno1", "whatever", "freedom", "starwars", "master", "shadow",
          "turtle", "coherent", "admin", "secret", "changeme", "qwerty", "abc123", "summer", "winter", "spring",
          "autumn", "qazwsx", "hello", "login", "michael", "jordan", "liverpool", "pokemon", "ninja", "passwort",
          "january", "february", "march", "april", "june", "july", "august", "september", "october", "november",
          "december", "asdfgh", "asdfghjkl", "zaqwsx", "zaqxsw", "abcd")
RUNS = ("abcdefghijklmnopqrstuvwxyz", "zyxwvutsrqponmlkjihgfedcba", "01234567890", "09876543210",
        "qwertyuiopasdfghjklzxcvbnm", "mnbvcxzlkjhgfdsapoiuytrewq", "1qaz2wsx3edc4rfv5tgb", "qazwsxedcrfvtgbyhn")


def norm_pw(pw: str) -> str:
    """The same password typed on another Mac or keyboard gives the same key (Unicode NFC; red-team M5 minor 3)."""
    import unicodedata
    return unicodedata.normalize("NFC", pw)


def password_problem(pw) -> str | None:
    """Minimum strength (red-team M5). None = acceptable."""
    if not isinstance(pw, str) or len(norm_pw(pw)) < PASSWORD_MIN:
        return f"use at least {PASSWORD_MIN} characters (a few unrelated words work well)"
    low = norm_pw(pw).lower()
    if len(set(low)) < 6:
        return "use more different characters"
    if low.isdigit() or any(low == (low[:n] * (len(low) // n + 1))[:len(low)] for n in range(1, len(low) // 2 + 1)):
        return "that is too easy to guess: try a few unrelated words"
    squashed = re.sub(r"(.)\1+", r"\1", low)          # "aaaaaabcdefg" -> "abcdefg"
    if len(squashed) < 8 or any(squashed in r for r in RUNS):
        return "that is too easy to guess: try a few unrelated words"
    raw_core = re.sub(r"[^a-z]", "", low)
    if raw_core in COMMON or len(set(raw_core)) < 5 or any(len(raw_core) >= 6 and raw_core in r for r in RUNS):
        return "that is too easy to guess: try a few unrelated words"
    leet = low.translate(str.maketrans("@4310$5!7+", "aaeiossitt"))
    core = re.sub(r"[^a-z]", "", leet)
    stripped = re.sub(r"[0-9\W_]+$", "", low).translate(str.maketrans("@4310$5!7+", "aaeiossitt"))
    if re.sub(r"[^a-z]", "", stripped) in COMMON:
        return "that is too easy to guess: try a few unrelated words"
    if stripped in COMMON or core in COMMON or any(low in r or (len(core) >= 8 and core in r) for r in RUNS):
        return "that is too easy to guess: try a few unrelated words"
    if any(core.startswith(w) and len(core) - len(w) < 5 for w in COMMON):
        return "that is too easy to guess: try a few unrelated words"
    for bad in COMMON:
        if bad in leet and len(re.sub(r"[0-9\W_]", "", leet.replace(bad, ""))) < 4:
            return "that is too easy to guess: try a few unrelated words"
    return None


# ------------------------------------------------------------------ the file
def pack(h: dict, payload: bytes, dk: bytes, sign: bytes) -> bytes:
    import crypto2
    hb = json.dumps(h, sort_keys=True, separators=(",", ":")).encode()
    if b"\n" in hb or len(hb) > HEADER_MAX:
        raise ValueError("header")
    body = _enc(dk, bytes.fromhex(h["nonce"]), hb, payload)
    pre = MAGIC + hb + b"\n" + body
    return pre + crypto2.ed_sign(sign, hashlib.sha256(pre).digest())


def parse(blob: bytes) -> tuple[dict, bytes, bytes, bytes]:
    """-> (header, header bytes, body, signed prefix). Structure only; nothing is trusted yet."""
    if not blob.startswith(MAGIC) or len(blob) < len(MAGIC) + 2 + 64:
        raise Refused("this is not a Turtle snapshot or export")
    nl = blob.find(b"\n", len(MAGIC), len(MAGIC) + HEADER_MAX + 1)
    if nl < 0:
        raise Refused("this is not a Turtle snapshot or export")
    hb = blob[len(MAGIC):nl]
    try:
        h = json.loads(hb)
    except ValueError:
        raise Refused("the file's header is damaged")
    if not isinstance(h, dict) or h.get("v") != VERSION:
        raise Refused("this file was made by a different Turtle version")
    ok = (h.get("kind") in ("snapshot", "export") and isinstance(h.get("org_id"), str)
          and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", h["org_id"]) and h["org_id"] not in (".", "..")
          and type(h.get("seq")) is int and h["seq"] >= 0 and isinstance(h.get("name"), str)
          and isinstance(h.get("created_at"), str) and isinstance(h.get("wrap"), dict)
          and isinstance(h.get("nonce"), str) and re.fullmatch(r"[0-9a-f]{32}", h["nonce"]))
    if not ok:
        raise Refused("the file's header is damaged")
    h["name"] = clean_name(h["name"])
    return h, hb, blob[nl + 1:-64], blob[:-64]


def clean_name(name: str) -> str:
    """No control, bidi or format characters in a name shown to the person (red-team M5 M1)."""
    import unicodedata
    return "".join(c for c in str(name) if unicodedata.category(c)[0] != "C")[:80].strip() or "Turtle"


def check_sig(blob: bytes, pub: bytes) -> bool:
    import crypto2
    return crypto2.ed_verify(pub, hashlib.sha256(blob[:-64]).digest(), blob[-64:])


def open_blob(blob: bytes, secret: dict, sign_pub: bytes | None) -> tuple[dict, dict, dict]:
    """-> (header, manifest, {member name: bytes}). sign_pub None = check against the key in the header (an export on a
    new Mac; the person sees its fingerprint); else the signature must be by this turtle's key."""
    h, hb, body, _pre = parse(blob)
    want = sign_pub if sign_pub is not None else _hex32(h.get("sign_pub"))
    if not want or not check_sig(blob, want):
        raise Refused("the signature does not check out: this file was not made by this turtle, or it was changed")
    if sign_pub is not None and h.get("sign_pub") != sign_pub.hex():
        raise Refused("this snapshot was signed by another turtle")
    dk = _unwrap(h, secret)
    payload = _dec(dk, bytes.fromhex(h["nonce"]), hb, body)
    return (h, *_untar(payload))


def _untar(payload: bytes) -> tuple[dict, dict]:
    members: dict[str, bytes] = {}
    total = 0
    try:
        d = zlib.decompressobj(16 + zlib.MAX_WBITS)      # gzip; capped while inflating (red-team M5 minor 8)
        cap = TOTAL_MAX + 8 * 1024 * 1024
        raw = d.decompress(payload, cap)
        if d.unconsumed_tail or len(raw) >= cap:
            raise Refused("the snapshot is larger than any Turtle makes")
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as tf:
            for m in tf.getmembers():
                if not m.isfile():
                    raise Refused("unexpected entry in the snapshot")
                n = m.name
                if n.startswith("/") or ".." in n.split("/") or n in members:
                    raise Refused("unexpected entry in the snapshot")
                total += m.size
                if total > TOTAL_MAX + 4 * 1024 * 1024:
                    raise Refused("the snapshot is larger than any Turtle makes")
                members[n] = tf.extractfile(m).read()
    except (OSError, tarfile.TarError, EOFError, zlib.error):
        raise Refused("the snapshot's contents are damaged")
    try:
        man = json.loads(members.pop("manifest.json"))
    except (KeyError, ValueError):
        raise Refused("the snapshot has no list of its files")
    for f in man.get("files") or []:
        name = f"{f.get('area')}/{f.get('path')}"
        if f.get("link") is None:
            if name not in members or hashlib.sha256(members[name]).hexdigest() != f.get("sha256"):
                raise Refused(f"the snapshot's copy of {f.get('path')} does not match its list")
    return man, members


def _tar(man: dict, files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:", format=tarfile.PAX_FORMAT) as tf:
        for name, data in [("manifest.json", json.dumps(man, sort_keys=True).encode()), *sorted(files.items())]:
            ti = tarfile.TarInfo(name)
            ti.size, ti.mode, ti.mtime = len(data), 0o600, 0
            tf.addfile(ti, io.BytesIO(data))
    return gzip.compress(buf.getvalue(), mtime=0)


# ------------------------------------------------------------------ what DNA is
def _rel_ok(rel: str) -> bool:
    return bool(rel) and not rel.startswith("/") and ".." not in rel.split("/") and "\x00" not in rel


def _member_dirs(root: Path) -> list[Path]:
    dirs = [root]
    if not (Path(root) / ".organism" / "registry.json").is_file():
        return dirs
    try:
        sys.path.insert(0, str(KIT / "core" / "registry"))
        import reg
        for m in reg.load(root).get("members", []):
            with contextlib.suppress(Exception):
                d = reg.member_dir(root, m)
                if d not in dirs:
                    dirs.append(d)
    except (Exception, SystemExit):      # noqa: BLE001
        pass
    return dirs


def collect(root: Path) -> list[tuple[str, str, Path]]:
    """[(area, relative path, path)]: area "tree" (relative to the turtle folder) or "private" (relative to
    ~/.local/state/organism/<id>). Links are listed, never followed. Only what lies inside the two places."""
    import immune
    root = Path(root)
    rr = root.resolve()
    out: list[tuple[str, str, Path]] = []
    seen = set()

    def add(area, top: Path, p: Path):
        try:
            rel = p.relative_to(top).as_posix() if area == "private" else os.path.relpath(p, root).replace(os.sep, "/")
        except ValueError:
            return
        if not _rel_ok(rel) or (area, rel) in seen:
            return
        if area == "tree":
            try:
                par = p.parent.resolve()
            except OSError:
                return
            if par != rr and rr not in par.parents:      # a folder link out of the turtle folder
                return
        seen.add((area, rel))
        out.append((area, rel, p))

    for p in immune.dna_files(root):
        if str(p).startswith(str(root) + os.sep) or p.parent == root:
            add("tree", root, p)
    for d in _member_dirs(root):
        for n in ("CANON.md",):
            q = d / n
            if q.is_file() or q.is_symlink():
                add("tree", root, q)
    for rel in TREE_EXTRA:
        q = root / rel
        if q.is_file() and not q.is_symlink():
            add("tree", root, q)
    pb = private_base(root)
    for n in PRIVATE_TURTLE:
        q = pb / "turtle" / n
        if q.is_file() and not q.is_symlink():
            add("private", pb, q)
    for n in PRIVATE_BASE:
        q = pb / n
        if q.is_file() and not q.is_symlink():
            add("private", pb, q)
    mh = pb / "mesh"
    if mh.is_dir() and not mh.is_symlink():
        for dp, dns, fns in os.walk(mh):
            dns[:] = sorted(x for x in dns if x not in MESH_SKIP_DIRS and not x.startswith(".")
                            and not (Path(dp) / x).is_symlink())
            for fn in sorted(fns):
                q = Path(dp) / fn
                if fn.endswith(MESH_SUFFIXES) and fn not in MESH_SKIP_NAMES and not fn.startswith(".") \
                        and q.is_file() and not q.is_symlink():
                    add("private", pb, q)
    return out


def _read_nofollow(p: Path, limit: int) -> bytes | None:
    try:
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as fh:
        if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
            return None
        data = fh.read(limit + 1)
    return data if len(data) <= limit else b""


def gather(root: Path) -> tuple[dict, dict[str, bytes]]:
    """-> (manifest, members). Within FILE_MAX / TOTAL_MAX; what does not fit is listed in manifest.skipped."""
    files, members, skipped, total = [], {}, [], 0
    for area, rel, p in collect(root):
        if p.is_symlink():
            try:
                t = os.readlink(p)
            except OSError:
                continue
            files.append({"area": area, "path": rel, "link": t})
            continue
        data = _read_nofollow(p, FILE_MAX)
        if data is None:
            continue
        if data == b"" and p.stat().st_size > FILE_MAX:
            skipped.append({"area": area, "path": rel, "why": "too big"})
            continue
        if total + len(data) > TOTAL_MAX:
            skipped.append({"area": area, "path": rel, "why": "over the total"})
            continue
        total += len(data)
        try:
            mode = stat.S_IMODE(p.stat().st_mode) & 0o755
        except OSError:
            mode = 0o644
        files.append({"area": area, "path": rel, "sha256": hashlib.sha256(data).hexdigest(), "mode": mode,
                      "bytes": len(data)})
        members[f"{area}/{rel}"] = data
    man = {"v": VERSION, "files": files, "skipped": skipped, "bytes": total}
    return man, members


def fingerprint(man: dict) -> str:
    """What the DNA is now (paths + contents + links), leaving out the dashboards that change in normal work:
    equal fingerprints = nothing to snapshot."""
    rows = sorted((f["area"], f["path"], f.get("sha256") or "", f.get("link") or "") for f in man.get("files", [])
                  if not (f["area"] == "tree" and f["path"] in VOLATILE))
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


# ------------------------------------------------------------------ snapshots
def _org(root: Path) -> tuple[str, str]:
    import slot
    oid = slot.org_id(Path(root))
    name = _rj(Path(root) / ".organism" / "organism.json", {}).get("name") or "turtle"
    return oid, clean_name(name)


def _password(b: Path) -> dict | None:
    p = _rj(b / "password.json", {})
    return p if _hex32(p.get("pub")) and isinstance(p.get("salt"), str) else None


def _lock_for(b: Path, keys: Keys) -> dict:
    pw = _password(b)
    if pw:
        return {"mode": "password", "pub": bytes.fromhex(pw["pub"]), "salt": bytes.fromhex(pw["salt"])}
    return {"mode": "keychain", "box": keys.box}


def _head(p: Path) -> dict | None:
    try:
        with open(p, "rb") as fh:
            head = fh.read(len(MAGIC) + HEADER_MAX + 1)
        h = json.loads(head[len(MAGIC):head.index(b"\n", len(MAGIC))])
        return h if isinstance(h, dict) and type(h.get("seq")) is int else None
    except (OSError, ValueError):
        return None


def _snap_files(b: Path) -> list[Path]:
    """Oldest first, by the signed header's number (a renamed file does not jump the queue: red-team M5 minor 7)."""
    return sorted((b / "snapshots").glob(f"*{SUFFIX}"), key=lambda p: ((_head(p) or {}).get("seq", -1), p.name))


def _seq_of(p: Path) -> int:
    return (_head(p) or {}).get("seq", -1)


def _refuse_task():
    if _session():
        raise Refused("snapshots, restore and moves are the person's (the app or their own shell), not a task's")


def _task_running(root: Path) -> bool:
    try:
        import immune
        if not immune.store_exists(root):
            return False
        st = _rj(immune.base(root) / "state.json", {})
        run = st.get("running") if isinstance(st.get("running"), dict) else None
        return bool(run and time.time() - float(run.get("ts", 0)) <= immune.RUNNING_STALE)
    except Exception:      # noqa: BLE001
        return False


def _dna_alert_open(root: Path) -> bool:
    try:
        import immune
        if not immune.store_exists(root):
            return False
        return any(a.get("sensor") == "dna" for a in immune.alerts(root, open_only=True))
    except Exception:      # noqa: BLE001
        return False


def _keep_seq(b: Path, keys: Keys, seq: int) -> None:
    """Without the app the number is also kept with the keys (red-team M5 minor 2); the app keeps its own."""
    if keys.source == "file":
        keys.seq = max(keys.seq, seq)
        _wj(b / "keys.json", keys.as_json())


def snapshot(root: Path, keys: Keys, reason: str = "manual", man_members=None, keep: str | None = None) -> dict:
    """Take one. -> {"id", "seq", "created_at", "files", "bytes", "skipped", "unchanged": False}"""
    _refuse_task()
    root = Path(root)
    b = base(root)
    with _locked(b):
        _recover(b)
        st = _state(b)
        man, members = man_members or gather(root)
        oid, name = _org(root)
        seq = max(int(st.get("seq") or 0), keys.seq, *[_seq_of(p) for p in _snap_files(b)]) + 1
        h = {"v": VERSION, "kind": "snapshot", "org_id": oid, "name": name, "seq": seq, "created_at": _now(),
             "reason": str(reason)[:40], "files": len(man["files"]), "bytes": man["bytes"],
             "skipped": len(man["skipped"]), "sign_pub": keys.sign_pub.hex(), "nonce": secrets.token_bytes(16).hex()}
        dk = secrets.token_bytes(32)
        h["wrap"] = _wrap(h, dk, _lock_for(b, keys))
        blob = pack(h, _tar(man, members), dk, keys.sign)
        sid = f"{seq:06d}-{h['created_at'].replace(':', '').replace('-', '')}"
        _write_private(b / "snapshots" / f"{sid}{SUFFIX}", blob)
        st.update(seq=seq, sign_pub=keys.sign_pub.hex(), last_at=time.time(), last_fp=fingerprint(man),
                  last_id=sid)
        _wj(b / "state.json", st)
        _keep_seq(b, keys, seq)
        _prune(b, keep={sid, keep} - {None})
    return {"id": sid, "seq": seq, "created_at": h["created_at"], "files": h["files"], "bytes": h["bytes"],
            "skipped": man["skipped"][:50], "reason": h["reason"], "unchanged": False}


KEEP_DAYS = 7      # besides the 10 newest: the newest of each of the last 7 days and of the last 4 weeks
KEEP_WEEKS = 5     # (red-team M5 M5: 10 hourly snapshots alone cover about 10 active hours; the current week is
                   # one of them, so 5 reaches back a month)


def _prune(b: Path, keep=()) -> None:
    snaps = _snap_files(b)
    keepers = {p.stem for p in snaps[-KEEP:]} | set(keep)
    days, weeks = {}, {}
    for p in reversed(snaps):                 # newest first: the first seen per day / week is that period's newest
        at = (_head(p) or {}).get("created_at") or ""
        try:
            t = time.strptime(at, "%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            continue
        d = at[:10]
        w = time.strftime("%G-%V", t)
        if d not in days and len(days) < KEEP_DAYS:
            days[d] = p.stem
        if w not in weeks and len(weeks) < KEEP_WEEKS:
            weeks[w] = p.stem
    keepers |= set(days.values()) | set(weeks.values())
    for p in snaps:
        if p.stem not in keepers:
            with contextlib.suppress(OSError):
                p.unlink()


def auto(root: Path, keys: Keys) -> dict:
    """The app (hourly) and the Linux service check: a snapshot when the DNA changed since the last one, at most
    hourly, never while a task runs or a safety alert about the DNA is open (so a hijacked task's edits to watched
    files are not kept); the safety check runs first, so a change made between its 5-minute runs is seen (and
    alerted) before it could be kept. Older ones are thinned, not all dropped: 10 newest + one per day for a week + one per week
    for four weeks, so a change found days later still has a clean snapshot (CANON.md and the router's provider list
    are not watched by the safety checks; said in docs/TURTLE.md)."""
    _refuse_task()
    root = Path(root)
    b = base(root)
    st = _state(b)
    if _task_running(root):
        return {"taken": False, "why": "a task is running"}
    if time.time() - float(st.get("last_at") or 0) < AUTO_EVERY and _snap_files(b):
        return {"taken": False, "why": "taken within the hour"}
    try:      # the safety check looks first, so a snapshot never keeps an outside change it has not seen (C-M1)
        import immune
        if immune.store_exists(root) and not immune.tick(root).get("ok"):
            return {"taken": False, "why": "the safety check could not run"}
    except Exception:      # noqa: BLE001
        return {"taken": False, "why": "the safety check could not run"}
    if _dna_alert_open(root):
        return {"taken": False, "why": "a safety alert about the turtle's files is open"}
    mm = gather(root)
    if _snap_files(b) and fingerprint(mm[0]) == st.get("last_fp"):
        return {"taken": False, "why": "nothing changed"}
    return {"taken": True, **snapshot(root, keys, "auto", mm)}


def _info(p: Path) -> dict | None:
    try:
        with open(p, "rb") as fh:
            head = fh.read(len(MAGIC) + HEADER_MAX + 1)
        h = json.loads(head[len(MAGIC):head.index(b"\n", len(MAGIC))])
    except (OSError, ValueError):
        return {"id": p.stem, "damaged": True}
    return {"id": p.stem, "seq": h.get("seq"), "created_at": h.get("created_at"), "reason": h.get("reason"),
            "files": h.get("files"), "bytes": h.get("bytes"), "skipped": h.get("skipped"),
            "lock": (h.get("wrap") or {}).get("mode"), "size": p.stat().st_size}


def listing(root: Path) -> list[dict]:
    b = base(root)
    return [i for i in (_info(p) for p in reversed(_snap_files(b))) if i]


def _find(b: Path, sid: str) -> Path:
    if not re.fullmatch(r"[0-9]{6}-[0-9TZ]+", sid or ""):
        raise Refused("no such snapshot")
    p = b / "snapshots" / f"{sid}{SUFFIX}"
    if not p.is_file() or p.is_symlink():
        raise Refused("no such snapshot")
    return p


def _secret_for(h: dict, keys: Keys, secret: dict) -> dict:
    s = dict(secret or {})
    if (h.get("wrap") or {}).get("mode") == "keychain":
        s["box"] = keys.box
    return s


def verify(root: Path, keys: Keys, sid: str, secret: dict | None = None) -> dict:
    """Signature always (no secret needed); contents too when the secret is at hand (keychain mode: always)."""
    b = base(root)
    blob = _find(b, sid).read_bytes()
    h, *_ = parse(blob)
    if not check_sig(blob, keys.sign_pub) or h.get("sign_pub") != keys.sign_pub.hex():
        return {"id": sid, "ok": False, "why": "signature"}
    mode = (h.get("wrap") or {}).get("mode")
    if mode == "password" and not (secret or {}).get("password"):
        return {"id": sid, "ok": True, "contents_checked": False, "seq": h.get("seq")}
    try:
        open_blob(blob, _secret_for(h, keys, secret or {}), keys.sign_pub)
    except Refused as e:
        return {"id": sid, "ok": False, "why": str(e)}
    return {"id": sid, "ok": True, "contents_checked": True, "seq": h.get("seq")}


def allowed(area: str, rel: str) -> bool:
    """Only the kinds of path `collect` produces may be written by restore or import (red-team M5 B1): never .git,
    never Turtle's sealed stores (immune/quarantine/runtime keys), never anything else in the private base."""
    import immune
    if not _rel_ok(rel) or "\\" in rel:
        return False
    parts = rel.split("/")
    low = [x.lower() for x in parts]
    if area == "tree":
        if ".git" in low or "node_modules" in low:
            return False
        if rel in immune.DNA_SETTINGS or rel in TREE_EXTRA or rel.startswith("rules/generated/"):
            return True
        if ".organism" in low:
            return False
        if parts[-1] == "CANON.md":
            return True
        if any(rel == n or rel.endswith("/" + n) for n in immune.DNA_NAMES):
            return True
        return any(x in immune.AGENT_DIRS for x in parts[:-1])
    if area == "private":
        if rel in PRIVATE_BASE or (len(parts) == 2 and parts[0] == "turtle" and parts[1] in PRIVATE_TURTLE):
            return True
        return (parts[0] == "mesh" and len(parts) >= 2 and parts[-1].endswith(MESH_SUFFIXES)
                and parts[-1] not in MESH_SKIP_NAMES and not any(x in MESH_SKIP_DIRS or x.startswith(".")
                                                                  for x in parts[1:]))
    return False


def _blockers(top: Path, area: str, rel: str) -> list:
    """[(area, rel of the blocker, path)]: links or files where a folder of rel's path must be; a link at rel itself is
    simply replaced. A real folder at rel is refused (Refused)."""
    out = []
    p = top
    parts = rel.split("/")
    for i, part in enumerate(parts[:-1]):
        p = p / part
        if p.is_symlink() or (p.exists() and not p.is_dir()):
            out.append((area, "/".join(parts[:i + 1]), p))
            break
    else:
        q = top / rel
        if q.is_dir() and not q.is_symlink():
            raise Refused(f"{rel} is a folder now: move it away, then restore")
    return out


def _check_target(top: Path, rel: str) -> None:
    """Every folder on the way is a real folder or missing; the target is not a folder (checked before anything
    moves: red-team M5 minor 1)."""
    p = top
    for part in rel.split("/")[:-1]:
        p = p / part
        if p.is_symlink() or (p.exists() and not p.is_dir()):
            raise Refused(f"{rel}: something on the way is not a folder now")
    q = top / rel
    if q.is_dir() and not q.is_symlink():
        raise Refused(f"{rel} is a folder now")


def _safe_target(top: Path, rel: str) -> Path:
    """A path under top whose every existing parent is a real folder (never written through a link)."""
    if not _rel_ok(rel):
        raise Refused(f"refusing path {rel!r}")
    p = top
    for part in rel.split("/")[:-1]:
        p = p / part
        if p.is_symlink() or (p.exists() and not p.is_dir()):
            raise Refused(f"{rel}: something on the way is a link or a file")
        if not p.exists():
            p.mkdir(mode=0o700)
    return top / rel


def _link_ok(top: Path, rel: str, target: str) -> bool:
    """Relative, never up (a chain of links could climb out: recheck2 R4), and inside the folder."""
    if target.startswith("/") or "\x00" in target or "\\" in target:
        return False
    dest = os.path.normpath(os.path.join(os.path.dirname(os.path.join(str(top), rel)), target))
    return dest == str(top) or dest.startswith(str(top) + os.sep)


def _put(top: Path, f: dict, members: dict, exec_ok: bool = True, transform=None) -> None:
    p = _safe_target(top, f["path"])
    if f.get("link") is not None:
        if f["area"] != "tree" or not _link_ok(top, f["path"], f["link"]):
            return False                    # listed by the caller as a link left out
        tmp = p.with_name(f".{p.name}.dnalink.{secrets.token_hex(3)}")
        os.symlink(f["link"], tmp)
        os.replace(tmp, p)
        return
    data = members[f"{f['area']}/{f['path']}"]
    if transform:
        data = transform(f, data)
    mode = int(f.get("mode") or 0o644) & (0o755 if exec_ok else 0o644)
    if f["area"] == "private":
        mode = 0o600
    if p.is_symlink() or (p.exists() and not p.is_file()):
        if p.is_dir() and not p.is_symlink():
            raise Refused(f"{f['path']} is a folder now")
        p.unlink()
    _write_private(p, data, mode)


def _links_inside(top: Path, files: list, aside: Path | None = None) -> list[str]:
    """After writing: every link (and every link on its way, chains included) must really end inside top (recheck2
    R4). One that does not is moved aside (or removed on import) and listed; the step goes on (recheck3 R7)."""
    rt = os.path.realpath(top)
    bad = []
    for f in files:
        if f.get("link") is None or f["area"] != "tree":
            continue
        q = Path(top) / f["path"]
        if not q.is_symlink():
            continue
        real = os.path.realpath(q)
        if real != rt and not real.startswith(rt + os.sep):
            with contextlib.suppress(OSError):
                if aside is not None:
                    (aside / "links" / f["path"]).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    os.replace(q, aside / "links" / f["path"])
                else:
                    q.unlink()
            bad.append(f["path"])
    return bad


def _relink_agents(top: Path, paths: list[str]) -> None:
    """An AGENTS.md link set aside comes back as the scaffold's own link to the folder's CLAUDE.md (recheck5 B)."""
    for rel in paths:
        q = Path(top) / rel
        if q.name == "AGENTS.md" and not os.path.lexists(q) and (q.parent / "CLAUDE.md").is_file() \
                and not (q.parent / "CLAUDE.md").is_symlink():
            with contextlib.suppress(OSError):
                os.symlink("CLAUDE.md", q)


def _check_manifest(man: dict) -> None:
    for f in man.get("files") or []:
        if not isinstance(f, dict) or f.get("area") not in ("tree", "private") or not isinstance(f.get("path"), str):
            raise Refused("the snapshot's list of files is damaged")
        if not allowed(f["area"], f["path"]):
            raise Refused(f"the file lists a place Turtle never keeps in a snapshot: {f['area']}/{f['path'][:120]}")
        if f.get("link") is not None and (f["area"] != "tree" or not isinstance(f["link"], str)):
            raise Refused(f"{f['path']}: a link where Turtle keeps none")


def _paused_consent(f: dict, data: bytes) -> bytes:
    """mesh/consent.json written paused (import always; restore when this turtle moved away: red-team M5 M2)."""
    if f["area"] == "private" and f["path"] == "mesh/consent.json":
        try:
            c = json.loads(data)
            if isinstance(c, dict):
                c["paused"] = True
                return (json.dumps(c, indent=1) + "\n").encode()
        except ValueError:
            pass
    return data


@contextlib.contextmanager
def _mesh_locked(pb: Path):
    """The mesh's own lock while its files are rewritten (red-team M5 minor 10)."""
    m = pb / "mesh"
    if not m.is_dir() or m.is_symlink():
        yield
        return
    fh = open(m / ".lock", "a")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fh, fcntl.LOCK_UN)
        fh.close()


def _kept_on_restore(area: str, rel: str) -> bool:
    """Never written or moved aside by a restore: append-only records, the mesh, the owner-wall seals (C-B1)."""
    return rel.endswith(".jsonl") or (area == "private" and (rel.split("/")[0] == "mesh" or rel in PRIVATE_BASE))


def _jd(data: bytes | None) -> dict | None:
    try:
        v = json.loads(data) if data is not None else {}
    except ValueError:
        return None
    return v if isinstance(v, dict) else None


def _closed_side(rel: str, snap: bytes, cur: bytes | None) -> bytes:
    """The snapshot's version of a RESTORE_MERGED file, never more open than the current one (C-B1)."""
    s, c = _jd(snap), _jd(cur) or {}
    if s is None:                       # a damaged copy in the snapshot: what is there now stays
        return cur if cur is not None else snap
    o = dict(s)
    if rel == "turtle/own_browser.json":
        ss = s.get("sites") if isinstance(s.get("sites"), dict) else {}
        cs = c.get("sites") if isinstance(c.get("sites"), dict) else {}
        sites = {h: "never" for d in (cs, ss) for h, v in d.items() if v == "never"}
        sites.update({h: "always" for h, v in ss.items() if v == "always" and cs.get(h) == "always"
                      and h not in sites})
        o["sites"] = sites
        o["stopped"] = bool(s.get("stopped") or c.get("stopped"))
        if c.get("stopped") and "stop_at" in c:
            o["stop_at"] = c["stop_at"]
        o["once"] = {}                  # a yes for one turn never comes back
        o["asks"] = c.get("asks") if isinstance(c.get("asks"), dict) else {}
    elif rel == "turtle/capabilities.json":
        import access
        son = s.get("on") if isinstance(s.get("on"), dict) else {}
        con = c.get("on") if isinstance(c.get("on"), dict) else {}

        def eff(on, k):
            return bool(on.get(k, access.DEFAULT_ON.get(k, False)))
        o["on"] = {k: eff(son, k) and eff(con, k) for k in sorted(set(son) | set(con))}
    elif rel == "turtle/control.json":
        def ids(d, k):
            v = d.get(k)
            return {x for x in v if isinstance(x, str)} if isinstance(v, list) else set()
        held = ids(c, "held") | (ids(s, "held") - ids(s, "taint_held"))
        if held or "held" in s or "held" in c:
            o["held"] = sorted(held)
        if "taint_held" in s or "taint_held" in c:
            o["taint_held"] = sorted(ids(c, "taint_held"))     # safe-mode holds follow taint.json, kept as now
        if c.get("paused"):
            o["paused"] = c["paused"]
        st = dict(s.get("settings")) if isinstance(s.get("settings"), dict) else None
        cst = c.get("settings") if isinstance(c.get("settings"), dict) else {}
        if st is not None and str(st.get("sandbox", "on")) == "off" and str(cst.get("sandbox", "on")) != "off":
            st["sandbox"] = "on"
            o["settings"] = st
    if cur is not None and _jd(cur) == o:
        return cur
    return (json.dumps(o, indent=1, sort_keys=True) + "\n").encode()


def restore(root: Path, keys: Keys, sid: str, secret: dict | None = None, older_ok: bool = False,
            app_seq: int | None = None) -> dict:
    """Put the turtle's DNA back as it was in snapshot sid. A snapshot of now is taken first (undo = restore that).
    DNA files that exist now but not in the snapshot are moved aside (never deleted) into dna.noindex/moved-aside/.
    Kept as they are now: files the snapshot skipped (too big), the append-only records (.jsonl), the mesh and the
    owner-wall seals; own-browser, abilities and control settings never come back more open than now (C-B1)."""
    _refuse_task()
    root = Path(root)
    if _task_running(root):
        raise Refused("a task is running: stop it first, then restore")
    b = base(root)
    with _locked(b):
        _recover(b)
    p = _find(b, sid)
    blob = p.read_bytes()
    h, man, members = open_blob(blob, _secret_for(parse(blob)[0], keys, secret or {}), keys.sign_pub)
    if h.get("kind") != "snapshot" or h.get("org_id") != _org(root)[0]:
        raise Refused("this snapshot belongs to another turtle")
    _check_manifest(man)
    roster_dirs = _roster_check(root, man, members)
    newest = max([i.get("seq") or 0 for i in listing(root)] + [0])
    highest = max(newest, int(_state(b).get("seq") or 0), int(app_seq or 0), keys.seq)
    if int(h["seq"]) < highest and not older_ok:
        why = ("newer snapshots exist" if newest > int(h["seq"]) else
               f"the newest snapshot this turtle made (number {highest}) is missing")
        raise Refused(f"this is an older snapshot ({why}): confirm to go back to it")
    pb = private_base(root)
    tops = {"tree": root, "private": pb}
    records = {(f["area"], f["path"]) for f in man["files"] if _kept_on_restore(f["area"], f["path"])}
    blockers = []                                # links / files where a folder must be: moved aside, never written
    for f in man["files"]:                       # through (red-team recheck minor 2); a folder where a file goes
        if (f["area"], f["path"]) not in records:    # is refused, before anything moves
            blockers += _blockers(tops[f["area"]], f["area"], f["path"])
    blockers += _roster_links(root, roster_dirs)
    pre = snapshot(root, keys, "before restore", keep=sid)
    want = {(f["area"], f["path"]) for f in man["files"]}
    want |= {(x.get("area"), x.get("path")) for x in man.get("skipped") or [] if isinstance(x, dict)}
    aside = b / "moved-aside" / (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + secrets.token_hex(3))
    aside_rows, written, kept = [], [], []
    try:
        with _mesh_locked(pb):
            for area, rel, q in dict.fromkeys(blockers):
                if os.path.lexists(q):
                    dst = aside / "in-the-way" / area / rel
                    dst.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    os.replace(q, dst)
                    aside_rows.append(f"{area}/{rel}")
            for area, rel, q in collect(root):
                if (area, rel) not in want and not _kept_on_restore(area, rel) and not (
                        area == "private" and rel in RESTORE_MERGED):
                    dst = aside / area / rel
                    dst.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    with contextlib.suppress(OSError):
                        os.replace(q, dst)
                        aside_rows.append(f"{area}/{rel}")
            for f in man["files"]:
                if (f["area"], f["path"]) in records:
                    kept.append(f"{f['area']}/{f['path']}")
                    continue
                cur = tops[f["area"]] / f["path"]
                same = False
                d = None
                if f.get("link") is not None:
                    with contextlib.suppress(OSError):
                        same = cur.is_symlink() and os.readlink(cur) == f["link"]
                else:
                    d = _read_nofollow(cur, FILE_MAX) if cur.is_file() and not cur.is_symlink() else None
                    same = d is not None and hashlib.sha256(d).hexdigest() == f.get("sha256")
                tr = None
                if f["area"] == "private" and f["path"] in RESTORE_MERGED and f.get("link") is None:
                    merged = _closed_side(f["path"], members[f"private/{f['path']}"], d or None)
                    same = d is not None and merged == d
                    tr = (lambda _f, _data, m=merged: m)      # noqa: E731
                if not same and _put(tops[f["area"]], f, members, transform=tr) is not False:
                    written.append(f"{f['area']}/{f['path']}")
        links_out = _links_inside(root, man["files"], aside)
        _relink_agents(root, links_out)
    except OSError as e:
        raise Refused(f"restore stopped part way ({e.strerror or e}); undo with the snapshot {pre['id']}")
    except Refused as e:
        raise Refused(f"{e}; undo with the snapshot {pre['id']}")
    try:                                # the person's action: the safety checks take these as theirs
        import immune
        if immune.store_exists(root):
            immune.accept_paths(root, [x.split("/", 1)[1] for x in written + aside_rows if x.startswith("tree/")],
                                "restored a snapshot")
    except Exception:      # noqa: BLE001
        pass
    links_out += [f["path"] for f in man["files"] if f.get("link") is not None and f["area"] == "tree"
                  and not _link_ok(root, f["path"], f["link"])]
    return {"restored": sid, "seq": pre["seq"], "restored_seq": h["seq"], "written": written,
            "links_left_out": sorted(set(links_out)), "moved_aside": aside_rows,
            "moved_aside_to": str(aside) if aside_rows or links_out else None, "undo": pre["id"], "skipped_then": man["skipped"],
            "note": RESTORE_NOTE,
            "kept_as_now": kept + [f"{x.get('area')}/{x.get('path')}" for x in man.get("skipped") or []
                                   if isinstance(x, dict)]}


# ------------------------------------------------------------------ password
# set / change / remove re-lock every snapshot as one step (red-team M5 M3): the re-locked copies are written next to
# the snapshots (*.turtledna.new), then a commit mark (password.commit.json, with the new password.json content or
# null), then the swap. A stop before the mark: the copies are dropped (nothing changed). After it: the swap is
# finished by the next call of anything here.
def _recover(b: Path) -> None:
    """Under _locked(b)."""
    mark = b / "password.commit.json"
    snaps = b / "snapshots"
    if mark.is_file():
        c = _rj(mark, {})
        if isinstance(c.get("password"), dict):
            _wj(b / "password.json", c["password"])
        elif "password" in c:
            with contextlib.suppress(FileNotFoundError):
                (b / "password.json").unlink()
        for n in sorted(snaps.glob(f"*{SUFFIX}.new")):
            os.replace(n, n.with_name(n.name[:-4]))
        mark.unlink()
    for n in snaps.glob(f"*{SUFFIX}.new"):
        with contextlib.suppress(OSError):
            n.unlink()


def _rewrap_all(b: Path, keys: Keys, old_secret: dict, new_lock: dict) -> int:
    n = 0
    for p in _snap_files(b):
        blob = p.read_bytes()
        try:
            h, hb, body, _ = parse(blob)
        except Refused:
            continue
        if not check_sig(blob, keys.sign_pub):
            continue                    # not ours / damaged: left as it is (verify says so)
        dk = _unwrap(h, _secret_for(h, keys, old_secret))
        payload = _dec(dk, bytes.fromhex(h["nonce"]), hb, body)
        h2 = {k: v for k, v in h.items() if k != "wrap"}
        h2["nonce"] = secrets.token_bytes(16).hex()
        h2["wrap"] = _wrap(h2, dk, new_lock)
        _write_private(p.with_name(p.name + ".new"), pack(h2, payload, dk, keys.sign))
        n += 1
    return n


def password(root: Path, keys: Keys, action: str, sec: dict) -> dict:
    """set: {password, confirm, sentence}; change: {old, password, confirm, sentence}; remove: {old}."""
    _refuse_task()
    b = base(root)
    with _locked(b):
        _recover(b)
        cur = _password(b)
        if action in ("change", "remove"):
            if not cur:
                raise Refused("no password is set")
            old = sec.get("old")
            priv = password_priv(old if isinstance(old, str) else "", bytes.fromhex(cur["salt"]), SCRYPT)
            import crypto2
            if crypto2.x25519_public(priv) != bytes.fromhex(cur["pub"]):
                raise WrongSecret("that is not your current password")
            old_secret = {"priv": priv}
        else:
            if cur:
                raise Refused("a password is already set: change it instead")
            old_secret = {}
        if action == "remove":
            new_pw, lock = None, {"mode": "keychain", "box": keys.box}
        else:
            if sec.get("sentence") != SENTENCE:
                raise Refused("type the sentence exactly as shown: " + SENTENCE)
            pw = sec.get("password")
            if not isinstance(pw, str) or norm_pw(pw) != norm_pw(sec.get("confirm") or ""):
                raise Refused("the two passwords are not the same")
            prob = password_problem(pw)
            if prob:
                raise Refused(prob)
            import crypto2
            salt = secrets.token_bytes(16)
            pub = crypto2.x25519_public(password_priv(pw, salt, SCRYPT))
            new_pw = {"pub": pub.hex(), "salt": salt.hex(), "kdf": {"name": "scrypt", **SCRYPT}, "set_at": _now()}
            lock = {"mode": "password", "pub": pub, "salt": salt}
        try:
            n = _rewrap_all(b, keys, old_secret, lock)
        except BaseException:
            _recover(b)                 # no mark yet: the copies are dropped, nothing changed
            raise
        _wj(b / "password.commit.json", {"password": new_pw})
        _recover(b)
        return {"password": new_pw is not None, "rewrapped": n}


# ------------------------------------------------------------------ export / import (another Mac)
def export(root: Path, keys: Keys, out: Path, sec: dict, for_move: bool = False) -> dict:
    """ALWAYS encrypted: with the password when one is set (the person types it and the sentence: proof they still
    know it, owner decision 5), else with a new transfer code shown once. Carries the snapshot keys (box, signing) so
    the other Mac continues this turtle; never the API keys (re-entered there). for_move: this turtle stops using its
    mesh identity (mesh off, cannot be turned on) so two Macs never speak as the same turtle."""
    _refuse_task()
    root = Path(root)
    out = Path(out).expanduser()
    if out.suffix != SUFFIX:
        out = out.with_name(out.name + SUFFIX)
    rr, pb = root.resolve(), private_base(root).resolve()
    o = out.parent.resolve() / out.name
    for top in (rr, pb):
        if o == top or top in o.parents:
            raise Refused("save the export outside the turtle's folders")
    if out.exists() or out.is_symlink():
        raise Refused(f"{out} exists already")
    b = base(root)
    pw = _password(b)
    code = None
    if pw:
        if sec.get("sentence") != SENTENCE:
            raise Refused("type the sentence exactly as shown: " + SENTENCE)
        import crypto2
        if crypto2.x25519_public(password_priv(sec.get("password") or "", bytes.fromhex(pw["salt"]), SCRYPT)) \
                != bytes.fromhex(pw["pub"]):
            raise WrongSecret("that is not your password")
        lock = {"mode": "password", "pub": bytes.fromhex(pw["pub"]), "salt": bytes.fromhex(pw["salt"])}
    else:
        code = new_code()
        lock = {"mode": "code", "code": code}
    with _locked(b):
        _recover(b)
        st = _state(b)
        man, members = gather(root)
        seq = max(int(st.get("seq") or 0), keys.seq, *[_seq_of(p) for p in _snap_files(b)]) + 1
        members["keys.json"] = json.dumps({**keys.as_json(), "seq": seq}).encode()
        members[CARRY] = json.dumps(_carry(root)).encode()
        man["password"] = ({"pub": pw["pub"], "salt": pw["salt"]} if pw else None)
        oid, name = _org(root)
        h = {"v": VERSION, "kind": "export", "org_id": oid, "name": name, "seq": seq, "created_at": _now(),
             "reason": "move" if for_move else "export", "files": len(man["files"]), "bytes": man["bytes"],
             "skipped": len(man["skipped"]), "sign_pub": keys.sign_pub.hex(), "nonce": secrets.token_bytes(16).hex()}
        dk = secrets.token_bytes(32)
        h["wrap"] = _wrap(h, dk, lock)
        blob = pack(h, _tar(man, members), dk, keys.sign)
        out.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(blob)
            fh.flush()
            os.fsync(fh.fileno())
        st["seq"] = seq
        _keep_seq(b, keys, seq)
        if for_move:
            st["moved"] = {"at": _now(), "export_sha256": hashlib.sha256(blob).hexdigest(), "seq": seq}
        _wj(b / "state.json", st)
    if for_move:
        _mesh_off(root)
    r = {"exported": str(out), "seq": seq, "files": h["files"], "bytes": len(blob), "lock": lock["mode"],
         "sha256": hashlib.sha256(blob).hexdigest(), "fingerprint": fp_words(keys.sign_pub), "moved": for_move,
         "note": EXPORT_NOTE,
         "skipped": man["skipped"][:50]}
    if code:
        r["code"] = code
    return r


CARRY = "carry.json"      # in an export, beside keys.json: closing decisions kept outside DNA (C-M2, C-M3)


def _carry(root: Path) -> dict:
    """What must stay closed on the other Mac but is not DNA: helpers in safe mode (taint.json: who, why, and the
    requests/walls a safe-mode turn wrote) and turtles whose sharing is paused or purged (the quarantine's per-link
    flags, never its contents). Unreadable = fail closed on the other side."""
    import slot
    out: dict = {"v": 1}
    try:
        import taint
        d = taint.load(root)
        out["taint"] = {"members": d.get("members") or {}, "refs": d.get("refs") or {}}
    except Exception:      # noqa: BLE001   (taint.Unreadable included: every helper in safe mode there)
        out["taint"] = {"unreadable": True}
    try:
        import quarantine
        q = quarantine.qdir(slot.state_dir(root)) / "links.json"
        d = json.loads(q.read_text()) if q.exists() else {}
        if not isinstance(d, dict):
            raise ValueError
        out["share_paused"] = {k: str(e.get("paused_why") or "paused")[:200] for k, e in d.items()
                               if isinstance(e, dict) and e.get("paused")}
    except Exception:      # noqa: BLE001
        out["share_paused_all"] = True
    return out


TAINT_UNREADABLE = b"unreadable on the other Mac: every helper is in safe mode until you clear it\n"


def _apply_carry(into: Path, pb: Path, raw: bytes | None, mesh_links: bytes | None) -> dict:
    """On import: the carried decisions are added (only ever more closed; nothing here is lifted)."""
    out = {"safe_mode": [], "sharing_paused": []}
    c = _jd(raw) if raw is not None else None
    if c is None:
        return out
    import taint
    t = c.get("taint") if isinstance(c.get("taint"), dict) else {"unreadable": True}
    sd = pb / "turtle"
    sd.mkdir(parents=True, exist_ok=True, mode=0o700)
    if t.get("unreadable"):
        if not (sd / taint.STORE).exists():
            _write_private(sd / taint.STORE, TAINT_UNREADABLE)
        out["safe_mode"] = ["every helper"]
    else:
        ms = {k: v for k, v in (t.get("members") or {}).items() if _ids_ok(k) and isinstance(v, dict)} \
            if isinstance(t.get("members"), dict) else {}
        refs = {k: v for k, v in (t.get("refs") or {}).items() if isinstance(k, str) and _rel_ok(k)
                and isinstance(v, dict)} if isinstance(t.get("refs"), dict) else {}
        if ms or refs:
            try:
                d = taint.load(into)
            except taint.Unreadable:
                d = None                      # already fail closed here
            if d is not None:
                for k, v in ms.items():
                    d["members"].setdefault(k, {"at": str(v.get("at") or _now())[:40],
                                                "ts": float(v.get("ts") or time.time())
                                                if isinstance(v.get("ts"), (int, float)) else time.time(),
                                                "turn": str(v.get("turn"))[:80] if v.get("turn") else None,
                                                "reason": "on the other Mac: " + str(v.get("reason") or "")[:260]})
                for k, v in list(refs.items())[-taint.REFS_MAX:]:
                    d["refs"].setdefault(k, {"turn": str(v.get("turn"))[:80] if v.get("turn") else None,
                                             "member": str(v.get("member") or "")[:80], "at": str(v.get("at") or "")[:40],
                                             "ts": float(v["ts"]) if isinstance(v.get("ts"), (int, float)) else time.time()})
                taint._save(into, d)
        out["safe_mode"] = sorted(ms)
    paused = c.get("share_paused") if isinstance(c.get("share_paused"), dict) else {}
    links = [k for k in paused if _ids_ok(k)]
    if c.get("share_paused_all") or not isinstance(c.get("share_paused"), dict):
        links += [k for k in (_jd(mesh_links) or {}) if _ids_ok(k)]
    if links:
        import quarantine
        for k in dict.fromkeys(links):
            quarantine.set_paused(sd, k, True)
        out["sharing_paused"] = sorted(set(links))
    return out


def fp_words(pub: bytes) -> str:
    """Short fingerprint of the turtle's signing key, read aloud on both Macs: 4 groups of 4 hex digits."""
    d = hashlib.sha256(b"turtle-dna fp|" + pub).hexdigest()[:16]
    return " ".join(d[i:i + 4] for i in range(0, 16, 4))


def _mesh_off(root: Path) -> None:
    """Moving away: the mesh is switched off here (linked turtles talk to the turtle on the other Mac). The mesh
    itself also refuses to wake (mesh.py _moved_away, checked when its store opens and saves)."""
    c = private_base(root) / "mesh" / "consent.json"
    with contextlib.suppress(Exception), _mesh_locked(private_base(root)):
        d = json.loads(c.read_text())
        if isinstance(d, dict) and not d.get("paused"):
            d["paused"] = True
            _write_private(c, (json.dumps(d, indent=1) + "\n").encode())
    import subprocess
    env = {k: v for k, v in os.environ.items() if k not in ("ORGANISM_TURN",)}
    env["ORGANISM_ROOT"] = str(root)
    with contextlib.suppress(Exception):
        subprocess.run([*launch.organism(KIT), "mesh", "off"], env=env, capture_output=True, timeout=60,
                       stdin=subprocess.DEVNULL)


def moved(root: Path) -> dict | None:
    """{"at", ...} when this turtle was exported for a move (mesh.py refuses `mesh on` then), else None."""
    try:
        st = _rj(private_base(Path(root)) / DIR / "state.json", {})
    except Exception:      # noqa: BLE001
        return None
    m = st.get("moved")
    return m if isinstance(m, dict) else None


UNDO_SENTENCE = "This turtle did not move to another Mac"


def unmove(root: Path, sec: dict) -> dict:
    _refuse_task()
    if sec.get("sentence") != UNDO_SENTENCE:
        raise Refused("type the sentence exactly as shown: " + UNDO_SENTENCE)
    b = base(root)
    with _locked(b):
        st = _state(b)
        st.pop("moved", None)
        _wj(b / "state.json", st)
    return {"moved": False, "mesh": "still off: turn it on in Settings if you want it"}


def peek(path: Path) -> dict:
    """What an export says about itself before it is opened (the import screen): name, date, lock, fingerprint."""
    blob = Path(path).read_bytes()
    h, *_ = parse(blob)
    pub = _hex32(h.get("sign_pub"))
    return {"kind": h.get("kind"), "name": h.get("name"), "created_at": h.get("created_at"),
            "warning": IMPORT_WARNING, "lock": (h.get("wrap") or {}).get("mode"), "files": h.get("files"),
            "fingerprint": fp_words(pub) if pub else None, "signature_ok": bool(pub and check_sig(blob, pub))}


def _live_elsewhere(oid: str) -> str | None:
    """The folder on this Mac where a turtle with this id lives (pinned and still holding it), else None."""
    import slot
    pins = _rj(slot.machine_dir() / slot.PINS, {})
    for k, v in pins.items():
        if v != oid or k.startswith("ino:"):
            continue
        if _rj(Path(k) / ".organism" / "organism.json", {}).get("id") == oid:
            return k
    return None


IMPORT_WARNING = ("Only open a file you saved yourself from your own turtle. The file decides what your turtle's "
                  "helpers are told to do and who it is to other turtles. Compare the code below with the one your "
                  "other Mac showed when you saved it.")
EXPORT_NOTE = ("Anyone who has this file and its code or password can open it and act as this turtle. Keep it like a "
               "key, and delete it after the move.")
IMPORT_HELD = ("Turtle starts paused, with its connections to other turtles paused. Its shared folders, abilities, "
               "loops and the settings of its AI tools (hooks, plugins, tool servers) are held back until you put them "
               "back, so nothing runs before you look. Helpers that were in safe mode there stay in it, and turtles "
               "whose sharing you paused there stay paused. API keys kept in the app are not in the file: connect "
               "them again in Settings (keys written into AI-tool settings files such as .mcp.json are in it, held "
               "back with those files).")


def held(root: Path) -> dict:
    lo = private_base(Path(root)) / DIR / "imported-left-out"
    rows = _rj(lo / "held.json", {}).get("files") or []
    urls = []                         # where held model settings would send turns (shown before put back: R3)
    for rel in HELD_TREE_PATHS + (ROSTER,):
        q = lo / "tree" / rel
        if q.is_file():
            urls += re.findall(r"https?://[^\s\"'<>]{1,200}", q.read_text(errors="replace"))
    notes = []                        # held settings that would run commands or drop the sandbox (recheck3 R5)
    orig_ctl = _rj(lo / "private" / CONTROL, {})
    hs = _held_settings(orig_ctl) if isinstance(orig_ctl, dict) else {}
    other = sorted(k for k in hs if k not in ("sandbox", "model_start"))
    if other:
        notes.append("these settings would change: " + ", ".join(other))
    if isinstance(orig_ctl, dict) and "slot_scope" in (orig_ctl.get("settings") or {}):
        notes.append("one setting is never taken from another Mac: how many turtles may work at once on this Mac "
                     "(set it again in Settings if you changed it)")
    c = orig_ctl.get("settings") if isinstance(orig_ctl, dict) else None
    if isinstance(c, dict):
        if str(c.get("sandbox", "on")) == "off":
            notes.append("tasks would run without the Mac's sandbox")
        ms = c.get("model_start")
        for v in (ms.values() if isinstance(ms, dict) else [ms] if isinstance(ms, str) else []):
            if isinstance(v, str) and v.strip():
                notes.append("a command Turtle would run to start a model: " + v.strip()[:200])
    return {"held": [f"{f.get('area')}/{f.get('path')}" for f in rows if isinstance(f, dict)],
            "folder": str(lo) if rows else None, "urls": sorted(set(urls))[:20], "notes": notes[:10]}


def _merge_back(f: dict, original: bytes, current: Path) -> bytes:
    """Put back a held original that was written changed on import: only the parts that were reset (recheck3 minor 2:
    a helper added since the import stays)."""
    try:
        orig = json.loads(original)
        cur = json.loads(current.read_text()) if current.is_file() else {}
    except (OSError, ValueError):
        return original
    if not isinstance(orig, dict) or not isinstance(cur, dict):
        return original
    if f["path"] == ROSTER:
        # a value comes back only where it is still what the import wrote (a choice made since stays: recheck4 C)
        reset = json.loads(_roster_pipes_reset(original) or original)
        if "default_pipe" in orig and cur.get("default_pipe") == reset.get("default_pipe"):
            cur["default_pipe"] = orig["default_pipe"]
        om = {m.get("id"): m for m in orig.get("members", []) if isinstance(m, dict)}
        rm = {m.get("id"): m for m in reset.get("members", []) if isinstance(m, dict)}
        for m in cur.get("members", []) if isinstance(cur.get("members"), list) else []:
            o = om.get(m.get("id")) if isinstance(m, dict) else None
            r = rm.get(m.get("id"), {})
            if o and all(m.get(k) == r.get(k) for k in ("pipe", "model")):     # pipe and model as a pair
                for k in ("pipe", "model"):
                    if k in o:
                        m[k] = o[k]
                    else:
                        m.pop(k, None)
        return (json.dumps(cur, indent=2) + "\n").encode()
    if f["path"] == CONTROL:            # only the held settings come back, checked; the person's choices since stay
        hs = _held_settings(orig)
        cs = cur.get("settings") if isinstance(cur.get("settings"), dict) else {}
        cur["settings"] = {**cs, **{k: v for k, v in hs.items() if k not in cs}}
        return (json.dumps(cur, indent=1) + "\n").encode()
    return original


def put_back_held(root: Path) -> dict:
    """The person checked: the held-back files go in (executable bits stay off; links only inside the folder). What
    could not be put back stays held, so it can be retried."""
    _refuse_task()
    root = Path(root)
    b = base(root)
    lo = b / "imported-left-out"
    rows = [f for f in (_rj(lo / "held.json", {}).get("files") or []) if isinstance(f, dict)]
    if not rows:
        return {"put_back": [], "not_put_back": []}
    if _task_running(root):
        raise Refused("a task is running: stop it first")
    _check_manifest({"files": rows})
    _roster_check(root, {"files": rows}, {f"tree/{ROSTER}": _read_nofollow(lo / "tree" / ROSTER, FILE_MAX) or b"{}"})
    tops = {"tree": root, "private": private_base(root)}
    blockers = []
    for f in rows:
        blockers += _blockers(tops[f["area"]], f["area"], f["path"])
    aside = b / "moved-aside" / (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + secrets.token_hex(3))
    for area, rel, q in dict.fromkeys(blockers):
        if os.path.lexists(q):
            (aside / area / rel).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            os.replace(q, aside / area / rel)
    done, not_done, keep = [], [], []
    for f in rows:
        name = f"{f['area']}/{f['path']}"
        data = None if f.get("link") is not None else _read_nofollow(lo / f["area"] / f["path"], FILE_MAX)
        if f.get("link") is None and (data is None or (
                f.get("sha256") and hashlib.sha256(data).hexdigest() != f["sha256"])):
            not_done.append(name + (" (missing)" if data is None else
                                    " (changed since the import: Turtle puts back only what came in the file)"))
            keep.append(f)
            continue
        if f.get("replaces"):
            data = _merge_back(f, data, tops[f["area"]] / f["path"])
        elif f["area"] == "private" and f["path"] in HELD_APPEND:     # rows written here since stay (recheck4 A)
            cur = _read_nofollow(tops["private"] / f["path"], 64 * 1024 * 1024) or b""
            data = (data or b"") + (b"" if not cur or (data or b"").endswith(b"\n") or not data else b"\n") + cur
        if _put(tops[f["area"]], f, {name: data or b""}, exec_ok=False) is False:
            not_done.append(name)
            continue
        done.append(name)
    links_out = _links_inside(root, rows, aside)
    import shutil
    if keep:
        _wj(lo / "held.json", {"files": keep, "at": _now()})
        for f in rows:
            if f not in keep:
                with contextlib.suppress(OSError):
                    (lo / f["area"] / f["path"]).unlink()
    else:
        shutil.rmtree(lo, ignore_errors=True)
    with contextlib.suppress(Exception):
        sys.path.insert(0, str(KIT / "core" / "hooks"))
        import install as hooks_install
        hooks_install.install(root)       # Turtle's own hooks stay in, for this Mac's toolkit
    with contextlib.suppress(Exception):
        import immune
        if immune.store_exists(root):
            immune.accept_paths(root, [x.split("/", 1)[1] for x in done if x.startswith("tree/")], "put back")
    return {"put_back": done, "not_put_back": not_done, "links_left_out": links_out}


HELD_TREE_NAMES = (".mcp.json", "opencode.json", "opencode.jsonc")
HELD_TREE_PATHS = (".organism/open_endpoints.json", ".organism/router/providers.json")   # where turns are sent
ROSTER = ".organism/registry.json"
HELD_PRIVATE = ("turtle/folders.json", "turtle/capabilities.json", "turtle/loops.json", "turtle/own_browser.json",
                "turtle/artifact_ledger.jsonl", "turtle/artifacts.jsonl")      # ledgers name paths of the other Mac
HELD_APPEND = ("turtle/artifact_ledger.jsonl", "turtle/artifacts.jsonl")    # put back adds their rows, never replaces
CONTROL = "turtle/control.json"     # its settings can turn the sandbox off or name start commands (recheck3 R5):
#   on import only {"paused": true, "settings": {"name"}} is written; the original is held ("replaces")


def held_on_import(f: dict) -> bool:
    """What an imported file could make run or reach before the person looked (red-team M5 M1 + recheck R1): every
    agent folder (.claude incl. settings: hooks, statusLine, apiKeyHelper; .opencode plugins; .gemini; .agents), MCP
    and OpenCode server lists, and the person's grants (folders, capabilities, loops, own browser). Kept aside in
    dna.noindex/imported-left-out/ until the person puts them back (`dna held --put-back`)."""
    import immune
    parts = f["path"].split("/")
    if f["area"] == "tree":
        return (f["path"] in HELD_TREE_PATHS or parts[-1] in HELD_TREE_NAMES
                or any(x in immune.AGENT_DIRS for x in parts[:-1]))
    return f["path"] in HELD_PRIVATE


def _roster_pipes_reset(data: bytes) -> bytes | None:
    """The roster without its model routing (default_pipe, each helper's pipe): an imported roster must not send
    turns to a server the person never chose (recheck2 R3). None = nothing to reset."""
    try:
        reg = json.loads(data)
    except ValueError:
        return None
    if not isinstance(reg, dict):
        return None
    changed = False

    def plain(v):          # "open:<endpoint>" -> "open" (the endpoint list is held); other pipe names stay
        if not isinstance(v, str):
            return None
        return "open" if v.startswith("open:") else v
    if "default_pipe" in reg and plain(reg["default_pipe"]) != reg["default_pipe"]:
        reg["default_pipe"] = plain(reg["default_pipe"]) or "claude"
        changed = True
    for m in reg.get("members", []) if isinstance(reg.get("members"), list) else []:
        if isinstance(m, dict):
            if "pipe" in m and plain(m["pipe"]) != m["pipe"]:
                m["pipe"] = plain(m["pipe"]) or "default"
                changed = True
            if m.pop("model", None) is not None:
                changed = True
    return (json.dumps(reg, indent=2) + "\n").encode() if changed else None


# An imported control.json keeps only what limits the turtle and what the person said about helpers (recheck4 R8,
# recheck5 R9): its name, spend cap / period / end date (validated as `turtle set` does) and the helper holds. Every
# other setting (sandbox, start commands, model profile, protection limits, prices that would hide spend) is held
# until Put Back; the machine-wide slot scope and the price tables never come from another Mac.
CONTROL_KEEP = ("name", "spend_cap_usd", "spend_period", "end_date")
CONTROL_NEVER = ("slot_scope", "prices", "usd_per_minute", "pipe_price")
CONTROL_TOP_KEEP = ("held", "taint_held", "pin")     # helper holds: lists of helper ids (turtle hold, taint)


def _ids_ok(v) -> bool:
    if isinstance(v, str):
        return bool(re.fullmatch(r"[A-Za-z0-9_.:-]{1,80}", v))
    if isinstance(v, list):
        return len(v) <= 500 and all(isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9_.:-]{1,80}", x) for x in v)
    if isinstance(v, dict):
        return len(v) <= 500 and all(isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9_.:-]{1,80}", x) for x in v)
    return False


def _setting_ok(k: str, v):
    """The value as `organism turtle set` would accept it, else None."""
    try:
        if k == "name":
            return clean_name(v) if isinstance(v, str) else None
        if k == "spend_cap_usd":
            x = float(v)
            return x if x == x and 0 <= x < float("inf") else None
        if k == "spend_period":
            return v if v in ("day", "week", "month", "total") else None
        if k == "end_date":           # stored in the full form the loop reads; an impossible date is dropped (J)
            if not isinstance(v, str):
                return None
            full = v + "T00:00:00Z" if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v) else v
            import sense                  # the loop's own parser, as `turtle set` checks it (recheck7 M)
            return full if sense._ts(full) else None
    except (TypeError, ValueError):
        return None
    return None


def _control_reset(data: bytes) -> bytes:
    try:
        c = json.loads(data)
        c = c if isinstance(c, dict) else {}
    except ValueError:
        c = {}
    st = c.get("settings") if isinstance(c.get("settings"), dict) else {}
    out = {k: c[k] for k in CONTROL_TOP_KEEP if k in c and _ids_ok(c[k])
           and (k == "pin" or not isinstance(c[k], str))}      # held / taint_held are lists (recheck7 L)
    out["settings"] = {}
    for k in CONTROL_KEEP:
        if k in st and _setting_ok(k, st[k]) is not None:
            out["settings"][k] = _setting_ok(k, st[k])
    out["paused"] = True
    return (json.dumps(out, indent=1, sort_keys=True) + "\n").encode()


def _held_settings(original: dict) -> dict:
    """The settings an import held (what Put Back may bring), each checked like `turtle set` checks it."""
    st = original.get("settings") if isinstance(original.get("settings"), dict) else {}
    out = {}
    try:
        import turtle as T             # this kit's core/turtle/turtle.py (HERE is first on sys.path)
        settable, minimum = T.SETTABLE, T.MINIMUM
    except Exception:      # noqa: BLE001
        return out
    for k, v in st.items():
        if k in CONTROL_KEEP or k in CONTROL_NEVER:
            continue
        if k == "model_start":
            if isinstance(v, dict) and all(isinstance(a, str) and isinstance(b, str) for a, b in v.items()):
                out[k] = v
            continue
        if k not in settable or isinstance(v, (dict, list)) or v is None:
            continue
        if k == "sandbox" and v not in ("on", "off") or k == "live_tap" and v not in ("on", "off"):
            continue
        if k == "root_cadence" and not (v in ("every", "needed") or
                                        (isinstance(v, str) and re.fullmatch(r"batch:[1-9]\d*", v))):
            continue                  # recheck6 H: the same check as `turtle set`
        try:
            x = settable[k](v)
        except (TypeError, ValueError):
            continue
        if isinstance(x, float) and not (x == x and 0 <= x < float("inf")):
            continue
        if isinstance(x, (int, float)) and x < minimum.get(k, 0):
            continue
        out[k] = x
    return out


def _import_transform():
    """Turtle paused (with no settings but its name) and the mesh paused on import."""
    def tr(f: dict, data: bytes) -> bytes:
        if f["area"] == "private" and f["path"] == CONTROL:
            return _control_reset(data)
        return _paused_consent(f, data)
    return tr


def _roster_check(root: Path, man: dict, members: dict) -> list[str]:
    """Every helper folder the roster names stays inside the turtle folder (red-team recheck R2): a roster could point
    a helper at ~/Projects, where hooks would be installed and the helper would work."""
    if not any(f["area"] == "tree" and f["path"] == ".organism/registry.json" for f in man["files"]):
        return []
    try:
        reg = json.loads(members["tree/.organism/registry.json"])
        ms = reg.get("members", []) if isinstance(reg, dict) else []
    except (KeyError, ValueError):
        raise Refused("the helper roster in the file is damaged")
    dirs = []
    for m in ms if isinstance(ms, list) else []:
        d = m.get("dir", ".") if isinstance(m, dict) else None
        if not isinstance(d, str) or d.startswith(("/", "~")) or ".." in d.split("/") or "\x00" in d:
            raise Refused(f"the helper roster points a helper outside the turtle folder ({str(d)[:80]})")
        dirs.append(d)
    return dirs      # lexically inside; links on the way are moved aside (restore) or refused (import)


def _roster_links(root: Path, dirs: list[str]) -> list:
    """Links (or files) where a helper folder of the roster must be: [(area, rel, path)]."""
    out = []
    for d in dirs:
        p = Path(root)
        rel = []
        for part in [x for x in d.split("/") if x not in ("", ".")]:
            p = p / part
            rel.append(part)
            if p.is_symlink() or (p.exists() and not p.is_dir()):
                out.append(("tree", "/".join(rel), p))
                break
    return out


def import_bundle(path: Path, into: Path, sec: dict) -> dict:
    """A turtle from an export, in an empty (or new) folder. -> {"root", "keys" (for the app's Keychain), ...}
    Everything is checked before anything is written; a refusal after the folder was made removes what this made."""
    _refuse_task()
    into = Path(into).expanduser()
    if into.is_symlink() or (into.exists() and (not into.is_dir() or any(into.iterdir()))):
        raise Refused(f"{into} must be a new or empty folder")
    blob = Path(path).read_bytes()
    h, *_ = parse(blob)
    if h.get("kind") != "export":
        raise Refused("this is a snapshot of a turtle on its own Mac, not an export: use Restore there")
    h, man, members = open_blob(blob, dict(sec or {}), None)
    _check_manifest(man)
    roster_dirs = _roster_check(into, man, members)
    try:
        k = json.loads(members.pop("keys.json"))
        keys = Keys(_hex32(k.get("box")), _hex32(k.get("sign")), int(k.get("seq") or 0), "import")
    except (KeyError, ValueError, TypeError, AttributeError):
        raise Refused("the export carries no turtle keys")
    if not keys.box or not keys.sign or keys.sign_pub.hex() != h.get("sign_pub"):
        raise Refused("the export's keys do not match its signature")
    here = _live_elsewhere(h["org_id"])
    if here:
        raise Refused(f"this turtle already lives on this Mac ({here}): use Restore there, or Start Fresh first")
    made_dir = not into.exists()
    import subprocess
    import slot
    pb, pb_made = None, False
    try:
        # a complete turtle first (the folders, URGENT key, member state `organism init` makes), then its DNA over it
        env = {k: v for k, v in os.environ.items() if k != "ORGANISM_ROOT"}
        r = subprocess.run([*launch.organism(KIT), "init", str(into), "--name", h["name"]],
                           env=env, capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
        if r.returncode or not (into / ".organism" / "organism.json").is_file():
            raise Refused("could not make the turtle folder: " + (r.stderr or r.stdout).strip()[-300:])
        into = into.resolve()
        left_out = [f for f in man["files"] if held_on_import(f)]
        replaced = []                       # written changed; the original held (put back merges it in)
        for f in man["files"]:
            if f["area"] == "tree" and f["path"] == ROSTER and f.get("link") is None:
                new = _roster_pipes_reset(members[f"tree/{ROSTER}"])
                if new is not None:
                    replaced.append((f, members[f"tree/{ROSTER}"]))
                    members = {**members, f"tree/{ROSTER}": new}
            if f["area"] == "private" and f["path"] == CONTROL and f.get("link") is None:
                orig = members[f"private/{CONTROL}"]
                if _control_reset(orig) != orig:
                    replaced.append((f, orig))
        tr = _import_transform()
        for f in man["files"]:
            if f["area"] == "tree" and f not in left_out:
                _put(into, f, members, exec_ok=False, transform=tr)
        links_out = _links_inside(into, man["files"])
        _relink_agents(into, links_out)
        links_out += [f["path"] for f in man["files"] if f.get("link") is not None and f["area"] == "tree"
                      and not _link_ok(into, f["path"], f["link"])]
        if _roster_links(into, roster_dirs):
            raise Refused("the helper roster points a helper outside the turtle folder")
        os.environ["ORGANISM_ROOT"] = str(into)
        if _rj(into / ".organism" / "organism.json", {}).get("id") == h["org_id"]:
            slot.pin(into, h["org_id"], force=True)      # init pinned its own new id here: the turtle keeps its own
        oid = slot.org_id(into)
        pb = slot.state_base() / oid
        pb_made = not pb.exists()
        pb.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not pb_made:                     # an earlier turtle's leftovers with this id: its grants go aside too
            prev = pb / DIR / "imported-left-out" / "previous"
            for rel in HELD_PRIVATE:
                if (pb / rel).is_file() or (pb / rel).is_symlink():
                    (prev / rel).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    os.replace(pb / rel, prev / rel)
        for f in man["files"]:
            if f["area"] == "private" and f not in left_out:
                _put(pb, f, members, exec_ok=False, transform=tr)
        if not any(f["path"] == "turtle/control.json" for f in man["files"]):
            _write_private(pb / "turtle" / "control.json", b'{"paused": true}\n')
        carried = _apply_carry(into, pb, members.get(CARRY), members.get("private/mesh/links.json"))
        b = base(into)
        lo = b / "imported-left-out"
        for f in left_out:
            if f.get("link") is None:
                _write_private(lo / f["area"] / f["path"], members[f"{f['area']}/{f['path']}"])
        for f, original in replaced:
            _write_private(lo / f["area"] / f["path"], original)
            left_out.append({**f, "sha256": hashlib.sha256(original).hexdigest(), "replaces": True})
        if left_out:
            _wj(lo / "held.json", {"files": left_out, "at": _now()})
        st = {"seq": keys.seq, "sign_pub": keys.sign_pub.hex(),
              "imported": {"at": _now(), "from_seq": h["seq"], "reason": h.get("reason")}}
        pw = man.get("password")
        if isinstance(pw, dict) and _hex32(pw.get("pub")) and isinstance(pw.get("salt"), str):
            _wj(b / "password.json", {"pub": pw["pub"], "salt": pw["salt"], "kdf": {"name": "scrypt", **SCRYPT},
                                      "set_at": _now()})
        _wj(b / "state.json", st)
        if not _app_mode():
            _wj(b / "keys.json", keys.as_json())
        sys.path.insert(0, str(KIT / "core" / "hooks"))
        import install as hooks_install
        hooks_install.install(into)      # Turtle's own hooks, for this Mac's toolkit
    except BaseException:
        if made_dir or (into.is_dir() and not any(p for p in into.iterdir() if p.name != ".git")):
            import shutil
            shutil.rmtree(into, ignore_errors=True)
        elif into.is_dir():
            import shutil
            shutil.rmtree(into, ignore_errors=True)
            with contextlib.suppress(OSError):
                into.mkdir()
        if pb is not None and pb_made and pb.is_dir():
            import shutil
            shutil.rmtree(pb, ignore_errors=True)
        raise
    return {"root": str(into), "org_id": oid, "name": h["name"], "files": len(man["files"]),
            "skipped": man["skipped"][:50], "fingerprint": fp_words(keys.sign_pub),
            "keys": keys.as_json() if _app_mode() else None,
            "left_out": [f"{f['area']}/{f['path']}" for f in left_out],
            "links_left_out": sorted(set(links_out)),
            "left_out_folder": str(lo) if left_out else None,
            "carried": carried, "next": IMPORT_HELD}


# ------------------------------------------------------------------ app state + CLI
def app_state(root: Path) -> dict:
    root = Path(root)
    b = private_base(root) / DIR
    import slot
    oid = slot.org_id(root)
    if not b.is_dir():
        return {"org_id": oid, "snapshots": [], "password": False, "moved": None, "keys": "app" if _app_mode() else "file",
                "sentence": SENTENCE, "warning": WARNING, "undo_sentence": UNDO_SENTENCE}
    st = _state(b)
    return {"org_id": oid, "snapshots": listing(root), "password": bool(_password(b)), "moved": st.get("moved"),
            "seq": st.get("seq"), "last_at": st.get("last_at"), "keys": "app" if _app_mode() else "file",
            "imported": st.get("imported"), "held": held(root)["held"], "held_urls": held(root)["urls"],
            "held_notes": held(root)["notes"],
            "sentence": SENTENCE, "warning": WARNING,
            "undo_sentence": UNDO_SENTENCE, "keep": KEEP}


def _arg(a: list[str], flag: str, default=None):
    return a[a.index(flag) + 1] if flag in a and a.index(flag) + 1 < len(a) else default


def cli(root: Path, a: list[str]) -> int:
    import organism_common as oc
    if _session():
        oc.die("turtle dna: snapshots and moves are the person's (the app or their own shell), not a task's", 3)
    sub = a[0] if a else "app-state"
    stdin_lines: list[str] = []
    if "--keys-stdin" in a or "--secret-stdin" in a:
        stdin_lines = sys.stdin.read().splitlines()
    kline = stdin_lines.pop(0) if "--keys-stdin" in a and stdin_lines else (None if "--keys-stdin" not in a else "")
    sec = {}
    if "--secret-stdin" in a:
        try:
            sec = json.loads(stdin_lines.pop(0) if stdin_lines else "{}")
            sec = sec if isinstance(sec, dict) else {}
        except ValueError:
            sec = {}

    def keys():
        return get_keys(base(root), kline)
    try:
        if sub == "app-state":
            out = app_state(root)
        elif sub == "snapshot":
            out = snapshot(root, keys(), _arg(a, "--reason", "manual"))
        elif sub == "auto":
            out = auto(root, keys())
        elif sub == "list":
            out = listing(root)
        elif sub == "verify":
            out = verify(root, keys(), a[1] if len(a) > 1 else "", sec)
        elif sub == "restore":
            out = restore(root, keys(), a[1] if len(a) > 1 else "", sec, older_ok="--older-ok" in a)
        elif sub == "export":
            dest = _arg(a, "--out")
            if not dest:
                oc.die("usage: organism turtle dna export --out FILE [--for-move]", 2)
            out = export(root, keys(), Path(dest), sec, for_move="--for-move" in a)
        elif sub == "peek":
            out = peek(Path(a[1]))
        elif sub == "import":
            dest = _arg(a, "--into")
            if len(a) < 2 or not dest:
                oc.die("usage: organism turtle dna import FILE --into DIR", 2)
            out = import_bundle(Path(a[1]), Path(dest), sec)
        elif sub == "password":
            act = a[1] if len(a) > 1 else ""
            if act not in ("set", "change", "remove"):
                oc.die("usage: organism turtle dna password set|change|remove --secret-stdin", 2)
            out = password(root, keys(), act, sec)
        elif sub == "held":
            out = put_back_held(root) if "--put-back" in a else held(root)
        elif sub == "moved" and "--undo" in a:
            out = unmove(root, sec)
        else:
            oc.die("usage: organism turtle dna [app-state|snapshot|auto|list|verify|restore|export|peek|import|"
                   "password|held [--put-back]|moved --undo]", 2)
            return 2
    except WrongSecret as e:
        print(json.dumps({"error": str(e), "wrong_secret": True}))
        return 4
    except Refused as e:
        print(json.dumps({"error": str(e)}))
        return 1
    print(json.dumps(out))
    return 0
