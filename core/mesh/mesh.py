#!/usr/bin/env python3
"""organism mesh: opt-in turtle-to-turtle pings (Turtle 0.1.4).

Off until the owner agrees to the explanation (`mesh explain`, `mesh on --agree <version>`). Ping only: a hello
(name, Turtle version, public key, fingerprint), "are you there" and "yes, I'm here". Rules (the project's network
boundary rules for links between agent teams): each turtle records its own side only; no trust or reputation
score; keys prove continuity of one turtle only and a changed key or fingerprint can only lower standing (the link
pauses); harm is bounded on what goes OUT (only the declared ping fields, per-link daily caps reserved before a
message is written) and on CONTROL (an incoming message is parsed as data and recorded; it can never run anything,
touch files outside the mesh folders, or change a setting); a turtle can always cut a link, locally, with the other
side unreachable.

Carriers: a folder both people can see (shared iCloud Drive / Dropbox / Syncthing folder, a USB stick, or two turtles
on one Mac), or (0.1.6) the internet: two turtles pair with a short code (472-amber-falcon) and turtle-net copies the
sealed notes between their private net folders. Messages are sealed with keys derived from the link secret
(HMAC-SHA256 keystream + HMAC-SHA256 tag, encrypt-then-MAC), so the folder service or relay sees opaque bytes.

This module deliberately imports nothing that starts programs or opens sockets (tests check it); core/mesh/net.py does
that for internet links. One consent (0.1.6): `mesh consent` shows three short lines with the full texts of pings,
projects and internet connections behind them; `mesh on --agree-all V` agrees to all three at once.
"""
import base64
import calendar
import contextlib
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
import ed25519  # noqa: E402

PROTOCOL = "turtle-mesh-1"
MAGIC = b"TMESH1"
CODE_PREFIX = "turtle-mesh1-"
MAX_MSG = 2048            # bytes of one sealed message on disk
MAX_SCAN = 64             # message files read per link per pass
MAX_LIST = 4096           # directory entries looked at per link per pass
IN_DAY = 200              # accepted messages per link per day
OUT_DAY = 100             # messages we write per link per day (reserved before writing)
SLIP_DAY = 20             # refused files per link per day before the link pauses itself
KEEP_OWN = 20             # our own newest files kept in a shared folder (older ones removed)
MAX_REFUSED = 512
NAME_MAX = 40
KINDS = {"hello": {"name", "version", "pub", "sig"}, "ping": {"nonce"}, "pong": {"reply_to"},
         # 0.1.7: a short message the person typed, and a project invitation (its code) sent to a linked turtle
         "msg": {"text"}, "invite": {"project", "part", "code", "expires"},
         # 0.1.7 M4: the opt-in ability card (what this turtle can do, signed) and its withdrawal
         "card": {"model", "ctx", "tools", "avail", "until", "sig"}, "uncard": set(),
         # 0.2 M3: sharing an artifact (share.py): what is coming, the answer, a withdrawal
         "offer": {"offer", "what", "title", "bytes", "sha256", "chunks", "note", "via"},
         "got": {"offer", "result", "why"}, "withdraw": {"offer", "delete"}}
TEXT_MAX = 500            # bytes (UTF-8) of one typed message
KEEP_MESSAGES = 50        # messages (both ways) kept per link for the app
MESSAGES_FROM = (0, 1, 7)  # Turtle version that reads msg/invite (older ones refuse unknown kinds and count them)
JIMMY = Path(__file__).resolve().parent / "jimmy.json"

# The ability card (0.1.7 M4; privacy review conditions C1-C3). Off by default, its own consent line, sent only to
# linked turtles, signed with this turtle's key and bound to the link, expires by itself, withdrawn on Off. It can only
# route a suggestion (which turtle could take a part); it never raises trust (C1). Free/busy only on a second,
# separate yes (C3), and only as "free" or "busy".
CARDS_FROM = (0, 1, 7)
ABILITY_CTX = b"turtle-mesh-1|ability|"
CARD_MODELS = ("small", "medium", "large", "unknown")
CARD_WINDOWS = (0, 4096, 8192, 16384, 32768, 65536, 131072, 262144)       # 0 = not known
CARD_TOOLS = ("browser", "image", "video")
CARD_LIFE = 3 * 86400       # a card not renewed is dropped by the other turtle after this long (reaches offline peers)
CARD_RESEND = 86400         # renewed once a day while sharing is on, or at once when it changes
PRESENCE_EVERY = 900        # a change of free/busy alone is sent at most every 15 minutes (no minute-by-minute trail)
CARDS_TEST_FROM = 4         # 0.1.7 test builds before test.4 do not read cards (they count them as bad notes)
ABILITY_LINES = [
    "Share what your turtle can do with turtles you link with: its model size (small, medium or large), how much it "
    "can read at once, and whether it can use a browser or make pictures.",
    "They use it only to suggest which part of a project your turtle could take. Never your files, your Mac's name "
    "or anything about your work.",
    "Turn it off any time; they drop it at once, or within 3 days if they are offline.",
]
PRESENCE_LINE = "Also show them whether your turtle is free or busy right now (only \"free\" or \"busy\")."
ABILITY_VERSION = hashlib.sha256(json.dumps([ABILITY_LINES, PRESENCE_LINE]).encode()).hexdigest()[:12]

EXPLAIN = [
    ["What turtle mesh is",
     "Turtle mesh lets your turtle say hello to turtles run by people you know. Turtles can ping each other "
     "(\"are you there?\" and \"yes, I'm here\", with each turtle's name and Turtle version), and you can send a "
     "turtle you are linked with a short message, an invitation to one of your projects, or a finished piece of work "
     "you choose to share (an artifact: a picture, video, document, table or app, up to 100 MB). Nothing else. It is "
     "off unless you turn it on."],
    ["What is shared",
     "Each message carries only: the name you give your turtle, the Turtle version, a public code that lets the "
     "other turtle recognise yours next time, a random number, and the time. A message you send carries the words "
     "you typed (up to 500 bytes); an invitation carries the project's name, the part offered and a one-time code. "
     "An artifact you share carries that one file, its title and your note; its hidden details (such as where a "
     "photo was taken, the camera, the author) are removed first unless you choose to keep them, and you see what "
     "leaves before it goes. Your turtle never sends anything of its own accord: never your files, folders, prompts, "
     "chats, results, models, keys or anything your turtle is working on. Only an artifact you choose to share "
     "leaves, and only to the turtle you pick."],
    ["How messages travel",
     "Turtles linked with a code connect over the internet, directly or through a relay (see Internet connections "
     "below). Turtles linked through a shared folder, for example a shared iCloud Drive or Dropbox folder, leave small "
     "locked notes there for each other. Either way only the two linked turtles can read the messages; the relay or "
     "the folder service sees only scrambled notes (that they exist, how big they are and when they were sent). Your "
     "turtle checks for messages while Turtle is running."],
    ["What others share with you",
     "Artifacts a linked turtle shares with you arrive in quarantine, apart from your files and out of reach of your "
     "turtle's tasks, after Turtle has checked them (programs, scripts, archives and documents that can run code are "
     "refused). They open only as a preview, and shared apps only in a sealed window without internet. At most "
     "100 MB per item and 1 GB a day from each turtle. You can choose \"Ask me first\" for any turtle, and stop "
     "accepting from it at any time."],
    ["What an incoming ping or message can do",
     "Nothing except be recorded and shown to you as plain text. A note from another turtle cannot run anything, open or change your files, change "
     "your settings or reach your turtle's model. Notes that are too big, come too often or don't check out are "
     "ignored and counted; if too many bad notes arrive on one link, Turtle pauses that link and shows it in "
     "Settings."],
    ["Your own record",
     "Your turtle keeps its own record of every hello, ping and reply it sent and received, on this Mac, in order. The other "
     "turtle keeps its own. Nobody keeps a central copy and nobody scores anyone. You can read your record any time "
     "in Settings."],
    ["Jimmy",
     "When you turn the mesh on, Jimmy, the Originator turtle run by Turtle's creator, is added to your contacts. "
     "Nothing is sent to Jimmy and Jimmy is not told; it has no special powers and never sees your files, prompts or "
     "work. You can remove Jimmy like any other contact."],
    ["You stay in control",
     "You can block or remove any turtle, pause the mesh, or leave it and delete your record whenever you like. "
     "Leaving deletes your mesh keys, contacts and record from this Mac and removes the notes your turtle left in "
     "shared folders. What the other person's turtle already received stays in their own record."],
    ["Invite codes",
     "A code links your turtle with one other turtle. Send it only to someone you know, in a way you trust. A code "
     "like 472-amber-falcon works once, for 10 minutes; a wrong code uses it up. The first turtle that answers a code "
     "is the one that is linked; if a different turtle later shows up on that link, Turtle pauses it and tells you."],
]
EXPLAIN_VERSION = hashlib.sha256(json.dumps(EXPLAIN).encode()).hexdigest()[:12]
# The 0.1.4-0.1.5 text. It described folder links only, so folder links keep working on an agreement to it; internet
# links need the current text (a new surface needs a yes, the same surface does not: protocol review of 0.1.6, Q8).
EXPLAIN_PRIOR = ("5186cabc09b7",)
# The 0.1.6 text (pings and internet links, no messages). Pings keep working on an agreement to it, folder and
# internet alike; messages and invitations need the current text (a new surface needs a yes).
EXPLAIN_PINGS_ONLY = ("2deceb36de94",)
# The 0.1.7-0.1.8 text (pings, messages and invitations, no sharing). Pings and messages keep working on an
# agreement to it; sharing artifacts (0.2 M3) needs the current text.
EXPLAIN_MESSAGES = ("0a90b773d51d",)

# One consent, once (owner 2026-12-17: "the additional details need to be optional"). The three lines are what a
# person reads before agreeing; everything else (pings, projects, internet connections: the full texts above and in
# project.py) is behind "Learn more". Agreeing records each part's own version, so nothing already agreed changes.
CONSENT_LINES = [
    "Link your turtle with people you choose.",
    "Your Mac connects directly to people you link with; they can see your internet address.",
    "It accepts connections only from them, while needed.",
    "You can send them messages and share work; what they share is kept apart.",
]
NET_KEEP_PEER = 40        # the other turtle's notes kept in our private net folder (it keeps its newest 20)
CARD_CTX = b"turtle-mesh-1|card|"

# Connect to Jimmy (0.1.8, owner 2026-12-23: "if people enable mesh and approve to connect to Jimmy, I should see their
# turtles appear in my mesh"). Its own yes, its own version, separate from the one consent (like the ability card):
# only turtles that turned the mesh on AND said yes here ever reach Jimmy. The user's turtle knocks on Jimmy's door
# (turtle-net, ALPN turtle-net/knock/1) at the endpoint in Jimmy's card, whose binding is signed by Jimmy's key, so
# nobody else (the relay included) can answer as Jimmy; Jimmy's hello must then carry Jimmy's key or the link pauses.
JIMMY_LINES = [
    "Connect your turtle to Jimmy, the Originator turtle run by Turtle's creator.",
    "Jimmy sees your turtle's name, its Turtle version and ID, whether it is online, and its ability card if you share "
    "it. Never your files, prompts, chats or work.",
    "Your Mac connects to Jimmy's Mac over the internet, so Jimmy can see your internet address (unless Hide my "
    "internet address is on).",
    "Disconnect any time. Turning the mesh off or removing Jimmy disconnects too; turning the mesh back on reconnects.",
]
JIMMY_VERSION = hashlib.sha256(json.dumps(JIMMY_LINES).encode()).hexdigest()[:12]
JIMMY_BYE_CTX = b"turtle-mesh-1|jimmy-bye|"
JIMMY_KNOCK_EVERY = 86400   # a connected turtle knocks again once a day (Jimmy refreshes it, or re-adds it)
KNOCK_BACKOFF = (300, 900, 3600)   # a knock that got no hello (or no answer) is tried again after 5, 15, then 60 min
JOINED_MAX = 1000           # Jimmy keeps at most this many turtles that joined through its door
JOINS_DAY = 300             # new turtles Jimmy takes per day (more knocks are refused and counted)
ONLINE_S = 300              # Jimmy shows a joined turtle as online if it reached Jimmy in the last 5 minutes
JOINED_FORGET = 30 * 86400  # a joined turtle not heard from for 30 days is removed (it re-joins on its next knock)
NEVER_ONLINE_FORGET = 2 * 86400   # a joiner that never once reached Jimmy is removed after 2 days (knocks don't count)
EVICT_OFFLINE = 7 * 86400   # when full, a joiner offline this long may make room for a new one
QUIET_S, QUIET_PULL = 3600, 900   # a joiner quiet for an hour is pulled every 15 minutes, not every 30 s
JOINED_KEEP = 8             # a joiner's notes Jimmy keeps
JOINED_BUDGET = {"day_bytes": 65536, "day_files": 64, "max_file": 4096}   # turtle-net per-peer budget for joiners
AFTER = {"jobs": [], "settle": False}
SHARE_JOBS = []                     # 0.2 M3: received items to check outside the lock (share.finish), then recorded   # knocks/goodbyes and turtle-net settling, run by net.py after the lock


class Refused(Exception):
    pass


# ---------------------------------------------------------------- store

def home() -> Path:
    """The mesh folder: the turtle's identity seed, link secrets, links, ledgers, projects and turtle-net's folder.
    0.1.8-test.6: private, ~/.local/state/organism/<id>/mesh, OUTSIDE the turtle folder tasks work in; on a Mac the
    turn sandbox denies reading and writing it (core/turtle/access.py), so a task can neither read the keys nor change
    the links. Before test.6 it was <turtle folder>/.organism/mesh: moved here once, by the first mesh command run
    outside a task (the app's), see _move_old. MESH_HOME (tests, a person's own setup) is used as given."""
    env = os.environ.get("MESH_HOME")
    if env:
        return Path(env)
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
    from organism_common import org_root
    root = org_root()
    new = private_home(root)
    old = root / ".organism" / "mesh"
    if os.path.lexists(old):
        if _in_task() and not os.path.lexists(new):
            # never let a task start a fresh mesh (a new identity) while the real one waits to be moved
            raise Refused("the mesh is being moved to Turtle's private folder; open the app (not from a task)")
        _move_old(old, new)
    return new


