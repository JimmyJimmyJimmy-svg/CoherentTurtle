"""share.py — share an artifact with a linked turtle (Turtle 0.2 M3, plans/MESH_IMMUNE_PLAN.md "M3 Share" + red-team
revisions; owner decisions 2026-12-24: 100 MB per artifact, 1 GB per connection per day, received items auto-received
into quarantine, hidden details stripped by default and shown before sending).

ONE transfer path for both carriers (shared folder and internet):
  1. the person picks an artifact and a linked turtle in the app (`organism mesh share send`); nothing else starts a
     share (a task cannot: the command refuses inside a session, and the mesh home is denied to every turn);
  2. a copy is made with its hidden details removed (core/turtle/meta_strip.py) unless the person chose to keep them,
     and checked with the SAME inspector the other turtle will apply (core/turtle/quarantine.py), so a file it would
     refuse is refused here, before anything travels;
  3. offers to one linked turtle go ONE AT A TIME: the current offer's sealed pieces sit in the link's own folder
     `<role>/x/` (internet: the private net folder turtle-net serves; folder links: the shared folder), and an `offer`
     note (turtle-mesh-1, sealed like every note; fields offer, what (the item's kind), title, bytes, sha256, chunks,
     note, via) tells the other turtle what is coming;
  4. the other turtle fetches the pieces (turtle-net, within the per-connection daily budget), checks each one, puts
     them together, checks the whole file's sha256, and hands it to the quarantine (quarantine.receive: caps, its own
     inspector, kept apart from every task); then it answers with a `got` note (received / refused + why / declined);
  5. the sender removes the pieces and starts the next queued offer.
0.1.x turtles and 0.2 test builds before test.5 never get an offer (they cannot read the kind).

Pieces: CHUNK bytes of the file each (48 KB), the last one zero-padded, sealed: MAGIC | role | offer id | index |
count | nonce | ciphertext | HMAC-SHA256 tag (encrypt-then-MAC; keystream SHAKE-256(key | nonce); keys derived from
the link secret with their own labels, so a piece can never be read as a note or moved to another offer or index).
The piece count is padded up (16 pieces, then multiples of 64) so the relay or folder service learns the size only
roughly. Piece names: <offer id>-<index:05d>.c.

Receiving: auto-received when the person has not chosen "Ask me first" for that turtle and tasks run in the macOS
sandbox (quarantine.auto_receive_ok; red-team C1); otherwise the offer waits for Accept / Decline. A turtle whose
sharing the person paused (quarantine) gets "declined" at once. Offers over today's 1 GB from that turtle, over
100 MB, or while another one from it is still in progress, are refused with a plain reason.

Withdraw: the sender can withdraw an offer not yet received (pieces removed, the other turtle drops what it has) and
ask the other turtle to delete a copy it already received (an honest turtle does; the app says plainly that a copy
already received cannot be forced back, and a copy the person saved elsewhere stays).

Store (<mesh home>/share, 0700): out.json, in.json, out/<offer>.bin (the prepared copy), in/<key>.part.

CLI (organism mesh share ...; every subcommand prints JSON with --json; refusal = exit 2 + "mesh: <why>" on stderr):
  prepare ART [--keep-details]  -> {"artifact": {"id","title","kind","ext","bytes","file","real_path","origin"},
                                    "details": {"found":[...],"removed":[...],"kept":[...]}, "bytes_after": N,
                                    "can_send": bool, "why_not"?: str, "seen"?: str, "recipients": [{"id","name","can":bool,
                                    "why_not"?,"today_left": N,"queued": N}], "caps": {"artifact","link_day"},
                                    "leaves": [plain lines], "they_can": [...], "they_cannot": [...]}
  send ART --to ID[,ID...] --seen SEEN [--note TEXT] [--keep-details]
                                -> {"offers": [{"offer","to","name","state"}]}
                                   SEEN = prepare's "seen" (with the same --keep-details): send refuses when what
                                   would leave is not exactly what the person was shown
  list                          -> {"v":1, "out": [OUT...], "in": [IN...], "links": {ID: {"name","ask_first":bool,
                                    "reads_shares":bool}}, "auto_receive": bool, "active": bool}
      OUT = {"offer","artifact","title","kind","bytes","to","name","state","state_words","at","why"?,"note"?}
            state: queued | sending | delivered | refused | declined | withdrawn | expired | failed
      IN  = {"offer","from","name","fingerprint","title","note"?,"kind","bytes","state","state_words","progress",
             "at","why"?,"item"?,"via"?}
            state: ask | fetching | checking | received | refused | declined | withdrawn | deleted
  accept OFFER | decline OFFER  (an IN offer waiting in "ask")           -> {"ok": true}
  withdraw OFFER [--delete]     (an OUT offer; --delete also asks for a received copy to be deleted) -> {"ok": true}
  ask-first ID on|off           (per linked turtle)                       -> {"ok": true, "ask_first": bool}
OFFER in accept/decline is the IN row's "offer" value as listed (it carries the link: "<link id>:<offer id>").
"""
from __future__ import annotations

import calendar
import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import stat
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "core" / "turtle"))
import artifact_ledger as al  # noqa: E402
import meta_strip  # noqa: E402
import quarantine as Q  # noqa: E402

CHUNK = 48 * 1024
SEAL_OVER = 7 + 1 + 8 + 4 + 4 + 16 + 32            # header + nonce + tag: a piece file is CHUNK + 72 bytes
MAGIC = b"TSHARE1"
ARTIFACT_MAX = al.ARTIFACT_MAX_BYTES                 # 100 MB (owner decision 2)
LINK_DAY = al.LINK_DAY_MAX_BYTES                     # 1 GB per connection per day (owner decision 2), both ways
OFFER_LIFE = 7 * 86400                               # an offer not finished in 7 days is withdrawn by the sender
QUEUE_MAX = 20                                       # offers waiting per linked turtle
KEEP_DONE = 200                                      # finished offers kept in the lists
PLACEHOLDER_KEEP = 86400                             # emptied pieces kept so turtle-net does not fetch them again
                                                     # (the sender removes them at its next sync after the answer)
