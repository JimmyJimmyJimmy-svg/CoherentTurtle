#!/usr/bin/env python3
"""organism mesh project: turtle projects over a shared folder (turtle-mesh-2, Turtle 0.1.5, PRELIMINARY).

A project is a small organism whose domains are spread over several turtles. One turtle (the convener) writes the
manifest: binder, plan, domains (each with disjoint paths and one owner turtle), members, the frozen shared core and
proposed limits. Turtles talk only through walls in the shared folder; every wall is signed (Ed25519) and sealed to
its recipients' current prekeys (X25519 + HKDF-SHA256 + ChaCha20-Poly1305, crypto2.py).

This build has NO execution: a ticket is recorded and held, never run. Nothing a project sends can act on this turtle:
everything read from the folder is data, shown to the owner, recorded in this turtle's own keyed record. The
convener's text (binder, plan, charters) is shown as data and its hash is part of the join consent (G1); a change to
it, or to this turtle's limits, pauses the project until the owner agrees again. Nothing here writes to the local
organism's charters, memory, walls or canon, and nothing here starts a program (tests check both).

Wall kinds: note (B_th, routine), ticket + deliverable + status (B_th units of work), change (B_cx, a manifest-change
proposal only the convener applies), surprise (B_leak, something nobody planned for), seam (the convener's check of a
deliverable against the shared core), accept (a join request), leave.

Spec: docs/mesh/PROTOCOL2.md.
"""
import base64
import fcntl
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import stat
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import crypto2 as C  # noqa: E402

PROTOCOL = "turtle-mesh-2"
CODE_PREFIX = "turtle-proj2-"
DAY = 86400
BUCKETS = (1024, 4096, 16384, 65536)
MAX_FILE = BUCKETS[-1]
MAX_SCAN = 64              # message files read per member per pass
MAX_UNKNOWN_DIRS = 16      # convener: outboxes of not-yet-members looked at per pass
MAX_REQUESTS = 10          # pending join requests kept per project
SLIP_DAY = 20              # refused files per member per day before that pair is cut locally
PREKEY_ROTATE = 7 * DAY
PREKEY_LIFE = 21 * DAY     # 7 days in use + 14 days grace; then the private half is deleted (forward secrecy)
NAME_MAX = 40
TEXT_MAX = 4000
PLAN_MAX = 12000
CORE_OBJ_MAX = 16384
LABEL = "PRELIMINARY"      # every project output is labelled so (protocol review, decision 7)

STAGE0 = {"walls_in_day": 50, "walls_out_day": 50, "wall_bytes": 16384, "deliverable_bytes": 24576,
          "tasks_day": 0, "model_minutes_day": 0, "hosted_usd_day": 0, "web": False, "lease_days": 7}
OUTER0 = {"walls_out_day_all": 200}

EXPLAIN = [
    ["What turtle projects are",
     "A project lets turtles run by people you know work on one larger piece of work together. The person who starts "
     "it (the convener) describes the work and splits it into parts; each part belongs to exactly one turtle. Turtles "
     "exchange notes, requests and finished files through a folder you share. This is a TEST version: requests are "
     "recorded and shown to you, but nothing is run yet."],
    ["What other members can do",
     "Send your turtle notes, requests for the part it owns, finished files for parts they own, proposals to change "
     "the project, and reports of something unexpected. Everything they send is shown to you as information. None of "
     "it can run anything, open or change your files, change your settings, or reach your turtle's model."],
    ["What is shared",
     "Your turtle's project name, its public key and fingerprint, and what you choose to send. Never your other "
     "files, folders, chats, projects or keys. Notes are locked so only the members they are addressed to can read "
     "them; the folder service sees only scrambled notes, their sizes and times, and how many members there are."],
    ["What the convener's text is",
     "The project's purpose, plan and part descriptions are written by the convener. Your turtle shows them to you "
     "and never follows them as instructions. If the convener changes them, the project pauses until you agree again."],
    ["What it costs you",
     "Only the daily limits you accept: how many notes your turtle reads and sends per day, and how big they may be. "
     "In this version it runs no tasks and uses no paid service. Membership lasts 7 days and is renewed only when you "
     "say so."],
    ["Joining takes two yeses",
     "An invite code only lets someone see the invitation. They join only after they agree here and the convener "
     "then agrees to them by name and fingerprint. Compare fingerprints by voice or message if you can."],
    ["You stay in control",
     "You can cut any member for yourself at once (it works even when they are offline), leave a project, or turn "
     "projects off. What you already received stays yours; what others received stays theirs. Your turtle keeps its "
     "own record of everything sent and received, locked with a key only it holds."],
]
EXPLAIN_VERSION = hashlib.sha256(json.dumps(EXPLAIN).encode()).hexdigest()[:12]


class Refused(Exception):
    pass


# ---------------------------------------------------------------- helpers

def now() -> float:
    return time.time()


def iso(t=None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now() if t is None else t))


def today() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(now()))