def private_home(root: Path) -> Path:
    """~/.local/state/organism/<organism id>/mesh (next to the turtle's private state, core/turtle/slot.py)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "core" / "turtle"))
    import slot                    # noqa: E402
    return slot.state_base() / slot.org_id(root) / "mesh"


def _moved_away() -> bool:
    """0.2 M5: exported for a move (core/turtle/dna.py): two Macs must never speak as the same turtle."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "core" / "turtle"))
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
        import dna                    # noqa: E402
        from organism_common import org_root
        return dna.moved(org_root()) is not None
    except (Exception, SystemExit):      # noqa: BLE001
        return False


def _in_task() -> bool:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
    import organism_common as oc   # noqa: E402
    return bool(os.environ.get("ORGANISM_TURN")) or oc.member_session()


def _move_old(old: Path, new: Path) -> None:
    """Move the pre-test.6 mesh folder into private state, keeping every key and link (the same identity, the same link
    secrets, turtle-net's transport key: linked turtles see no change). Never from inside a task (a task never moves
    keys; on a Mac it could not write the private folder anyway), never through a link planted in the turtle folder.
    The old folder was writable by tasks, so it is COPIED, not renamed: only regular files and folders, each file into
    a new inode (a hard link a task left in the turtle folder does not follow the key), no symbolic links (a planted
    net -> <turtle folder>/x would have put turtle-net's transport key back in reach), no sockets; the old folder is
    removed only after the copy is complete in place. A turtle-net still running from the old folder is stopped first
    (the app starts it again from the new one). If a private mesh folder already exists, what is in the turtle folder
    is NOT merged into it (it may be something a task wrote): it is set aside in private state as mesh.old-<UTC>."""
    if old.is_symlink() or not old.is_dir() or _in_task():
        return
    base = new.parent
    try:
        base.mkdir(mode=0o700, parents=True, exist_ok=True)
        lf = open(base / ".mesh_move.lock", "a")
    except OSError:
        return
    try:
        fcntl.flock(lf, fcntl.LOCK_EX)
        if old.is_symlink() or not old.is_dir():
            return                 # another process moved it meanwhile
        import net                 # noqa: E402  (the only module that stops turtle-net)
        net.stop_pidfile(old / "net" / "turtle-net.pid")
        for t in base.glob(".mesh_copy.*"):          # a copy an earlier, interrupted move left
            shutil.rmtree(t, ignore_errors=True)
        dest = new
        if os.path.lexists(new):
            dest = base / ("mesh.old-" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + secrets.token_hex(3))
        tmp = base / (".mesh_copy." + secrets.token_hex(4))
        try:
            skipped = _copy_plain(old, tmp)
            os.rename(tmp, dest)
            for d in (dest, base):             # the new folder is on disk before the old one goes
                dfd = os.open(d, os.O_RDONLY)
                try:
                    os.fsync(dfd)
                finally:
                    os.close(dfd)
        except OSError as e:       # never carry on with an empty mesh while the links are still in the old folder
            shutil.rmtree(tmp, ignore_errors=True)
            raise Refused(f"the mesh folder could not be moved out of the Turtle folder ({e.strerror or e}); "
                          f"nothing was changed in {old}")
        if skipped:
            with contextlib.suppress(OSError):
                _write(dest / "moved_skipped.json", {"at": iso(), "skipped": skipped[:200]}, private=True)
        shutil.rmtree(old, ignore_errors=True)
        if os.path.lexists(old):           # could not be removed (a folder without write permission): never copied
            with contextlib.suppress(OSError):           # again; set aside where turns may not read it either
                os.rename(old, old.with_name("mesh.moved-" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())))
    finally:
        fcntl.flock(lf, fcntl.LOCK_UN)
        lf.close()


def _copy_plain(src: Path, dst: Path) -> list:
    """Copy folders and regular files only, never following a link, each file into a new inode (mode 0600, folders
    0700). Returns what was left out (links, sockets, other special files) relative to src."""
    skipped = []
    os.mkdir(dst, 0o700)
    def refuse(e):
        raise e                    # a folder that cannot be read: refuse the move instead of leaving keys behind
    for dirpath, dirnames, filenames in os.walk(src, followlinks=False, onerror=refuse):
        rel = os.path.relpath(dirpath, src)
        out = dst if rel == "." else dst / rel
        rel = "" if rel == "." else rel
        for n in list(dirnames):
            st = os.lstat(os.path.join(dirpath, n))
            if stat.S_ISDIR(st.st_mode):
                os.mkdir(out / n, 0o700)
            else:                  # a link to a folder: not entered, not copied
                dirnames.remove(n)
                skipped.append(os.path.join(rel, n))
        for n in filenames:
            sp = os.path.join(dirpath, n)
            st = os.lstat(sp)
            if not stat.S_ISREG(st.st_mode):
                skipped.append(os.path.join(rel, n))
                continue
            fd = os.open(sp, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
            with os.fdopen(fd, "rb") as fi, open(os.open(out / n, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
                                                 "wb") as fo:
                shutil.copyfileobj(fi, fo)
                fo.flush()
                os.fsync(fo.fileno())
    return skipped


def now() -> float:
    return time.time()


def iso(t=None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now() if t is None else t))


def today() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(now()))


def _write(path: Path, data: dict, private=False):
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600 if private else 0o644)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _read(path: Path, default):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return default