UNKNOWN_KEEP = 86400
BAD_MAX = 64                                         # pieces that do not check out before the offer is refused
SCAN_MAX = 60000                                     # pieces-folder entries looked at per sync for cleanup
RESEND_EVERY = 86400                                 # an unanswered offer note is sent again (notes are kept 20 deep)
BAD_OFFERS_PAUSE = 5                                 # offers from one turtle refused in a day before its sharing pauses
CHECK_AGAIN = 180                                    # a whole-file check (hash + quarantine, <= ~60 s) left this long
SHARE_FROM = (0, 2, 0)
SHARE_TEST_FROM = 5                                  # 0.2.0-test.1..4 cannot read offers
NOTE_MAX = 500
TITLE_MAX = 80
NET_DAY_BYTES = 8 * 1024 * 1024 + (LINK_DAY // CHUNK + 2 * 64 + 1) * (CHUNK + SEAL_OVER)   # turtle-net per-peer budget
NET_DAY_FILES = 2000 + LINK_DAY // CHUNK + 2 * 64 + 1
SECRET_PLACES = (".ssh", ".aws", ".gnupg", ".config", ".netrc", ".kube", ".docker", ".local/state", ".password-store",
                 ".zsh_history", ".bash_history", ".git-credentials", ".npmrc", ".pypirc", ".azure", ".gcloud",
                 "library/keychains", "library/cookies", "library/application support/google/chrome",
                 "library/application support/firefox", "library/application support/bravesoftware",
                 "library/application support/microsoft edge", "library/application support/arc",
                 "library/application support/vivaldi", "library/safari", "library/mail", "library/messages",
                 "appdata")                          # Windows: browser profiles, sign-ins and app secrets live there
                                                     # compared in lower case, "/" separated (APFS and NTFS are
                                                     # case-insensitive by default)
WORDS_OUT = {"queued": "Waiting to send", "sending": "Sending", "delivered": "Delivered", "refused": "Refused",
             "declined": "Declined", "withdrawn": "Withdrawn", "expired": "Not fetched in 7 days", "failed": "Failed"}
WORDS_IN = {"ask": "Waiting for you", "fetching": "Arriving", "checking": "Checking", "received": "Received",
            "refused": "Refused", "declined": "Declined", "withdrawn": "Withdrawn by the sender",
            "deleted": "Deleted (the sender asked)"}
OUT_ACTIVE = ("queued", "sending")
IN_ACTIVE = ("ask", "fetching", "checking")


class Refused(Exception):
    pass


def _M():
    import mesh                    # noqa: E402  (the module that holds links, notes and the lock)
    return mesh


def now() -> float:
    return time.time()


def iso(t=None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now() if t is None else t))


def today() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


# ------------------------------------------------------------------------------------------------- the store
def sdir(root: Path) -> Path:
    d = Path(root) / "share"
    for p in (d, d / "out", d / "in"):
        try:
            os.mkdir(p, 0o700)
        except FileExistsError:
            pass
        if not stat.S_ISDIR(os.lstat(p).st_mode):
            raise Refused("the sharing folder has something unexpected in it")
    return d


def _read(p: Path, default):
    try:
        v = json.loads(p.read_text())
        return v if isinstance(v, type(default)) else default
    except (OSError, ValueError):
        return default