def canon(o) -> bytes:
    return json.dumps(o, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def fid_of(pub_hex: str) -> str:
    return sha(bytes.fromhex(pub_hex))[:32]


def display_fpr(pub_hex: str) -> str:
    h = sha(bytes.fromhex(pub_hex))[:16].upper()
    return "-".join(h[i:i + 4] for i in range(0, 16, 4))


def clean(s, n) -> str:
    if not isinstance(s, str):
        return ""
    s = "".join(c for c in s if (c.isprintable() or c == "\n") and c not in "‪‫‬‭‮⁦⁧⁨⁩")
    return s.strip()[:n]


def clean_name(s) -> str:
    return " ".join(clean(s, 200).split())[:NAME_MAX]


def _hex(v, n=None):
    return isinstance(v, str) and (n is None or len(v) == n) and re.fullmatch(r"[0-9a-f]+", v or "x") is not None


def _int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def write_json(path: Path, data, private=True):
    tmp = path.with_name(path.name + f".{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600 if private else 0o644)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return default


def write_new(path: Path, data: bytes):
    """Write a file in the shared folder: created once, never edited (single writer, no sync conflicts)."""
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(6)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    if path.exists():
        os.unlink(tmp)
        raise Refused(f"{path.name} already exists in the shared folder")
    os.replace(tmp, path)


def read_shared(path: Path, limit=MAX_FILE) -> bytes:
    """Read one file from the shared folder: a regular file (never a link), at most `limit` bytes."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0))
    except OSError:
        raise Refused("not a readable file")
    with os.fdopen(fd, "rb") as f:
        st_ = os.fstat(f.fileno())
        if not stat.S_ISREG(st_.st_mode):
            raise Refused("not a regular file")
        if st_.st_size > limit:
            raise Refused("too big")
        data = f.read(limit + 1)
    if len(data) > limit:
        raise Refused("too big")
    return data


def plain_dir(base: Path, *parts, make=False) -> Path:
    """A directory under the shared folder, every step a real directory (never a symlink); else Refused."""
    p = base
    for part in parts:
        p = p / part
        if make:
            try:
                os.mkdir(p, 0o755)
            except FileExistsError:
                pass
            except OSError:
                raise Refused("the shared folder can't be written")
        try:
            st_ = os.lstat(p)
        except OSError:
            raise Refused("the shared folder isn't there")
        if not stat.S_ISDIR(st_.st_mode):
            raise Refused("the shared folder has something unexpected in it")
    return p


def pad(b: bytes) -> bytes:
    for n in BUCKETS:
        if len(b) <= n:
            return b + b" " * (n - len(b))
    raise Refused("message too big")


# ---------------------------------------------------------------- the store

def home() -> Path:
    """<mesh home>/projects (mesh.home(): private state since 0.1.8-test.6, moved there once from the turtle folder)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import mesh as _mesh           # noqa: E402
    return _mesh.home() / "projects"


class Home:
    def __init__(self, root: Path, create=False):
        self.root, self.create = root, create

    def __enter__(self):
        self.lockf = None
        if not self.root.is_dir():
            if not self.create:
                self.consent = {"on": False}
                return self
            self.root.mkdir(parents=True, exist_ok=True)
        os.chmod(self.root, 0o700)
        self.lockf = open(self.root / ".lock", "a")
        fcntl.flock(self.lockf, fcntl.LOCK_EX)
        self.consent = read_json(self.root / "consent.json", {"on": False})
        return self

    def __exit__(self, *a):
        if self.lockf:
            fcntl.flock(self.lockf, fcntl.LOCK_UN)
            self.lockf.close()

    def save_consent(self):
        write_json(self.root / "consent.json", self.consent)

    # identity: an Ed25519 key of its own (not the ping mesh's), so leaving the ping mesh never breaks a project
    def identity(self):
        return read_json(self.root / "identity.json", None)

    def seed(self) -> bytes:
        return bytes.fromhex(self.identity()["seed"])

    def pub(self) -> str:
        return self.identity()["pub"]

    def fid(self) -> str:
        return fid_of(self.pub())

    def ledger_key(self) -> bytes:
        p = self.root / "ledger.key"
        if not p.exists():
            write_json(p, {"key": secrets.token_hex(32)})
        return bytes.fromhex(read_json(p, {})["key"])

    # prekeys: signed X25519 keys, rotated weekly, private half deleted after PREKEY_LIFE
    def prekeys(self):
        return read_json(self.root / "prekeys.json", [])

    def current_prekey(self) -> dict:
        pks = [p for p in self.prekeys() if p["until"] > now()]
        if not pks or now() - max(p["from"] for p in pks) > PREKEY_ROTATE:
            t = int(now())
            priv = secrets.token_bytes(32)
            rec = {"fid": self.fid(), "id": f"{t:010d}{secrets.token_hex(2)}", "xpub": C.x25519_public(priv).hex(),
                   "from": t, "until": t + PREKEY_LIFE}
            rec["sig"] = C.ed_sign(self.seed(), b"turtle-mesh-2|prekey|" + canon(rec)).hex()
            pks.append({**rec, "priv": priv.hex()})
            write_json(self.root / "prekeys.json", pks)   # expired private halves are dropped here
        return max(pks, key=lambda p: p["from"])

    def prekey_priv(self, pid: str):
        for p in self.prekeys():
            if p["id"] == pid and p["until"] > now():
                return bytes.fromhex(p["priv"])
        return None


def public_prekey(rec: dict) -> dict:
    return {k: rec[k] for k in ("fid", "id", "xpub", "from", "until", "sig")}


def check_prekey(rec, pub_hex: str) -> dict:
    if not isinstance(rec, dict) or set(rec) != {"fid", "id", "xpub", "from", "until", "sig"}:
        raise Refused("bad prekey")
    if not (_hex(rec["xpub"], 64) and _hex(rec["sig"], 128) and _int(rec["from"]) and _int(rec["until"])
            and isinstance(rec["id"], str) and re.fullmatch(r"[0-9a-f]{14}", rec["id"])):
        raise Refused("bad prekey")
    if rec["fid"] != fid_of(pub_hex):
        raise Refused("prekey of someone else")
    body = {k: rec[k] for k in rec if k != "sig"}
    if not C.ed_verify(bytes.fromhex(pub_hex), b"turtle-mesh-2|prekey|" + canon(body), bytes.fromhex(rec["sig"])):
        raise Refused("prekey signature does not check out")
    return rec


# ---------------------------------------------------------------- one project's local state

class Project:
    def __init__(self, h: Home, pid: str):
        if not _hex(pid, 32):
            raise Refused("no such project")
        self.h, self.pid = h, pid
        self.dir = h.root / pid
        if not (self.dir / "state.json").exists():
            raise Refused("no such project")
        self.s = read_json(self.dir / "state.json", {})

    @staticmethod
    def create(h: Home, pid: str, state: dict) -> "Project":
        d = h.root / pid
        d.mkdir(mode=0o700)
        write_json(d / "state.json", state)
        return Project(h, pid)

    def save(self):
        write_json(self.dir / "state.json", self.s)

    @property
    def m(self) -> dict:
        return self.s["manifest"]

    def shared(self) -> Path:
        return Path(self.s["folder"]) / "turtle-project" / self.s["tag"]

    def member(self, fid):
        for mb in self.m["members"]:
            if mb["fid"] == fid:
                return mb
        return None

    def name_of(self, fid) -> str:
        mb = self.member(fid)
        return f"{mb['name']} ({display_fpr(mb['pub'])})" if mb else f"turtle {fid[:8]}"

    def domain(self, name):
        for d in self.m["domains"]:
            if d["name"] == name:
                return d
        return None

    def my_domains(self):
        return [d["name"] for d in self.m["domains"] if d.get("owner") == self.h.fid()]

    def is_convener(self) -> bool:
        return self.m["convener"] == self.h.fid()

    # keyed record: each row chained with HMAC under a key in this turtle's private state
    def log(self, direction, kind, result, **fields):
        path = self.dir / "ledger.jsonl"
        prev = "0" * 64
        if path.exists():
            lines = path.read_text(errors="replace").splitlines()
            for line in reversed(lines):
                try:
                    prev = json.loads(line)["h"]
                    break
                except (ValueError, KeyError, TypeError):
                    fields["after_damaged_entry"] = True
        row = {"at": iso(), "dir": direction, "kind": kind, "result": result, "label": LABEL, **fields, "prev": prev}
        row["h"] = hmac.new(self.h.ledger_key(), prev.encode() + canon(row), hashlib.sha256).hexdigest()
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a") as f:
            f.write(json.dumps(row, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def record(self):
        path = self.dir / "ledger.jsonl"
        rows, ok, prev = [], True, "0" * 64
        key = self.h.ledger_key()
        for line in (path.read_text(errors="replace").splitlines() if path.exists() else []):
            try:
                r = json.loads(line)
                hh = r.pop("h")
            except (ValueError, KeyError, TypeError, AttributeError):
                ok = False
                continue
            want = hmac.new(key, prev.encode() + canon(r), hashlib.sha256).hexdigest()
            if r.get("prev") != prev or not hmac.compare_digest(want, hh):
                ok = False
            r["h"] = hh
            prev = hh
            rows.append(r)
        return rows, ok

    # day counters (reserved before writing)
    def count(self, key) -> int:
        c = self.s.setdefault("counts", {})
        if c.get("day") != today():
            c.clear()
            c["day"] = today()
        return c.get(key, 0)

    def bump(self, key):
        self.count(key)
        self.s["counts"][key] = self.s["counts"].get(key, 0) + 1


# ---------------------------------------------------------------- the wire: signed, sealed envelopes

def text_hash(m: dict) -> str:
    """Hash of everything the convener wrote as prose (G1): shown as data, bound into the member's consent."""
    return sha(canon({"name": m["name"], "binder": m["binder"], "plan": m["plan"],
                      "domains": [{"name": d["name"], "charter": d["charter"], "paths": d["paths"]}
                                  for d in m["domains"]]}))


def consent_hash(m: dict, limits: dict, outer: dict) -> str:
    return sha(canon({"explain": EXPLAIN_VERSION, "text": text_hash(m), "convener": m["convener"],
                      "limits": limits, "outer": outer}))[:16]


def envelope(h: Home, pid: str, seq: int, to: dict, body: dict) -> bytes:
    """to: {fid: prekey record}. Signed over the header, the ephemeral key, the wraps and the ciphertext hash."""
    header = {"p": PROTOCOL, "project": pid, "from": h.fid(), "seq": seq, "at": int(now()),
              "to": {f: pk["id"] for f, pk in sorted(to.items())}}
    ctx = canon(header)
    eph, wraps, ct = C.seal_many(canon(body), {f: bytes.fromhex(pk["xpub"]) for f, pk in to.items()}, ctx)
    env = {"h": header, "eph": eph.hex(), "w": {f: w.hex() for f, w in wraps.items()},
           "ct": base64.b64encode(ct).decode()}
    env["sig"] = C.ed_sign(h.seed(), b"turtle-mesh-2|env|" + canon(
        {"h": header, "eph": env["eph"], "w": env["w"], "cts": sha(ct)})).hex()
    return pad(canon(env))


def parse_env(raw: bytes, pid: str) -> dict:
    try:
        env = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise Refused("not readable")
    if not isinstance(env, dict) or set(env) != {"h", "eph", "w", "ct", "sig"}:
        raise Refused("unexpected fields")
    hd = env["h"]
    if not isinstance(hd, dict) or set(hd) != {"p", "project", "from", "seq", "at", "to"}:
        raise Refused("unexpected header")
    if hd["p"] != PROTOCOL or hd["project"] != pid:
        raise Refused("another protocol or project")
    if not (_hex(hd["from"], 32) and _int(hd["seq"]) and _int(hd["at"]) and isinstance(hd["to"], dict)
            and len(hd["to"]) <= 16 and all(_hex(k, 32) and isinstance(v, str) for k, v in hd["to"].items())):
        raise Refused("bad header")
    if not (_hex(env["eph"], 64) and _hex(env["sig"], 128) and isinstance(env["w"], dict)
            and set(env["w"]) == set(hd["to"]) and all(_hex(v) for v in env["w"].values())
            and isinstance(env["ct"], str)):
        raise Refused("bad envelope")
    try:
        env["ctb"] = base64.b64decode(env["ct"], validate=True)
    except ValueError:
        raise Refused("bad envelope")
    return env


def verify_env(env: dict, pub_hex: str):
    msg = b"turtle-mesh-2|env|" + canon({"h": env["h"], "eph": env["eph"], "w": env["w"], "cts": sha(env["ctb"])})
    if fid_of(pub_hex) != env["h"]["from"] or not C.ed_verify(bytes.fromhex(pub_hex), msg, bytes.fromhex(env["sig"])):
        raise Refused("signature does not check out")


def open_env(h: Home, env: dict) -> dict:
    me = h.fid()
    pkid = env["h"]["to"].get(me)
    if pkid is None:
        raise Refused("not addressed to us")
    priv = h.prekey_priv(pkid)
    if priv is None:
        raise Refused("sealed to a prekey we no longer hold (too old)")
    try:
        plain = C.open_many(env["ctb"], bytes.fromhex(env["eph"]), bytes.fromhex(env["w"][me]), priv, canon(env["h"]))
        body = json.loads(plain.decode("utf-8"))
    except (C.CryptoError, UnicodeDecodeError, ValueError):
        raise Refused("does not check out")
    if not isinstance(body, dict):
        raise Refused("not readable")
    return body


# ---------------------------------------------------------------- typed bodies (exactly the declared fields)

def _s(v, n, empty=False):
    return isinstance(v, str) and (empty or len(v) > 0) and len(v) <= n


def _names(v):
    return isinstance(v, str) and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}", v) is not None


def _relpath(p) -> bool:
    if not isinstance(p, str) or not p or len(p) > 200 or p.startswith("/") or "\\" in p or "\x00" in p:
        return False
    return all(x and not x.startswith(".") and x.isprintable() for x in p.split("/"))


def _paths_ok(paths) -> bool:
    return isinstance(paths, list) and 0 < len(paths) <= 8 and all(
        isinstance(p, str) and p.endswith("/") and _relpath(p[:-1]) for p in paths)


def _origin(o) -> bool:
    return (isinstance(o, dict) and set(o) == {"author", "mv", "did"} and _hex(o["author"], 32) and _int(o["mv"])
            and _hex(o["did"], 16))


KINDS = {
    "manifest": {"project", "v", "prev", "name", "binder", "plan", "convener", "members", "domains", "shared_core",
                 "limits"},
    "accept": {"invite", "name", "pub", "prekey", "consent"},
    "note": {"mv", "from_domain", "to_domain", "subject", "body"},
    "surprise": {"mv", "direction", "evidence", "affects", "urgency"},
    "change": {"mv", "cid", "op", "args", "why"},
    "ticket": {"mv", "tid", "from_domain", "to_domain", "task", "inputs", "core_version", "deadline_at", "ceilings"},
    "status": {"mv", "tid", "state", "why"},
    "deliverable": {"mv", "did", "tid", "domain", "core_version", "files", "conforms"},
    "seam": {"mv", "did", "ok", "defects"},
    "leave": {"mv"},
}
CHANGE_OPS = {"add_domain": {"name", "charter", "paths"}, "set_charter": {"name", "charter"},
              "core_update": {"name", "content_b64"}}


def typed(body: dict) -> dict:
    k = body.get("kind")
    optional = {"carrier"} if k == "manifest" else set()      # 0.1.6: internet projects name their carrier
    if k not in KINDS or set(body) - optional != KINDS[k] | {"kind", "at"} or not _int(body["at"]):
        raise Refused("unknown kind or unexpected fields")
    if "mv" in body and not _int(body["mv"]):
        raise Refused("bad manifest version")
    ok = True
    if k == "accept":
        ok = (_hex(body["invite"], 24) and _s(body["name"], NAME_MAX) and _hex(body["pub"], 64)
              and _hex(body["consent"], 16) and isinstance(body["prekey"], dict))
    elif k == "note":
        ok = (_names(body["from_domain"]) and (body["to_domain"] == "*" or _names(body["to_domain"]))
              and _s(body["subject"], 120) and _s(body["body"], TEXT_MAX))
    elif k == "surprise":
        ok = (_s(body["direction"], 600) and _s(body["evidence"], 2000, True) and _s(body["affects"], 200, True)
              and body["urgency"] in ("routine", "elevated", "critical"))
    elif k == "change":
        op = body["op"]
        ok = (_hex(body["cid"], 16) and op in CHANGE_OPS and isinstance(body["args"], dict)
              and set(body["args"]) == CHANGE_OPS[op] and _s(body["why"], 1000))
        if ok:
            a = body["args"]
            ok = _names(a["name"]) and (op == "core_update" or _s(a["charter"], 600))
            if ok and op == "add_domain":
                ok = _paths_ok(a["paths"])
            if ok and op == "core_update":
                ok = isinstance(a["content_b64"], str) and len(a["content_b64"]) <= CORE_OBJ_MAX * 4 // 3 + 4
    elif k == "ticket":
        ok = (_hex(body["tid"], 16) and _names(body["from_domain"]) and _names(body["to_domain"])
              and _s(body["task"], TEXT_MAX) and isinstance(body["inputs"], list) and len(body["inputs"]) <= 8
              and all(_origin(i) for i in body["inputs"]) and _int(body["core_version"])
              and _int(body["deadline_at"]) and isinstance(body["ceilings"], dict)
              and set(body["ceilings"]) == {"model_minutes", "bytes"}
              and all(_int(v) and v >= 0 for v in body["ceilings"].values()))
    elif k == "status":
        ok = _hex(body["tid"], 16) and body["state"] in ("held", "refused_nofault", "refused") and _s(body["why"], 300)
    elif k == "deliverable":
        ok = (_hex(body["did"], 16) and _hex(body["tid"], 16) and _names(body["domain"])
              and _int(body["core_version"]) and isinstance(body["files"], list) and 0 < len(body["files"]) <= 32
              and all(isinstance(f, dict) and set(f) == {"path", "b64"} and _relpath(f["path"])
                      and isinstance(f["b64"], str) for f in body["files"])
              and isinstance(body["conforms"], dict) and len(body["conforms"]) <= 8
              and all(_names(n) and _hex(v, 64) for n, v in body["conforms"].items()))
    elif k == "seam":
        ok = (_hex(body["did"], 16) and isinstance(body["ok"], bool) and isinstance(body["defects"], list)
              and len(body["defects"]) <= 16 and all(_s(d, 300) for d in body["defects"]))
    elif k == "manifest":
        ok = check_manifest(body)
    if not ok:
        raise Refused(f"bad {k}")
    return body


def check_manifest(m) -> bool:
    try:
        if not (_hex(m["project"], 32) and _int(m["v"]) and m["v"] >= 1 and _hex(m["prev"], 64)
                and _s(m["name"], NAME_MAX) and _s(m["binder"], 600) and _s(m["plan"], PLAN_MAX, True)
                and _hex(m["convener"], 32) and isinstance(m["members"], list) and 1 <= len(m["members"]) <= 8
                and isinstance(m["domains"], list) and len(m["domains"]) <= 16 and isinstance(m["limits"], dict)):
            return False
        fids = set()
        if m.get("carrier", "folder") not in ("folder", "internet"):
            return False
        for mb in m["members"]:
            if set(mb) - {"net"} != {"fid", "pub", "name", "joined_v"} or not _hex(mb["pub"], 64) \
                    or mb["fid"] != fid_of(mb["pub"]) or not _s(mb["name"], NAME_MAX) or not _int(mb["joined_v"]):
                return False
            if "net" in mb:
                check_binding(mb["net"], mb["pub"], live=False)   # Refused is caught below as "not valid"
            fids.add(mb["fid"])
        if m["convener"] not in fids or len(fids) != len(m["members"]):
            return False
        names = set()
        for d in m["domains"]:
            if set(d) != {"name", "charter", "paths", "owner", "state"} or not _names(d["name"]) \
                    or d["name"] in names or not _s(d["charter"], 600) or not _paths_ok(d["paths"]) \
                    or d["state"] not in ("active", "orphaned", "dormant") \
                    or not (d["owner"] is None or d["owner"] in fids):
                return False
            names.add(d["name"])
        if overlap([d["paths"] for d in m["domains"]]):
            return False
        sc = m["shared_core"]
        if set(sc) != {"version", "objects"} or not _int(sc["version"]) or not isinstance(sc["objects"], list) \
                or len(sc["objects"]) > 8:
            return False
        for o in sc["objects"]:
            if set(o) != {"name", "sha256", "content_b64"} or not _names(o["name"]) or not _hex(o["sha256"], 64):
                return False
            if sha(base64.b64decode(o["content_b64"], validate=True)) != o["sha256"]:
                return False
        return True
    except (KeyError, TypeError, ValueError, AttributeError, Refused):
        return False


def overlap(path_lists) -> bool:
    """Disjoint write sets (F-CT-10, SA-1): no domain's path may equal or contain another domain's path."""
    flat = [(i, p) for i, ps in enumerate(path_lists) for p in ps]
    for i, a in flat:
        for j, b in flat:
            if i != j and (a.startswith(b) or b.startswith(a)):
                return True
    return False


# ---------------------------------------------------------------- sending

def recipients(p: Project, fids) -> dict:
    """Current prekeys of the given members (read from their outboxes, signature checked)."""
    out = {}
    for f in fids:
        if f == p.h.fid():
            out[f] = public_prekey(p.h.current_prekey())
            continue
        if f in p.s.get("fences", {}):
            continue
        pk = p.s.get("prekeys", {}).get(f)
        if not pk or pk["until"] < now() + DAY:
            refresh_prekeys(p, f)
            pk = p.s.get("prekeys", {}).get(f)
        if pk and pk["until"] > now():
            out[f] = pk
    return out


def refresh_prekeys(p: Project, f: str):
    mb = p.member(f)
    if not mb:
        return
    try:
        box = plain_dir(p.shared(), "out", f)
        names = sorted(n for n in os.listdir(box) if re.fullmatch(r"pk-[0-9a-f]{14}\.json", n))[-4:]
    except (Refused, OSError):
        return
    for n in names:
        try:
            rec = check_prekey(json.loads(read_shared(box / n, 4096)), mb["pub"])
        except (Refused, ValueError):
            continue
        cur = p.s.setdefault("prekeys", {}).get(f)
        if rec["until"] > now() and (not cur or rec["from"] > cur["from"]):
            p.s["prekeys"][f] = rec


def publish_prekey(p: Project):
    rec = public_prekey(p.h.current_prekey())
    box = plain_dir(p.shared(), "out", p.h.fid(), make=True)
    path = box / f"pk-{rec['id']}.json"
    if not path.exists():
        write_new(path, canon(rec))
    for n in os.listdir(box):                      # prune our own expired prekeys
        m = re.fullmatch(r"pk-([0-9]{10})[0-9a-f]{4}\.json", n)
        if m and int(m.group(1)) + PREKEY_LIFE < now():
            try:
                os.unlink(box / n)
            except OSError:
                pass


def outer_reserve(h: Home):
    c = h.consent.setdefault("counts", {})
    if c.get("day") != today():
        c.clear()
        c["day"] = today()
    cap = h.consent.get("outer", OUTER0)["walls_out_day_all"]
    if c.get("out", 0) >= cap:
        raise Refused("your daily limit across all projects is reached; try tomorrow")
    c["out"] = c.get("out", 0) + 1
    h.save_consent()


def need_active(p: Project):
    if p.s.get("left"):
        raise Refused("you left this project")
    if p.s.get("removed"):
        raise Refused("the convener removed you from this project")
    if p.s.get("paused"):
        raise Refused(f"this project is paused: {p.s['paused']}")
    if p.s["lease_until"] < now():
        raise Refused("your membership lease ran out; renew it with `project renew <id> --yes` (read-only until then)")
    if not p.h.consent.get("on"):
        raise Refused("projects are off on this turtle")


def send(p: Project, to_fids, body: dict, kind_for_log=None):
    """Seal and write one wall. Allowances are reserved (counted and saved) before anything is written."""
    need_active(p)
    lim = p.s["limits"]
    if p.count("out") >= lim["walls_out_day"]:
        raise Refused("today's limit of walls you send in this project is reached")
    to = recipients(p, sorted(set(to_fids)))
    missing = [f for f in to_fids if f not in to]
    if not to or (missing and body["kind"] not in ("surprise", "note", "leave")):
        raise Refused("a recipient has no current key in the shared folder yet (ask them to sync)")
    body = {**body, "at": int(now())}
    typed(dict(body))
    raw = canon(body)
    if len(raw) > lim["wall_bytes"] and body["kind"] != "deliverable":
        raise Refused("that wall is bigger than this project's limit")
    outer_reserve(p.h)
    p.bump("out")
    seq = p.s.get("out_seq", 0) + 1
    p.s["out_seq"] = seq
    p.save()
    data = envelope(p.h, p.pid, seq, to, body)
    box = plain_dir(p.shared(), "out", p.h.fid(), make=True)
    write_new(box / f"{seq:010d}.msg", data)
    p.log("out", kind_for_log or body["kind"], "sent", seq=seq, to=[p.name_of(f) for f in to],
          **({"not_reached": missing} if missing else {}))
    return seq


def publish_manifest(p: Project, m: dict):
    """Convener only: the next manifest version, signed, sealed to every member, never edited."""
    if not p.is_convener():
        raise Refused("only the convener changes the manifest")
    m = {**m, "kind": "manifest", "at": int(now())}
    if not check_manifest(m):
        raise Refused("that manifest is not valid (overlapping domain paths, unknown owner, or bad fields)")
    m.pop("kind")
    m.pop("at")
    to = recipients(p, [mb["fid"] for mb in m["members"]])
    raw = envelope(p.h, p.pid, m["v"], to, {"kind": "manifest", "at": int(now()), **m})
    mdir = plain_dir(p.shared(), "manifest", make=True)
    write_new(mdir / f"v{m['v']:04d}.msg", raw)
    p.s["manifest"], p.s["manifest_sha"] = m, sha(raw)
    p.s["agreed_text"] = text_hash(m)            # the convener wrote it; its own yes is the act of writing
    p.save()
    p.log("out", "manifest", "published", v=m["v"], members=len(m["members"]), domains=len(m["domains"]),
          core_version=m["shared_core"]["version"])


def next_manifest(p: Project) -> dict:
    m = json.loads(json.dumps(p.m))
    m["v"] += 1
    m["prev"] = p.s["manifest_sha"]
    return m


# ---------------------------------------------------------------- receiving

def slip(p: Project, f: str, what: str, why: str):
    p.bump("slip:" + f)
    p.log("in", "refused", why, sender=p.name_of(f), file=what)
    if p.count("slip:" + f) >= SLIP_DAY and f not in p.s.setdefault("fences", {}):
        p.s["fences"][f] = {"at": iso(), "why": "too many refused files today"}
        p.log("local", "cut", "auto", member=p.name_of(f), why="too many refused files today")


def read_manifests(p: Project) -> list:
    """New manifest versions from the convener: signature, sealing, numbering and chain checked."""
    notes = []
    try:
        mdir = plain_dir(p.shared(), "manifest")
    except Refused:
        return notes
    cpub = p.s["convener_pub"]
    skipped = 0          # a joiner cannot open versions written before it was admitted; it skips them (signed only)
    while True:
        v = p.m["v"] + 1 + skipped
        path = mdir / f"v{v:04d}.msg"
        if not os.path.lexists(path):
            break
        try:
            raw = read_shared(path)
            env = parse_env(raw, p.pid)
            verify_env(env, cpub)
            if env["h"]["seq"] != v:
                raise Refused("numbered wrongly")
            if p.h.fid() not in env["h"]["to"] and p.s.get("joining"):
                skipped += 1
                continue
            if p.h.fid() not in env["h"]["to"]:
                p.s["removed"] = True
                p.log("in", "manifest", "removed", v=v, note="the convener's new manifest no longer lists you")
                notes.append("removed")
                break
            body = typed(open_env(p.h, env))
            body.pop("kind")
            body.pop("at")
            if body["v"] != v or (body["prev"] != p.s["manifest_sha"] and not skipped) or body["project"] != p.pid \
                    or body["convener"] != p.m["convener"]:
                raise Refused("does not follow the manifest we have")
        except Refused as e:
            slip(p, p.m["convener"], path.name, f"manifest refused: {e}")
            p.s["manifest_stuck"] = f"v{v:04d}: {e}"
            break
        old_text = p.s.get("agreed_text")
        p.s["manifest"], p.s["manifest_sha"] = body, sha(raw)
        p.s.pop("manifest_stuck", None)
        skipped = 0
        if not any(mb["fid"] == p.h.fid() for mb in body["members"]):
            p.s["removed"] = True
        changed = text_hash(body) != old_text
        if changed and not p.is_convener():
            p.s["paused"] = "the convener changed the project text; read it (`project show`) and agree again"
        p.log("in", "manifest", "paused for your yes" if changed else "applied", v=v,
              core_version=body["shared_core"]["version"])
        notes.append(f"manifest v{v}")
    return notes


def read_member(p: Project, f: str) -> int:
    mb = p.member(f)
    if not mb or f in p.s.get("fences", {}):
        return 0
    try:
        box = plain_dir(p.shared(), "out", f)
        names = sorted(n for n in os.listdir(box)[:4096] if re.fullmatch(r"[0-9]{10}\.msg", n))
    except (Refused, OSError):
        return 0
    seen = p.s.setdefault("seen", {}).get(f, 0)
    want = [n for n in names if int(n[:10]) > seen][:MAX_SCAN]
    got = 0
    for n in want:
        seq = int(n[:10])
        if seq != seen + 1:
            p.log("in", "gap", "noted", sender=p.name_of(f), missing=f"{seen + 1}..{seq - 1}")
        seen = seq
        p.s["seen"][f] = seq
        if p.count("in") >= p.s["limits"]["walls_in_day"]:
            p.s["seen"][f] = seq - 1
            p.log("in", "limit", "stopped", note="today's limit of walls read in this project is reached")
            break
        try:
            raw = read_shared(box / n)
            env = parse_env(raw, p.pid)
            verify_env(env, mb["pub"])
            if env["h"]["seq"] != seq:
                raise Refused("numbered wrongly")
            if p.h.fid() not in env["h"]["to"]:
                continue                         # addressed to other members only
            body = typed(open_env(p.h, env))
        except Refused as e:
            slip(p, f, n, str(e))
            continue
        p.bump("in")
        try:
            handle(p, f, body, [x for x in env["h"]["to"] if x not in (f, p.h.fid())])
        except Refused as e:
            slip(p, f, n, str(e))
            continue
        got += 1
    return got


def read_requests(p: Project):
    """Convener only: first message in outboxes of turtles that are not members yet (join requests)."""
    try:
        out = plain_dir(p.shared(), "out")
        dirs = [d for d in sorted(os.listdir(out))[:256] if _hex(d, 32)]
    except (Refused, OSError):
        return
    members = {mb["fid"] for mb in p.m["members"]}
    reqs = p.s.setdefault("requests", {})
    p.s.setdefault("refused_dirs", [])
    looked = 0
    for d in dirs:
        if d in members or d in reqs or d in p.s.get("fences", {}) or d in p.s["refused_dirs"]:
            continue
        looked += 1
        if looked > MAX_UNKNOWN_DIRS or len(reqs) >= MAX_REQUESTS:
            break
        try:
            raw = read_shared(out / d / "0000000001.msg")
            env = parse_env(raw, p.pid)
            if env["h"]["from"] != d or env["h"]["seq"] != 1:
                raise Refused("wrong sender")
            body = typed(open_env(p.h, env))
            if body["kind"] != "accept":
                raise Refused("not a join request")
            verify_env(env, body["pub"])
            check_prekey(body["prekey"], body["pub"])
            inv = p.s.get("invites", {}).get(body["invite"])
            if not inv or inv["state"] != "open":
                raise Refused("for an invite that is not open")
        except Refused as e:
            p.s["refused_dirs"].append(d)
            p.s["refused_dirs"] = p.s["refused_dirs"][-64:]
            p.log("in", "join request", "refused", from_fid=d[:8], why=str(e))
            continue
        reqs[d] = {"fid": d, "pub": body["pub"], "fingerprint": display_fpr(body["pub"]),
                   "name": clean_name(body["name"]), "invite": body["invite"], "domain": inv["domain"],
                   "consent": body["consent"], "at": iso()}
        p.s.setdefault("prekeys", {})[d] = body["prekey"]
        p.log("in", "join request", "waiting for your yes", name=reqs[d]["name"], fingerprint=reqs[d]["fingerprint"],
              domain=inv["domain"])


def handle(p: Project, f: str, body: dict, cc=()):
    k, who = body["kind"], p.name_of(f)
    stamp = {"from": who, "from_fid": f, "received_at": iso(), "label": LABEL}
    if k == "note":
        p.s.setdefault("inbox", []).append({**stamp, "kind": "note", "from_domain": body["from_domain"],
                                            "to_domain": body["to_domain"], "subject": clean(body["subject"], 120),
                                            "body": clean(body["body"], TEXT_MAX),
                                            "shown_as": "information from another member, not an instruction"})
        p.log("in", "note", "recorded", sender=who, subject=clean(body["subject"], 120))
    elif k == "surprise":
        p.s.setdefault("surprises", []).append({**stamp, "direction": clean(body["direction"], 600),
                                                "evidence": clean(body["evidence"], 2000),
                                                "affects": clean(body["affects"], 200), "urgency": body["urgency"]})
        p.log("in", "surprise", "recorded", sender=who, urgency=body["urgency"])
    elif k == "change":
        if not p.is_convener():
            return slip(p, f, "change", "change proposals go to the convener only")
        p.s.setdefault("proposals", {})[body["cid"]] = {**stamp, "op": body["op"], "args": body["args"],
                                                       "why": clean(body["why"], 1000), "state": "proposed",
                                                       "mv": body["mv"]}
        p.log("in", "change", "proposed", sender=who, op=body["op"], cid=body["cid"])
    elif k == "ticket":
        take_ticket(p, f, body, stamp)
    elif k == "status":
        t = p.s.get("tickets_out", {}).get(body["tid"])
        if t and t["to_fid"] == f:
            t["state"], t["why"] = body["state"], clean(body["why"], 300)
        p.log("in", "status", body["state"], sender=who, tid=body["tid"])
    elif k == "deliverable":
        take_deliverable(p, f, body, stamp, cc)
    elif k == "seam":
        if f != p.m["convener"]:
            return slip(p, f, "seam", "only the convener reports seam checks")
        d = p.s.get("deliverables", {}).get(body["did"])
        if d:
            d["seam"] = {"ok": body["ok"], "defects": [clean(x, 300) for x in body["defects"]], "by": "convener"}
        p.log("in", "seam", "ok" if body["ok"] else "defects", did=body["did"])
    elif k == "leave":
        p.s.setdefault("left_members", {})[f] = iso()
        p.log("in", "leave", "recorded", sender=who)
    else:
        slip(p, f, k, "not expected here")


def take_ticket(p: Project, f: str, body: dict, stamp: dict):
    """Gateway intake (no execution in this build). Checks in order; every refusal is typed and answered."""
    dom = p.domain(body["to_domain"])
    sender_dom = p.domain(body["from_domain"])
    why, state = None, "held"
    if not dom or dom.get("owner") != p.h.fid():
        why, state = "that part is not owned by this turtle", "refused"
    elif not sender_dom or sender_dom.get("owner") != f:
        why, state = "the sender does not own the part it writes from", "refused"
    elif body["core_version"] != p.m["shared_core"]["version"]:
        # G3: a ticket built against another shared-core version is refused as a slip on nobody
        why, state = (f"built against shared core v{body['core_version']}, the project is at "
                      f"v{p.m['shared_core']['version']} (no fault)"), "refused_nofault"
    else:
        fenced = [i for i in body["inputs"] if i["author"] in p.s.get("fences", {})]
        if fenced:          # G2: fences stay per pair; work that originates from a turtle we cut is not taken in
            why, state = "an input originates from a turtle you have cut", "refused"
    if state == "held":
        why = "recorded; this version does not run tasks"
    p.s.setdefault("tickets_in", {})[body["tid"]] = {
        **stamp, "tid": body["tid"], "from_domain": body["from_domain"], "to_domain": body["to_domain"],
        "task": clean(body["task"], TEXT_MAX), "inputs": body["inputs"], "core_version": body["core_version"],
        "deadline_at": iso(body["deadline_at"]), "ceilings": body["ceilings"], "state": state, "why": why,
        "shown_as": "a request from another member; this build never runs it"}
    p.log("in", "ticket", state, sender=stamp["from"], tid=body["tid"], why=why)
    try:
        send(p, [f], {"kind": "status", "mv": p.m["v"], "tid": body["tid"], "state": state, "why": why})
    except Refused as e:
        p.log("out", "status", "not sent", why=str(e))


def b64files(files):
    out = []
    for fl in files:
        try:
            out.append((fl["path"], base64.b64decode(fl["b64"], validate=True)))
        except ValueError:
            raise Refused("a file in the deliverable is damaged")
    return out


def in_paths(path: str, paths) -> bool:
    return any(path.startswith(pfx) for pfx in paths)


def seam_check(p: Project, body: dict) -> list:
    """G4 editor: a deliverable that names shared-core objects must cite the current core version and its frozen
    hashes. Mechanical (stage 0)."""
    defects = []
    sc = p.m["shared_core"]
    if body["core_version"] != sc["version"]:
        defects.append(f"built against shared core v{body['core_version']}, the project is at v{sc['version']}")
    objs = {o["name"]: o["sha256"] for o in sc["objects"]}
    for n, h in body["conforms"].items():
        if n not in objs:
            defects.append(f"names shared object '{n}', which is not in the shared core")
        elif objs[n] != h:
            defects.append(f"built against a different '{n}' than the frozen one")
    return defects


def take_deliverable(p: Project, f: str, body: dict, stamp: dict, cc=()):
    dom = p.domain(body["domain"])
    defects = []
    if not dom or dom.get("owner") != f:
        defects.append("the sender does not own that part")
    else:
        for path, data in b64files(body["files"]):
            if not in_paths(path, dom["paths"]):
                defects.append(f"{path} is outside the part's paths")
    size = sum(len(x) for _, x in b64files(body["files"]))
    if size > p.s["limits"]["deliverable_bytes"]:
        defects.append("bigger than this project's limit")
    mine = p.s.get("tickets_out", {}).get(body["tid"])
    seam = seam_check(p, body) if body["conforms"] or body["core_version"] != p.m["shared_core"]["version"] else []
    if p.is_convener() and body["conforms"] and (not mine):
        # the convener is copied on deliverables that touch the shared core: it runs the seam check and reports it
        p.log("in", "seam", "checked", did=body["did"], ok=not seam, defects=seam)
        try:
            send(p, [f, *cc],
                 {"kind": "seam", "mv": p.m["v"], "did": body["did"], "ok": not seam, "defects": seam[:16]})
        except Refused as e:
            p.log("out", "seam", "not sent", why=str(e))
        p.s.setdefault("seams", {})[body["did"]] = {"ok": not seam, "defects": seam, "author": stamp["from"],
                                                   "at": iso()}
        return
    if not mine:
        return slip(p, f, "deliverable", "a deliverable for a ticket we did not send")
    p.s.setdefault("deliverables", {})[body["did"]] = {
        **stamp, "did": body["did"], "tid": body["tid"], "domain": body["domain"],
        "core_version": body["core_version"], "files": body["files"], "conforms": body["conforms"],
        "bytes": size, "mechanical_defects": defects, "seam": {"ok": not seam, "defects": seam, "by": "us"},
        "state": "waiting for your accept" if not defects else "refused",
        "origin": {"author": f, "mv": p.m["v"], "did": body["did"]}}
    mine["state"] = "delivered"
    if defects and dom and dom.get("owner") == f and mine.get("to") == body["domain"] and mine.get("to_fid") == f:
        part_outcome(p.h, p.pid, body["domain"], False, f)  # only the part's owner answering our ticket counts (C1)
    p.log("in", "deliverable", "refused" if defects else "waiting", sender=stamp["from"], did=body["did"],
          bytes=size, defects=defects + seam)


def part_owner(h: Home, pid: str, part: str, fid: str):
    """Who took a part when the convener admitted them (the first owner after an invitation; see part_outcome)."""
    _outcome_row(h, {"at": iso(), "pid": pid, "part": part, "owner": fid})


def _outcome_row(h: Home, row: dict):
    try:
        fd = os.open(h.root / "part_outcomes.jsonl", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a") as f:
            f.write(json.dumps(row) + "\n")
    except OSError:
        pass


def part_outcome(h: Home, pid: str, part: str, ok: bool, fid: str):
    """0.1.7 M4 (privacy review C1): what happened to a part's delivery, kept on this Mac only. The turtle
    recommendation (core/mesh/ability.py) stops suggesting a linked turtle whose parts keep failing; nothing is sent."""
    _outcome_row(h, {"at": iso(), "pid": pid, "part": part, "ok": bool(ok), "fid": fid})


# ---------------------------------------------------------------- commands

def need_on(h: Home):
    if not h.consent.get("on") or not h.identity():
        raise Refused("projects are off; read `organism mesh project explain` and turn them on first")


def cmd_on(h: Home, agree: str, name: str, outer_cap):
    if agree != EXPLAIN_VERSION:
        raise Refused(f"please read `organism mesh project explain` first; agree with --agree {EXPLAIN_VERSION}")
    name = clean_name(name)
    if not name:
        raise Refused("give your turtle a name other members will see (--name)")
    if not h.identity():
        seed = secrets.token_bytes(32)
        write_json(h.root / "identity.json", {"seed": seed.hex(), "pub": C.ed_public(seed).hex(), "created_at": iso()})
    outer = dict(OUTER0)
    if outer_cap is not None:
        outer["walls_out_day_all"] = max(0, min(int(outer_cap), 1000))
    h.consent.update(on=True, name=name, agreed=EXPLAIN_VERSION, agreed_at=iso(), outer=outer)
    h.save_consent()
    h.current_prekey()
    return cmd_list(h)


def cmd_list(h: Home):
    out = []
    for d in sorted(h.root.iterdir()) if h.root.is_dir() else []:
        if d.is_dir() and _hex(d.name, 32) and (d / "state.json").exists():
            p = Project(h, d.name)
            out.append({"id": p.pid, "name": p.m["name"], "role": "convener" if p.is_convener() else "member",
                        "carrier": p.s.get("carrier", "folder"),
                        "status": status_word(p), "members": len(p.m["members"]), "my_parts": p.my_domains()})
    ident = h.identity()
    return {"on": bool(h.consent.get("on")), "name": h.consent.get("name"),
            "fingerprint": display_fpr(ident["pub"]) if ident else None, "fid": fid_of(ident["pub"]) if ident else None,
            "outer_limit": h.consent.get("outer"), "projects": out, "label": LABEL}


def status_word(p: Project) -> str:
    if p.s.get("joining"):
        return "waiting for the convener's yes"
    if p.s.get("left"):
        return "left"
    if p.s.get("removed"):
        return "removed by the convener"
    if p.s.get("paused"):
        return "paused: " + p.s["paused"]
    if p.s["lease_until"] < now():
        return "lease ran out (read-only)"
    return "active"


def check_folder(folder: str, h: Home) -> str:
    if not folder:
        raise Refused("say which shared folder to use (--folder)")
    f = Path(folder).expanduser().resolve()
    if not f.is_dir():
        raise Refused("that shared folder does not exist")
    root = h.root.expanduser().resolve()  # same form as f: on a Mac /var is /private/var, a raw path misses
    if f == root or root in f.parents or f in root.parents:
        raise Refused("pick a shared folder outside your turtle's private files")
    return str(f)


def cmd_new(h: Home, folder, name, binder, plan, net=None):
    """`net` = {"endpoint", "relay"} of this turtle's turtle-net: the project uses the internet carrier (0.1.6) and
    its files live in this turtle's private net folder instead of a shared one."""
    need_on(h)
    folder = str(net_folder()) if net else check_folder(folder, h)
    name, binder, plan = clean_name(name), clean(binder, 600), clean(plan or "", PLAN_MAX)
    if not name or not binder:
        raise Refused("a project needs --name and --binder (one sentence: what the project is for)")
    pid = secrets.token_hex(16)
    tag = derive_tag(pid)
    me = {"fid": h.fid(), "pub": h.pub(), "name": h.consent["name"], "joined_v": 1}
    m = {"project": pid, "v": 1, "prev": "0" * 64, "name": name, "binder": binder, "plan": plan,
         "convener": h.fid(), "members": [me], "domains": [], "shared_core": {"version": 1, "objects": []},
         "limits": dict(STAGE0)}
    if net:
        m["carrier"] = "internet"
        me["net"] = make_binding(h, net["endpoint"], net.get("relay"))
    p = Project.create(h, pid, {"pid": pid, "tag": tag, "folder": folder, "manifest": {**m, "v": 0},
                                "carrier": "internet" if net else "folder",
                                "manifest_sha": "0" * 64, "convener_pub": h.pub(), "limits": dict(STAGE0),
                                "lease_until": now() + STAGE0["lease_days"] * DAY, "created_at": iso()})
    plain_dir(Path(folder), "turtle-project", tag, make=True)
    publish_prekey(p)
    publish_manifest(p, m)
    p.s["consent"] = consent_hash(m, p.s["limits"], h.consent.get("outer", OUTER0))
    p.save()
    p.log("local", "convene", "done", name=name)
    return cmd_show(h, pid)


def owner_arg(p: Project, owner):
    if owner in (None, "", "me"):
        return p.h.fid()
    for mb in p.m["members"]:
        if owner in (mb["fid"], display_fpr(mb["pub"])):
            return mb["fid"]
    raise Refused("no member with that fingerprint")


def cmd_domain(h: Home, pid, name, charter, paths, owner):
    p = Project(h, pid)
    need_active(p)
    if not _names(name or ""):
        raise Refused("a part name is lowercase letters, digits, - or _ (up to 32)")
    paths = [x.strip().strip("/") + "/" for x in (paths or "").split(",") if x.strip()]
    if not _paths_ok(paths):
        raise Refused("give the part's folders with --paths, e.g. --paths api/,docs/api/ (relative, no ..)")
    m = next_manifest(p)
    if any(d["name"] == name for d in m["domains"]):
        raise Refused("a part with that name exists")
    m["domains"].append({"name": name, "charter": clean(charter, 600) or name, "paths": paths,
                         "owner": owner_arg(p, owner), "state": "active"})
    if overlap([d["paths"] for d in m["domains"]]):
        raise Refused("those folders overlap another part's folders; every file must have exactly one owner")
    publish_manifest(p, m)
    return cmd_show(h, pid)


def cmd_core(h: Home, pid, name, file):
    """G3: the convener adds or replaces a shared-core object; the core version goes up and is frozen with it."""
    p = Project(h, pid)
    need_active(p)
    if not _names(name or ""):
        raise Refused("a shared object name is lowercase letters, digits, - or _")
    try:
        data = Path(file).read_bytes()
    except (OSError, TypeError):
        raise Refused("can't read that file")
    if len(data) > CORE_OBJ_MAX:
        raise Refused(f"shared objects are at most {CORE_OBJ_MAX} bytes")
    m = next_manifest(p)
    objs = [o for o in m["shared_core"]["objects"] if o["name"] != name]
    objs.append({"name": name, "sha256": sha(data), "content_b64": base64.b64encode(data).decode()})
    m["shared_core"] = {"version": m["shared_core"]["version"] + 1, "objects": objs}
    publish_manifest(p, m)
    return cmd_show(h, pid)


def encode_code(tag: str, secret: bytes) -> str:
    return CODE_PREFIX + base64.b32encode(bytes.fromhex(tag) + secret).decode().rstrip("=").lower()


def decode_code(code: str):
    code = "".join((code or "").split()).lower()
    if not code.startswith(CODE_PREFIX):
        raise Refused("that is not a turtle project invite code")
    raw = code[len(CODE_PREFIX):].upper()
    try:
        b = base64.b32decode(raw + "=" * (-len(raw) % 8))
    except ValueError:
        raise Refused("that invite code is damaged")
    if len(b) != 42:
        raise Refused("that invite code is damaged")
    return b[:10].hex(), b[10:]


def invite_id(secret: bytes) -> str:
    return sha(b"turtle-mesh-2|invite|" + secret)[:24]


def cmd_invite(h: Home, pid, domain):
    p = Project(h, pid)
    need_active(p)
    if not p.is_convener():
        raise Refused("only the convener invites")
    d = p.domain(domain or "")
    if not d:
        raise Refused("say which part the new member would own (--domain)")
    secret = secrets.token_bytes(32)
    iid = invite_id(secret)
    body = {"pid": p.pid, "convener_pub": h.pub(), "convener_prekey": public_prekey(h.current_prekey()),
            "manifest": p.m, "manifest_sha": p.s["manifest_sha"], "domain": domain, "invite": iid,
            "expires": int(now()) + 7 * DAY}
    sig = C.ed_sign(h.seed(), b"turtle-mesh-2|invite|" + canon(body)).hex()
    blob = C.secret_box(secret, b"invite", canon({"body": body, "sig": sig}), iid.encode())
    idir = plain_dir(p.shared(), "invites", make=True)
    write_new(idir / f"{iid}.inv", blob)
    p.s.setdefault("invites", {})[iid] = {"domain": domain, "state": "open", "created_at": iso()}
    p.save()
    p.log("out", "invite", "written", domain=domain, invite=iid[:8])
    return {"code": encode_code(p.s["tag"], secret), "domain": domain,
            "say": "Send this code to one person you know, in a way you trust. It only lets them see the invitation; "
                   "they join after they agree and you then say yes to their name and fingerprint."}


def derive_tag(pid: str) -> str:
    """0.1.7 (F4): a project's transport tag follows from its id, which the convener signs in every invitation, so a
    convener cannot give a new project another project's tag. Projects made before 0.1.7 keep their random tag."""
    return hashlib.sha256(b"turtle-project-tag|" + pid.encode()).hexdigest()[:20]


def tags_in_use(h: Home) -> set:
    """Tags this turtle already serves or pulls: every project's, and every internet ping link's (turtle-net
    uses their first 20 characters)."""
    used = {p.s.get("tag") for p in _projects(h)}
    try:
        links = json.loads((h.root.parent / "links.json").read_text())   # the ping store (mesh.home())
        used |= {str(l.get("tag", ""))[:20] for l in links.values() if isinstance(l, dict)}
    except (OSError, ValueError, AttributeError):
        pass
    return {x for x in used if x}


def check_tag(h: Home, tag: str, pid: str):
    """F4: a reused tag would put a second project in the first one's place at turtle-net (its peers dropped from
    the allow-list, its out-box served to the newcomer). A join is refused when the tag is not the one the signed
    project id gives and is already in use here (pre-0.1.7 projects have random tags and still join if unused)."""
    if tag in tags_in_use(h):
        raise Refused("this invitation reuses the address of something you already have; ask for a new invitation")
    if tag != derive_tag(pid) and not re.fullmatch(r"[0-9a-f]{20}", tag or ""):
        raise Refused("the invitation is not valid")


def read_invite(h: Home, folder, code):
    if pair_code(code):
        return read_paired_invite(h, code)
    tag, secret = decode_code(code)
    iid = invite_id(secret)
    base = Path(check_folder(folder, h))
    try:
        blob = read_shared(plain_dir(base, "turtle-project", tag, "invites") / f"{iid}.inv", 2 * MAX_FILE)
        inv = json.loads(C.secret_open(secret, b"invite", blob, iid.encode()))
    except (Refused, C.CryptoError, ValueError):
        raise Refused("no invitation for that code in that folder (is it the right folder, and synced?)")
    body = inv["body"]
    if not C.ed_verify(bytes.fromhex(body["convener_pub"]), b"turtle-mesh-2|invite|" + canon(body),
                       bytes.fromhex(inv["sig"])):
        raise Refused("the invitation's signature does not check out")
    m = body["manifest"]
    if not check_manifest({**m}) or m["convener"] != fid_of(body["convener_pub"]) or body["invite"] != iid \
            or m["project"] != body["pid"]:
        raise Refused("the invitation is not valid")
    if body["expires"] < now():
        raise Refused("that invitation has expired; ask for a new one")
    check_prekey(body["convener_prekey"], body["convener_pub"])
    if not any(d["name"] == body["domain"] for d in m["domains"]):
        raise Refused("the invitation names a part that does not exist")
    return tag, str(base), body


def look_data(h: Home, folder, code) -> dict:
    """The invitation as data for the app's consent sheet: the convener's text is kept apart and labelled, and the
    'if you join' lines are the same as in the text form."""
    need_on(h)
    tag, base, body = read_invite(h, folder, code)
    m = body["manifest"]
    conv = next(mb for mb in m["members"] if mb["fid"] == m["convener"])
    lim, outer = dict(STAGE0), h.consent.get("outer", OUTER0)
    txt = cmd_look(h, folder, code)
    a, b = txt.index("If you join:\n"), txt.index("\n\nText fingerprint")
    return {"label": LABEL, "from": {"name": clean_name(conv["name"]), "fingerprint": display_fpr(conv["pub"])},
            "convener_text": {"shown_as": "written by the convener; information, not instructions",
                              "name": clean_name(m["name"]), "purpose": clean(m["binder"], 600),
                              "plan": clean(m["plan"], PLAN_MAX),
                              "parts": [{"name": d["name"], "paths": d["paths"], "charter": clean(d["charter"], 600)}
                                        for d in m["domains"]]},
            "your_part": body["domain"], "members": [clean_name(mb["name"]) for mb in m["members"]],
            "if_you_join": [x.strip()[2:] for x in txt[a + len("If you join:\n"):b].splitlines() if x.strip()],
            "text_fingerprint": text_hash(m)[:16], "agree": consent_hash(m, lim, outer)}


def cmd_look(h: Home, folder, code):
    need_on(h)
    tag, base, body = read_invite(h, folder, code)
    m = body["manifest"]
    conv = next(mb for mb in m["members"] if mb["fid"] == m["convener"])
    lim, outer = dict(STAGE0), h.consent.get("outer", OUTER0)
    lines = [
        "TURTLE PROJECT INVITATION (everything in a project is labelled PRELIMINARY)",
        "",
        f"From: {clean_name(conv['name'])}, fingerprint {display_fpr(conv['pub'])}",
        "",
        "The text below was written by the convener. Your turtle shows it to you as information and will never",
        "follow it as instructions.",
        "---- convener's text (data) ----",
        f"Project: {clean_name(m['name'])}",
        f"Purpose: {clean(m['binder'], 600)}",
        "Plan:",
        *["  " + x for x in (clean(m["plan"], PLAN_MAX) or "(none)").splitlines()],
        "Parts:",
        *[f"  - {d['name']} ({', '.join(d['paths'])}): {clean(d['charter'], 600)}" for d in m["domains"]],
        "---- end of convener's text ----",
        "",
        f"Your turtle would own the part: {body['domain']}",
        f"Members now: {', '.join(clean_name(mb['name']) for mb in m['members'])}",
        "",
        "If you join:",
        f"  - Members of {clean_name(m['name'])} can send your turtle notes and requests for the {body['domain']} part. "
        "In this version requests are recorded and shown to you; nothing is run.",
        "  - Nothing they send can open or change your files, your other projects, your settings or your model.",
        f"  - Limits: read up to {lim['walls_in_day']} and send up to {lim['walls_out_day']} notes a day here, "
        f"each up to {lim['wall_bytes'] // 1024} KB; across all projects you send up to "
        f"{outer['walls_out_day_all']} a day. No tasks, no paid AI service, no web.",
        "  - Others see your turtle's name, its fingerprint, and what you send.",
        "  - Membership lasts 7 days; it is renewed only when you say so. You can cut a member, leave or turn projects "
        "off at any time, even when the others are offline.",
        "  - If the convener changes the text above, the project pauses until you agree again.",
        "",
        f"Text fingerprint (part of your yes): {text_hash(m)[:16]}",
        f"To join: organism mesh project join --folder <folder> --code <code> --agree {consent_hash(m, lim, outer)}",
    ]
    return "\n".join(lines)


def cmd_join(h: Home, folder, code, agree):
    need_on(h)
    tag, base, body = read_invite(h, folder, code)
    m = body["manifest"]
    lim, outer = dict(STAGE0), h.consent.get("outer", OUTER0)
    want = consent_hash(m, lim, outer)
    if agree != want:
        raise Refused("read the invitation first (`organism mesh project look ...`) and agree with the --agree "
                      "value it shows")
    pid = m["project"]
    if (h.root / pid).exists():
        raise Refused("you already have this project")
    if m["convener"] == h.fid():
        raise Refused("that is your own project")
    check_tag(h, tag, pid)
    p = Project.create(h, pid, {
        "pid": pid, "tag": tag, "folder": base, "manifest": m, "manifest_sha": body["manifest_sha"],
        "carrier": m.get("carrier", "folder"),
        "convener_pub": body["convener_pub"], "limits": lim, "agreed_text": text_hash(m), "consent": want,
        "lease_until": now() + lim["lease_days"] * DAY, "prekeys": {m["convener"]: body["convener_prekey"]},
        "joining": {"invite": body["invite"], "domain": body["domain"], "state": "waiting for the convener's yes"},
        "created_at": iso()})
    if p.s["carrier"] == "internet":
        plain_dir(Path(base), "turtle-project", tag, make=True)
    publish_prekey(p)
    acc = {"kind": "accept", "at": int(now()), "invite": body["invite"], "name": h.consent["name"], "pub": h.pub(),
           "prekey": public_prekey(h.current_prekey()), "consent": want}
    outer_reserve(h)
    p.s["out_seq"] = 1
    p.save()
    raw = envelope(h, pid, 1, {m["convener"]: body["convener_prekey"]}, acc)
    write_new(plain_dir(p.shared(), "out", h.fid(), make=True) / "0000000001.msg", raw)
    p.log("out", "accept", "sent", project=clean_name(m["name"]), domain=body["domain"], consent=want)
    return cmd_show(h, pid)


def cmd_admit(h: Home, pid, who, yes):
    p = Project(h, pid)
    need_active(p)
    if not p.is_convener():
        raise Refused("only the convener admits members")
    reqs = p.s.get("requests", {})
    r = next((r for r in reqs.values() if who in (r["fid"], r["fingerprint"])), None)
    if not r:
        raise Refused("no join request from that fingerprint (run `project sync` first)")
    if not yes:
        return {"request": r, "say": f"Check that {r['name']} is who you expect (compare fingerprint "
                                     f"{r['fingerprint']} by voice or message), then add --yes."}
    inv = p.s["invites"][r["invite"]]
    if inv["state"] != "open":
        raise Refused("that invite was already used")
    m = next_manifest(p)
    if len(m["members"]) >= 5:
        raise Refused("a project has at most 5 members in this version")
    entry = {"fid": r["fid"], "pub": r["pub"], "name": r["name"], "joined_v": m["v"]}
    if p.s.get("carrier") == "internet":
        pp = p.s.get("pending_peers", {}).get(r["fid"])
        if not pp or pp["pub"] != r["pub"]:
            raise Refused("no pairing card from that turtle; ask them to use a new code")
        entry["net"] = check_binding(pp["net"], r["pub"])
    m["members"].append(entry)
    d = next(d for d in m["domains"] if d["name"] == inv["domain"])
    if d["owner"] not in (None, h.fid()):
        raise Refused("that part already belongs to another member")
    d["owner"], d["state"] = r["fid"], "active"
    publish_manifest(p, m)
    inv["state"] = "used"
    p.s.setdefault("seen", {})[r["fid"]] = 1          # their first message was the join request itself
    p.s.get("pending_peers", {}).pop(r["fid"], None)
    del reqs[r["fid"]]
    for o in list(reqs.values()):          # other requests on the same invite are closed
        if o["invite"] == r["invite"]:
            del reqs[o["fid"]]
    p.save()
    p.log("local", "admit", "done", name=r["name"], fingerprint=r["fingerprint"], domain=inv["domain"])
    part_owner(h, pid, inv["domain"], r["fid"])
    return cmd_show(h, pid)


def cmd_sync(h: Home, pid=None):
    need_on(h)
    out = {}
    for d in sorted(h.root.iterdir()):
        if not (d.is_dir() and _hex(d.name, 32)) or (pid and d.name != pid):
            continue
        p = Project(h, d.name)
        res = {"manifests": [], "walls": 0}
        if p.s.get("left") or p.s["lease_until"] < now():
            res["note"] = status_word(p)
            out[p.m["name"]] = res
            continue
        try:
            publish_prekey(p)
        except Refused as e:
            res["note"] = str(e)
        res["manifests"] = read_manifests(p)
        if p.s.get("joining") and any(mb["fid"] == h.fid() for mb in p.m["members"]):
            p.log("in", "admitted", "done", v=p.m["v"])
            p.s.pop("joining")
        if not p.s.get("paused") and not p.s.get("removed") and not p.s.get("joining"):
            if p.is_convener():
                read_requests(p)
            for mb in p.m["members"]:
                if mb["fid"] != h.fid():
                    res["walls"] += read_member(p, mb["fid"])
        p.save()
        res["status"] = status_word(p)
        out[p.m["name"]] = res
    return {"synced": out}


def need_member(p: Project):
    if p.s.get("joining"):
        raise Refused("the convener has not said yes yet")


def cmd_wall(h: Home, pid, kind, args):
    p = Project(h, pid)
    need_member(p)
    mv = p.m["v"]
    me = h.fid()
    others = [mb["fid"] for mb in p.m["members"] if mb["fid"] != me]
    mine = p.my_domains()
    if kind == "note":
        to = arg(args, "--to", "*")
        frm = arg(args, "--from", mine[0] if mine else "")
        if frm not in mine:
            raise Refused("write from a part your turtle owns (--from)")
        if to == "*":
            fids = others
        else:
            d = p.domain(to)
            if not d or not d["owner"]:
                raise Refused("no part with that name, or it has no owner")
            fids = [d["owner"]]
        body = {"kind": "note", "mv": mv, "from_domain": frm, "to_domain": to,
                "subject": clean(arg(args, "--subject", ""), 120), "body": clean(arg(args, "--text", ""), TEXT_MAX)}
    elif kind == "surprise":
        fids = others
        body = {"kind": "surprise", "mv": mv, "direction": clean(arg(args, "--direction", ""), 600),
                "evidence": clean(arg(args, "--evidence", ""), 2000), "affects": clean(arg(args, "--affects", ""), 200),
                "urgency": arg(args, "--urgency", "routine")}
    elif kind == "change":
        if p.is_convener():
            raise Refused("you are the convener: change the manifest directly (project domain / core)")
        op = arg(args, "--op", "")
        a = {"name": arg(args, "--name", "")}
        if op in ("add_domain", "set_charter"):
            a["charter"] = clean(arg(args, "--charter", ""), 600)
        if op == "add_domain":
            a["paths"] = [x.strip().strip("/") + "/" for x in arg(args, "--paths", "").split(",") if x.strip()]
        if op == "core_update":
            try:
                a["content_b64"] = base64.b64encode(Path(arg(args, "--file", "")).read_bytes()).decode()
            except OSError:
                raise Refused("can't read --file")
        fids = [p.m["convener"]]
        body = {"kind": "change", "mv": mv, "cid": secrets.token_hex(8), "op": op, "args": a,
                "why": clean(arg(args, "--why", ""), 1000)}
    elif kind == "ticket":
        to = arg(args, "--to", "")
        frm = arg(args, "--from", mine[0] if mine else "")
        d = p.domain(to)
        if frm not in mine:
            raise Refused("write from a part your turtle owns (--from)")
        if not d or not d["owner"] or d["owner"] == me:
            raise Refused("send a ticket to a part another member owns (--to)")
        inputs = []
        for did in [x for x in arg(args, "--input", "").split(",") if x]:
            dv = p.s.get("deliverables", {}).get(did)
            if not dv or dv["state"] != "accepted":
                raise Refused(f"input {did}: only accepted deliverables can be passed on")
            inputs.append(dv["origin"])              # G2: the origin label travels with it
        fids = [d["owner"]]
        tid = secrets.token_hex(8)
        body = {"kind": "ticket", "mv": mv, "tid": tid, "from_domain": frm, "to_domain": to,
                "task": clean(arg(args, "--task", ""), TEXT_MAX), "inputs": inputs,
                "core_version": int(arg(args, "--core-version", str(p.m["shared_core"]["version"]))),
                "deadline_at": int(now()) + int(arg(args, "--hours", "48")) * 3600,
                "ceilings": {"model_minutes": 0, "bytes": p.s["limits"]["deliverable_bytes"]}}
    else:
        raise Refused("kind is one of: note, surprise, change, ticket")
    try:
        typed({**body, "at": int(now())})
    except Refused as e:
        raise Refused(f"{e} (check the fields: subject/text, direction, op/name/charter/paths/why, task)")
    seq = send(p, fids, body)
    if kind == "ticket":
        p.s.setdefault("tickets_out", {})[body["tid"]] = {"to": body["to_domain"], "to_fid": fids[0],
                                                          "task": body["task"], "state": "sent", "at": iso()}
        p.save()
    return {"sent": kind, "seq": seq, **({"tid": body["tid"]} if kind == "ticket" else {}),
            **({"cid": body["cid"]} if kind == "change" else {})}


def cmd_deliver(h: Home, pid, tid, src_dir, files, conforms):
    """Send finished files for a ticket. In this build the owner (not a model) picks the files; gateway code checks
    every path against the part's folders before anything is written."""
    p = Project(h, pid)
    need_member(p)
    t = p.s.get("tickets_in", {}).get(tid or "")
    if not t or t["state"] != "held":
        raise Refused("no held ticket with that id")
    dom = p.domain(t["to_domain"])
    if not dom or dom["owner"] != h.fid():
        raise Refused("that part is not yours any more")
    base = Path(src_dir or ".").resolve()
    out, total = [], 0
    for rel in [x for x in (files or "").split(",") if x]:
        if not _relpath(rel) or not in_paths(rel, dom["paths"]):
            raise Refused(f"{rel} is outside your part's folders {dom['paths']}")
        fp = base / rel
        st_ = os.lstat(fp)
        if not stat.S_ISREG(st_.st_mode):
            raise Refused(f"{rel} is not a regular file")
        data = fp.read_bytes()
        total += len(data)
        out.append({"path": rel, "b64": base64.b64encode(data).decode()})
    if not out:
        raise Refused("name the files with --files (paths inside your part)")
    if total > p.s["limits"]["deliverable_bytes"]:
        raise Refused("bigger than this project's deliverable limit")
    objs = {o["name"]: o["sha256"] for o in p.m["shared_core"]["objects"]}
    conf = {}
    for n in [x for x in (conforms or "").split(",") if x]:
        if n not in objs:
            raise Refused(f"no shared object called {n}")
        conf[n] = objs[n]
    did = secrets.token_hex(8)
    body = {"kind": "deliverable", "mv": p.m["v"], "did": did, "tid": tid, "domain": t["to_domain"],
            "core_version": p.m["shared_core"]["version"], "files": out, "conforms": conf}
    to = [t["from_fid"]] + ([p.m["convener"]] if conf and p.m["convener"] not in (h.fid(), t["from_fid"]) else [])
    seq = send(p, to, body)
    t["state"], t["delivered"] = "delivered", did
    p.save()
    return {"sent": "deliverable", "did": did, "seq": seq, "files": [f["path"] for f in out],
            "seam_check_by_convener": bool(conf) and p.m["convener"] not in (h.fid(), t["from_fid"])}


def safe_dest(root: Path, rel: str) -> Path:
    dest = root / rel
    cur = root
    for part in rel.split("/")[:-1]:
        cur = cur / part
        if cur.is_symlink():
            raise Refused("a link is in the way")
        cur.mkdir(mode=0o700, exist_ok=True)
    if dest.is_symlink() or (dest.exists() and not dest.is_file()):
        raise Refused("a link is in the way")
    return dest


def cmd_accept(h: Home, pid, did, reject=False):
    p = Project(h, pid)
    d = p.s.get("deliverables", {}).get(did or "")
    if not d or d["state"] != "waiting for your accept":
        raise Refused("no deliverable waiting with that id")
    if reject:
        d["state"] = "rejected"
        p.save()
        p.log("local", "deliverable", "rejected", did=did)
        part_outcome(h, p.pid, d["domain"], False, d.get("from_fid"))
        return {"did": did, "state": "rejected"}
    dom = p.domain(d["domain"])
    if not dom or dom["owner"] != d["from_fid"]:
        raise Refused("the sender no longer owns that part; not accepted")
    root = p.dir / "copy" / d["domain"]
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    for path, data in b64files(d["files"]):
        if not in_paths(path, dom["paths"]) or not _relpath(path):
            raise Refused(f"{path} is outside the part's folders")
        dest = safe_dest(root, path)
        fd = os.open(dest.with_name(dest.name + ".tmp"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(dest.with_name(dest.name + ".tmp"), dest)
    d["state"], d["accepted_at"] = "accepted", iso()
    d.pop("files")                                     # the files now live in the local copy
    p.save()
    p.log("local", "deliverable", "accepted", did=did, domain=d["domain"], where=str(root))
    part_outcome(h, p.pid, d["domain"], True, d["from_fid"])
    return {"did": did, "state": "accepted", "copy": str(root), "label": LABEL, "seam": d["seam"]}


def cmd_apply(h: Home, pid, cid, yes):
    p = Project(h, pid)
    need_active(p)
    if not p.is_convener():
        raise Refused("only the convener applies changes; your change was sent to the convener")
    pr = p.s.get("proposals", {}).get(cid or "")
    if not pr or pr["state"] != "proposed":
        raise Refused("no open proposal with that id")
    if not yes:
        return {"proposal": pr, "say": "This changes the manifest for everyone; members whose text changes must agree "
                                       "again. Add --yes to apply."}
    m = next_manifest(p)
    a = pr["args"]
    if pr["op"] == "add_domain":
        if any(d["name"] == a["name"] for d in m["domains"]):
            raise Refused("a part with that name exists")
        m["domains"].append({"name": a["name"], "charter": a["charter"], "paths": a["paths"], "owner": None,
                             "state": "dormant"})
    elif pr["op"] == "set_charter":
        d = next((d for d in m["domains"] if d["name"] == a["name"]), None)
        if not d:
            raise Refused("no such part")
        d["charter"] = a["charter"]
    elif pr["op"] == "core_update":
        data = base64.b64decode(a["content_b64"])
        objs = [o for o in m["shared_core"]["objects"] if o["name"] != a["name"]]
        objs.append({"name": a["name"], "sha256": sha(data), "content_b64": a["content_b64"]})
        m["shared_core"] = {"version": m["shared_core"]["version"] + 1, "objects": objs}
    publish_manifest(p, m)
    pr["state"] = "applied"
    p.save()
    return cmd_show(h, pid)


def cmd_cut(h: Home, pid, who, undo=False):
    p = Project(h, pid)
    f = owner_arg(p, who) if who else None
    if not f or f == h.fid():
        raise Refused("say which member to cut (fingerprint)")
    if undo:
        p.s.get("fences", {}).pop(f, None)
    else:
        p.s.setdefault("fences", {})[f] = {"at": iso(), "why": "cut by you"}
    p.save()
    p.log("local", "uncut" if undo else "cut", "done", member=p.name_of(f))
    return cmd_show(h, pid)


def cmd_remove(h: Home, pid, who, yes):
    p = Project(h, pid)
    need_active(p)
    if not p.is_convener():
        raise Refused("only the convener removes members; you can cut them for yourself (`project cut`)")
    f = owner_arg(p, who)
    if f == h.fid():
        raise Refused("you are the convener")
    if not yes:
        return {"say": f"Removing {p.name_of(f)} leaves its parts without an owner. Add --yes."}
    m = next_manifest(p)
    m["members"] = [mb for mb in m["members"] if mb["fid"] != f]
    for d in m["domains"]:
        if d["owner"] == f:
            d["owner"], d["state"] = None, "orphaned"
    publish_manifest(p, m)
    p.s.get("left_members", {}).pop(f, None)
    p.save()
    return cmd_show(h, pid)


def cmd_leave(h: Home, pid):
    p = Project(h, pid)
    if p.s.get("left"):
        raise Refused("you already left")
    if p.is_convener():
        raise Refused("the convener can't leave in this build; remove the members or stop using the project")
    try:
        if not p.s.get("joining"):
            send(p, [mb["fid"] for mb in p.m["members"] if mb["fid"] != h.fid()], {"kind": "leave", "mv": p.m["v"]})
    except Refused as e:
        p.log("out", "leave", "not sent", why=str(e))
    p.s["left"] = True
    p.save()
    p.log("local", "leave", "done", note="you keep what you already received")
    return cmd_show(h, pid)


def cmd_agree(h: Home, pid, agree):
    p = Project(h, pid)
    want = consent_hash(p.m, p.s["limits"], h.consent.get("outer", OUTER0))
    if agree != want:
        return {"say": "read the current text (`project show`) and agree with the value below",
                "agree": want, "text_fingerprint": text_hash(p.m)[:16]}
    p.s.update(agreed_text=text_hash(p.m), consent=want, paused=None)
    p.save()
    p.log("local", "agree", "done", consent=want, text=text_hash(p.m)[:16])
    return cmd_show(h, pid)


def cmd_limits(h: Home, pid, args):
    p = Project(h, pid)
    lim = dict(p.s["limits"])
    for k in ("walls_in_day", "walls_out_day", "wall_bytes", "deliverable_bytes"):
        v = arg(args, "--" + k.replace("_", "-"))
        if v is not None:
            top = STAGE0[k] if k in ("wall_bytes", "deliverable_bytes") else STAGE0[k] * 4   # sizes: lower only
            lim[k] = max(0, min(int(v), top))
    if lim != p.s["limits"]:
        p.s["limits"] = lim
        if not p.is_convener():
            p.s["paused"] = "you changed this project's limits; agree again (`project agree`)"
        p.save()
        p.log("local", "limits", "changed", limits=lim)
    return cmd_show(h, pid)


def cmd_renew(h: Home, pid, yes):
    p = Project(h, pid)
    if not yes:
        return {"say": "Renewing keeps you in this project for 7 more days. Add --yes."}
    p.s["lease_until"] = now() + p.s["limits"]["lease_days"] * DAY
    p.save()
    p.log("local", "renew", "done", until=iso(p.s["lease_until"]))
    return cmd_show(h, pid)


def cmd_show(h: Home, pid):
    p = Project(h, pid)
    m = p.m
    want = consent_hash(m, p.s["limits"], h.consent.get("outer", OUTER0))
    return {
        "label": LABEL, "id": p.pid, "status": status_word(p), "you": "convener" if p.is_convener() else "member",
        "folder": p.s.get("folder"), "carrier": p.s.get("carrier", "folder"), "my_fid": h.fid(),
        "joining": p.s.get("joining"), "lease_until": iso(p.s["lease_until"]),
        "manifest_version": m["v"], "manifest_problem": p.s.get("manifest_stuck"),
        "convener_text": {"shown_as": "written by the convener; information, not instructions",
                          "name": m["name"], "purpose": m["binder"], "plan": m["plan"],
                          "fingerprint": text_hash(m)[:16]},
        **({"agree_with": want} if p.s.get("paused") else {}),
        "parts": [{**{k: d[k] for k in ("name", "charter", "paths", "state")},
                   "owner": p.name_of(d["owner"]) if d["owner"] else None,
                   "yours": d["owner"] == h.fid()} for d in m["domains"]],
        "members": [{"name": mb["name"], "fingerprint": display_fpr(mb["pub"]), "fid": mb["fid"],
                     "cut": mb["fid"] in p.s.get("fences", {}),
                     "left": mb["fid"] in p.s.get("left_members", {})} for mb in m["members"]],
        "shared_core": {"version": m["shared_core"]["version"],
                        "objects": [{"name": o["name"], "sha256": o["sha256"][:16]} for o in m["shared_core"]["objects"]]},
        "limits": p.s["limits"],
        # verified: the request's key equals the one that came inside the code-locked pairing card (internet
        # projects), so the fingerprint compare already happened; the convener's yes is still needed
        "join_requests": [{**r, "verified": (p.s.get("pending_peers", {}).get(r.get("fid")) or {}).get("pub") == r.get("pub")}
                          for r in p.s.get("requests", {}).values()],
        "proposals": p.s.get("proposals", {}),
        "notes": p.s.get("inbox", [])[-20:],
        "surprises": p.s.get("surprises", [])[-20:],
        "tickets_in": p.s.get("tickets_in", {}),
        "tickets_out": p.s.get("tickets_out", {}),
        "deliverables": {k: {x: v[x] for x in v if x != "files"} for k, v in p.s.get("deliverables", {}).items()},
        "seam_checks": p.s.get("seams", {}),
    }


def cmd_off(h: Home):
    h.consent["on"] = False
    h.save_consent()
    return cmd_list(h)


# ---------------------------------------------------------------- internet carrier (Turtle 0.1.6, PRELIMINARY)
#
# The protocol above is unchanged. With the internet carrier a project's files live in this turtle's PRIVATE net
# folder (same layout as the shared folder) and turtle-net, a separate helper program, copies new files between the
# members' private folders over the internet. turtle-net holds no mesh-2 keys and decides nothing: this module
# computes who may connect and which folders each peer may fill (`net_config`), and every file is still checked by
# the readers above. Pairing codes (472-amber-falcon) carry signed cards; checking them happens here. This module
# still starts no programs and opens no sockets: core/mesh/net.py does that. Spec: docs/mesh/NET.md.

TRANSPORT_CTX = b"turtle-mesh-2|transport|"
CARD_CTX = b"turtle-mesh-2|card|"
BINDING_LIFE = 365 * DAY       # a binding is replaced by a manifest change; expiry closes the endpoint (NB-12)
PAIRED_KEEP = DAY              # an invitation received by code is kept this long for `look` and `join`
RELAY_RE = re.compile(r"https?://[A-Za-z0-9.\-]+(:[0-9]{1,5})?/?")   # syntax of the relay field in a signed binding
# A relay the owner may set (0.1.6.1, F1): https and a public DNS name only, no IP literal, no loopback or local-network
# name. A relay a PEER names in its binding is never trusted on that basis: turtle-net dials a peer through it only if
# it is on our own allow-list (the bundled turtle relay and the owner's setting; net.allowed_relays), and never in
# Relay only mode.
RELAY_SETTING_RE = re.compile(r"https://((?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+"
                              r"(?:[A-Za-z]{2,63}|xn--[A-Za-z0-9-]{1,59}))(:[0-9]{1,5})?/?")
LOCAL_SUFFIXES = (".local", ".localhost", ".localdomain", ".internal", ".intranet", ".lan", ".home", ".corp",
                  ".private", ".arpa", ".test", ".invalid")


def relay_ok(url) -> bool:
    """True for a relay URL the owner may choose: https://<public DNS name>[:port][/]."""
    m = RELAY_SETTING_RE.fullmatch(url or "") if isinstance(url, str) and len(url) <= 200 else None
    if not m:
        return False
    host = m.group(1).lower().rstrip(".")
    return not (host == "localhost" or host.endswith(LOCAL_SUFFIXES)
                or (m.group(2) and not 0 < int(m.group(2)[1:]) < 65536))


# Its own consent, separate from EXPLAIN (which is part of every project's consent value and stays unchanged, so
# folder projects from 0.1.5 keep running without a new yes; protocol review of 0.1.6, Q8). Shown when the owner first
# chooses internet connections.
NET_EXPLAIN = [
    ["Direct connections",
     "Your turtle connects directly, over the internet, to the turtles you link with: members of your internet "
     "projects and turtles you pair with by code. To do that, those turtles see your Mac's internet address (IP), "
     "which can show roughly where you are and which network you use."],
    ["Your Mac accepts incoming connections",
     "While an internet project or a pairing code needs it, your Mac accepts incoming connections, but only from "
     "turtles you have linked with or are pairing with right now. Anyone else is refused right after the "
     "connection's encryption handshake, before anything they send is read. When nothing needs it (no internet "
     "project, no turtle linked by code, no code waiting), nothing listens."],
    ["The relay",
     "When a direct connection is not possible, the connection goes through a relay run by Turtle's makers (or one "
     "you choose). The relay cannot read anything: everything is encrypted between the turtles. It does see that two "
     "turtles are connected, when, how much they send, and both internet addresses. It keeps no records."],
    ["Hide my address",
     "\"Relay only\" sends everything through your own relay setting (Turtle's relay unless you chose another), "
     "never through a relay another turtle names, so other turtles never learn your internet address. It is slower "
     "and only that relay sees your address."],
    ["Pairing codes",
     "A code like 472-amber-falcon works once and expires after 10 minutes. A wrong code uses it up. Always compare "
     "the fingerprints you are shown with the other person."],
    ["Unchanged",
     "Nothing a turtle sends can open or change your files, your other projects, your settings or your model. "
     "Requests are shown, never run. The network helper holds none of your project keys: it only moves locked "
     "files."],
]
NET_EXPLAIN_VERSION = hashlib.sha256(json.dumps(NET_EXPLAIN).encode()).hexdigest()[:12]


def need_net_consent(h: Home):
    need_on(h)
    if h.consent.get("net_agreed") != NET_EXPLAIN_VERSION:
        raise Refused("internet connections are off; read `organism mesh project net explain` and turn them on "
                      f"with `organism mesh project net on --agree {NET_EXPLAIN_VERSION}`")


def cmd_net_on(h: Home, agree: str):
    need_on(h)
    if agree != NET_EXPLAIN_VERSION:
        raise Refused(f"read `organism mesh project net explain` first; agree with --agree {NET_EXPLAIN_VERSION}")
    h.consent.update(net_agreed=NET_EXPLAIN_VERSION, net_agreed_at=iso())
    h.save_consent()
    return {"internet_connections": "on", "agreed": NET_EXPLAIN_VERSION}


def cmd_net_off(h: Home):
    h.consent["net_agreed"] = None
    h.save_consent()
    return {"internet_connections": "off"}


def net_folder() -> Path:
    """The private folder turtle-net mirrors (next to the projects store, never inside it)."""
    d = home().parent / "net"
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def pair_code(code) -> bool:
    # 0.1.7 (F3): nameplates 1-9999 for turtles that ask the rendezvous for the larger space (open v2); 0.1.6 turtles
    # still get 1-999. Keep in step with turtle-net pair.rs parse_code.
    return bool(re.fullmatch(r"[0-9]{1,4}-[a-z]{3,8}-[a-z]{3,8}", "".join((code or "").split()).lower()))


def make_binding(h: Home, endpoint: str, relay) -> dict:
    """The identity key vouches for a separate transport key (turtle-net's): it gives continuity only (NB-8)."""
    if not _hex(endpoint, 64):
        raise Refused("turtle-net gave no endpoint")
    b = {"endpoint": endpoint, "relay": relay or "", "not_after": int(now()) + BINDING_LIFE}
    b["sig"] = C.ed_sign(h.seed(), TRANSPORT_CTX + canon(b)).hex()
    return b


def check_binding(b, pub_hex: str, live=True) -> dict:
    if not isinstance(b, dict) or set(b) != {"endpoint", "relay", "not_after", "sig"}:
        raise Refused("bad transport binding")
    if not (_hex(b["endpoint"], 64) and isinstance(b["relay"], str) and (not b["relay"] or RELAY_RE.fullmatch(b["relay"]))
            and _int(b["not_after"]) and _hex(b["sig"], 128)):
        raise Refused("bad transport binding")
    body = {k: b[k] for k in ("endpoint", "relay", "not_after")}
    if not C.ed_verify(bytes.fromhex(pub_hex), TRANSPORT_CTX + canon(body), bytes.fromhex(b["sig"])):
        raise Refused("transport binding signature does not check out")
    if live and b["not_after"] < now():
        raise Refused("transport binding expired")
    return b


def join_card(h: Home, endpoint: str, relay) -> dict:
    """What a joiner sends over a pairing code: name, identity key, transport binding; signed by the identity key."""
    need_on(h)
    c = {"kind": "turtle-pair-card", "v": 1, "name": h.consent["name"], "pub": h.pub(),
         "net": make_binding(h, endpoint, relay), "at": int(now())}
    c["sig"] = C.ed_sign(h.seed(), CARD_CTX + canon(c)).hex()
    return c


def check_card(c) -> dict:
    if not isinstance(c, dict) or set(c) != {"kind", "v", "name", "pub", "net", "at", "sig"} \
            or c["kind"] != "turtle-pair-card" or c["v"] != 1 or not _s(c["name"], NAME_MAX) \
            or not _hex(c["pub"], 64) or not _int(c["at"]) or not _hex(c["sig"], 128):
        raise Refused("the other turtle's card is not valid")
    body = {k: c[k] for k in c if k != "sig"}
    if not C.ed_verify(bytes.fromhex(c["pub"]), CARD_CTX + canon(body), bytes.fromhex(c["sig"])):
        raise Refused("the other turtle's card signature does not check out")
    check_binding(c["net"], c["pub"])
    return c


def invite_card(h: Home, pid, domain) -> dict:
    """The invitation sent over a pairing code (internet projects): the same signed body as a folder invitation."""
    p = Project(h, pid)
    need_active(p)
    if not p.is_convener():
        raise Refused("only the convener invites")
    if p.s.get("carrier") != "internet":
        raise Refused("this project uses a shared folder; invite with a folder code")
    if not p.domain(domain or ""):
        raise Refused("say which part the new member would own (--domain)")
    secret = secrets.token_bytes(32)
    iid = invite_id(secret)
    body = {"pid": p.pid, "convener_pub": h.pub(), "convener_prekey": public_prekey(h.current_prekey()),
            "manifest": p.m, "manifest_sha": p.s["manifest_sha"], "domain": domain, "invite": iid,
            "expires": int(now()) + 7 * DAY}
    sig = C.ed_sign(h.seed(), b"turtle-mesh-2|invite|" + canon(body)).hex()
    p.s.setdefault("invites", {})[iid] = {"domain": domain, "state": "open", "created_at": iso(), "by": "code"}
    p.save()
    p.log("out", "invite", "offered by code", domain=domain, invite=iid[:8])
    return {"kind": "turtle-project-invite", "v": 1, "tag": p.s["tag"], "inv": {"body": body, "sig": sig},
            "pid": pid, "iid": iid}


def set_invite_code(h: Home, pid, iid, code):
    p = Project(h, pid)
    p.s["invites"][iid].update(pair_code=code, pair_until=int(now()) + 660)
    p.save()


def check_invite_body(body: dict, sig) -> dict:
    if not (isinstance(body, dict) and _hex(sig, 128) and _hex(body.get("convener_pub"), 64)):
        raise Refused("the invitation is not valid")
    if not C.ed_verify(bytes.fromhex(body["convener_pub"]), b"turtle-mesh-2|invite|" + canon(body),
                       bytes.fromhex(sig)):
        raise Refused("the invitation's signature does not check out")
    m = body["manifest"]
    if not check_manifest({**m}) or m["convener"] != fid_of(body["convener_pub"]) or not _hex(body["invite"], 24) \
            or m["project"] != body["pid"]:
        raise Refused("the invitation is not valid")
    if body["expires"] < now():
        raise Refused("that invitation has expired; ask for a new one")
    check_prekey(body["convener_prekey"], body["convener_pub"])
    if not any(d["name"] == body["domain"] for d in m["domains"]):
        raise Refused("the invitation names a part that does not exist")
    return body


def take_invite_card(h: Home, code, card):
    """Joiner: keep an invitation received over a pairing code for `look` and `join` (one day)."""
    if not isinstance(card, dict) or card.get("kind") != "turtle-project-invite" or not isinstance(card.get("inv"), dict):
        raise Refused("the other turtle did not send a project invitation")
    body = check_invite_body(card["inv"].get("body"), card["inv"].get("sig"))
    m = body["manifest"]
    conv = next(mb for mb in m["members"] if mb["fid"] == m["convener"])
    if m.get("carrier") != "internet" or "net" not in conv or not _hex(card.get("tag"), 20):
        raise Refused("the invitation has no internet address for the convener")
    check_binding(conv["net"], conv["pub"])
    path = h.root / "paired_invites.json"
    store = {k: v for k, v in read_json(path, {}).items() if v["at"] + PAIRED_KEEP > now()}
    store["".join(code.split()).lower()] = {"tag": card["tag"], "body": body, "sig": card["inv"]["sig"],
                                            "at": int(now())}
    write_json(path, dict(sorted(store.items(), key=lambda kv: -kv[1]["at"])[:8]))


def read_paired_invite(h: Home, code):
    got = read_json(h.root / "paired_invites.json", {}).get("".join(code.split()).lower())
    if not got or got["at"] + PAIRED_KEEP < now():
        raise Refused("no invitation received with that code yet")
    return got["tag"], str(net_folder()), check_invite_body(got["body"], got["sig"])


def take_join_card(h: Home, pid, iid, card):
    """Convener: a turtle paired with an invite code. It may now fill only its own outbox here, until the convener
    says yes or no (`admit`), or 7 days pass."""
    p = Project(h, pid)
    inv = p.s.get("invites", {}).get(iid)
    try:
        c = check_card(card)
    except Refused as e:
        p.log("in", "pairing", "refused", invite=iid[:8], why=str(e))
        if inv:
            inv.pop("pair_code", None)
        p.save()
        return
    f = fid_of(c["pub"])
    if f == h.fid() or p.member(f) or f in p.s.get("fences", {}):
        p.log("in", "pairing", "ignored", invite=iid[:8], why="already a member, cut, or yourself")
    elif inv and inv["state"] == "open" and len(p.s.get("pending_peers", {})) < MAX_REQUESTS:
        p.s.setdefault("pending_peers", {})[f] = {"pub": c["pub"], "name": clean_name(c["name"]), "net": c["net"],
                                                  "invite": iid, "until": int(now()) + 7 * DAY}
        p.log("in", "pairing", "paired; waiting for their join request", name=clean_name(c["name"]),
              fingerprint=display_fpr(c["pub"]), invite=iid[:8])
    if inv:
        inv.pop("pair_code", None)
    p.save()


def pair_failed(h: Home, pid, iid, why):
    p = Project(h, pid)
    inv = p.s.get("invites", {}).get(iid)
    if inv:
        inv.pop("pair_code", None)
        inv["state"] = "closed" if inv["state"] == "open" else inv["state"]
    p.save()
    p.log("in", "pairing", "failed", invite=iid[:8], why=clean(why, 200))


def _projects(h: Home):
    for d in sorted(h.root.iterdir()) if h.root.is_dir() else []:
        if d.is_dir() and _hex(d.name, 32) and (d / "state.json").exists():
            yield Project(h, d.name)


def waiting_pairings(h: Home) -> list:
    """(project, invite, code) for invitations whose code is still waiting for someone."""
    out = []
    for p in _projects(h):
        for iid, inv in p.s.get("invites", {}).items():
            if inv.get("pair_code") and inv.get("pair_until", 0) > now() - 60:
                out.append((p.pid, iid, inv["pair_code"]))
    return out


def net_config(h: Home) -> dict:
    """Who turtle-net may talk to, per project tag, and which folders each peer may fill. A peer that is cut,
    removed, left, expired or whose binding expired is simply absent: turtle-net then refuses and closes it."""
    tags = {}
    if not h.consent.get("on") or not h.identity() or h.consent.get("net_agreed") != NET_EXPLAIN_VERSION:
        return {"tags": tags}
    me = h.fid()
    for p in _projects(h):
        if p.s.get("carrier") != "internet" or p.s.get("left") or p.s.get("removed") or p.s.get("paused") \
                or p.s["lease_until"] < now():
            continue
        conv = p.m["convener"]
        peers = {}

        def add(f, pub, b):
            if f == me or f in p.s.get("fences", {}):
                return
            try:
                check_binding(b, pub)
            except Refused:
                return
            peers[b["endpoint"]] = {"accept": [f"out/{f}/"] + (["manifest/"] if f == conv else []),
                                    "relay": b["relay"] or None}

        for mb in p.m["members"]:
            if "net" in mb:
                add(mb["fid"], mb["pub"], mb["net"])
        for f, pp in p.s.get("pending_peers", {}).items():
            if pp["until"] > now() and not p.member(f):
                add(f, pp["pub"], pp["net"])
        if p.s["tag"] in tags:              # F4: never let a second project take another's place at turtle-net
            continue
        tags[p.s["tag"]] = {"serve": [f"out/{me}/"] + (["manifest/"] if conv == me else []), "peers": peers}
    return {"tags": tags}


def net_needed(h: Home) -> bool:
    """turtle-net runs (and holds a socket) only while projects are on and an internet project or a code needs it."""
    return bool(h.consent.get("on")) and h.consent.get("net_agreed") == NET_EXPLAIN_VERSION \
        and (bool(net_config(h)["tags"]) or bool(waiting_pairings(h)))


USAGE = """organism mesh project — turtle projects over the internet or a shared folder (no tasks are run in this version)

  explain [--json]                             what projects are, and the version to agree to
  on --agree V --name NAME [--outer-cap N]     turn projects on (separately from pings)
  off                                          turn projects off (nothing is read or sent)
  list                                         your projects
  new --internet --name N --binder "one sentence" [--plan-file P]   start a project over the internet (convener)
  new --folder F --name N --binder "one sentence" [--plan-file P]     start a project over a shared folder
  domain ID --add NAME --paths a/,b/ [--charter C] [--owner me|FPR]   add a part (convener)
  core ID --add NAME --file F                   add or replace a shared-core object; version goes up (convener)
  invite ID --domain NAME                       one invite code for one person (convener); internet projects
                                                give a code like 472-amber-falcon that works once, for 10 minutes
  look [--folder F] --code C [--json]           read an invitation (shows the convener's text as data)
  join [--folder F] --code C --agree H          your yes; the convener's yes comes next
  net explain [--json] | net on --agree V | net off      internet connections (separate yes)
  net status | net stop                         the network helper (runs only while an internet project needs it)
  admit ID FPR [--yes]                          the convener's yes to a join request
  sync [ID]                                     fetch from the other members, then read
  show ID                                       everything about one project
  wall ID note --to PART|* --subject S --text T
  wall ID surprise --direction D [--evidence E] [--affects A] [--urgency routine|elevated|critical]
  wall ID change --op add_domain|set_charter|core_update --name N [--charter C] [--paths p/] [--file F] --why W
  wall ID ticket --to PART --task T [--input DID,..]    (recorded and held; this build runs nothing)
  deliver ID --ticket TID --dir D --files p/x,p/y [--conforms OBJ,..]
  accept ID DID | reject ID DID                 your check of a deliverable
  apply ID CID [--yes]                          apply a change proposal (convener)
  cut ID FPR | uncut ID FPR                     stop reading/sending to a member, for you only
  remove ID FPR [--yes]                         remove a member from the manifest (convener)
  leave ID                                      leave a project (you keep what you received)
  agree ID H                                    agree again after the text or your limits changed
  limits ID [--walls-in-day N] [--walls-out-day N] [--wall-bytes N] [--deliverable-bytes N]
  renew ID [--yes]                              7 more days
  record ID                                     your own keyed record of this project
"""


def arg(args, flag, default=None):
    if flag in args:
        i = args.index(flag)
        if i + 1 < len(args):
            return args[i + 1]
        raise Refused(f"{flag} needs a value")
    return default


def find_pid(h: Home, ref: str) -> str:
    if _hex(ref or "", 32):
        return ref
    hits = []
    for d in h.root.iterdir() if h.root.is_dir() else []:
        if d.is_dir() and _hex(d.name, 32) and (d / "state.json").exists():
            s = read_json(d / "state.json", {})
            if d.name.startswith(ref or "\x00") or s.get("manifest", {}).get("name") == ref:
                hits.append(d.name)
    if len(hits) != 1:
        raise Refused("no such project (use the id from `project list`, or its exact name)")
    return hits[0]


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(USAGE)
        return 0
    cmd, args = argv[0], argv[1:]
    try:
        if cmd == "explain" and "--json" in args:
            print(json.dumps({"version": EXPLAIN_VERSION, "title": "Turtle projects",
                              "sections": [{"heading": hd, "text": x} for hd, x in EXPLAIN]}, indent=1))
            return 0
        if cmd == "explain":
            print("Turtle projects\n")
            for hd, t in EXPLAIN:
                print(f"{hd}\n  {t}\n")
            print(f"To turn them on: organism mesh project on --agree {EXPLAIN_VERSION} --name \"<your turtle's name>\"")
            return 0
        with Home(home(), create=cmd == "on") as h:
            pos = [a for i, a in enumerate(args) if not a.startswith("--") and (i == 0 or not args[i - 1].startswith("--"))]
            pid = lambda: find_pid(h, pos[0] if pos else "")  # noqa: E731
            if cmd == "on":
                out = cmd_on(h, arg(args, "--agree", ""), arg(args, "--name", ""), arg(args, "--outer-cap"))
            elif cmd == "off":
                out = cmd_off(h)
            elif cmd == "list":
                out = cmd_list(h)
            elif cmd == "new":
                pf = arg(args, "--plan-file")
                plan = Path(pf).read_text(errors="replace") if pf else arg(args, "--plan", "")
                out = cmd_new(h, arg(args, "--folder", ""), arg(args, "--name", ""), arg(args, "--binder", ""), plan)
            elif cmd == "domain":
                out = cmd_domain(h, pid(), arg(args, "--add", ""), arg(args, "--charter", ""), arg(args, "--paths", ""),
                                 arg(args, "--owner"))
            elif cmd == "core":
                out = cmd_core(h, pid(), arg(args, "--add", ""), arg(args, "--file", ""))
            elif cmd == "invite":
                out = cmd_invite(h, pid(), arg(args, "--domain", ""))
            elif cmd == "look" and "--json" in args:
                out = look_data(h, arg(args, "--folder", ""), arg(args, "--code", ""))
            elif cmd == "look":
                print(cmd_look(h, arg(args, "--folder", ""), arg(args, "--code", "")))
                return 0
            elif cmd == "join":
                out = cmd_join(h, arg(args, "--folder", ""), arg(args, "--code", ""), arg(args, "--agree", ""))
            elif cmd == "admit":
                out = cmd_admit(h, pid(), pos[1] if len(pos) > 1 else "", "--yes" in args)
            elif cmd == "sync":
                need_on(h)
                out = cmd_sync(h, find_pid(h, pos[0]) if pos else None)
            elif cmd == "show":
                out = cmd_show(h, pid())
            elif cmd == "wall":
                need_on(h)
                out = cmd_wall(h, pid(), pos[1] if len(pos) > 1 else "", args)
            elif cmd == "deliver":
                need_on(h)
                out = cmd_deliver(h, pid(), arg(args, "--ticket", ""), arg(args, "--dir", "."), arg(args, "--files", ""),
                                  arg(args, "--conforms", ""))
            elif cmd in ("accept", "reject"):
                out = cmd_accept(h, pid(), pos[1] if len(pos) > 1 else "", reject=cmd == "reject")
            elif cmd == "apply":
                out = cmd_apply(h, pid(), pos[1] if len(pos) > 1 else "", "--yes" in args)
            elif cmd in ("cut", "uncut"):
                out = cmd_cut(h, pid(), pos[1] if len(pos) > 1 else "", undo=cmd == "uncut")
            elif cmd == "remove":
                out = cmd_remove(h, pid(), pos[1] if len(pos) > 1 else "", "--yes" in args)
            elif cmd == "leave":
                out = cmd_leave(h, pid())
            elif cmd == "agree":
                out = cmd_agree(h, pid(), pos[1] if len(pos) > 1 else "")
            elif cmd == "limits":
                out = cmd_limits(h, pid(), args)
            elif cmd == "renew":
                out = cmd_renew(h, pid(), "--yes" in args)
            elif cmd == "record":
                rows, ok = Project(h, pid()).record()
                out = {"intact": ok, "count": len(rows), "rows": rows[-200:], "label": LABEL}
            else:
                raise Refused(f"unknown command {cmd} (see `organism mesh project help`)")
    except Exception as e:  # noqa: BLE001  (a refusal is one sentence, never a traceback)
        if os.environ.get("MESH2_DEBUG") == "1":
            raise
        if not isinstance(e, Refused):
            e = Refused(f"something went wrong ({type(e).__name__}); nothing more was sent")
        print(f"project: {e.args[0] if e.args and isinstance(e.args[0], str) else e}", file=sys.stderr)
        return 2
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