class Store:
    def __init__(self, root: Path, create=False):
        self.root = root
        self.create = create

    def __enter__(self):
        self.lockf = None
        if not self.root.is_dir():
            if not self.create:          # nothing is written anywhere before the owner turns the mesh on
                self.consent, self.links = {"on": False}, {}
                return self
            self.root.mkdir(parents=True, exist_ok=True)
        os.chmod(self.root, 0o700)
        self.lockf = open(self.root / ".lock", "a")
        fcntl.flock(self.lockf, fcntl.LOCK_EX)
        self.consent = _read(self.root / "consent.json", {"on": False})
        self.links = _read(self.root / "links.json", {})
        if self.consent.get("on") and not self.consent.get("paused") and _moved_away():
            self.consent["paused"] = True     # 0.2 M5: moved to another Mac; one gate for every verb (red-team M2)
            _write(self.root / "consent.json", self.consent)
        fill_jimmy(self)
        return self

    def __exit__(self, *a):
        if self.lockf:
            fcntl.flock(self.lockf, fcntl.LOCK_UN)
            self.lockf.close()

    def save(self):
        if self.consent.get("on") and not self.consent.get("paused") and _moved_away():
            self.consent["paused"] = True     # 0.2 M5: unpause / on --agree-all / on cannot wake a moved turtle
        _write(self.root / "consent.json", self.consent)
        _write(self.root / "links.json", self.links, private=True)

    def identity(self):
        return _read(self.root / "identity.json", None)

    # the ledger: our side only, append-only, each row chained to the one before
    def log(self, link, direction, kind, result, **fields):
        path = self.root / "ledger.jsonl"
        prev, gap = "0" * 64, False
        if path.exists():
            with open(path, "rb") as f:
                try:
                    f.seek(-65536, os.SEEK_END)
                except OSError:
                    f.seek(0)
                for line in reversed(f.read().splitlines()):
                    try:
                        prev = json.loads(line)["h"]
                        break
                    except (ValueError, KeyError, TypeError):
                        gap = True       # a torn or damaged line: chain from the last good one and say so
        if gap:
            fields["after_damaged_entry"] = True
        row = {"at": iso(), "link": link, "dir": direction, "kind": kind, "result": result, **fields, "prev": prev}
        row["h"] = hashlib.sha256((prev + json.dumps(row, sort_keys=True)).encode()).hexdigest()
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a") as f:
            f.write(json.dumps(row, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())


def ledger_rows(root: Path):
    path = root / "ledger.jsonl"
    if not path.exists():
        return [], True
    rows, ok, prev = [], True, "0" * 64
    for line in path.read_text(errors="replace").splitlines():
        try:
            r = json.loads(line)
            h = r.pop("h")
        except (ValueError, KeyError, TypeError, AttributeError):
            ok = False
            continue
        if r.get("prev") != prev or hashlib.sha256((prev + json.dumps(r, sort_keys=True)).encode()).hexdigest() != h:
            ok = False
        r["h"] = h
        prev = h
        rows.append(r)
    return rows, ok


# ---------------------------------------------------------------- crypto and wire

def _k(secret: bytes, label: str) -> bytes:
    return hmac.new(secret, label.encode(), hashlib.sha256).digest()


def tag_of(secret: bytes) -> str:
    return _k(secret, "tag").hex()[:24]


def fingerprint(pub_hex: str) -> str:
    h = hashlib.sha256(bytes.fromhex(pub_hex)).hexdigest()[:16].upper()
    return "-".join(h[i:i + 4] for i in range(0, 16, 4))


def _stream(key: bytes, nonce: bytes, n: int) -> bytes:
    out, i = b"", 0
    while len(out) < n:
        out += hmac.new(key, nonce + i.to_bytes(4, "big"), hashlib.sha256).digest()
        i += 1
    return out[:n]


def seal(secret: bytes, role: str, seq: int, body: dict) -> bytes:
    plain = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    header = MAGIC + role.encode() + seq.to_bytes(8, "big")
    nonce = secrets.token_bytes(16)
    ct = bytes(a ^ b for a, b in zip(plain, _stream(_k(secret, "enc" + role), nonce, len(plain))))
    mac = hmac.new(_k(secret, "mac" + role), header + nonce + ct, hashlib.sha256).digest()
    return header + nonce + ct + mac


def unseal(secret: bytes, role: str, seq: int, blob: bytes) -> dict:
    if len(blob) > MAX_MSG:
        raise Refused("too big")
    if len(blob) < 15 + 16 + 32 + 2:
        raise Refused("too small")
    header, nonce, ct, mac = blob[:15], blob[15:31], blob[31:-32], blob[-32:]
    if header != MAGIC + role.encode() + seq.to_bytes(8, "big"):
        raise Refused("wrong header")
    want = hmac.new(_k(secret, "mac" + role), header + nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(want, mac):
        raise Refused("does not check out")
    plain = bytes(a ^ b for a, b in zip(ct, _stream(_k(secret, "enc" + role), nonce, len(ct))))
    try:
        body = json.loads(plain.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise Refused("not readable")
    return typed(body)


def _hex(v, n):
    return isinstance(v, str) and len(v) == n and re.fullmatch(r"[0-9a-f]+", v) is not None


def typed(body) -> dict:
    """Exactly the declared fields, each of the declared type and size; anything else is refused."""
    if not isinstance(body, dict) or body.get("kind") not in KINDS:
        raise Refused("unknown kind")
    want = KINDS[body["kind"]] | {"kind", "at"}
    if set(body) != want:
        raise Refused("unexpected fields")
    if not isinstance(body["at"], int) or isinstance(body["at"], bool):
        raise Refused("bad time")
    k = body["kind"]
    if k == "hello":
        if not (isinstance(body["name"], str) and 0 < len(body["name"]) <= NAME_MAX):
            raise Refused("bad name")
        if not (isinstance(body["version"], str) and re.fullmatch(r"[0-9A-Za-z.\-]{1,20}", body["version"])):
            raise Refused("bad version")
        if not (_hex(body["pub"], 64) and _hex(body["sig"], 128)):
            raise Refused("bad key")
        body["name"] = clean_name(body["name"])
        if not body["name"]:
            raise Refused("bad name")
    elif k == "ping" and not _hex(body["nonce"], 32):
        raise Refused("bad ping")
    elif k == "pong" and not _hex(body["reply_to"], 32):
        raise Refused("bad reply")
    elif k == "msg":
        if not isinstance(body["text"], str) or len(body["text"].encode()) > TEXT_MAX:
            raise Refused("bad message")
        body["text"] = clean_text(body["text"])
        if not body["text"]:
            raise Refused("empty message")
    elif k == "invite":
        P = _project()
        if not (isinstance(body["project"], str) and isinstance(body["part"], str) and isinstance(body["code"], str)
                and P.pair_code(body["code"]) and isinstance(body["expires"], int)
                and not isinstance(body["expires"], bool)):
            raise Refused("bad invitation")
        body.update(project=clean_name(body["project"]), part=clean_name(body["part"]),
                    code="".join(body["code"].split()).lower())
        if not body["project"] or not body["part"]:
            raise Refused("bad invitation")
    elif k == "card":
        t = body["tools"]
        if not (body["model"] in CARD_MODELS and type(body["ctx"]) is int and body["ctx"] in CARD_WINDOWS
                and isinstance(t, list) and len(t) <= len(CARD_TOOLS) and all(x in CARD_TOOLS for x in t)
                and len(set(t)) == len(t) and body["avail"] in ("", "free", "busy")
                and type(body["until"]) is int and _hex(body["sig"], 128)):
            raise Refused("bad card")
    elif k == "offer":
        S = _share()
        if not (_hex(body["offer"], 16) and body["what"] in S.al.KINDS and type(body["bytes"]) is int
                and 0 < body["bytes"] <= S.ARTIFACT_MAX and _hex(body["sha256"], 64) and type(body["chunks"]) is int
                and isinstance(body["title"], str) and len(body["title"].encode()) <= S.TITLE_MAX
                and isinstance(body["note"], str) and len(body["note"].encode()) <= S.NOTE_MAX
                and isinstance(body["via"], str) and len(body["via"]) <= 19):
            raise Refused("bad offer")
        body.update(title=clean_name(body["title"])[:S.TITLE_MAX], note=clean_text(body["note"]),
                    via=re.sub(r"[^0-9A-F-]", "", body["via"]))
    elif k == "got":
        if not (_hex(body["offer"], 16) and body["result"] in ("received", "refused", "declined")
                and isinstance(body["why"], str) and len(body["why"]) <= 200):
            raise Refused("bad answer")
        body["why"] = clean_text(body["why"])
    elif k == "withdraw":
        if not (_hex(body["offer"], 16) and type(body["delete"]) is bool):
            raise Refused("bad withdrawal")
    return body


def clean_name(s: str) -> str:
    s = "".join(c for c in s if c.isprintable() and c not in "‪‫‬‭‮⁦⁧⁨⁩")
    return " ".join(s.split())[:NAME_MAX]


def clean_text(s: str) -> str:
    """A typed message as plain text: printable characters and line breaks only (no direction overrides), at most 12
    lines, trimmed."""
    s = "".join(c for c in s if (c.isprintable() or c == "\n") and c not in "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
    lines = [ln.rstrip() for ln in s.strip().split("\n")]
    return "\n".join(lines[:12])[:TEXT_MAX]


def hello_bytes(tag: str, role: str, pub: str) -> bytes:
    return f"{PROTOCOL}|hello|{tag}|{role}|{pub}".encode()


def encode_code(secret: bytes) -> str:
    return CODE_PREFIX + base64.b32encode(secret).decode().rstrip("=").lower()


def decode_code(code: str) -> bytes:
    code = "".join(code.split()).lower()
    if not code.startswith(CODE_PREFIX):
        raise Refused("that is not a turtle mesh invite code")
    raw = code[len(CODE_PREFIX):].upper()
    try:
        secret = base64.b32decode(raw + "=" * (-len(raw) % 8))
    except ValueError:
        raise Refused("that invite code is damaged")
    if len(secret) != 32:
        raise Refused("that invite code is damaged")
    return secret


# ---------------------------------------------------------------- links

def app_version() -> str:
    env = os.environ.get("TURTLE_APP_VERSION")
    if env and re.fullmatch(r"[0-9A-Za-z.\-]{1,20}", env):
        return env
    toolkit = Path(__file__).resolve().parents[2]
    brand = toolkit / "mac" / "brand.env"
    try:
        m = re.search(r'^APP_VERSION="([0-9A-Za-z.\-]{1,20})"', brand.read_text(), re.M)
        if m:
            return m.group(1)
    except OSError:
        pass
    # the toolkit inside the app (<app>/Contents/Resources/toolkit) has no mac/brand.env: when the app did not pass
    # TURTLE_APP_VERSION (Terminal use, the in-app test suites), read the app's own version so a hello never says "0"
    plist = toolkit.parent.parent / "Info.plist"
    if toolkit.name == "toolkit" and toolkit.parent.name == "Resources" and plist.is_file():
        try:
            import plistlib
            v = str(plistlib.loads(plist.read_bytes()).get("CFBundleShortVersionString") or "")
            if re.fullmatch(r"[0-9A-Za-z.\-]{1,20}", v):
                return v
        except (OSError, ValueError, plistlib.InvalidFileException):
            pass
    return "0"


def mailbox(link: dict, role: str) -> Path:
    return Path(link["folder"]) / "turtle-mesh" / link["tag"] / role


def net_dir() -> Path:
    """The private folder turtle-net mirrors (shared with projects: <mesh>/net, mode 0700)."""
    d = home() / "net"
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def plain_dir(link: dict, role: str, make=False) -> Path:
    """The mailbox, every step of it a real directory (never a symlink); else Refused. Internet links keep their
    mailboxes in the private net folder (`turtle-project/<tag[:20]>/<role>`, the layout turtle-net serves)."""
    if link.get("carrier") == "internet":
        p, parts, mode = net_dir(), ("turtle-project", link["tag"][:20], role), 0o700
    else:
        p, parts, mode = Path(link["folder"]), ("turtle-mesh", link["tag"], role), 0o755
    for part in parts:
        p = p / part
        if make:
            try:
                os.mkdir(p, mode)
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


def day_count(link: dict, key: str) -> int:
    c = link.setdefault("counts", {})
    if c.get("day") != today():
        c.clear()
        c["day"] = today()
    return c.get(key, 0)


def bump(link: dict, key: str):
    day_count(link, key)
    link["counts"][key] = link["counts"].get(key, 0) + 1


def send(st: Store, lid: str, kind: str, **fields):
    """Write one message to the shared folder. The day's allowance is reserved (counted and saved) before writing."""
    link = st.links[lid]
    if day_count(link, "out") >= OUT_DAY:
        st.log(lid, "out", kind, "refused", note="daily limit for this link reached")
        raise Refused("daily message limit for this turtle reached; try tomorrow")
    secret = bytes.fromhex(link["secret"])
    seq = link.get("out_seq", 0) + 1
    link["out_seq"] = seq
    bump(link, "out")
    st.save()
    body = {"kind": kind, "at": int(now()), **fields}
    blob = seal(secret, link["role"], seq, body)
    try:
        box = plain_dir(link, link["role"], make=True)
        tmp = box / f".{seq:010d}.{secrets.token_hex(6)}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
        with os.fdopen(fd, "wb") as f:
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, box / f"{seq:010d}.msg")
    except Refused as e:
        st.log(lid, "out", kind, "not written", note=str(e))
        raise
    except OSError:
        st.log(lid, "out", kind, "not written", note="the shared folder can't be written")
        raise Refused("the shared folder can't be written")
    st.log(lid, "out", kind, "sent", seq=seq, bytes=len(blob), sha256=hashlib.sha256(blob).hexdigest())
    own_files(box, keep=KEEP_OWN)
    return seq


def own_files(box: Path, keep: int):
    """Remove our older notes (plain files with our name pattern only; never follows a link)."""
    try:
        own = sorted(n for n in os.listdir(box) if re.fullmatch(r"[0-9]{10}\.msg", n))
    except OSError:
        return
    for n in (own[:-keep] if keep else own):
        try:
            if stat.S_ISREG(os.lstat(box / n).st_mode):
                os.unlink(box / n)
        except OSError:
            pass


def send_hello(st: Store, lid: str):
    ident = st.identity()
    link = st.links[lid]
    sig = ed25519.sign(bytes.fromhex(ident["seed"]), hello_bytes(link["tag"], link["role"], ident["pub"])).hex()
    send(st, lid, "hello", name=st.consent["name"], version=app_version(), pub=ident["pub"], sig=sig)
    st.links[lid]["hello_v"] = app_version()
    st.save()


def pause(st: Store, lid: str, why: str, identity=False):
    link = st.links[lid]
    if identity:
        link["identity_changed"] = True     # kept for good: this link can't be resumed, only removed
    if link["state"] not in ("blocked",):
        link["state"] = "paused"
        link["note"] = why
        st.save()
        st.log(lid, "local", "pause", "done", note=why)


def slip(st: Store, lid: str, name: str, why: str):
    link = st.links[lid]
    refused = link.setdefault("refused", [])
    if name in refused:
        return
    refused.append(name)
    del refused[:-MAX_REFUSED]
    bump(link, "slip")
    st.save()
    st.log(lid, "in", "unknown", "refused", file=name[:40], note=why)
    if day_count(link, "slip") >= SLIP_DAY and link["state"] == "live":
        pause(st, lid, "This turtle sent too many notes that didn't check out, so Turtle paused the link.")


def receive(st: Store, lid: str) -> int:
    """Read the other turtle's new notes. Returns the number accepted. Data only: nothing here runs anything."""
    link = st.links[lid]
    if link["state"] in ("blocked", "paused", "contact", "pairing") or \
            not (link.get("folder") or link.get("carrier") == "internet"):
        return 0
    peer = "b" if link["role"] == "a" else "a"
    try:
        box = plain_dir(link, peer)
    except Refused:
        return 0
    todo = []
    try:
        with os.scandir(box) as it:
            for i, e in enumerate(it):
                if i >= MAX_LIST:
                    break
                n = e.name     # only our exact name pattern counts; sync-tool files (.icloud, conflict copies) are ignored
                if re.fullmatch(r"[0-9]{10}\.msg", n) and int(n[:10]) > link.get("in_seq", 0) \
                        and n not in link.get("refused", []):
                    todo.append(n)
    except OSError:
        return 0
    accepted = 0
    secret = bytes.fromhex(link["secret"])
    for n in sorted(todo)[:MAX_SCAN]:
        if link["state"] != "live" and link["state"] != "waiting":
            break
        if day_count(link, "in") >= IN_DAY:
            st.log(lid, "in", "unknown", "deferred", note="daily limit reached; the rest is read tomorrow")
            break
        seq = int(n[:10])
        if seq <= link.get("in_seq", 0):
            continue
        try:
            fd = os.open(box / n, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0))
        except OSError:
            slip(st, lid, n, "could not be opened as a plain file")
            continue
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                slip(st, lid, n, "not a plain file")
                continue
            blob = os.read(fd, MAX_MSG + 1)
        finally:
            os.close(fd)
        try:
            body = unseal(secret, peer, seq, blob)
            if link["state"] == "waiting" and body["kind"] != "hello":
                raise Refused("a hello must come first")
            handle(st, lid, seq, body, blob)
        except Refused as e:
            slip(st, lid, n, str(e))
            continue
        accepted += 1
    if link.get("carrier") == "internet":
        own_files(box, keep=JOINED_KEEP if link.get("via_jimmy") else NET_KEEP_PEER)  # it serves its newest 20
    if link.get("via_jimmy"):                 # a joiner is a stranger: nothing but its notes stays on Jimmy's disk
        try:
            for n in os.listdir(box):
                if not re.fullmatch(r"[0-9]{10}\.msg", n) and stat.S_ISREG(os.lstat(box / n).st_mode):
                    os.unlink(box / n)
        except OSError:
            pass
    return accepted


def handle(st: Store, lid: str, seq: int, body: dict, blob: bytes):
    link = st.links[lid]
    if seq > link.get("in_seq", 0) + 1 and link.get("in_seq", 0) > 0:
        st.log(lid, "in", "gap", "not received", note=f"{seq - link['in_seq'] - 1} earlier notes were not there")
    link["in_seq"] = seq
    link["last_seen"] = iso()
    bump(link, "in")
    meta = {"seq": seq, "bytes": len(blob), "sha256": hashlib.sha256(blob).hexdigest()}
    k = body["kind"]
    if k == "hello":
        peer = "b" if link["role"] == "a" else "a"
        if not ed25519.verify(bytes.fromhex(body["pub"]), hello_bytes(link["tag"], peer, body["pub"]),
                              bytes.fromhex(body["sig"])):
            link["in_seq"] = seq
            st.save()
            raise Refused("hello signature does not check out")
        fp = fingerprint(body["pub"])
        if link.get("peer_pub") and link["peer_pub"] != body["pub"]:
            st.save()
            st.log(lid, "in", "hello", "identity changed", **meta, fingerprint=fp, was=link.get("fingerprint"))
            pause(st, lid, "A different turtle answered on this link (its fingerprint changed), so Turtle paused it. "
                           "If you expected this, remove the link and send a new invite.", identity=True)
            return
        # 0.2 M3: the name the person knew it by (a link from before 0.2 keeps the name it had, not a new hello's)
        link.setdefault("first_name", link.get("name") if link.get("peer_pub") and link.get("name") else body["name"])
        link.update(peer_pub=body["pub"], fingerprint=fp, version=body["version"])
        if link.get("name") != body["name"]:
            link["name"] = body["name"]
        if link["state"] == "waiting":
            link["state"] = "live"
        st.save()
        st.log(lid, "in", "hello", "accepted", **meta, name=body["name"], fingerprint=fp, version=body["version"])
        return
    if k == "ping":
        st.save()
        st.log(lid, "in", "ping", "accepted", **meta)
        try:
            send(st, lid, "pong", reply_to=body["nonce"])
        except Refused:
            pass
        return
    if k in ("offer", "got", "withdraw"):
        st.save()
        if link.get("via_jimmy") or link.get("jimmy_joined"):
            st.log(lid, "in", k, "ignored", **meta, note="not kept on a connection through Jimmy")
            return
        if link["state"] != "live":
            raise Refused("sharing needs a live link")
        _share().handle(st, lid, body)
        return
    if k in ("msg", "invite") and (link.get("via_jimmy") or link.get("jimmy_joined")):
        st.save()                 # Jimmy's connection carries names, online state and ability cards only
        st.log(lid, "in", k, "ignored", **meta, note="not kept on a connection through Jimmy")
        return
    if k in ("msg", "invite"):
        held = not messages_ok(st)     # not agreed to messages yet: kept, shown after the yes, never counted as bad
        item = {"dir": "in", "kind": k, "at": iso(), **({"held": True} if held else {})}
        item.update({"text": body["text"]} if k == "msg" else
                    {f: body[f] for f in ("project", "part", "code", "expires")})
        keep_message(link, item)
        if not held:
            link["unread"] = min(99, link.get("unread", 0) + 1)
        st.save()
        st.log(lid, "in", k, "held until you agree to the new mesh text" if held else "accepted", **meta)
        return
    if k == "card":
        pub = link.get("peer_pub")
        fields = {f: body[f] for f in ("model", "ctx", "tools", "avail", "until")}
        if not pub or not ed25519.verify(bytes.fromhex(pub), card_bytes(link["tag"], fields),
                                         bytes.fromhex(body["sig"])):
            st.save()
            raise Refused("ability card signature does not check out")
        if not now() < body["until"] <= now() + CARD_LIFE + 3600:
            st.save()
            raise Refused("ability card out of date")
        link["card"] = {**fields, "at": iso()}
        st.save()
        st.log(lid, "in", "card", "accepted", **meta)
        return
    if k == "uncard":
        link.pop("card", None)
        st.save()
        st.log(lid, "in", "uncard", "accepted", **meta)
        return
    if k == "pong":
        pending = link.get("pending", [])
        hit = next((p for p in pending if p["nonce"] == body["reply_to"]), None)
        if not hit:
            st.save()
            raise Refused("a reply to a ping we did not send")
        link["pending"] = [p for p in pending if p is not hit]
        link["last_pong"] = iso()
        st.save()
        st.log(lid, "in", "pong", "accepted", **meta, round_trip_s=round(now() - hit["t"], 1))


# ---------------------------------------------------------------- commands

def need_on(st: Store):
    if not st.consent.get("on"):
        raise Refused("turtle mesh is off; read `organism mesh explain` and turn it on first")


def agreed_ok(st: Store, internet=False) -> bool:
    ok = (EXPLAIN_VERSION, *EXPLAIN_MESSAGES, *EXPLAIN_PINGS_ONLY) + (() if internet else EXPLAIN_PRIOR)
    return st.consent.get("agreed") in ok


def messages_ok(st: Store) -> bool:
    """Messages and invitations (0.1.7) need the agreement to the text that describes them."""
    return st.consent.get("agreed") in (EXPLAIN_VERSION, *EXPLAIN_MESSAGES)


def share_ok(st: Store) -> bool:
    """Sharing artifacts (0.2 M3) needs the agreement to the text that describes it."""
    return st.consent.get("agreed") == EXPLAIN_VERSION


def need_current(st: Store, internet=False):
    """Anything that reads or sends needs the owner's agreement to the CURRENT explanation and the mesh not paused
    (folder links: the 0.1.4-0.1.5 text is enough). Cutting (block, remove, pause, leave) never needs it."""
    need_on(st)
    if not agreed_ok(st, internet):
        raise Refused("the explanation changed; read it again and agree before your turtle reads or sends anything")
    if st.consent.get("paused"):
        raise Refused("turtle mesh is paused")


def need_link(st: Store, lid: str) -> dict:
    if lid not in st.links:
        raise Refused(f"no turtle with id {lid}")
    return st.links[lid]


def new_id(st: Store) -> str:
    while True:
        i = "t" + secrets.token_hex(4)
        if i not in st.links:
            return i


def check_folder(folder: str, root: Path) -> str:
    f = Path(folder).expanduser()
    if not f.is_dir():
        raise Refused("that folder doesn't exist")
    f, r = f.resolve(), root.resolve()
    if f == r or r in f.parents:
        raise Refused("choose a shared folder outside Turtle's own mesh folder")
    return str(f)


def _in_app() -> bool:
    return ".app/Contents/Resources/" in str(Path(__file__).resolve())


def jimmy_path():
    """(path, test). Tests may point at another card with TURTLE_TEST_JIMMY_CARD, never inside the app, and a test card
    is always shown as "Test Jimmy" (so no turtle is pointed at another Jimmy silently)."""
    t = os.environ.get("TURTLE_TEST_JIMMY_CARD")
    if t and not _in_app():
        return Path(t), True
    return JIMMY, False


_JIMMY_CACHE = {}


def jimmy_card():
    """Jimmy's public card: key, fingerprint and (0.1.8) `net`, Jimmy's transport binding signed by Jimmy's key, or
    None when the card has none or it does not check out."""
    path, test = jimmy_path()
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if _JIMMY_CACHE.get("raw") == raw and _JIMMY_CACHE.get("test") == test:
        return dict(_JIMMY_CACHE["card"])
    try:
        c = json.loads(raw)
    except ValueError:
        return None
    pub = c.get("public_key")
    net = None
    if _hex(pub, 64) and c.get("net") is not None:
        P = _project()
        try:
            net = P.check_binding(c["net"], pub)
        except (P.Refused, ValueError, TypeError):
            net = None
    out = {"name": "Jimmy", "subtitle": "Test Jimmy (not the Originator turtle)" if test else "Originator turtle",
           "pub": pub if _hex(pub, 64) else None,
           "fingerprint": fingerprint(pub) if _hex(pub, 64) else None, "net": net, "test": test}
    _JIMMY_CACHE.update(raw=raw, test=test, card=out)
    return dict(out)


def fill_jimmy(st) -> None:
    """0.1.4.1: a turtle that turned the mesh on while Jimmy's card was a placeholder gets the key filled in. Only the
    'jimmy' contact that is still a placeholder (no key) changes; a removed Jimmy is never re-added and a key already
    set is never replaced.

    0.1.8: Jimmy's internet binding comes with an update the same way. A contact reads it from the card when the person
    says yes (jimmy_link_open), so nothing is stored for it here; a link already joined to Jimmy takes a newer binding
    from the card (Jimmy re-exported it) only when the card's key is the key it joined, and never an older one."""
    link = st.links.get("jimmy")
    if not link:
        return
    if link.get("jimmy_joined") and link.get("peer_pub"):
        j = jimmy_card()
        net, old = (j or {}).get("net"), link.get("net_peer") or {}
        if net and j["pub"] == link["peer_pub"] and net != old \
                and int(net["not_after"]) > int(old.get("not_after") or 0):
            link["net_peer"] = dict(net)
            link["knocked_at"] = 0         # knock at the new address on the next pass, not a day later
            st.save()
            st.log("jimmy", "local", "jimmy", "address updated", fingerprint=j["fingerprint"],
                   note="Jimmy's newer internet address arrived with an update; nothing sent")
        return
    if link.get("peer_pub") or link.get("state") != "contact":
        return
    j = jimmy_card()
    if not (j and j["pub"]):
        return
    link.update(peer_pub=j["pub"], fingerprint=j["fingerprint"], note=None)
    st.save()
    st.log("jimmy", "local", "contact", "card filled", name="Jimmy", fingerprint=j["fingerprint"],
           note="Originator turtle's public card arrived with an update; nothing sent")


def cmd_on(st: Store, agree: str, name: str):
    if _moved_away():
        raise Refused("this turtle was moved to another Mac: the turtle there uses this identity now")
    if agree != EXPLAIN_VERSION:
        raise Refused("please read the current explanation first (`organism mesh explain`); "
                      f"agree with --agree {EXPLAIN_VERSION}")
    name = clean_name(name or "")
    if not name:
        raise Refused("give your turtle a name others will see")
    if not st.identity():
        seed = secrets.token_bytes(32)
        _write(st.root / "identity.json", {"seed": seed.hex(), "pub": ed25519.public_key(seed).hex(),
                                           "created_at": iso()}, private=True)
    first = not st.consent.get("agreed_at")
    st.consent.update(on=True, paused=False, name=name, agreed=EXPLAIN_VERSION, agreed_at=iso())
    if first and not st.consent.get("jimmy_removed") and "jimmy" not in st.links:
        j = jimmy_card()
        if j:
            st.links["jimmy"] = {"id": "jimmy", "state": "contact", "name": j["name"], "subtitle": j["subtitle"],
                                 "peer_pub": j["pub"], "fingerprint": j["fingerprint"], "created_at": iso(),
                                 "note": None if j["pub"] else "Jimmy's contact card is missing from this copy of Turtle."}
    st.save()
    st.log(None, "local", "on", "done", explain=EXPLAIN_VERSION, name=name)
    if "jimmy" in st.links and first:
        st.log("jimmy", "local", "contact", "added", name="Jimmy", fingerprint=st.links["jimmy"].get("fingerprint"),
               note="pre-listed Originator turtle; nothing sent")


def cmd_invite(st: Store, folder: str, label: str):
    need_current(st)
    secret = secrets.token_bytes(32)
    lid = new_id(st)
    st.links[lid] = {"id": lid, "role": "a", "secret": secret.hex(), "tag": tag_of(secret),
                     "folder": check_folder(folder, st.root), "state": "waiting",
                     **({"label": clean_name(label)} if clean_name(label or "") else {}),
                     "name": clean_name(label or "") or "Invited turtle", "created_at": iso()}
    st.save()
    st.log(lid, "local", "invite", "made", folder_name=Path(folder).name[:60])
    send_hello(st, lid)
    return {"id": lid, "code": encode_code(secret)}


def cmd_join(st: Store, code: str, folder: str, label: str):
    need_current(st)
    secret = decode_code(code)
    tag = tag_of(secret)
    if any(l.get("tag") == tag for l in st.links.values()):
        raise Refused("this invite code is already used on this turtle")
    lid = new_id(st)
    st.links[lid] = {"id": lid, "role": "b", "secret": secret.hex(), "tag": tag,
                     "folder": check_folder(folder, st.root), "state": "waiting",
                     **({"label": clean_name(label)} if clean_name(label or "") else {}),
                     "name": clean_name(label or "") or "New turtle", "created_at": iso()}
    st.save()
    st.log(lid, "local", "join", "made", folder_name=Path(folder).name[:60])
    send_hello(st, lid)
    receive(st, lid)
    return {"id": lid}


def cmd_ping(st: Store, lid: str):
    need_current(st)
    link = need_link(st, lid)
    need_current(st, internet=link.get("carrier") == "internet")
    if link["state"] != "live":
        raise Refused({"contact": "this is a contact card only; there is no link to ping",
                       "waiting": "the other turtle hasn't said hello yet",
                       "paused": "this link is paused", "blocked": "this turtle is blocked"}.get(link["state"], "no"))
    nonce = secrets.token_hex(16)
    link.setdefault("pending", []).append({"nonce": nonce, "t": now()})
    link["pending"] = link["pending"][-20:]
    link["last_ping"] = iso()
    st.save()
    return {"seq": send(st, lid, "ping", nonce=nonce)}


def keep_message(link: dict, item: dict):
    link["messages"] = (link.get("messages") or [])[-(KEEP_MESSAGES - 1):] + [item]


def version_tuple(v) -> tuple:
    """(major, minor, patch); '0.2' reads as (0, 2, 0). 0.1.x turtles read only X.Y.Z (a bare '0.2' is (0, 0, 0)
    to them), so the app itself always says three parts (0.2.0)."""
    m = re.match(r"([0-9]+)\.([0-9]+)(?:\.([0-9]+))?", v if isinstance(v, str) else "")
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)) if m else (0, 0, 0)