def _write(p: Path, obj) -> None:
    tmp = p.with_name(f".{p.name}.{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(obj, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)


def load(root: Path) -> tuple[dict, dict]:
    d = Path(root) / "share"
    out = _read(d / "out.json", {})
    inn = _read(d / "in.json", {})
    out.setdefault("offers", {})
    out.setdefault("day", {})
    inn.setdefault("offers", {})
    inn.setdefault("done", {})
    inn.setdefault("ask_first", {})
    return out, inn


def save(root: Path, out: dict, inn: dict) -> None:
    d = sdir(root)
    for key, rows in ((out, out["offers"]), (inn, inn["offers"])):
        done = sorted((k for k, v in rows.items() if v.get("state") not in OUT_ACTIVE + IN_ACTIVE),
                      key=lambda k: rows[k].get("at", ""))
        for k in done[:-KEEP_DONE] if len(done) > KEEP_DONE else []:
            rows.pop(k, None)
    out["day"] = {k: v for k, v in out["day"].items() if k == today()}
    cut = now() - 30 * 86400
    inn["done"] = {k: v for k, v in inn["done"].items() if isinstance(v, (int, float)) and v > cut}
    _write(d / "out.json", out)
    _write(d / "in.json", inn)


def state_dir(root: Path) -> Path:
    """The turtle's private state (slot.state_dir): <base>/<organism id>/turtle, next to the mesh home."""
    return Path(root).parent / "turtle"


def sandbox_on(root: Path) -> bool:
    c = _read(state_dir(root) / "control.json", {})
    return str((c.get("settings") or {}).get("sandbox", "on")) != "off"


def auto_ok(root: Path) -> bool:
    # TURTLE_TEST_AUTO_RECEIVE=1: the test suites' stand-in for "tasks run in the macOS sandbox" off a Mac (the app
    # never sets it; on a Mac the real check decides)
    return Q.auto_receive_ok(sandbox_on(root)) or os.environ.get("TURTLE_TEST_AUTO_RECEIVE") == "1"


# ------------------------------------------------------------------------------------------------ versions
def reads_shares(version) -> bool:
    M = _M()
    if M.version_tuple(version) < SHARE_FROM:
        return False
    m = re.match(r"0\.2\.0-test\.([0-9]+)$", version or "")
    return not m or int(m.group(1)) >= SHARE_TEST_FROM


def padded_count(n_bytes: int) -> int:
    n = max(1, -(-n_bytes // CHUNK))
    if n <= 16:
        return 16
    return -(-n // 64) * 64


# ---------------------------------------------------------------------------------------------- piece seal
def _keys(secret: bytes, role: str) -> tuple[bytes, bytes]:
    k = lambda label: hmac.new(secret, label.encode(), hashlib.sha256).digest()      # noqa: E731
    return k("share-enc|" + role), k("share-mac|" + role)


def _xor(a: bytes, b: bytes) -> bytes:
    return (int.from_bytes(a, "big") ^ int.from_bytes(b, "big")).to_bytes(len(a), "big")


def seal_piece(secret: bytes, role: str, offer: str, i: int, n: int, data: bytes) -> bytes:
    if len(data) != CHUNK:
        raise ValueError("a piece is exactly CHUNK bytes")
    ek, mk = _keys(secret, role)
    header = MAGIC + role.encode() + bytes.fromhex(offer) + i.to_bytes(4, "big") + n.to_bytes(4, "big")
    nonce = secrets.token_bytes(16)
    ct = _xor(data, hashlib.shake_256(ek + nonce).digest(CHUNK))
    tag = hmac.new(mk, header + nonce + ct, hashlib.sha256).digest()
    return header + nonce + ct + tag


def open_piece(secret: bytes, role: str, offer: str, i: int, n: int, blob: bytes) -> bytes:
    if len(blob) != CHUNK + SEAL_OVER:
        raise Refused("wrong size")
    ek, mk = _keys(secret, role)
    header = MAGIC + role.encode() + bytes.fromhex(offer) + i.to_bytes(4, "big") + n.to_bytes(4, "big")
    if blob[:24] != header:
        raise Refused("wrong header")
    nonce, ct, tag = blob[24:40], blob[40:-32], blob[-32:]
    if not hmac.compare_digest(tag, hmac.new(mk, header + nonce + ct, hashlib.sha256).digest()):
        raise Refused("does not check out")
    return _xor(ct, hashlib.shake_256(ek + nonce).digest(CHUNK))


PIECE = re.compile(r"([0-9a-f]{16})-([0-9]{5})\.c")


def piece_dir(link: dict, role: str, make=False) -> Path:
    """<the link's mailbox for role>/x, every step a real directory."""
    M = _M()
    box = M.plain_dir(link, role, make=make)
    p = box / "x"
    if make:
        try:
            os.mkdir(p, 0o700 if link.get("carrier") == "internet" else 0o755)
        except FileExistsError:
            pass
        except OSError:
            raise Refused("the shared folder can't be written")
    try:
        if not stat.S_ISDIR(os.lstat(p).st_mode):
            raise Refused("the shared folder has something unexpected in it")
    except FileNotFoundError:
        raise Refused("no pieces folder")
    return p


def _clear_dir(p: Path, keep=None) -> None:
    with contextlib.suppress(OSError):
        for e in os.scandir(p):
            if keep and keep(e.name):
                continue
            with contextlib.suppress(OSError):
                if e.is_file(follow_symlinks=False) or e.is_symlink():
                    os.unlink(e.path)


# ------------------------------------------------------------------------------------------- who can receive
def why_not_to(st, link: dict) -> str | None:
    M = _M()
    if not M.share_ok(st):
        return "sharing is new: agree to the updated mesh text first"
    if link.get("via_jimmy") or link.get("jimmy_joined") or link.get("id") == "jimmy":
        return "the connection with Jimmy carries names, online state and ability cards only"
    if link.get("state") != "live":
        return {"contact": "this is a contact card only; link with this turtle first",
                "waiting": "the other turtle hasn't said hello yet", "paused": "this link is paused",
                "blocked": "you paused this turtle"}.get(link.get("state"), "this turtle is not linked")
    if not reads_shares(link.get("version")):
        return f"{_known_name(link)} runs an older Turtle that can't receive shared items (it needs 0.2)"
    return None


def _art(root: Path, art_id: str) -> dict:
    cur, _m = al.fold(state_dir(root))
    r = cur.get(str(art_id))
    if not r:
        raise Refused("no artifact with that id (it may have been removed)")
    if r.get("origin") != "shared" and isinstance(r.get("safe_mode"), dict):     # RC A-B1: made in safe mode
        try:                                    # the taint record (core/turtle/taint.py STORE) next to the ledger
            rec = json.loads((state_dir(root) / "taint.json").read_text())
        except FileNotFoundError:
            rec = {"members": {}, "refs": {}, "cleared": [], "cleared_at": {}}
        except (OSError, ValueError):
            rec = None                          # unreadable: held (fail closed)
        if al.safe_hold(r, rec if isinstance(rec, dict) else None):
            raise Refused("it was made in safe mode; if you trust what that helper read, clear safe mode under "
                          "Safety first")
    return r


def _check_source(r: dict) -> tuple[Path, str]:
    """The artifact's file: a regular file (never a link), not inside a place that holds keys or sign-ins, at most
    100 MB. Returns (path, real path)."""
    p = Path(str(r.get("path") or ""))
    if not p.is_absolute():
        raise Refused("this artifact has no file to share")
    try:
        st_ = os.lstat(p)
    except OSError:
        raise Refused("its file is no longer there")
    if stat.S_ISLNK(st_.st_mode) or not stat.S_ISREG(st_.st_mode):
        raise Refused("its file is a link or not a plain file; Turtle shares plain files only")
    real = os.path.realpath(p)
    home = os.path.realpath(os.path.expanduser("~"))
    rel = os.path.relpath(real, home) if real.startswith(home + os.sep) else None
    if r.get("origin") != "shared" and st_.st_nlink > 1:
        raise Refused("its file has another name on this disk (a hard link); save a plain copy to share it")
    if r.get("origin") != "shared" and rel is not None:
        low = rel.replace(os.sep, "/").lower()      # Windows: "\\" (W7 run 52093088816: .ssh\\id.txt was not refused)
        for place in SECRET_PLACES:
            if low == place or low.startswith(place + "/"):
                raise Refused(f"its file is inside ~/{place}, where keys and sign-ins live; Turtle never shares from "
                              "there")
    if st_.st_size <= 0:
        raise Refused("its file is empty")
    if st_.st_size > ARTIFACT_MAX:
        raise Refused(f"it is {Q.size_words(st_.st_size)}; shared items are at most {Q.size_words(ARTIFACT_MAX)}")
    return p, real


def _prepare_copy(root: Path, r: dict, keep: bool, dst: Path) -> dict:
    p, _real = _check_source(r)
    fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Refused("its file is not a plain file")
        raw = dst.with_name(dst.name + ".orig")
        with os.fdopen(os.dup(fd), "rb") as src, open(raw, "wb") as f:
            n = 0
            while True:
                b = src.read(1 << 20)
                if not b:
                    break
                n += len(b)
                if n > ARTIFACT_MAX:
                    raise Refused(f"shared items are at most {Q.size_words(ARTIFACT_MAX)}")
                f.write(b)
    finally:
        os.close(fd)
    os.chmod(raw, 0o600)
    try:
        if keep:
            rep = meta_strip.strip(raw, dst.with_name(dst.name + ".probe"), r.get("kind") or "", r.get("ext") or "")
            dst.with_name(dst.name + ".probe").unlink(missing_ok=True)
            rep = {"found": rep["found"], "removed": [], "kept": list(rep["found"]), "changed": False}
            os.replace(raw, dst)
        else:
            rep = meta_strip.strip(raw, dst, r.get("kind") or "", r.get("ext") or "")
    finally:
        raw.unlink(missing_ok=True)
    os.chmod(dst, 0o600)
    # the other turtle's own check, run here first (the same inspector): a file it would refuse never travels
    try:
        info = Q.inspect(dst, None, Path(str(r.get("path") or "")).name)
    except Q.Refused as e:
        dst.unlink(missing_ok=True)
        raise Refused(f"the other turtle would refuse it: {e.args[0] if e.args else e}")
    rep["kind"], rep["ext"] = info["kind"], info["ext"]
    return rep


def _title(r: dict) -> str:
    t = Q.clean_text(r.get("title") or "", TITLE_MAX * 4)
    while len(t.encode()) > TITLE_MAX:
        t = t[:-1]
    return t or Q.generic_title(str(r.get("kind") or "other"))


LEAVES = ["The file (with its hidden details removed unless you keep them), its title and size, and your note.",
          "It travels locked, so only that turtle can open it; a direct connection shows them your internet address."]
THEY_CAN = ["Preview it, save a copy and share it on.", "Give it to their turtle as a task (in safe mode)."]
THEY_CANNOT = ["Run it outside a sealed window with no internet.", "Reach your Mac, your files or your turtle."]


def cmd_prepare(st, art_id: str, keep: bool) -> dict:
    M = _M()
    M.need_current(st)
    r = _art(st.root, art_id)
    d = sdir(st.root)
    tmp = d / "out" / f".prep-{secrets.token_hex(6)}"
    why = None
    rep = {"found": [], "removed": [], "kept": []}
    size_after = 0
    seen = None
    try:
        try:
            rep = _prepare_copy(st.root, r, keep, tmp)
            size_after = tmp.stat().st_size
            seen = _sha_file(tmp)
        except Refused as e:
            why = e.args[0]
    finally:
        tmp.unlink(missing_ok=True)
    out, _inn = load(st.root)
    recips = []
    for lid, link in st.links.items():
        if link.get("state") in ("pairing",) or link.get("id") == "jimmy" or link.get("via_jimmy"):
            continue
        w = why_not_to(st, link)
        used = int(out["day"].get(today(), {}).get(lid, 0))
        queued = sum(1 for o in out["offers"].values() if o.get("lid") == lid and o.get("state") in OUT_ACTIVE)
        x = {"id": lid, "name": _known_name(link), "fingerprint": link.get("fingerprint"), "can": w is None, "today_left": max(0, LINK_DAY - used),
             "queued": queued}
        if w:
            x["why_not"] = w[:1].upper() + w[1:] + "."
        recips.append(x)
    real = None
    with contextlib.suppress(Refused, OSError):
        real = _check_source(r)[1]
    return {"artifact": {"id": r.get("id"), "title": r.get("title"), "kind": rep.get("kind") or r.get("kind"),
                         "ext": rep.get("ext") or r.get("ext"), "bytes": r.get("bytes"), "file": Path(str(r.get("path")
                         or "")).name, "real_path": real, "origin": r.get("origin")},
            "details": {k: rep.get(k, []) for k in ("found", "removed", "kept")}, "bytes_after": size_after,
            "can_send": why is None, **({"why_not": why[:1].upper() + why[1:] + "."} if why else {}),
            **({"seen": seen} if seen else {}),
            "recipients": recips, "caps": {"artifact": ARTIFACT_MAX, "link_day": LINK_DAY},
            "leaves": LEAVES, "they_can": THEY_CAN, "they_cannot": THEY_CANNOT}


def _sha_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def cmd_send(st, art_id: str, lids: list[str], note: str, keep: bool, seen: str = "") -> dict:
    """The person shares one artifact with one or more linked turtles. Owner-only (refused inside a task)."""
    M = _M()
    M.need_current(st)
    if len((note or "").encode()) > NOTE_MAX:
        raise Refused(f"a note is at most {NOTE_MAX} bytes; make it shorter")
    note = M.clean_text(note or "")
    if len(note.encode()) > NOTE_MAX:
        raise Refused(f"a note is at most {NOTE_MAX} bytes; make it shorter")
    lids = [x for x in dict.fromkeys(lids) if x]
    if not lids:
        raise Refused("pick a turtle to share with")
    for lid in lids:
        link = M.need_link(st, lid)
        w = why_not_to(st, link)
        if w:
            raise Refused(w)
    r = _art(st.root, art_id)
    probe = {"kind": "offer", "at": int(now()), "offer": "0" * 16, "what": "document", "title": _title(r),
             "bytes": ARTIFACT_MAX, "sha256": "0" * 64, "chunks": 99999, "note": note, "via": "0" * 19}
    if len(json.dumps(probe, sort_keys=True, separators=(",", ":"))) + 63 > M.MAX_MSG:
        raise Refused("the note is too long for the characters it uses (emoji take more room); make it shorter")
    out, inn = load(st.root)
    d = sdir(st.root)
    oid = secrets.token_hex(8)
    plain = d / "out" / f"{oid}.bin"
    rep = _prepare_copy(st.root, r, keep, plain)
    size = plain.stat().st_size
    sha = _sha_file(plain)
    # what leaves is exactly what the person was shown (prepare's "seen"): a file changed in between (a task can write
    # the person's folders) is refused, never sent (red-team C2 / check M5)
    if not hmac.compare_digest(sha, str(seen or "")):
        plain.unlink(missing_ok=True)
        raise Refused("the file changed after you looked at it (or was not looked at); open Share again")
    padded = padded_count(size) * CHUNK
    day = out["day"].setdefault(today(), {})
    for lid in lids:
        if int(day.get(lid, 0)) + padded > LINK_DAY:
            plain.unlink(missing_ok=True)
            raise Refused(f"today's limit with {_known_name(st.links[lid])} is reached "
                          f"({Q.size_words(LINK_DAY)} a day); try tomorrow")
        if sum(1 for o in out["offers"].values() if o.get("lid") == lid and o.get("state") in OUT_ACTIVE) >= QUEUE_MAX:
            plain.unlink(missing_ok=True)
            raise Refused(f"{QUEUE_MAX} items are already waiting to go to that turtle")
    via = ""
    if r.get("origin") == "shared":
        via = Q.clean_text(str((r.get("shared_by") or {}).get("fingerprint") or ""), 19)
    made = []
    for n, lid in enumerate(lids):
        o = oid if n == 0 else secrets.token_hex(8)
        if n:
            os.link(plain, d / "out" / f"{o}.bin")
        day[lid] = int(day.get(lid, 0)) + padded            # reserved before anything is written (as notes are)
        out["offers"][o] = {"lid": lid, "art": r.get("id"), "title": _title(r), "kind": rep["kind"], "ext": rep["ext"],
                            "bytes": size, "chunks": padded_count(size), "sha256": sha, "note": note, "via": via,
                            "state": "queued", "at": iso(), "details": rep.get("removed", [])}
        made.append(o)
    save(st.root, out, inn)
    for o, lid in zip(made, lids):
        st.log(lid, "out", "offer", "queued", offer=o, bytes=size, sha256=sha)
    for lid in lids:
        activate(st, lid)
    out, _inn = load(st.root)
    return {"offers": [{"offer": o, "to": out["offers"][o]["lid"], "name": _known_name(st.links[out["offers"][o]["lid"]]),
                        "state": out["offers"][o]["state"]} for o in made]}


def activate(st, lid: str) -> None:
    """If nothing is being sent to this turtle, seal the next queued offer's pieces into its folder and send the
    offer note. Caller holds the mesh lock."""
    out, inn = load(st.root)
    link = st.links.get(lid)
    mine = [(k, o) for k, o in out["offers"].items() if o.get("lid") == lid]
    if not link or any(o.get("state") == "sending" for _k, o in mine):
        return
    queued = sorted(((k, o) for k, o in mine if o.get("state") == "queued"), key=lambda x: x[1].get("at", ""))
    if not queued:
        return
    k, o = queued[0]
    w = why_not_to(st, link)
    plain = sdir(st.root) / "out" / f"{k}.bin"
    if w or not plain.is_file():
        o.update(state="failed", why=w or "its prepared copy is gone")
        save(st.root, out, inn)
        return
    try:
        px = piece_dir(link, link["role"], make=True)
    except Refused as e:
        o.update(state="failed", why=str(e.args[0]))
        save(st.root, out, inn)
        return
    _clear_dir(px)
    secret = bytes.fromhex(link["secret"])
    n = int(o["chunks"])
    try:
        with open(plain, "rb") as f:
            for i in range(n):
                data = f.read(CHUNK)
                data = data + bytes(CHUNK - len(data))
                blob = seal_piece(secret, link["role"], k, i, n, data)
                tmp = px / f".{k}-{i:05d}.{secrets.token_hex(3)}.tmp"
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                with os.fdopen(fd, "wb") as g:
                    g.write(blob)
                os.replace(tmp, px / f"{k}-{i:05d}.c")
    except OSError:
        _clear_dir(px)
        o.update(state="failed", why="the pieces could not be written (disk full?)")
        save(st.root, out, inn)
        return
    o.update(state="sending", activated_at=iso())
    save(st.root, out, inn)
    if not _send_offer(st, lid, k):
        _clear_dir(px)


def _send_offer(st, lid: str, k: str) -> bool:
    """The offer note (again, when unanswered); records its sequence number so it can be sent again in time."""
    M = _M()
    out, inn = load(st.root)
    o = out["offers"][k]
    try:
        seq = M.send(st, lid, "offer", offer=k, what=o["kind"], title=o["title"], bytes=int(o["bytes"]),
                     sha256=o["sha256"], chunks=int(o["chunks"]), note=o.get("note", ""), via=o.get("via", ""))
    except M.Refused as e:
        out, inn = load(st.root)
        if o.get("note_seq"):
            return True                    # sent before; try again next time
        out["offers"][k].update(state="failed", why=str(e.args[0] if e.args else e))
        save(st.root, out, inn)
        return False
    out, inn = load(st.root)
    out["offers"][k].update(note_seq=seq, note_at=now())
    save(st.root, out, inn)
    return True


def _finish_out(st, k: str, state: str, why: str = "") -> None:
    out, inn = load(st.root)
    o = out["offers"].get(k)
    if not o:
        return
    link = st.links.get(o["lid"])
    if o.get("state") == "sending" and link:
        with contextlib.suppress(Refused, OSError):
            _clear_dir(piece_dir(link, link["role"]), keep=lambda n: not n.startswith(k))
    o.update(state=state, done_at=iso(), **({"why": why} if why else {}))
    save(st.root, out, inn)
    (sdir(st.root) / "out" / f"{k}.bin").unlink(missing_ok=True)     # each offer has its own name (hard links)


# --------------------------------------------------------------------------------------------- incoming notes
def handle(st, lid: str, body: dict) -> None:
    """An offer / got / withdraw note that passed mesh.typed and the link checks. Caller holds the mesh lock."""
    M = _M()
    link = st.links[lid]
    k = body["kind"]
    if k == "offer":
        _take_offer(st, lid, link, body)
    elif k == "got":
        out, _inn = load(st.root)
        o = out["offers"].get(body["offer"])
        if not o or o.get("lid") != lid or o.get("state") != "sending":
            raise M.Refused("an answer about something we are not sending")
        res = {"received": "delivered", "refused": "refused", "declined": "declined"}[body["result"]]
        _finish_out(st, body["offer"], res, M.clean_text(body.get("why") or "")[:200])
        st.log(lid, "in", "got", res, offer=body["offer"])
        activate(st, lid)
    elif k == "withdraw":
        out, inn = load(st.root)
        key = f"{lid}:{body['offer']}"
        o = inn["offers"].get(key)
        if not o:
            raise M.Refused("a withdrawal of something we never got")
        if o["state"] in IN_ACTIVE:
            if o["state"] != "checking":
                (sdir(st.root) / "in" / f"{_fname(key)}.part").unlink(missing_ok=True)
            o.update(state="withdrawn", done_at=iso())
            inn["done"][body["offer"]] = now()
        elif o["state"] == "received" and body.get("delete") and o.get("item"):
            with contextlib.suppress(ValueError, OSError):
                Q.delete(state_dir(st.root), o["item"])
            o.update(state="deleted", done_at=iso())
        save(st.root, out, inn)
        st.log(lid, "in", "withdraw", o["state"], offer=body["offer"])


def _fname(key: str) -> str:
    return key.replace(":", "_")


def _qlink_paused(root: Path, lid: str) -> bool:
    try:
        return bool((Q._links(state_dir(root)).get(lid) or {}).get("paused"))
    except Exception:      # noqa: BLE001
        return False


def _q_today(root: Path, lid: str) -> int:
    try:
        e = Q._links(state_dir(root)).get(lid) or {}
        return int(e.get("bytes", 0)) if e.get("day") == Q._day() else 0
    except Exception:      # noqa: BLE001
        return 0


def _known_name(link: dict) -> str:
    """The name this person knows that turtle by: the label they gave it, else the name it had when the link was
    made (a later hello may rename itself; it cannot pose as another contact on shared items: check M6)."""
    return link.get("label") or link.get("first_name") or link.get("name") or "another turtle"


def _answer(st, lid: str, offer: str, result: str, why: str = "") -> None:
    M = _M()
    if lid not in st.links:              # removed meanwhile: nobody to answer (check n1)
        return
    with contextlib.suppress(M.Refused, KeyError):
        M.send(st, lid, "got", offer=offer, result=result, why=why[:200])


def _bad_offer(st, inn: dict, lid: str) -> None:
    """An offer that broke the rules (did not add up, bad pieces, wrong hash): counted per turtle per day; too many
    pause that turtle's sharing, as refusals in the quarantine do (check m1)."""
    c = inn.setdefault("bad", {})
    e = c.get(lid) if isinstance(c.get(lid), dict) and c[lid].get("day") == today() else {"day": today(), "n": 0}
    e["n"] = int(e.get("n", 0)) + 1
    c[lid] = e
    if e["n"] >= BAD_OFFERS_PAUSE:
        with contextlib.suppress(Exception):
            sd = state_dir(st.root)
            with Q._locked(sd):
                d = Q._links(sd)
                q = Q._link(d, lid)
                q.update(paused=True, paused_why="Turtle paused it: it sent several items that broke the rules")
                Q._wj(Q.qdir(sd) / "links.json", d)


def _take_offer(st, lid: str, link: dict, b: dict) -> None:
    M = _M()
    out, inn = load(st.root)
    key = f"{lid}:{b['offer']}"
    if key in inn["offers"]:
        # the sender sends an unanswered offer again (its notes are kept 20 deep): answer again if it is finished,
        # else nothing new
        o = inn["offers"][key]
        if o.get("state") not in IN_ACTIVE and int(o.get("answered_again", 0)) < 2:
            o["answered_again"] = int(o.get("answered_again", 0)) + 1      # a replay cannot drain our notes (n6)
            save(st.root, out, inn)
            res = {"received": "received", "refused": "refused"}.get(o.get("state"), "declined")
            _answer(st, lid, b["offer"], res, o.get("why", ""))
        return
    if b["offer"] in inn["done"]:
        return
    # an honest sender has one offer at a time: a new one means the old one is over on its side
    for k2, o2 in inn["offers"].items():
        if o2.get("lid") == lid and o2.get("state") in ("ask", "fetching"):
            o2.update(state="withdrawn", done_at=iso(), why="the sender moved on to another item")
            if o2.get("state") == "withdrawn" and int(o2.get("have", 0)):
                _bad_offer(st, inn, lid)     # bytes were pulled and never charged anywhere (check n3)
            inn["done"][o2["offer"]] = now()
            (sdir(st.root) / "in" / f"{_fname(k2)}.part").unlink(missing_ok=True)
    row = {"lid": lid, "offer": b["offer"], "name": _known_name(link),
           "fp": link.get("fingerprint") or "", "title": b["title"], "note": b["note"], "kind": b["what"],
           "bytes": b["bytes"], "chunks": b["chunks"], "sha256": b["sha256"], "via": b["via"], "at": iso(), "have": 0,
           "bits": ""}
    why = None
    if b["chunks"] != padded_count(b["bytes"]):
        why = "its description does not add up"
    elif b["bytes"] > ARTIFACT_MAX:
        why = f"it is bigger than {Q.size_words(ARTIFACT_MAX)}"
    elif any(o.get("lid") == lid and o.get("state") in IN_ACTIVE for o in inn["offers"].values()):
        why = "another item from this turtle is still being checked"
    elif _q_today(st.root, lid) + b["bytes"] > LINK_DAY:
        why = f"today's limit from this turtle is reached ({Q.size_words(LINK_DAY)} a day); send it again tomorrow"
    if why:
        if b["chunks"] != padded_count(b["bytes"]) or b["bytes"] > ARTIFACT_MAX:
            _bad_offer(st, inn, lid)
        row.update(state="refused", why=why, done_at=iso())
        inn["offers"][key] = row
        inn["done"][b["offer"]] = now()
        save(st.root, out, inn)
        _answer(st, lid, b["offer"], "refused", why)
        st.log(lid, "in", "offer", "refused", offer=b["offer"], why=why)
        return
    if _qlink_paused(st.root, lid):
        row.update(state="declined", why="you paused sharing from this turtle", done_at=iso())
        inn["offers"][key] = row
        inn["done"][b["offer"]] = now()
        save(st.root, out, inn)
        _answer(st, lid, b["offer"], "declined", "they paused sharing from you")
        st.log(lid, "in", "offer", "declined", offer=b["offer"])
        return
    ask = bool(inn["ask_first"].get(lid)) or not auto_ok(st.root) or not M.share_ok(st)
    row["state"] = "ask" if ask else "fetching"
    inn["offers"][key] = row
    save(st.root, out, inn)
    st.log(lid, "in", "offer", row["state"], offer=b["offer"], bytes=b["bytes"])


# ------------------------------------------------------------------------------------------ assembling pieces
def _bits_get(bits: str, i: int) -> bool:
    j = i // 4
    return j < len(bits) and bool(int(bits[j], 16) & (1 << (i % 4)))


def _bits_set(bits: str, i: int, n: int) -> str:
    want = -(-n // 4)
    bits = (bits + "0" * want)[:want]
    j = i // 4
    return bits[:j] + format(int(bits[j], 16) | (1 << (i % 4)), "x") + bits[j + 1:]


def pieces(st, lid: str) -> list[dict]:
    """Read the arrived pieces of this link's current incoming offer; returns finish jobs (offers complete). Caller
    holds the mesh lock. Internet: a piece read is emptied (kept as a 0-byte placeholder so turtle-net does not fetch
    it again) or removed when it does not check out (fetched again). Folder links: the sender's files are only read."""
    out, inn = load(st.root)
    link = st.links.get(lid)
    if not link or link.get("state") not in ("live",):
        return []
    peer = "b" if link["role"] == "a" else "a"
    internet = link.get("carrier") == "internet"
    try:
        px = piece_dir(link, peer)
    except Refused:
        return []
    cur = {o["offer"]: (k, o) for k, o in inn["offers"].items() if o.get("lid") == lid and o.get("state") == "fetching"}
    jobs = []
    changed = False
    secret = bytes.fromhex(link["secret"])
    if internet:                # cleanup: emptied pieces of finished offers and pieces of nothing we know
        with contextlib.suppress(OSError):
            with os.scandir(px) as it:
                for n_, e in enumerate(it):
                    if n_ >= SCAN_MAX:
                        break
                    m = PIECE.fullmatch(e.name)
                    if not m or m.group(1) in cur:
                        continue
                    with contextlib.suppress(OSError):
                        p = px / e.name
                        st_ = os.lstat(p)
                        done_at = inn["done"].get(m.group(1))
                        old = (done_at and now() - done_at > PLACEHOLDER_KEEP) or \
                            (not done_at and now() - st_.st_mtime > UNKNOWN_KEEP)
                        if old or not stat.S_ISREG(st_.st_mode) or (not done_at and st_.st_size):
                            os.unlink(p)               # an id we do not know yet: fetched again if it is real (n4)
                        elif st_.st_size:
                            os.truncate(p, 0)          # finished: kept empty, no disk, never fetched again (m4)
    # the current offer's pieces by their expected names (never limited by how full the folder is: check M2)
    want = []
    for oid, (k, o) in cur.items():
        for i in range(int(o["chunks"])):
            if not _bits_get(o.get("bits", ""), i):
                want.append((oid, i))
    for oid, i in want:
        name = f"{oid}-{i:05d}.c"
        p = px / name
        if not os.path.lexists(p):
            continue
        k, o = cur[oid]
        if o.get("state") != "fetching":
            continue
        try:
            fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0))
        except OSError:
            continue
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                blob = b""
            else:
                blob = os.read(fd, CHUNK + SEAL_OVER + 1)
        finally:
            os.close(fd)
        if not blob:
            continue                            # not there yet (or an emptied placeholder of ours)
        try:
            data = open_piece(secret, peer, oid, i, int(o["chunks"]), blob)
        except Refused:
            o["bad"] = int(o.get("bad", 0)) + 1
            changed = True
            if internet:
                with contextlib.suppress(OSError):
                    os.unlink(p)                # fetched again on the next pull
            if o["bad"] >= BAD_MAX:
                _bad_offer(st, inn, lid)
                o.update(state="refused", why="its pieces did not check out", done_at=iso())
                inn["done"][oid] = now()
                (sdir(st.root) / "in" / f"{_fname(k)}.part").unlink(missing_ok=True)
                _answer(st, lid, oid, "refused", "its pieces did not check out")
            continue
        start = i * CHUNK
        real = max(0, min(CHUNK, int(o["bytes"]) - start))
        part = sdir(st.root) / "in" / f"{_fname(k)}.part"
        if real:
            fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            try:
                os.pwrite(fd, data[:real], start)
            finally:
                os.close(fd)
        elif data.strip(b"\x00"):
            o["bad"] = int(o.get("bad", 0)) + 1  # padding must be zeros
        o["bits"] = _bits_set(o.get("bits", ""), i, int(o["chunks"]))
        o["have"] = int(o.get("have", 0)) + 1
        changed = True
        if internet:
            with contextlib.suppress(OSError):
                os.truncate(p, 0)
        if o["have"] >= int(o["chunks"]) and o["state"] == "fetching":
            o.update(state="checking", checking_at=now())
            jobs.append({"key": k, "lid": lid})
    if changed:
        save(st.root, out, inn)
    return jobs


def finish(root: Path, job: dict) -> dict:
    """Outside the mesh lock: the whole file's hash, then the quarantine (its caps and its own inspector, up to 45 s)."""
    out, inn = load(root)
    o = inn["offers"].get(job["key"])
    if not o or o.get("state") != "checking":
        return {}
    part = sdir(root) / "in" / f"{_fname(job['key'])}.part"
    h = hashlib.sha256()
    n = 0
    try:
        with open(part, "rb") as f:
            for b in iter(lambda: f.read(1 << 20), b""):
                h.update(b)
                n += len(b)
    except OSError:
        # cut short after the quarantine kept it (the record is what was lost): it is there under this offer id
        with contextlib.suppress(Exception):
            for it in Q.overview(state_dir(root))["items"]:
                if it.get("offer_id") == o["offer"] and it.get("link") == o["lid"]:
                    return {"result": "received", "item": it["id"]}
        return {"result": "refused", "why": "the file did not arrive"}
    if n != int(o["bytes"]) or h.hexdigest() != o["sha256"]:
        part.unlink(missing_ok=True)
        return {"result": "refused", "why": "the file did not arrive intact"}
    try:
        r = Q.receive(state_dir(root), part, link=o["lid"], name=o["name"], fingerprint=o["fp"] or "unknown",
                      declared=o["kind"], title=o["title"], note=o.get("note", ""), offer_id=o["offer"])
    except (ValueError, OSError) as e:
        r = {"ok": False, "reason": f"it could not be kept ({type(e).__name__})"}
    finally:
        part.unlink(missing_ok=True)
    if r.get("ok"):
        return {"result": "received", "item": r["id"], "dedup": bool(r.get("dedup"))}
    return {"result": "refused", "why": str(r.get("reason") or "refused")}


def record(st, job: dict, res: dict) -> None:
    """Back under the lock: the outcome, the answer to the sender."""
    if not res:
        return
    out, inn = load(st.root)
    o = inn["offers"].get(job["key"])
    if o and o.get("state") == "withdrawn" and res.get("result") == "received" and not res.get("dedup"):
        with contextlib.suppress(ValueError, OSError):        # withdrawn while it was being checked: not kept
            Q.delete(state_dir(st.root), res["item"])
        return
    if not o or o.get("state") != "checking":
        return
    if res["result"] == "received":
        o.update(state="received", item=res["item"], done_at=iso())
    else:
        if res.get("why") in ("the file did not arrive intact",):
            _bad_offer(st, inn, job["lid"])
        o.update(state="refused", why=res.get("why", ""), done_at=iso())
    inn["done"][o["offer"]] = now()
    save(st.root, out, inn)
    _answer(st, job["lid"], o["offer"], res["result"], res.get("why", ""))
    st.log(job["lid"], "in", "share", o["state"], offer=o["offer"], **({"why": o["why"]} if o.get("why") else {}))


def upkeep(st) -> list[dict]:
    """Every sync (caller holds the lock): expired offers withdrawn, the next offer started, pieces read."""
    out, inn = load(st.root)
    t = now()
    for k, o in list(out["offers"].items()):
        if o.get("state") in OUT_ACTIVE:
            at = calendar.timegm(time.strptime(o.get("at") or iso(), "%Y-%m-%dT%H:%M:%SZ"))
            if t - at > OFFER_LIFE:
                lid = o["lid"]
                was = o["state"]
                _finish_out(st, k, "expired")
                if was == "sending" and lid in st.links:
                    with contextlib.suppress(_M().Refused):
                        _M().send(st, lid, "withdraw", offer=k, delete=False)
    # incoming: an item not finished in 7 days, or from a turtle no longer linked live, is dropped
    out, inn = load(st.root)
    dropped = False
    for k, o in inn["offers"].items():
        if o.get("state") not in ("ask", "fetching"):
            continue
        link = st.links.get(o.get("lid"))
        at = calendar.timegm(time.strptime(o.get("at") or iso(), "%Y-%m-%dT%H:%M:%SZ"))
        why = None
        if not link or link.get("state") != "live":
            why = "the link with that turtle was paused or removed"
        elif t - at > OFFER_LIFE:
            why = "it did not arrive within 7 days"
        if why:
            o.update(state="withdrawn", why=why, done_at=iso())
            inn["done"][o["offer"]] = now()
            (sdir(st.root) / "in" / f"{_fname(k)}.part").unlink(missing_ok=True)
            dropped = True
    if dropped:
        save(st.root, out, inn)
    # outgoing: an offer note not answered for a day (or pushed out of the 20 notes kept) goes again
    out, inn = load(st.root)
    for k, o in out["offers"].items():
        link = st.links.get(o.get("lid"))
        if o.get("state") != "sending" or not link or link.get("state") != "live":
            continue
        pushed = int(link.get("out_seq", 0)) - int(o.get("note_seq") or 0) >= _M().KEEP_OWN - 2
        if pushed or t - float(o.get("note_at") or 0) > RESEND_EVERY:
            _send_offer(st, o["lid"], k)
    jobs = []
    for lid in list(st.links):
        if st.links[lid].get("state") != "live":
            continue
        activate(st, lid)
        jobs += pieces(st, lid)
    # a check cut short (the app stopped a long sync, a crash) is taken up again once its time is clearly over
    out, inn = load(st.root)
    stale = [k for k, o in inn["offers"].items() if o.get("state") == "checking"
             and now() - float(o.get("checking_at") or 0) > CHECK_AGAIN and not any(j["key"] == k for j in jobs)]
    for k in stale:
        inn["offers"][k]["checking_at"] = now()
        jobs.append({"key": k, "lid": inn["offers"][k]["lid"]})
    if stale:
        save(st.root, out, inn)
    return jobs


def active(root: Path) -> bool:
    out, inn = load(root)
    return any(o.get("state") == "sending" for o in out["offers"].values()) or \
        any(o.get("state") in ("fetching", "checking") for o in inn["offers"].values())


def net_extras(root: Path, link: dict) -> dict:
    """For mesh.net_links (no lock; read from disk): what turtle-net serves/accepts for this link's pieces, and the
    per-peer budget while something is arriving."""
    out, inn = load(root)
    lid = link.get("id")
    serve = any(o.get("lid") == lid and o.get("state") == "sending" for o in out["offers"].values())
    fetch = any(o.get("lid") == lid and o.get("state") == "fetching" for o in inn["offers"].values())
    return {"serve": serve, "fetch": fetch}


# ------------------------------------------------------------------------------------------- person's actions
def _in_key(inn: dict, ref: str) -> str:
    if ref in inn["offers"]:
        return ref
    hits = [k for k in inn["offers"] if k.split(":", 1)[-1] == ref]
    if len(hits) == 1:
        return hits[0]
    raise Refused("no such incoming item")


def cmd_accept(st, ref: str, yes: bool) -> dict:
    M = _M()
    M.need_current(st)
    out, inn = load(st.root)
    k = _in_key(inn, ref)
    o = inn["offers"][k]
    if o["state"] != "ask" and not (not yes and o["state"] == "fetching"):
        raise Refused("this item is not waiting for you")
    if yes:
        if not M.share_ok(st):
            raise Refused("sharing is new: agree to the updated mesh text first")
        if _q_today(st.root, o["lid"]) + int(o["bytes"]) > LINK_DAY:
            raise Refused(f"today's limit from this turtle is reached ({Q.size_words(LINK_DAY)} a day); try tomorrow")
        o["state"] = "fetching"
        save(st.root, out, inn)
        st.log(o["lid"], "local", "share", "accepted", offer=o["offer"])
        return {"ok": True}
    o.update(state="declined", done_at=iso())
    inn["done"][o["offer"]] = now()
    (sdir(st.root) / "in" / f"{_fname(k)}.part").unlink(missing_ok=True)
    save(st.root, out, inn)
    _answer(st, o["lid"], o["offer"], "declined", "")
    st.log(o["lid"], "local", "share", "declined", offer=o["offer"])
    return {"ok": True}


def cmd_withdraw(st, oid: str, delete: bool) -> dict:
    M = _M()
    out, inn = load(st.root)
    o = out["offers"].get(oid)
    if not o:
        raise Refused("no such item you shared")
    lid = o["lid"]
    if o["state"] == "queued":
        _finish_out(st, oid, "withdrawn")
        return {"ok": True}
    if o["state"] == "sending":
        _finish_out(st, oid, "withdrawn")
        with contextlib.suppress(M.Refused):
            M.send(st, lid, "withdraw", offer=oid, delete=False)
        activate(st, lid)
        return {"ok": True}
    if o["state"] == "delivered" and delete:
        M.send(st, lid, "withdraw", offer=oid, delete=True)
        out, inn = load(st.root)
        out["offers"][oid]["delete_asked"] = iso()
        save(st.root, out, inn)
        return {"ok": True, "asked": True}
    raise Refused("this item can no longer be withdrawn")


def cmd_ask_first(st, lid: str, on: bool) -> dict:
    M = _M()
    M.need_link(st, lid)
    out, inn = load(st.root)
    if on:
        inn["ask_first"][lid] = True
    else:
        inn["ask_first"].pop(lid, None)
    save(st.root, out, inn)
    return {"ok": True, "ask_first": on}


def cmd_list(st) -> dict:
    out, inn = load(st.root)
    o_rows = []
    newest = lambda d: [kv for _n, kv in sorted(enumerate(d.items()), key=lambda x: (x[1][1].get("at", ""), x[0]),
                                                 reverse=True)]                                   # noqa: E731
    for k, o in newest(out["offers"]):
        x = {"offer": k, "artifact": o.get("art"), "title": o.get("title"), "kind": o.get("kind"),
             "bytes": o.get("bytes"), "to": o.get("lid"), "name": _known_name(st.links.get(o.get("lid")) or {}),
             "state": o.get("state"), "state_words": WORDS_OUT.get(o.get("state"), ""), "at": o.get("at")}
        for f in ("why", "note", "delete_asked"):
            if o.get(f):
                x[f] = o[f]
        o_rows.append(x)
    i_rows = []
    for k, o in newest(inn["offers"]):
        x = {"offer": k, "from": o.get("lid"), "name": o.get("name"), "fingerprint": o.get("fp"),
             "title": o.get("title"), "kind": o.get("kind"), "bytes": o.get("bytes"), "state": o.get("state"),
             "state_words": WORDS_IN.get(o.get("state"), ""), "at": o.get("at"),
             "progress": round(int(o.get("have", 0)) / max(1, int(o.get("chunks") or 1)), 3)}
        for f in ("why", "note", "item", "via"):
            if o.get(f):
                x[f] = o[f]
        i_rows.append(x)
    links = {}
    for lid, link in st.links.items():
        if link.get("state") in ("pairing", "contact") or link.get("via_jimmy") or lid == "jimmy":
            continue
        links[lid] = {"name": _known_name(link), "ask_first": bool(inn["ask_first"].get(lid)),
                      "reads_shares": reads_shares(link.get("version"))}
    return {"v": 1, "out": o_rows, "in": i_rows, "links": links, "auto_receive": auto_ok(st.root),
            "active": active(st.root)}


def main(st, args: list[str]) -> dict:
    """organism mesh share <sub> ... (the caller holds the mesh lock; every sub is the person's, never a task's)."""
    M = _M()
    if M._in_task():
        raise Refused("sharing is the person's, from the app; a task cannot share")
    sub = args[0] if args else "list"
    rest = args[1:]
    vals, flags, pos = {}, set(), []          # --to / --note take the next word as their value, whatever it is
    i = 0
    while i < len(rest):
        x = rest[i]
        if x in ("--to", "--note", "--seen"):
            if i + 1 >= len(rest):
                raise Refused(f"{x} needs a value")
            vals[x] = rest[i + 1]
            i += 2
            continue
        (flags.add(x) if x.startswith("--") else pos.append(x))
        i += 1
    try:
        if sub == "list":
            return cmd_list(st)
        if sub == "prepare":
            return cmd_prepare(st, pos[0] if pos else "", "--keep-details" in flags)
        if sub == "send":
            return cmd_send(st, pos[0] if pos else "", vals.get("--to", "").split(","), vals.get("--note", ""),
                            "--keep-details" in flags, vals.get("--seen", ""))
        if sub in ("accept", "decline"):
            return cmd_accept(st, pos[0] if pos else "", sub == "accept")
        if sub == "withdraw":
            return cmd_withdraw(st, pos[0] if pos else "", "--delete" in flags)
        if sub == "ask-first":
            if len(pos) < 2 or pos[1] not in ("on", "off"):
                raise Refused("share ask-first ID on|off")
            return cmd_ask_first(st, pos[0], pos[1] == "on")
    except (Q.Refused,) as e:
        raise Refused(str(e.args[0] if e.args else e))
    raise Refused("share list | prepare ART | send ART --to ID | accept|decline OFFER | withdraw OFFER [--delete] | "
                  "ask-first ID on|off")