def need_messages(st: Store, lid: str) -> dict:
    """A message or invitation goes only to a live link whose turtle reads them, after the owner agreed."""
    need_current(st)
    link = need_link(st, lid)
    need_current(st, internet=link.get("carrier") == "internet")
    if not messages_ok(st):
        raise Refused("messages are new: agree to the updated mesh text first")
    if link.get("via_jimmy") or link.get("jimmy_joined"):
        raise Refused("the connection with Jimmy carries names, online state and ability cards only")
    if link["state"] != "live":
        raise Refused({"contact": "this is a contact card only; link with this turtle first",
                       "waiting": "the other turtle hasn't said hello yet",
                       "paused": "this link is paused", "blocked": "you paused this turtle"}.get(link["state"], "no"))
    if version_tuple(link.get("version")) < MESSAGES_FROM:
        raise Refused(f"{link.get('name') or 'that turtle'} runs an older Turtle that can't read messages "
                      f"(it needs 0.1.7 or later)")
    return link


def cmd_message(st: Store, lid: str, text: str):
    link = need_messages(st, lid)
    if len((text or "").encode()) > TEXT_MAX:
        raise Refused(f"a message is at most {TEXT_MAX} bytes; make it shorter")
    text = clean_text(text or "")
    if not text:
        raise Refused("type a message first")
    seq = send(st, lid, "msg", text=text)
    keep_message(link, {"dir": "out", "kind": "msg", "at": iso(), "text": text})
    st.save()
    return {"seq": seq}


def cmd_invite_to(st: Store, lid: str, pid: str, part: str):
    """Invite a linked turtle to one of your internet projects: a one-time project code (the same as Invite in the
    project) travels inside this link, so only that turtle can read it. They still read the invitation and agree,
    and you still say yes to them."""
    link = need_messages(st, lid)
    out = _net().invite_code(pid, part)
    seq = send(st, lid, "invite", project=out["project"], part=out["domain"], code=out["code"],
               expires=int(now()) + 60 * out["expires_in_minutes"])
    keep_message(link, {"dir": "out", "kind": "invite", "at": iso(), "project": out["project"],
                        "part": out["domain"], "code": out["code"],
                        "expires": int(now()) + 60 * out["expires_in_minutes"]})
    st.save()
    return {"seq": seq, "code": out["code"], "project": out["project"], "part": out["domain"],
            "expires_in_minutes": out["expires_in_minutes"]}


def cmd_messages(st: Store, lid: str, mark_read=True):
    link = need_link(st, lid)
    if mark_read and link.get("unread"):
        link["unread"] = 0
        st.save()
    now_ = now()
    msgs = []
    shown = messages_ok(st)
    for mm in link.get("messages") or []:
        if mm.get("held") and not shown:
            continue
        x = {k: v for k, v in mm.items() if k != "held"}
        if x["kind"] == "invite":
            x["expired"] = x.get("expires", 0) < now_
        msgs.append(x)
    why_not = None
    try:
        need_messages(st, lid)
    except Refused as e:
        why_not = e.args[0] if e.args and isinstance(e.args[0], str) else str(e)
        why_not = why_not[:1].upper() + why_not[1:] + "."
    return {"id": lid, "name": link.get("name"), "can_send": why_not is None, "why_not": why_not, "messages": msgs}


def cmd_shared(st: Store, lid: str):
    """'What we share' with one linked turtle, as data: what this link carries and which of your projects that
    turtle is in (internet projects: matched by its turtle-net address, which both pairings bind)."""
    link = need_link(st, lid)
    P = _project()
    projects = []
    ep = (link.get("net_peer") or {}).get("endpoint")
    proot = st.root / "projects"
    if ep and proot.is_dir():
        try:
            with P.Home(proot) as h:
                for p in P._projects(h):
                    if p.s.get("left") or p.s.get("removed"):
                        continue
                    for mb in p.m.get("members", []):
                        if (mb.get("net") or {}).get("endpoint") == ep:
                            part = next((d["name"] for d in p.m.get("domains", []) if d.get("owner") == mb["fid"]),
                                        None)
                            projects.append({"id": p.pid, "name": p.m.get("name"), "their_part": part,
                                             "you_convene": p.is_convener()})
        except Exception:      # noqa: BLE001  (projects off or unreadable: nothing to list)
            projects = []
    sent = sum(1 for mm in link.get("messages") or [] if mm["dir"] == "out")
    got = sum(1 for mm in link.get("messages") or [] if mm["dir"] == "in")
    try:                       # 0.2 M6: what this connection gave you (counts from local records; value.py)
        import value
        val = value.tally(st).get(lid)
    except Exception:      # noqa: BLE001  (a damaged record never hides the rest of the sheet)
        val = None
    return {"id": lid, "value": val, "name": link.get("name"), "carrier": link.get("carrier", "folder"),
            "fingerprint": link.get("fingerprint"), "their_version": link.get("version"),
            "since": link.get("created_at"), "last_seen": link.get("last_seen"),
            "messages_sent": sent, "messages_received": got, "projects": projects,
            "what_travels": ["your turtle's name and Turtle version", "pings and replies",
                             "messages and project invitations you send", "artifacts you choose to share"],
            "never": "other files, folders, prompts, chats, results, models or keys"}


# ---------------------------------------------------------------- the ability card (0.1.7 M4)

def card_bytes(tag: str, fields: dict) -> bytes:
    """What the card's signature covers: the card fields bound to this one link (a card cannot be replayed on another
    link, and the other turtle checks it against the key it already knows for this link)."""
    return ABILITY_CTX + tag.encode() + _canon(fields)


def reads_cards(version) -> bool:
    """0.1.7 and later, except the 0.1.7 test builds made before cards existed (0.1.7-test.1 to test.3)."""
    if version_tuple(version) < CARDS_FROM:
        return False
    m = re.match(r"0\.1\.7-test\.([0-9]+)$", version or "")
    return not m or int(m.group(1)) >= CARDS_TEST_FROM


def ability_on(st: Store) -> bool:
    a = st.consent.get("ability") or {}
    return bool(a.get("on") and a.get("agreed") == ABILITY_VERSION and st.consent.get("on")
                and not st.consent.get("paused") and agreed_ok(st))


def own_card(st: Store):
    """The card this turtle would send now (None when sharing is off or nothing is known yet). The facts are written by
    `mesh ability refresh` (core/mesh/ability.py); this module only reads them."""
    if not ability_on(st):
        return None
    f = _read(st.root / "ability.json", None)
    try:
        tools = sorted(t for t in f["tools"] if t in CARD_TOOLS)
        card = {"model": f["model"] if f["model"] in CARD_MODELS else "unknown",
                "ctx": f["ctx"] if f["ctx"] in CARD_WINDOWS else 0, "tools": tools, "avail": ""}
    except (KeyError, TypeError):
        return None
    if (st.consent.get("ability") or {}).get("presence"):
        card["avail"] = "busy" if f.get("busy") else "free"
    return card


def card_upkeep(st: Store, lid: str):
    """While sharing is on: send the card to a live link whose turtle reads cards when it changed or once a day.
    When it is off: withdraw it from every link that got one (retried on every sync until it is sent)."""
    link = st.links[lid]
    if link["state"] != "live" or not reads_cards(link.get("version")) or not st.consent.get("on") \
            or st.consent.get("paused"):
        return                       # a paused mesh sends nothing; a withdrawal waits for the next sync
    card = own_card(st)
    if card is None:
        if link.get("card_sent"):
            send(st, lid, "uncard")
            link.pop("card_sent", None)
            st.save()
        return
    digest = hashlib.sha256(_canon(card)).hexdigest()[:16]
    base = hashlib.sha256(_canon(dict(card, avail="shown" if card["avail"] else ""))).hexdigest()[:16]
    sent = link.get("card_sent") or {}
    age = now() - sent.get("t", 0)
    if sent.get("digest") == digest and age < CARD_RESEND:
        return
    if sent.get("base") == base and age < PRESENCE_EVERY:
        return                       # only free/busy changed, and it was sent less than 15 minutes ago
    fields = {**card, "until": int(now()) + CARD_LIFE}
    ident = st.identity()
    sig = ed25519.sign(bytes.fromhex(ident["seed"]), card_bytes(link["tag"], fields)).hex()
    send(st, lid, "card", **fields, sig=sig)
    link["card_sent"] = {"digest": digest, "base": base, "t": int(now())}
    st.save()


def cmd_ability_set(st: Store, on: bool, agree: str = "", presence=None):
    if on or presence:
        need_current(st)             # turning it off (or free/busy off) never needs anything: cutting is always allowed
    a = dict(st.consent.get("ability") or {})
    if on:
        if agree != ABILITY_VERSION:
            raise Refused("read the ability-card text (`organism mesh ability show`) and agree to its current "
                          f"version ({ABILITY_VERSION})")
        a.update(on=True, agreed=ABILITY_VERSION, since=iso())
        if presence is not None:
            a["presence"] = bool(presence)
    elif presence is not None:
        a["presence"] = bool(presence)
    else:
        a.update(on=False, presence=False)
    st.consent["ability"] = a
    st.save()
    st.log(None, "local", "ability", "on" if a.get("on") else "off", presence=bool(a.get("presence")))
    for lid in list(st.links):          # withdraw (or send the changed card) now; sync retries what fails
        try:
            card_upkeep(st, lid)
        except Exception:  # noqa: BLE001  (one link's trouble never stops the others)
            pass
    return cmd_ability_show(st)


def cmd_ability_show(st: Store) -> dict:
    a = st.consent.get("ability") or {}
    return {"on": ability_on(st), "presence": bool(a.get("presence")), "version": ABILITY_VERSION,
            "lines": ABILITY_LINES, "presence_line": PRESENCE_LINE,
            "card": own_card(st) if ability_on(st) else None,
            "would_send": own_card(st) if ability_on(st) else _preview(st),
            "shared_with": sorted(l.get("name") or l["id"] for l in st.links.values() if l.get("card_sent"))}


def _preview(st: Store):
    """What would be sent if sharing were on (the 'see exactly what is shared' preview), without the free/busy field
    unless that is on too."""
    f = _read(st.root / "ability.json", None)
    if not isinstance(f, dict):
        return None
    try:
        c = {"model": f["model"] if f["model"] in CARD_MODELS else "unknown",
             "ctx": f["ctx"] if f["ctx"] in CARD_WINDOWS else 0,
             "tools": sorted(t for t in f["tools"] if t in CARD_TOOLS), "avail": ""}
    except (KeyError, TypeError):
        return None
    if (st.consent.get("ability") or {}).get("presence"):
        c["avail"] = "busy" if f.get("busy") else "free"
    return c


def cmd_sync(st: Store):
    if not st.consent.get("on") or st.consent.get("paused") or not agreed_ok(st):
        return {"accepted": 0}
    n = 0
    for lid in list(st.links):
        try:                       # one link's trouble never stops the others
            n += receive(st, lid)
            link = st.links[lid]
            # 0.1.7: after an update, say hello once more so the other turtle knows this one reads messages (links
            # made before 0.1.7 have no hello_v; their first sync re-announces once)
            if link["state"] == "live" and link.get("hello_v") != app_version() \
                    and agreed_ok(st, internet=link.get("carrier") == "internet"):
                send_hello(st, lid)
            card_upkeep(st, lid)
        except Exception as e:     # noqa: BLE001
            try:
                st.log(lid, "in", "unknown", "error", note=type(e).__name__)
            except Exception:      # noqa: BLE001
                pass
    try:                           # 0.2 M3: start the next offer, read arrived pieces (finished outside the lock)
        SHARE_JOBS.extend(_share().upkeep(st))
    except Exception as e:         # noqa: BLE001
        st.log(None, "local", "share", "error", note=type(e).__name__)
    return {"accepted": n}


def remove_own_notes(link: dict):
    """Our notes and then the empty folders (ours, the link's, turtle-mesh) in the shared folder; never follows links."""
    if not ((link.get("folder") or link.get("carrier") == "internet") and link.get("tag") and link.get("role")):
        return
    try:
        box = plain_dir(link, link["role"])
    except Refused:
        return
    own_files(box, keep=0)
    if link.get("carrier") == "internet":       # our private copies of the other turtle's notes go too
        try:
            own_files(plain_dir(link, "b" if link["role"] == "a" else "a"), keep=0)
        except Refused:
            pass
    try:
        for n in os.listdir(box):
            if n.startswith(".") and n.endswith(".tmp") and stat.S_ISREG(os.lstat(box / n).st_mode):
                os.unlink(box / n)
    except OSError:
        pass
    for d in (box, box.parent, box.parent.parent):
        try:
            os.rmdir(d)          # only if empty
        except OSError:
            break


def cmd_block(st: Store, lid: str):
    link = need_link(st, lid)
    link["state"] = "blocked"
    link["note"] = "Paused by you. Nothing from this turtle is read and nothing is sent to it."
    link.pop("pending", None)
    st.save()
    remove_own_notes(link)
    st.log(lid, "local", "block", "done")


def cmd_resume(st: Store, lid: str):
    link = need_link(st, lid)
    if link["state"] not in ("paused", "blocked"):
        raise Refused("this link isn't paused or blocked")
    if link.get("identity_changed"):
        raise Refused("a different turtle answered on this link; remove it and send a new invite instead")
    link["state"] = "live" if link.get("peer_pub") and link.get("secret") else "waiting"
    if not link.get("secret"):
        link["state"] = "contact"
    link["note"] = None
    link.get("counts", {}).pop("slip", None)
    st.save()
    st.log(lid, "local", "resume", "done")


def cmd_remove(st: Store, lid: str):
    link = need_link(st, lid)
    remove_own_notes(link)
    del st.links[lid]
    if lid == "jimmy":
        st.consent["jimmy_removed"] = True
    st.save()
    st.log(lid, "local", "remove", "done")


def cmd_leave(st: Store):
    for link in st.links.values():
        remove_own_notes(link)
    for n in ("links.json", "identity.json", "ledger.jsonl", "consent.json", "links.json.tmp", "consent.json.tmp",
              "identity.json.tmp", ".lock"):
        try:
            (st.root / n).unlink()
        except FileNotFoundError:
            pass
    st.links, st.consent = {}, {"on": False}


def public_link(link: dict) -> dict:
    keep = ("id", "name", "subtitle", "state", "fingerprint", "version", "last_seen", "last_ping", "last_pong",
            "note", "created_at")
    out = {k: link.get(k) for k in keep if link.get(k) is not None}
    # 0.2 M3 (check M6): the name the person knew it by; a later self-chosen name is shown beside it, never instead
    known = link.get("label") or link.get("first_name")
    if known and link.get("name") and known != link.get("name"):
        out["name"], out["says_name"] = known, link["name"]
    out["carrier"] = link.get("carrier", "folder") if link["state"] != "contact" else None
    # verified: the other turtle's key came inside the code-locked pairing card and its hello matched it, so the
    # fingerprint compare already happened (the code is the shared secret); folder links compare by hand
    out["verified"] = bool(link.get("verified") and link.get("peer_pub") and link["state"] == "live")
    out["dot"] = {"live": "green", "waiting": "yellow"}.get(link["state"], "gray")
    out["contact_only"] = link["state"] == "contact"
    out["folder_name"] = Path(link["folder"]).name if link.get("folder") else None
    out["waiting_reply"] = bool(link.get("pending"))
    out["unread"] = int(link.get("unread", 0))
    if out.get("note", "").startswith("Blocked by you."):         # links paused before 0.1.7 said "Blocked"
        out["note"] = "Paused by you." + out["note"][len("Blocked by you."):]
    out["reads_messages"] = version_tuple(link.get("version")) >= MESSAGES_FROM
    try:
        out["reads_shares"] = _share().reads_shares(link.get("version"))
    except Exception:              # noqa: BLE001
        out["reads_shares"] = False
    c = link.get("card")
    if c and c.get("until", 0) > now():          # what that turtle shares about itself (a claim, not a trust mark)
        out["card"] = {f: c[f] for f in ("model", "ctx", "tools", "avail")}
    out["card_shared"] = bool(link.get("card_sent"))
    j = jimmy_card()
    out["is_jimmy"] = link["id"] == "jimmy" or bool(j and j["pub"] and link.get("peer_pub") == j["pub"])
    if out["is_jimmy"]:
        out["subtitle"] = j["subtitle"] if j else "Originator turtle"
    elif "jimmy" in (link.get("name") or "").lower() or "originator" in (link.get("name") or "").lower():
        out["subtitle"] = "Not the Originator turtle"
    elif link.get("via_jimmy"):
        out["subtitle"] = "Joined via Jimmy"
    if link.get("via_jimmy"):
        # Jimmy's view of a turtle that joined through its door: online = it reached Jimmy in the last 5 minutes
        last = max(int(link.get("net_seen") or 0), _ts(link.get("last_seen")))
        out["joined_via_jimmy"] = True
        out["online"] = link["state"] == "live" and now() - last < ONLINE_S
        out["last_online"] = iso(last) if last else None
        out["dot"] = "green" if out["online"] else "gray"
    return out


def _ts(v) -> int:
    try:
        return calendar.timegm(time.strptime(v, "%Y-%m-%dT%H:%M:%SZ"))
    except (TypeError, ValueError):
        return 0


def cmd_status(st: Store) -> dict:
    ident = st.identity()
    me = None
    if ident and st.consent.get("on"):
        me = {"name": st.consent.get("name"), "fingerprint": fingerprint(ident["pub"])}
    cur = consent_current(st)
    return {"on": bool(st.consent.get("on")), "paused": bool(st.consent.get("paused")),
            "explain_version": EXPLAIN_VERSION, "agreed_version": st.consent.get("agreed"),
            "needs_new_agreement": bool(st.consent.get("on") and not agreed_ok(st)),
            # one consent: current = everything (pings, projects, internet) agreed in its current version; when the
            # mesh is on but this is false, the app asks once more with one line + Agree (only before a new surface)
            "consent": {"version": consent_version(), "current": cur,
                        "new_line": None if cur or not st.consent.get("on") else new_line(st)},
            "me": me, "links": [public_link(l) for l in st.links.values() if l["state"] != "pairing"],
            "jimmy": jimmy_status(st),
            "pairing": [{"id": l["id"], "code": l.get("pair_code"), "until": l.get("pair_until")}
                        for l in st.links.values() if l["state"] == "pairing" and l.get("pair_until", 0) > now()],
            "limits": {"message_bytes": MAX_MSG, "in_per_day": IN_DAY, "out_per_day": OUT_DAY,
                       "bad_notes_before_pause": SLIP_DAY},
            "share_active": _share_active(st)}


def _share_active(st: Store) -> bool:
    """Something is being sent or arriving (the app syncs more often then)."""
    try:
        return bool(st.consent.get("on")) and _share().active(st.root)
    except Exception:              # noqa: BLE001
        return False


def cmd_card(st: Store) -> dict:
    need_on(st)
    ident = st.identity()
    return {"protocol": PROTOCOL, "name": st.consent.get("name"), "public_key": ident["pub"],
            "fingerprint": fingerprint(ident["pub"])}


# ---------------------------------------------------------------- one consent (0.1.6)

NEW_LINE = "New: your Mac connects directly to people you link with; they can see your internet address."
NEW_LINE_MESSAGES = "New: you can send turtles you link with short messages and invitations to your projects."
NEW_LINE_SHARING = ("New: you can share finished work (a picture, a video, a document, an app) with turtles you link with; "
                    "what they share with you is checked and kept apart.")


def new_line(st: Store) -> str:
    """The one line shown when asking once more: what is new since what this person agreed to."""
    pc = project_consent(st.root)
    if pc.get("net_agreed") == _project().NET_EXPLAIN_VERSION and st.consent.get("agreed") in EXPLAIN_MESSAGES:
        return NEW_LINE_SHARING
    if pc.get("net_agreed") == _project().NET_EXPLAIN_VERSION and st.consent.get("agreed") in EXPLAIN_PINGS_ONLY:
        return NEW_LINE_MESSAGES
    return NEW_LINE


def _project():
    import project as P            # noqa: E402  (projects: their own store and consent; no sockets there either)
    return P


def _share():
    import share as S              # noqa: E402  (0.2 M3 sharing artifacts: offers, pieces, the quarantine hand-off)
    return S


def consent_version() -> str:
    P = _project()
    return hashlib.sha256(json.dumps([CONSENT_LINES, EXPLAIN_VERSION, P.EXPLAIN_VERSION,
                                      P.NET_EXPLAIN_VERSION]).encode()).hexdigest()[:12]


def consent_text() -> dict:
    P = _project()
    return {"version": consent_version(), "title": "Turtle mesh", "lines": CONSENT_LINES, "new_line": NEW_LINE_SHARING,
            "details": [{"title": "Pings", "version": EXPLAIN_VERSION,
                         "sections": [{"heading": h, "text": t} for h, t in EXPLAIN]},
                        {"title": "Projects", "version": P.EXPLAIN_VERSION,
                         "sections": [{"heading": h, "text": t} for h, t in P.EXPLAIN]},
                        {"title": "Internet connections", "version": P.NET_EXPLAIN_VERSION,
                         "sections": [{"heading": h, "text": t} for h, t in P.NET_EXPLAIN]}]}


def project_consent(root: Path) -> dict:
    return _read(root / "projects" / "consent.json", {})       # project.home() is <mesh home>/projects


def consent_current(st: Store) -> bool:
    P = _project()
    pc = project_consent(st.root)
    return bool(st.consent.get("on") and st.consent.get("agreed") == EXPLAIN_VERSION
                and st.consent.get("all_agreed") == consent_version()
                and pc.get("agreed") == P.EXPLAIN_VERSION and pc.get("net_agreed") == P.NET_EXPLAIN_VERSION)


def cmd_on_all(st: Store, agree: str, name: str):
    """The one consent: pings, projects and internet connections, each recording its own version."""
    P = _project()
    if _moved_away():
        raise Refused("this turtle was moved to another Mac: the turtle there uses this identity now")
    if agree != consent_version():
        raise Refused(f"read `organism mesh consent` first; agree with --agree-all {consent_version()}")
    name = clean_name(name or "") or st.consent.get("name") or project_consent(st.root).get("name") or ""
    if not name:
        raise Refused("give your turtle a name others will see (--name)")
    if not (st.consent.get("on") and st.consent.get("agreed") == EXPLAIN_VERSION):
        cmd_on(st, EXPLAIN_VERSION, name)
    st.consent.update(paused=False, all_agreed=consent_version(), all_agreed_at=iso())
    st.save()
    with P.Home(st.root / "projects", create=True) as h:
        if not (h.consent.get("on") and h.consent.get("agreed") == P.EXPLAIN_VERSION and h.identity()):
            cap = (h.consent.get("outer") or {}).get("walls_out_day_all")
            P.cmd_on(h, P.EXPLAIN_VERSION, h.consent.get("name") or name, cap)
        P.cmd_net_on(h, P.NET_EXPLAIN_VERSION)
    st.log(None, "local", "consent", "agreed", version=consent_version(), pings=EXPLAIN_VERSION,
           projects=P.EXPLAIN_VERSION, internet=P.NET_EXPLAIN_VERSION)
    return cmd_status(st)


def cmd_switch(st: Store, on: bool):
    """The on/off switch: off pauses pings and projects (nothing read or sent, turtle-net stopped); on resumes them
    when everything is still agreed. Keys, links and records stay."""
    P = _project()
    need_on(st)
    if on and _moved_away():
        raise Refused("this turtle was moved to another Mac: the turtle there uses this identity now")
    if on and not agreed_ok(st):
        raise Refused("the explanation changed; agree again first")
    st.consent["paused"] = not on
    st.save()
    if (st.root / "projects").is_dir():
        with P.Home(st.root / "projects") as h:
            if h.identity() and h.consent.get("agreed"):
                h.consent["on"] = on and h.consent.get("agreed") == P.EXPLAIN_VERSION
                h.save_consent()
    st.log(None, "local", "on" if on else "off", "done")
    return cmd_status(st)


# ---------------------------------------------------------------- internet links (0.1.6; sockets live in net.py)

def _canon(o) -> bytes:
    return json.dumps(o, sort_keys=True, separators=(",", ":")).encode()


def make_binding(st: Store, endpoint: str, relay) -> dict:
    """The transport binding, signed by this turtle's mesh key: `endpoint` (its turtle-net key) belongs to it."""
    P = _project()
    if not _hex(endpoint, 64):
        raise Refused("turtle-net gave no endpoint")
    b = {"endpoint": endpoint, "relay": relay or "", "not_after": int(now()) + P.BINDING_LIFE}
    b["sig"] = ed25519.sign(bytes.fromhex(st.identity()["seed"]), P.TRANSPORT_CTX + P.canon(b)).hex()
    return b


def ping_card(st: Store, endpoint: str, relay, secret_hex=None) -> dict:
    """What this turtle sends inside a pairing code: name, mesh key, a transport binding signed by the mesh key, and
    (inviter only) the link secret. The pairing channel is locked by the code, so only the code holder reads it."""
    ident = st.identity()
    seed = bytes.fromhex(ident["seed"])
    b = make_binding(st, endpoint, relay)
    c = {"kind": "turtle-ping-card", "v": 1, "name": st.consent.get("name") or "Turtle", "pub": ident["pub"],
         "net": b, "at": int(now())}
    if secret_hex:
        c["secret"] = secret_hex
    c["sig"] = ed25519.sign(seed, CARD_CTX + _canon(c)).hex()
    return c


def check_ping_card(c, with_secret: bool) -> dict:
    P = _project()
    want = {"kind", "v", "name", "pub", "net", "at", "sig"} | ({"secret"} if with_secret else set())
    if not isinstance(c, dict) or set(c) != want or c["kind"] != "turtle-ping-card" or c["v"] != 1 \
            or not (isinstance(c["name"], str) and 0 < len(c["name"]) <= NAME_MAX) or not _hex(c["pub"], 64) \
            or not isinstance(c["at"], int) or not _hex(c["sig"], 128) \
            or (with_secret and not _hex(c["secret"], 64)):
        raise Refused("the other turtle's card is not valid")
    body = {k: c[k] for k in c if k != "sig"}
    if not ed25519.verify(bytes.fromhex(c["pub"]), CARD_CTX + _canon(body), bytes.fromhex(c["sig"])):
        raise Refused("the other turtle's card signature does not check out")
    try:
        P.check_binding(c["net"], c["pub"])
    except P.Refused as e:
        raise Refused(str(e))
    c["name"] = clean_name(c["name"]) or "Turtle"
    return c


def start_pairing(st: Store, code: str, secret_hex: str) -> dict:
    """Inviter: a link waiting for its code to be used (10 minutes)."""
    lid = new_id(st)
    st.links[lid] = {"id": lid, "role": "a", "secret": secret_hex, "tag": tag_of(bytes.fromhex(secret_hex)),
                     "carrier": "internet", "state": "pairing", "pair_code": code, "pair_until": int(now()) + 600,
                     "name": "Invited turtle", "created_at": iso()}
    st.save()
    st.log(lid, "local", "invite", "code made", carrier="internet")
    return {"id": lid, "code": code, "expires_in_minutes": 10}


def pairing_done(st: Store, lid: str, card) -> dict:
    """Inviter: the code was used. The joiner's card (key + binding) arrived inside the code-locked channel."""
    link = st.links[lid]
    try:
        c = check_ping_card(card, with_secret=False)
    except Refused as e:
        st.log(lid, "in", "pairing", "refused", why=str(e))
        del st.links[lid]
        st.save()
        return {}
    if any(l.get("peer_pub") == c["pub"] and l["state"] in ("live", "waiting") and l["id"] != lid
           for l in st.links.values()):
        st.log(lid, "in", "pairing", "ignored", why="already linked with this turtle", fingerprint=fingerprint(c["pub"]))
        del st.links[lid]
        st.save()
        return {}
    link.update(state="waiting", peer_pub=c["pub"], fingerprint=fingerprint(c["pub"]), name=c["name"],
                net_peer=c["net"], verified=True)
    for k in ("pair_code", "pair_until"):
        link.pop(k, None)
    st.save()
    st.log(lid, "in", "pairing", "paired", name=c["name"], fingerprint=link["fingerprint"])
    send_hello(st, lid)
    return {"id": lid}


def pairing_failed(st: Store, lid: str, why: str):
    st.links.pop(lid, None)
    st.save()
    st.log(lid, "local", "pairing", "failed", why=str(why)[:200])


def joined_by_code(st: Store, card) -> dict:
    """Joiner: the inviter's card (with the link secret) arrived inside the code-locked channel."""
    c = check_ping_card(card, with_secret=True)
    secret = bytes.fromhex(c["secret"])
    tag = tag_of(secret)
    if any(l.get("tag") == tag for l in st.links.values()):
        raise Refused("this code is already used on this turtle")
    lid = new_id(st)
    st.links[lid] = {"id": lid, "role": "b", "secret": c["secret"], "tag": tag, "carrier": "internet",
                     "state": "waiting", "peer_pub": c["pub"], "fingerprint": fingerprint(c["pub"]),
                     "name": c["name"], "net_peer": c["net"], "verified": True, "created_at": iso()}
    st.save()
    st.log(lid, "local", "join", "paired", carrier="internet", name=c["name"], fingerprint=fingerprint(c["pub"]))
    send_hello(st, lid)
    return {"kind": "turtle", "id": lid, "name": c["name"], "fingerprint": fingerprint(c["pub"]), "verified": True}


def net_links(root: Path = None):
    """(tags, waiting): turtle-net config for internet links, read from disk without the lock (net.py merges it with
    the projects' config). A blocked, paused or removed link, or one whose binding expired, is simply absent."""
    P = _project()
    root = root or home()
    consent = _read(root / "consent.json", {"on": False})
    links = _read(root / "links.json", {})
    if not consent.get("on") or consent.get("paused") or consent.get("agreed") != EXPLAIN_VERSION or _moved_away():
        return {}, False
    tags, waiting = {}, False
    for link in links.values():
        if link.get("carrier") != "internet":
            continue
        if link.get("state") == "pairing":
            waiting = waiting or link.get("pair_until", 0) > now() - 60
            continue
        if link.get("state") not in ("live", "waiting"):
            continue
        try:
            b = P.check_binding(link.get("net_peer"), link.get("peer_pub", ""))
        except (Refused, P.Refused, ValueError, TypeError):
            continue
        peer = "b" if link["role"] == "a" else "a"
        pv = {"accept": [f"{peer}/"], "relay": b["relay"] or None}
        serve = [f"{link['role']}/"]
        if not link.get("via_jimmy") and link.get("state") == "live":
            try:                   # 0.2 M3: a shared item's pieces (one offer at a time per link)
                x = _share().net_extras(root, link)
            except Exception:      # noqa: BLE001
                x = {}
            if x.get("serve"):
                serve.append(f"{link['role']}/x/")
            if x.get("fetch"):
                S = _share()
                pv["accept"].append(f"{peer}/x/")
                pv.update(day_bytes=S.NET_DAY_BYTES, day_files=S.NET_DAY_FILES)
        if link.get("via_jimmy"):
            act = _activity(link)
            quiet = now() - (act or _ts(link.get("created_at"))) > QUIET_S
            pv.update(JOINED_BUDGET, pull_every=QUIET_PULL if quiet else 0)
        tags[link["tag"][:20]] = {"serve": serve, "peers": {b["endpoint"]: pv}}
    return tags, waiting


def _net():
    import net                     # noqa: E402  (the only module that starts turtle-net or opens its socket)
    return net


def wants_net(st: Store) -> bool:
    return any(l.get("carrier") == "internet" for l in st.links.values()) \
        or bool(st.consent.get("jimmy_link")) or is_me_jimmy(st)


# ---------------------------------------------------------------- Jimmy's door (0.1.8; sockets live in net.py)

def is_me_jimmy(st: Store) -> bool:
    ident = st.identity()
    j = jimmy_card()
    return bool(ident and j and j["pub"] and ident.get("pub") == j["pub"])


def _activity(link) -> int:
    """When a joined turtle last really reached Jimmy (its turtle-net asked us something, or a note of it arrived).
    Knocks do not count: anyone can knock."""
    return max(int(link.get("net_seen") or 0), _ts(link.get("last_seen")))


def _evictable(links: dict, t: int):
    """Who makes room when Jimmy is full: the oldest joiner that never reached Jimmy, else the one offline longest
    (at least EVICT_OFFLINE); None = nobody, Jimmy is full."""
    joined = [(i, l) for i, l in links.items() if l.get("via_jimmy") and l.get("state") != "blocked"]
    never = sorted((_ts(l.get("created_at")), i) for i, l in joined if not _activity(l))
    if never:
        return never[0][1]
    old = sorted((_activity(l), i) for i, l in joined if t - _activity(l) > EVICT_OFFLINE)
    return old[0][1] if old else None


def jimmy_door_full(root: Path = None) -> bool:
    """Jimmy's door answers new turtles 'not taking new turtles right now': the day's joins are used up, or it holds
    JOINED_MAX turtles and none can make room. Read from disk (net.py hands it to turtle-net)."""
    root = root or home()
    consent = _read(root / "consent.json", {})
    d = consent.get("jimmy_door") or {}
    if d.get("day") == today() and d.get("joins", 0) >= JOINS_DAY:
        return True
    links = _read(root / "links.json", {})
    return sum(1 for l in links.values() if l.get("via_jimmy")) >= JOINED_MAX and _evictable(links, int(now())) is None


def jimmy_door(root: Path = None) -> bool:
    """Jimmy's own turtle (identity key = the key in Jimmy's card) takes knocks while its mesh is on, agreed and not
    paused. Read from disk without the lock (net.py hands it to turtle-net with the allow-list)."""
    root = root or home()
    consent = _read(root / "consent.json", {"on": False})
    ident = _read(root / "identity.json", None)
    j = jimmy_card()
    return bool(consent.get("on") and not consent.get("paused") and consent.get("agreed") == EXPLAIN_VERSION
                and ident and j and j["pub"] and ident.get("pub") == j["pub"])


def jimmy_wanted(st: Store) -> bool:
    """The user's side: connected to Jimmy only while the yes to JIMMY_LINES stands, the mesh is on (not paused), the
    one consent is current, Jimmy is in the contacts and its card carries a binding that checks out."""
    j = jimmy_card()
    return bool((st.consent.get("jimmy_link") or {}).get("agreed") == JIMMY_VERSION and st.consent.get("on")
                and not st.consent.get("paused") and agreed_ok(st, internet=True) and consent_current(st)
                and "jimmy" in st.links and j and j.get("net") and not is_me_jimmy(st))


def jimmy_link_open(st: Store):
    """A fresh internet link with Jimmy on the 'jimmy' contact: a new link secret (sent to Jimmy inside the knock), Jimmy's
    key and binding from its card. Our hello waits in our outbox until Jimmy pulls it."""
    j = jimmy_card()
    old = st.links.get("jimmy") or {"id": "jimmy", "created_at": iso()}
    secret = secrets.token_bytes(32)
    link = {k: old[k] for k in ("id", "created_at") if k in old}
    link.update(name=old.get("name") or "Jimmy", subtitle=j["subtitle"], role="a", secret=secret.hex(),
                tag=tag_of(secret), carrier="internet", state="waiting", peer_pub=j["pub"],
                fingerprint=j["fingerprint"], net_peer=j["net"], jimmy_joined=True, joined_at=iso())
    st.links["jimmy"] = link
    st.save()
    st.log("jimmy", "local", "jimmy", "connecting", fingerprint=j["fingerprint"])
    send_hello(st, "jimmy")


def jimmy_close(st: Store, why: str):
    """Cut the link with Jimmy here, whatever Jimmy heard: our notes go, the contact card stays."""
    link = st.links.get("jimmy")
    if not (link and link.get("jimmy_joined")):
        return
    remove_own_notes(link)
    keep = {k: link[k] for k in ("id", "name", "subtitle", "peer_pub", "fingerprint", "created_at") if k in link}
    st.links["jimmy"] = {**keep, "state": "contact", "note": None}
    st.save()
    st.log("jimmy", "local", "jimmy", "disconnected", note=why)


def jimmy_knock_card(st: Store, endpoint: str, relay) -> dict:
    """The knock: our ping card with the link secret (signed by our key, binding included) and how far we read Jimmy's
    notes (so a Jimmy that forgot us goes on numbering after them)."""
    link = st.links["jimmy"]
    return {"kind": "turtle-jimmy-knock", "v": 1, "card": ping_card(st, endpoint, relay, secret_hex=link["secret"]),
            "seq": int(link.get("in_seq", 0))}


def jimmy_bye_card(st: Store):
    link = st.links.get("jimmy") or {}
    ident = st.identity()
    if not (link.get("jimmy_joined") and link.get("tag") and ident):
        return None
    b = {"kind": "turtle-jimmy-bye", "v": 1, "pub": ident["pub"], "tag": link["tag"], "at": int(now())}
    b["sig"] = ed25519.sign(bytes.fromhex(ident["seed"]), JIMMY_BYE_CTX + _canon(b)).hex()
    return b


def jimmy_after(st: Store):
    """After on/off/pause/block/resume/remove/leave/consent: the Jimmy link follows (best effort; never stops the
    command). Knocks and goodbyes are queued here and sent by net.run_after once the lock is released."""
    if not (st.consent.get("jimmy_link") or (st.links.get("jimmy") or {}).get("jimmy_joined")):
        return
    try:
        _net().jimmy_upkeep(st)
    except Exception as e:  # noqa: BLE001
        if (st.links.get("jimmy") or {}).get("jimmy_joined") and not jimmy_wanted(st):
            jimmy_close(st, f"cut here ({type(e).__name__})")


def jimmy_knock_result(st: Store, job: dict, err):
    if job["op"] == "bye":
        st.log("jimmy", "out", "goodbye", "not delivered" if err else "sent", **({"note": err[:200]} if err else {}))
        return
    link = st.links.get("jimmy")
    if not link or link.get("tag") != job.get("tag"):
        return                     # disconnected meanwhile
    prev = link.get("knock_error")
    if err and err.startswith("Jimmy is not taking"):
        err = "Jimmy is not taking new turtles right now; Turtle tries again later."
    elif err:
        err = f"Jimmy's turtle could not be reached ({err[:120]}); Turtle tries again later."
    if err:
        link["knock_error"] = err
    else:
        link.pop("knock_error", None)
    if err != prev or not err:     # a run of failed retries is one record entry, not one per try
        st.log("jimmy", "out", "knock", "not delivered" if err else "sent", **({"note": err} if err else {}))


def _door_count(st: Store, key: str) -> int:
    d = st.consent.setdefault("jimmy_door", {})
    if d.get("day") != today():
        d.clear()
        d["day"] = today()
    return d.get(key, 0)


def _door_bump(st: Store, key: str):
    _door_count(st, key)
    st.consent["jimmy_door"][key] = st.consent["jimmy_door"].get(key, 0) + 1


def jimmy_take(st: Store, frm, knock):
    """Jimmy's side: one knock handed over by turtle-net. Data only: it can add, refresh or remove one joined turtle,
    nothing else. Refused knocks are counted, not logged one by one (strangers can knock)."""
    if not is_me_jimmy(st) or not st.consent.get("on") or st.consent.get("paused") or not agreed_ok(st, internet=True):
        return
    try:                          # the caller saves once per pass
        kind = knock.get("kind") if isinstance(knock, dict) else None
        if kind == "turtle-jimmy-knock":
            _jimmy_join(st, frm, knock)
        elif kind == "turtle-jimmy-bye":
            _jimmy_bye(st, knock)
        else:
            raise Refused("unknown knock")
    except (Refused, ValueError, TypeError, KeyError):
        _door_bump(st, "refused")


def _jimmy_join(st: Store, frm, knock):
    if set(knock) != {"kind", "v", "card", "seq"} or knock["v"] != 1 or type(knock["seq"]) is not int \
            or not 0 <= knock["seq"] < 10 ** 9 or not _hex(frm, 64):
        raise Refused("bad knock")
    c = check_ping_card(knock["card"], with_secret=True)
    if c["net"]["endpoint"] != frm:
        raise Refused("knock from another address than its card")
    if c["pub"] == st.identity()["pub"]:
        raise Refused("own key")
    if any(l.get("peer_pub") == c["pub"] and l.get("state") == "blocked" for l in st.links.values()):
        raise Refused("you paused this turtle")      # never replaced or refreshed behind the owner's back
    tag = tag_of(bytes.fromhex(c["secret"]))
    same = next((l for l in st.links.values() if l.get("tag") == tag), None)
    if same:
        if not (same.get("via_jimmy") and same.get("peer_pub") == c["pub"]):
            raise Refused("tag in use")
        same.update(net_peer=c["net"], name=c["name"], knock_at=int(now()),
                    out_seq=max(int(same.get("out_seq", 0)), knock["seq"]))
        return
    for lid, l in list(st.links.items()):          # the same turtle with an older link (lost goodbye): replaced
        if l.get("via_jimmy") and l.get("peer_pub") == c["pub"]:
            remove_own_notes(l)
            del st.links[lid]
            st.log(lid, "local", "jimmy", "replaced", note="the same turtle joined again")
    if _door_count(st, "joins") >= JOINS_DAY:
        raise Refused("too many today")
    if sum(1 for l in st.links.values() if l.get("via_jimmy")) >= JOINED_MAX:
        out = _evictable(st.links, int(now()))
        if not out:
            raise Refused("full")
        remove_own_notes(st.links[out])
        del st.links[out]
        st.log(out, "local", "jimmy", "made room", note="never reached Jimmy, or offline for a week")
    _door_bump(st, "joins")
    lid = new_id(st)
    # live at once: the knock came over a connection to its own endpoint, whose binding its key signed, so its key is
    # known; its hello must carry the same key or the link pauses (as on every link)
    st.links[lid] = {"id": lid, "role": "b", "secret": c["secret"], "tag": tag, "carrier": "internet", "state": "live",
                     "peer_pub": c["pub"], "fingerprint": fingerprint(c["pub"]), "name": c["name"],
                     "net_peer": c["net"], "via_jimmy": True, "created_at": iso(), "knock_at": int(now()),
                     "out_seq": knock["seq"]}
    st.save()
    st.log(lid, "in", "knock", "joined", name=c["name"], fingerprint=fingerprint(c["pub"]))
    send_hello(st, lid)


def _jimmy_bye(st: Store, b):
    if not isinstance(b, dict) or set(b) != {"kind", "v", "pub", "tag", "at", "sig"} or b["v"] != 1 \
            or not (_hex(b["pub"], 64) and _hex(b["tag"], 24) and _hex(b["sig"], 128)) or type(b["at"]) is not int:
        raise Refused("bad goodbye")
    lid = next((i for i, l in st.links.items() if l.get("via_jimmy") and l.get("tag") == b["tag"]
                and l.get("peer_pub") == b["pub"]), None)
    if not lid:
        raise Refused("no such turtle")
    body = {k: b[k] for k in b if k != "sig"}
    if not ed25519.verify(bytes.fromhex(b["pub"]), JIMMY_BYE_CTX + _canon(body), bytes.fromhex(b["sig"])):
        raise Refused("goodbye signature does not check out")
    remove_own_notes(st.links[lid])
    del st.links[lid]
    st.log(lid, "in", "knock", "left", note="the turtle disconnected from Jimmy")


def jimmy_seen(st: Store, seen: dict):
    """Jimmy's side: when each joined turtle last reached Jimmy (from turtle-net); forget those silent for 30 days."""
    t = int(now())
    for lid, l in list(st.links.items()):
        if not l.get("via_jimmy") or l.get("state") == "blocked":
            continue      # a turtle Jimmy's owner paused stays paused (never forgotten, so it cannot rejoin live)
        ep = (l.get("net_peer") or {}).get("endpoint")
        v = seen.get(ep) if isinstance(seen, dict) else None
        if type(v) is int and v > int(l.get("net_seen") or 0):
            l["net_seen"] = min(v, t)
        act = _activity(l)
        if (act and t - act > JOINED_FORGET) or (not act and t - _ts(l.get("created_at")) > NEVER_ONLINE_FORGET):
            remove_own_notes(l)
            del st.links[lid]
            st.log(lid, "local", "jimmy", "forgotten",
                   note="no word for 30 days" if act else "never reached Jimmy in 2 days")
    st.save()


def jimmy_status(st: Store) -> dict:
    j = jimmy_card()
    if is_me_jimmy(st):
        return {"is_me": True, "door": jimmy_door(st.root) if st.root.is_dir() else False,
                "joined": sum(1 for l in st.links.values() if l.get("via_jimmy")),
                "refused_today": (st.consent.get("jimmy_door") or {}).get("refused", 0)
                if (st.consent.get("jimmy_door") or {}).get("day") == today() else 0,
                "test_card": bool(j and j.get("test"))}
    agreed = (st.consent.get("jimmy_link") or {}).get("agreed") == JIMMY_VERSION
    link = st.links.get("jimmy") or {}
    joined = bool(link.get("jimmy_joined"))
    why = None
    if not (j and j["pub"]):
        why = "Jimmy's card is missing from this copy of Turtle."
    elif not j.get("net"):
        why = "This copy of Turtle doesn't have Jimmy's internet address yet."
    if joined and link.get("state") == "live":
        state, label = "connected", "Connected to Jimmy"
    elif joined and link.get("state") == "waiting":
        state, label = "waiting", "Waiting for Jimmy"
        if not link.get("knock_error") and int(link.get("knock_tries") or 0) >= 2:
            why = "Jimmy hasn't answered yet. It may be offline or not taking new turtles; Turtle keeps trying."
    else:
        state, label = "off", "Not connected"
        if joined and link.get("note"):
            why = link["note"]
        elif agreed and (not st.consent.get("on") or st.consent.get("paused")):
            why = "Turtle mesh is off; turning it on reconnects."
    return {"is_me": False, "available": bool(j and j.get("net")), "agreed": agreed, "state": state,
            "label": label, "why": why, "version": JIMMY_VERSION, "lines": JIMMY_LINES,
            "fingerprint": (j or {}).get("fingerprint"), "test_card": bool(j and j.get("test")),
            "last_knock": iso(link["knocked_at"]) if link.get("knocked_at") else None,
            "knock_problem": link.get("knock_error") if joined and link.get("state") != "blocked" else None}


def cmd_jimmy(st: Store, args) -> dict:
    sub = args[0] if args and not args[0].startswith("--") else "show"
    if sub == "show":
        return jimmy_status(st)
    if sub == "connect":
        need_current(st, internet=True)
        if not consent_current(st):
            raise Refused("turn the mesh on first (one Agree covers it)")
        if arg(args, "--agree", "") != JIMMY_VERSION:
            raise Refused(f"read `organism mesh jimmy show` first; agree with --agree {JIMMY_VERSION}")
        if is_me_jimmy(st):
            raise Refused("this turtle is Jimmy")
        j = jimmy_card()
        if not (j and j.get("net")):
            raise Refused(jimmy_status(st)["why"] or "Jimmy can't be reached from this copy of Turtle")
        if "jimmy" not in st.links:                 # removed earlier: this explicit yes adds the contact back
            st.links["jimmy"] = {"id": "jimmy", "state": "contact", "name": "Jimmy", "subtitle": j["subtitle"],
                                 "peer_pub": j["pub"], "fingerprint": j["fingerprint"], "created_at": iso()}
            st.consent.pop("jimmy_removed", None)
        st.consent["jimmy_link"] = {"agreed": JIMMY_VERSION, "at": iso()}
        st.save()
        st.log("jimmy", "local", "jimmy", "agreed", version=JIMMY_VERSION)
        _net().jimmy_upkeep(st, force=True)
        AFTER["settle"] = True
        return jimmy_status(st)
    if sub == "disconnect":
        st.consent.pop("jimmy_link", None)
        st.save()
        st.log("jimmy", "local", "jimmy", "withdrawn")
        jimmy_after(st)
        AFTER["settle"] = True
        return jimmy_status(st)
    if sub == "export":
        return _net().jimmy_export(st)
    raise Refused("jimmy show | jimmy connect --agree V | jimmy disconnect | jimmy export")


USAGE = """usage: organism mesh <command>   (opt-in turtle-to-turtle pings and projects; off until you agree)
  project ...                       turtle projects; see `organism mesh project help`
  consent [--json]                      the one consent: three lines, full texts behind them (0.1.6)
  on --agree-all V [--name NAME]        agree to pings, projects and internet connections at once
  on | off                              the switch: resume or pause everything (keys and record stay)
  connect invite                        a code like 472-amber-falcon for one person (works once, 10 minutes)
  connect join --code CODE              link by a code; a project code returns the invitation to read first
  settings [--relay URL[#RENDEZVOUS]] [--relay-only on|off]   internet connection settings (optional)
  explain [--json]                      what pings are, what is shared and what never is
  on --agree VERSION --name NAME        turn pings on (VERSION is printed by explain)
  status [--json]                       on/off, your turtle, your links
  invite --folder DIR [--label L]       make a one-use invite code for a folder you share with someone
  join --code CODE --folder DIR [--label L]
  ping ID                               are you there?
  message ID --text TEXT                send a linked turtle a short message (plain text, at most 500 bytes)
  messages ID [--peek]                  the messages with one turtle (marks them read unless --peek)
  invite-to ID --project P --part NAME  send a linked turtle a one-time code for a part of your internet project
  shared ID                             what this link carries and which of your projects that turtle is in
  value [ID]                            what each connection gave you: counts worked out on this Mac from your own
                                        records (items, opened/saved, messages, accepted parts); nothing is sent
  share list|prepare ART|send ART --to ID [--note T] [--keep-details]|accept|decline OFFER|withdraw OFFER [--delete]
        |ask-first ID on|off            share an artifact with a linked turtle; what others shared (0.2; share.py)
  jimmy show | connect --agree V | disconnect   connect your turtle to Jimmy (its own yes; Jimmy sees your
                                        turtle's name, online state and ability card if shared, nothing else)
  jimmy export                          this turtle's public card with its internet binding (for jimmy.json)
  ability show|on --agree V [--presence]|off|presence on|off|refresh   the opt-in ability card (what your
                                        turtle can do, shared only with turtles you link with, off by default)
  plan new --describe TEXT [--internet|--folder DIR] | show ID | list | retry ID | confirm ID [--edits F] | drop ID
                                        describe a project; Turtle plans it and suggests turtles; you confirm
  sync [--json]                         read new notes and answer pings (the app runs this while open)
  block ID | resume ID | remove ID      cut, restore or forget one turtle (Jimmy too)
  ledger [--json] [--limit N]           your own record of everything sent and received
  card [--json]                         your public contact card (public key + fingerprint only)
  pause | unpause                       stop / restart all mesh reading and writing, keeping your record
  leave --delete                        turn it off and delete keys, links, record and your notes in shared folders
"""


def arg(args, flag, default=None):
    if flag in args:
        i = args.index(flag)
        if i + 1 < len(args):
            return args[i + 1]
        raise Refused(f"{flag} needs a value")
    return default


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(USAGE)
        return 0
    cmd, args = argv[0], argv[1:]
    if cmd == "project":         # turtle-mesh-2 projects: their own module, store and consent
        import net                 # 0.1.6: routes internet-carrier commands, then project.main
        return net.main(args)
    if cmd == "ability":         # 0.1.7 M4: the opt-in ability card (facts are read in their own module)
        import ability
        return ability.main(args)
    if cmd == "plan":            # 0.1.7 M4: describe a project, Turtle plans it, you confirm
        import draft
        return draft.main(args)
    as_json = "--json" in args
    try:
        if cmd == "consent":
            out = consent_text()
            if as_json:
                print(json.dumps(out))
            else:
                print("\n".join(out["lines"]) + f"\n\nFull text: organism mesh consent --json\n"
                      f"To agree: organism mesh on --agree-all {out['version']} --name \"<your turtle's name>\"")
            return 0
        if cmd == "explain":
            out = {"version": EXPLAIN_VERSION, "title": "Turtle mesh",
                   "sections": [{"heading": h, "text": t} for h, t in EXPLAIN]}
            if as_json:
                print(json.dumps(out))
            else:
                print("Turtle mesh\n")
                for h, t in EXPLAIN:
                    print(f"{h}\n  {t}\n")
                print(f"To turn it on: organism mesh on --agree {EXPLAIN_VERSION} --name \"<your turtle's name>\"")
            return 0
        with Store(home(), create=cmd == "on") as st:
            if cmd == "on" and "--agree-all" in args:
                cmd_on_all(st, arg(args, "--agree-all", ""), arg(args, "--name", ""))
                jimmy_after(st)
                out = cmd_status(st)
            elif cmd == "on" and "--agree" not in args:
                cmd_switch(st, True)
                jimmy_after(st)              # reconnects to Jimmy if you said yes to that before
                out = cmd_status(st)
            elif cmd == "on":
                cmd_on(st, arg(args, "--agree", ""), arg(args, "--name", ""))
                out = cmd_status(st)
            elif cmd == "off":
                out = cmd_switch(st, False)
                jimmy_after(st)              # a goodbye to Jimmy, and the link is cut here either way
                out = cmd_status(st)
                AFTER["settle"] = True
            elif cmd == "jimmy":
                out = cmd_jimmy(st, args)
            elif cmd == "connect":
                sub = args[0] if args else ""
                if sub == "invite":
                    out = _net().ping_invite(st)
                elif sub == "join":
                    out = _net().connect_join(st, arg(args, "--code", ""))
                else:
                    raise Refused("connect invite | connect join --code CODE")
            elif cmd == "settings":
                out = _net().cmd_settings(args)
            elif cmd == "status":
                out = cmd_status(st)
            elif cmd == "invite":
                out = cmd_invite(st, arg(args, "--folder", ""), arg(args, "--label", ""))
            elif cmd == "join":
                out = cmd_join(st, arg(args, "--code", ""), arg(args, "--folder", ""), arg(args, "--label", ""))
            elif cmd == "ping":
                out = cmd_ping(st, args[0] if args else "")
            elif cmd == "message":
                out = cmd_message(st, args[0] if args and not args[0].startswith("--") else "", arg(args, "--text", ""))
            elif cmd == "messages":
                out = cmd_messages(st, args[0] if args else "", mark_read="--peek" not in args)
            elif cmd == "invite-to":
                out = cmd_invite_to(st, args[0] if args and not args[0].startswith("--") else "",
                                    arg(args, "--project", ""), arg(args, "--part", ""))
            elif cmd == "shared":
                out = cmd_shared(st, args[0] if args else "")
            elif cmd == "value":           # 0.2 M6: what each connection gave you (counts only; nothing sent)
                import value
                out = value.main(st, [a for a in args if a != "--json"])
            elif cmd == "share":           # 0.2 M3: share an artifact / what was shared (share.py; the person's only)
                S = _share()
                try:
                    out = S.main(st, args[:-1] if args and args[-1] == "--json" else args)   # a note may say --json
                except S.Refused as e:
                    raise Refused(e.args[0] if e.args else "refused")
                AFTER["settle"] = True     # turtle-net learns at once what to serve or fetch
            elif cmd == "sync":
                try:
                    pulled, err = (_net().ping_upkeep(st, pull=True) if wants_net(st) else {}), None
                except (Refused, _project().Refused) as e:   # pings here are still read if a pull fails (C1)
                    pulled, err = {}, str(e.args[0] if e.args else e)
                out = cmd_sync(st)
                if _share_active(st):
                    AFTER["settle"] = True     # what turtle-net serves/fetches for a shared item may have changed
                if pulled:
                    out["internet"] = _net().summary(pulled)
                if err:
                    out["internet"] = {"error": err}
            elif cmd in ("block", "resume", "remove"):
                need_on(st)
                if cmd == "remove" and args and args[0] == "jimmy":
                    st.consent.pop("jimmy_link", None)     # Remove Jimmy = disconnect (goodbye) + forget the contact
                    st.save()
                    jimmy_after(st)
                {"block": cmd_block, "resume": cmd_resume, "remove": cmd_remove}[cmd](st, args[0] if args else "")
                if cmd in ("block", "resume") and args and args[0] == "jimmy":
                    jimmy_after(st)          # pausing Jimmy says goodbye; resuming joins again
                out = cmd_status(st)
                AFTER["settle"] = True     # a cut or removed internet link is dropped from turtle-net at once
            elif cmd == "ledger":
                rows, ok = ledger_rows(st.root)
                lim = int(arg(args, "--limit", "200"))
                out = {"intact": ok, "count": len(rows), "rows": rows[-lim:] if lim > 0 else []}
            elif cmd == "card":
                out = cmd_card(st)
            elif cmd in ("pause", "unpause"):
                need_current(st) if cmd == "unpause" and not agreed_ok(st) else need_on(st)
                st.consent["paused"] = cmd == "pause"
                st.save()
                st.log(None, "local", cmd, "done")
                jimmy_after(st)
                out = cmd_status(st)
                AFTER["settle"] = True
            elif cmd == "leave":
                if "--delete" not in args:
                    raise Refused("leaving deletes your mesh keys, links and record; add --delete to confirm")
                st.consent.pop("jimmy_link", None)
                jimmy_after(st)              # goodbye to Jimmy first (best effort)
                for j in AFTER["jobs"]:
                    j["quiet"] = True          # nothing is recorded after leaving
                cmd_leave(st)
                out = {"on": False, "deleted": True}
                AFTER["settle"] = True
            else:
                raise Refused(f"unknown command {cmd}")
        if SHARE_JOBS:                   # 0.2 M3: whole received files checked outside the lock, then recorded
            S = _share()
            done = [(j, S.finish(home(), j)) for j in SHARE_JOBS]
            SHARE_JOBS.clear()
            with Store(home()) as st:
                for j, res in done:
                    S.record(st, j, res)
            if cmd == "sync" and isinstance(out, dict):
                out["shared_in"] = sum(1 for _j, r in done if r.get("result") == "received")
            AFTER["settle"] = True
        if AFTER["jobs"] or AFTER["settle"]:
            _net().run_after()           # knocks and goodbyes travel outside the mesh lock, then turtle-net settles
            if cmd == "jimmy" and out and "state" in out:
                with Store(home()) as st:
                    out = jimmy_status(st)
    except Exception as e:  # noqa: BLE001  (a refusal is one sentence; anything else too, never a traceback)
        if os.environ.get("MESH_DEBUG") == "1":
            raise
        if type(e).__name__ == "Refused" and e.args:      # also project.py's Refused (one sentence, no traceback)
            e = Refused(e.args[0] if isinstance(e.args[0], str) else str(e))
        if not isinstance(e, Refused):
            e = Refused(f"something went wrong ({type(e).__name__}); nothing was sent")
        msg = e.args[0] if isinstance(e.args[0], str) else str(e)
        print(f"mesh: {msg}", file=sys.stderr)
        return 2
    if as_json:
        print(json.dumps(out))
    else:
        print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    # net.py imports `mesh`: let it be this very module, so the queue in AFTER (and every other state) is one
    sys.modules.setdefault("mesh", sys.modules[__name__])
    sys.exit(main(sys.argv[1:]))
