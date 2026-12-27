"""winundo.py — remove the access entries and labels Turtle added to the person's folders (Windows plan W9,
owner: "uninstall that removes Turtle's access entries"). Called by `organism turtle uninstall` on Windows
(core/turtle/turtle.py) and by the machine report's confinement self-check (core/turtle/hwcheck.py) to undo exactly
what it did.

What Turtle adds (core/turtle/winturn.py grants(), lib/win/winjail.py):
  given folders    (the organism's folder, folders the person added) an explicit allow for the organism's turn SID,
                   right after it an explicit deny of every turn (TURNS_SID), and a Low label (ML;OICI;NW;;;LW).
                   Recorded in the turtle's state folder (win-turn-grants.json: {turn SID: {folder: [flags]}})
                   BEFORE any change (review M5: a refused grant still leaves its record). Flag "had_low": the folder
                   carried its own Low label before Turtle, so uninstall leaves it (review m3).
  PRIVATE places   an explicit inheritable deny of every turn (TURNS_SID); except libraries and app containers also a
                   Medium no-read-up label (ML;OICI;NRNW;;;ME), on a file entry (ML;;NRNW;;;ME). Each place closed is
                   also recorded ("_private": {place: [flags]}), so a place that is no longer on the list (a known
                   folder moved after it was closed, an older build's list) is still undone (review m4); flag
                   "had_label": it carried exactly that label before Turtle, so uninstall keeps it (review m3).
  taken back       a given folder taken back gets an explicit Medium label (winturn.grants); recorded ("_revoked")
                   and removed by uninstall when it is still exactly that label (review m3).
  AppData          (winturn.app_data_rules) AppData/Local: an inherit-only deny of every turn; Local/Programs,
                   Local/Temp (and the kit if it is elsewhere in Local): an explicit read + run allow for every turn;
                   LocalLow and Temp/Low: an explicit deny of every turn. Registry HKCU/Software/AppDataLow: a deny of
                   every turn's writes (container-inherit). Found by winturn.closed_places, removed like the others.
Removal rules (never touch what Turtle did not add):
  - only EXPLICIT entries are removed (inherited ones go with their parent's); only entries naming a SID known to be
    Turtle's: TURNS_SID, every turn SID in a record, the turn SID of every organism with turtle state on this PC;
    plus an allow for an S-1-9 SID that is immediately followed by Turtle's deny of every turn (the exact pair
    grants() writes; it identifies a turn SID whose record was lost). Any other S-1-9 entry is reported, not removed.
  - a label is removed only if it is exactly the one Turtle writes for that kind of folder (private: Medium no-read-up
    on a PRIVATE place; low: on a folder Turtle opened). Removing it lets the folder take what its parent gives again.
  - never through a link: an item that is a link or junction, or whose real path differs from the path recorded, is
    skipped and reported.
The machine report's self-check (hwcheck.selfcheck) writes a journal of the places' state BEFORE it changes any
(JOURNAL, in the state folder), and removes it when it has put everything back. A journal left behind (the check was
killed: console closed, time limit, power) is replayed at the next self-check, the next loop start (winturn.grants)
and by uninstall (review M3): replay_selfcheck().
The SDDL parsing is plain Python (tested on every OS); the security calls run on Windows only.
"""
from __future__ import annotations

import os
import re

ACE = re.compile(r"\([^()]*\)")
PRIVATE_LABEL = "(ML;OICI;NRNW;;;ME)"        # winjail.set_private_label (a folder)
PRIVATE_FILE_LABEL = "(ML;;NRNW;;;ME)"       # winjail.set_private_label (a file: no inherit flags)
LOW_LABEL = "(ML;OICI;NW;;;LW)"              # winjail.set_low_label (inherit=True)
MEDIUM_LABEL = "(ML;OICI;NW;;;ME)"           # winjail.set_medium_label (a folder taken back from tasks)
JOURNAL = "selfcheck-undo.json"              # in the state base (organism_state/..): the self-check's undo journal
_RIGHTS = re.compile(r"[A-Z]{2}")


def _fields(ace: str) -> list[str]:
    return ace[1:-1].split(";")


def _explicit(ace: str) -> bool:
    f = _fields(ace)
    return len(f) >= 6 and "ID" not in f[1]


def _sid(ace: str) -> str:
    f = _fields(ace)
    return f[5] if len(f) >= 6 else ""


def plan_dacl(sddl: str, known: set[str], turns_sid: str) -> tuple[str | None, list[str], list[str]]:
    """(new SDDL or None if nothing changes, removed entries, other S-1-9 entries left alone).
    Removes the explicit entries that name a known Turtle SID, and an explicit allow for an unknown S-1-9 SID that
    comes right before Turtle's explicit deny of every turn (winturn.grants writes exactly that pair). Refuses (raises
    ValueError) a list it cannot parse completely, like winjail.add_ace: never rewrite what is not understood."""
    i = sddl.find("(")
    head, body = (sddl, "") if i < 0 else (sddl[:i], sddl[i:])
    aces = ACE.findall(body)
    if "".join(aces) != body:
        raise ValueError("an access list with entries Turtle cannot edit safely")
    drop: set[int] = set()
    for n, a in enumerate(aces):
        if not _explicit(a):
            continue
        s = _sid(a)
        if s in known:
            drop.add(n)
        elif s.startswith("S-1-9-") and _fields(a)[0] == "A" and n + 1 < len(aces):
            nxt = aces[n + 1]
            if _explicit(nxt) and _sid(nxt) == turns_sid and _fields(nxt)[0] == "D":
                drop.add(n)
    left = [a for n, a in enumerate(aces) if n not in drop and _explicit(a) and _sid(a).startswith("S-1-9-")]
    if not drop:
        return None, [], left
    return head + "".join(a for n, a in enumerate(aces) if n not in drop), [aces[n] for n in sorted(drop)], left


def _norm_label_ace(ace: str) -> str:
    """A label entry with its rights in a fixed order (SDDL may print NRNW or NWNR)."""
    f = _fields(ace)
    if len(f) < 6:
        return ace
    r = f[2]
    if r.lower().startswith("0x"):                  # SDDL may print the rights as a number: NW 1, NR 2, NX 4
        v = int(r, 16)
        r = "".join(t for b, t in ((1, "NW"), (2, "NR"), (4, "NX")) if v & b) + ("?" if v & ~7 else "")
    toks = sorted(_RIGHTS.findall(r)) + (["?"] if "?" in r else [])
    flags = "".join(sorted(re.findall(r"[A-Z]{2}", f[1])))
    return "(" + ";".join([f[0], flags, "".join(toks), f[3], f[4], f[5]]) + ")"


def label_kind(label_sddl: str) -> str | None:
    """'private' or 'low' if the item's own (explicit) label is exactly one Turtle writes, else None (no explicit
    label, an inherited one, or someone else's)."""
    aces = [a for a in ACE.findall(label_sddl or "") if _explicit(a) and a.startswith("(ML;")]
    if len(aces) != 1:
        return None
    a = _norm_label_ace(aces[0])
    if a in (_norm_label_ace(PRIVATE_LABEL), _norm_label_ace(PRIVATE_FILE_LABEL)):
        return "private"
    if a == _norm_label_ace(LOW_LABEL):
        return "low"
    return None


def _norm(p) -> str:
    return os.path.normcase(os.path.abspath(str(p))).rstrip("\\/")


def is_medium_label(label_sddl: str) -> bool:
    """The item's own label is exactly the Medium one winturn writes on a folder taken back from tasks."""
    aces = [a for a in ACE.findall(label_sddl or "") if _explicit(a) and a.startswith("(ML;")]
    return len(aces) == 1 and _norm_label_ace(aces[0]) == _norm_label_ace(MEDIUM_LABEL)


def write_durable(path, obj) -> None:
    """Write JSON so that it is on disk before the caller goes on (a temporary file, flushed to disk, then renamed
    over the old one): a record written before a change survives the process being killed right after."""
    import json
    from pathlib import Path
    path = Path(path)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(json.dumps(obj))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read_json(path) -> dict:
    import json
    try:
        with open(path, encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def record_sections(rec: dict) -> tuple[dict, dict, dict]:
    """(given folders {folder: flags} over every turn SID, closed PRIVATE places {place: flags}, taken back
    {folder: flags}) of one record; anything malformed is ignored."""
    def flat(v) -> dict:
        return {k: (f if isinstance(f, list) else []) for k, f in v.items() if isinstance(k, str)} \
            if isinstance(v, dict) else {}
    given: dict = {}
    for ts, folders in rec.items():
        if isinstance(ts, str) and SID_RE.match(ts):
            for k, f in flat(folders).items():
                given.setdefault(k, set()).update(x for x in f if isinstance(x, str))
    return ({k: sorted(v) for k, v in given.items()}, flat(rec.get("_private")), flat(rec.get("_revoked")))


def is_link(p) -> bool:
    return os.path.islink(p) or getattr(os.path, "isjunction", lambda _x: False)(str(p))


# ------------------------------------------------------------------------------------------------- Windows only
def clear_label(path) -> None:
    """Remove the item's explicit mandatory label (an empty label list): it then takes what its parent passes down,
    or Windows' default (Medium, no write up). Windows carries the change to what is inside, as when it was set."""
    import ctypes
    import winjail as wj
    buf = ctypes.create_string_buffer(64)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    if not adv.InitializeAcl(buf, 64, 2):                               # ACL_REVISION
        raise OSError(ctypes.get_last_error(), "empty label list")
    st = wj.SetNamedSecurityInfoW(str(path), 1, wj.LABEL_INFO, None, None, None, ctypes.addressof(buf))
    if st:
        raise OSError(st, f"remove label of {path}", None, st)


def undo_item(path, known: set[str], turns_sid: str, labels: set[str], expect_real: str | None = None) -> dict:
    """Remove Turtle's entries (plan_dacl) and, if it is one of `labels` ('private', 'low'), Turtle's label from one
    folder or file. Never through a link. Returns {path, removed: [...], label: kind|None, left: [...], skipped|error}.
    A low label goes only together with a Turtle allow on the same item (a folder Turtle opened), or when the caller
    knows it opened it (labels contains 'low!')."""
    import winjail as wj
    p = str(path)
    out: dict = {"path": p, "removed": [], "label": None, "left": []}
    if not os.path.lexists(p):
        out["skipped"] = "gone"
        return out
    if is_link(p) or (expect_real is not None and _norm(os.path.realpath(p)) != _norm(expect_real)):
        out["skipped"] = "a link (Turtle never changes anything through a link)"
        return out
    try:
        sddl, protected = wj._dacl_sddl(p)
        new, removed, left = plan_dacl(sddl, known, turns_sid)
        out["left"] = left
        if new is not None:
            wj._write_dacl(p, new, protected)
            out["removed"] = removed
        kind = label_kind(wj.label_of(p))
        opened = any(_fields(a)[0] == "A" for a in removed) or "low!" in labels
        if kind and kind in labels and (kind != "low" or opened):
            clear_label(p)
            out["label"] = kind
    except (OSError, ValueError) as e:
        out["error"] = str(e)
    return out


def subdirs(top, depth: int, cap: int) -> tuple[list[str], bool]:
    """Folders below top down to `depth` levels, never following a link; (folders, capped)."""
    out: list[str] = []
    level = [str(top)]
    for _ in range(depth):
        nxt = []
        for d in level:
            try:
                with os.scandir(d) as it:
                    for e in it:
                        try:
                            if e.is_dir(follow_symlinks=False) and not is_link(e.path):
                                nxt.append(e.path)
                        except OSError:
                            continue
            except OSError:
                continue
            if len(out) + len(nxt) >= cap:
                return out + nxt[:cap - len(out)], True
        out += nxt
        level = nxt
    return out, False


SID_RE = re.compile(r"^S-1-9(-\d+){1,8}$")
RECORD = "win-turn-grants.json"          # core/turtle/winturn.py RECORD


def undo_key(name: str, turns_sid: str) -> dict:
    """Remove Turtle's explicit entries for every turn (TURNS_SID) from a registry key ("CURRENT_USER\\Software\\...").
    Only TURNS_SID: Turtle names no other SID on a key."""
    import winjail as wj
    out: dict = {"path": "HKEY_" + name, "removed": [], "label": None, "left": []}
    try:
        sddl, protected = wj._dacl_sddl(name, wj.REGISTRY_KEY)
    except OSError as e:
        if (e.args and e.args[0] == 2) or getattr(e, "winerror", None) == 2:
            out["skipped"] = "gone"
        else:
            out["error"] = str(e)
        return out
    try:
        new, removed, left = plan_dacl(sddl, {turns_sid}, turns_sid)
        out["left"] = left
        if new is not None:
            wj._write_dacl(name, new, protected, wj.REGISTRY_KEY)
            out["removed"] = removed
    except (OSError, ValueError) as e:
        out["error"] = str(e)
    return out


def uninstall(state_base, places: list, turn_sid_fn, turns_sid: str, depth: int = 2, cap: int = 5000,
              keys: list | tuple = (), roots: list | tuple = ()) -> dict:
    """Remove every entry and label Turtle added on this PC for this person: first the folders in each organism's
    record (state_base/<org id>/turtle/win-turn-grants.json), then the PRIVATE places and the AppData places
    (`places`: [(folder, _)], as winturn.private_dirs and closed_places give them) plus every place a record says was
    closed, and the folders below them down to `depth` levels (a folder given inside one whose record was lost), then
    the organisms' own folders (`roots`: %USERPROFILE%\\Turtle*, the app's folder; review M5: a grant refused before
    its record was written in an older build), then the registry `keys` (winturn.REG_LOW).
    Labels a record says were there before Turtle are kept (review m3). Records whose folders were all undone are
    deleted. Returns what was done."""
    from pathlib import Path
    base = Path(state_base)
    known = {turns_sid}
    recs: list = []
    if base.is_dir():
        for d in sorted(base.iterdir()):
            if not d.is_dir() or is_link(d):
                continue
            known.add(turn_sid_fn(d.name))
            rp = d / "turtle" / RECORD
            if not rp.is_file():
                continue
            rec = read_json(rp)
            recs.append((rp, rec))
            known |= {k for k in rec if isinstance(k, str) and SID_RE.match(k)}
    res: dict = {"changed": [], "skipped": [], "errors": [], "left": [], "records_removed": 0, "scanned": 0,
                 "capped": False}
    keep_low, keep_private, recorded_private, revoked = set(), set(), [], []
    for _rp, rec in recs:
        given, priv, rev = record_sections(rec)
        keep_low |= {_norm(k) for k, f in given.items() if "had_low" in f}
        keep_private |= {_norm(k) for k, f in priv.items() if "had_label" in f}
        recorded_private += list(priv)
        revoked += list(rev)

    def note(r: dict) -> bool:
        if r.get("error"):
            res["errors"].append(r)
        elif r.get("skipped") and r["skipped"] != "gone":
            res["skipped"].append(r)
        if r.get("removed") or r.get("label"):
            res["changed"].append(r)
        if r.get("left"):
            res["left"].append({"path": r["path"], "entries": r["left"]})
        return not r.get("error") and r.get("skipped") in (None, "gone")

    def low(p) -> set:
        return set() if _norm(p) in keep_low else {"low"}

    for rp, rec in recs:
        ok = True
        given, priv, rev = record_sections(rec)
        for f, flags in given.items():
            labels = set() if "had_low" in flags else {"low", "low!"}
            ok = note(undo_item(f, known, turns_sid, labels, expect_real=f)) and ok
        for f in rev:
            ok = note(undo_revoked(f)) and ok
        if ok:
            try:
                rp.unlink()
                res["records_removed"] += 1
            except OSError as e:
                res["errors"].append({"path": str(rp), "error": str(e)})
    seen = set()
    for place in [p for p, _s in places] + recorded_private:
        if _norm(place) in seen:
            continue
        seen.add(_norm(place))
        res["scanned"] += 1
        # a recorded place is undone only where it is now (never through a link put there since)
        note(undo_item(place, known, turns_sid, set() if _norm(place) in keep_private else {"private"}))
        subs, capped = subdirs(place, depth, cap)
        res["capped"] = res["capped"] or capped
        for sd in subs:
            res["scanned"] += 1
            note(undo_item(sd, known, turns_sid, low(sd)))
    for r in roots:
        if _norm(r) in seen or not os.path.isdir(r):
            continue
        seen.add(_norm(r))
        res["scanned"] += 1
        note(undo_item(r, known, turns_sid, low(r)))
    for k in keys:
        res["scanned"] += 1
        note(undo_key(k, turns_sid))
    return res


def undo_revoked(path) -> dict:
    """A folder taken back from tasks: its explicit Medium label (winturn.grants) is removed if it is still exactly
    that one, so it takes what its parent gives again (inside a PRIVATE place: that place's no-read-up label)."""
    import winjail as wj
    p = str(path)
    out: dict = {"path": p, "removed": [], "label": None, "left": []}
    if not os.path.lexists(p):
        out["skipped"] = "gone"
        return out
    if is_link(p) or _norm(os.path.realpath(p)) != _norm(p):
        out["skipped"] = "a link (Turtle never changes anything through a link)"
        return out
    try:
        if is_medium_label(wj.label_of(p)):
            clear_label(p)
            out["label"] = "medium"
    except OSError as e:
        out["error"] = str(e)
    return out


# ------------------------------------------------------------------ is Turtle running (uninstall, self-check, replay)
def running(state_base, exclude_state=None, tasks: bool = True) -> list[str]:
    """What of Turtle runs on this PC now: "a Turtle loop" (a held loop.lock of any organism, except the state folder
    `exclude_state`: the caller's own) and, if `tasks`, "a Turtle task" (a process carrying the turn marker; a turn's
    own runner carries it too, so a turn asks about loops only). Windows and POSIX."""
    from pathlib import Path
    import slot
    out = []
    base = Path(state_base)
    ex = _norm(exclude_state) if exclude_state else None
    if base.is_dir():
        for d in base.iterdir():
            sd = d / "turtle"
            if d.is_dir() and _norm(sd) != ex and slot.flock_held(sd / "loop.lock"):
                out.append("a Turtle loop")
                break
    if tasks and task_pids():
        out.append("a Turtle task")
    return out


def task_pids() -> list[int]:
    """Processes carrying a turn marker (any organism), except this one and Windows' console hosts (which copy the
    environment of the program they serve: slot.marked)."""
    import organism_proc as proc
    me = os.getpid()
    conhost = os.path.normcase(os.path.join(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "conhost.exe")) \
        if os.name == "nt" else None
    out = []
    for n in proc.pids():
        if n == me:
            continue
        env = proc.environ(n) or b""
        if b"ORGANISM_TURN=" not in env:
            continue
        if conhost and os.path.normcase(proc.exe(n) or "") == conhost:
            continue
        if any(kv.startswith(b"ORGANISM_TURN=") for kv in env.split(b"\0")) and proc.state(n) != "Z":
            out.append(n)
    return out


# ------------------------------------------------------------------ the self-check's undo journal (review M3)
def journal_path(state_base):
    from pathlib import Path
    return Path(state_base) / JOURNAL


def _explicit_for(sddl: str, sid: str) -> bool:
    """The list has an EXPLICIT entry naming sid (inherited ones are the parent's)."""
    return any(_explicit(a) and _sid(a) == sid for a in ACE.findall(sddl or ""))


def same_acl(before: str, now: str) -> bool:
    """The same access: identical entries in the same order and the same protection ('P'), only the 'AI' header flag
    (auto-inherited bookkeeping, which Windows sets on every write through the security API) may differ. CI run
    52043172071: HKCU AppDataLow went 'D:' -> 'D:AI' after its own entry was removed, nothing else changed."""
    if before == now:
        return True
    hb, hn = (before or "").split("(", 1)[0], (now or "").split("(", 1)[0]
    if ACE.findall(before or "") != ACE.findall(now or ""):
        return False
    return hb.replace("AI", "") == hn.replace("AI", "")


def acl_diff(before: str, now: str) -> str:
    """How two SDDL lists differ, without anything personal (account SIDs shown as <account>): the head flags and the
    entries only in one of them. For the report and the CI log, so a difference can be read, not guessed."""
    def anon(x: str) -> str:
        return re.sub(r"S-1-5-21(-\d+)+", "<account>", x)
    hb, hn = before.split("(", 1)[0], now.split("(", 1)[0]
    ab, an = ACE.findall(before or ""), ACE.findall(now or "")
    gone = [a for a in ab if a not in an]
    new = [a for a in an if a not in ab]
    out = []
    if hb != hn:
        out.append(f"head {hb!r} -> {hn!r}")
    if gone:
        out.append("only before " + "".join(gone))
    if new:
        out.append("only now " + "".join(new))
    if not gone and not new and hb == hn:
        out.append("same entries in another order")
    return anon("; ".join(out))[:600]


def restore_selfcheck(j: dict, turns_sid: str) -> tuple[list[str], list[str]]:
    """Put back the places of a self-check journal exactly as they were: on each place whose state before had no
    entry for every turn (TURNS_SID), remove the explicit TURNS_SID entries and put its own label back; then compare
    (after all are undone: a parent's change reaches its children). Also the registry's AppDataLow. Returns
    (problems, notes): problems = what could not be put back (words without paths)."""
    import winjail as wj
    problems: list[str] = []
    notes: list[str] = []
    changed = []
    for ent in j.get("places") or []:
        try:
            path, dacl0, label0 = ent
        except (TypeError, ValueError):
            continue
        if not os.path.isdir(path) and not os.path.isfile(path) or is_link(path):
            continue
        try:
            dacl, label = wj._dacl_sddl(str(path))[0], wj.label_of(path)
        except OSError as e:
            problems.append(f"a private place: {e}")
            continue
        if same_acl(dacl0, dacl) and label == label0:
            continue
        changed.append(ent)
        partial = False
        if not _explicit_for(dacl0, turns_sid):
            # Turtle had no entry of its own there before (an INHERITED one, from AppData\\Local or a folder above
            # that Turtle closed, does not count: CI run 52041245317 left the check's deny on every such place)
            try:
                wj.remove_aces(str(path), turns_sid)          # its deny, or the allow of an AppData place
            except OSError:
                partial = True
        if label != label0:
            try:
                own = [x for x in ACE.findall(label0 or "") if _explicit(x)]
                if own:
                    wj._set_label(str(path), "S:" + "".join(own))
                else:
                    clear_label(path)
            except OSError:
                partial = True
        if partial:
            notes.append("Windows refused to change some items inside a private place back; the place itself is as "
                         "it was")
    for path, dacl0, label0 in changed:
        try:
            now = (wj._dacl_sddl(str(path))[0], wj.label_of(path))
            if not (same_acl(dacl0, now[0]) and now[1] == label0):
                acl = not same_acl(dacl0, now[0])
                diff = acl_diff(dacl0, now[0]) if acl else acl_diff(label0, now[1])
                problems.append(f"a private place could not be put back exactly as it was "
                                f"({'access list' if acl else 'label'}: {diff})")
        except OSError as e:
            problems.append(f"a private place: {e}")
    reg0 = j.get("reg_before")
    if isinstance(reg0, str) and not _explicit_for(reg0, turns_sid) and j.get("reg_key"):
        try:
            if not same_acl(reg0, wj._dacl_sddl(j["reg_key"], wj.REGISTRY_KEY)[0]):
                wj.remove_aces(j["reg_key"], turns_sid, objtype=wj.REGISTRY_KEY)
                now_r = wj._dacl_sddl(j["reg_key"], wj.REGISTRY_KEY)[0]
                if not same_acl(reg0, now_r):
                    problems.append("the registry's AppDataLow could not be put back exactly as it was ("
                                    + acl_diff(reg0, now_r) + ")")
        except OSError as e:
            problems.append(f"the registry's AppDataLow: {e}")
    return problems, notes


def cleanup_selfcheck(j: dict) -> list[str]:
    """Remove the self-check's own test key and folders (named in the journal). Returns what could not be."""
    import shutil
    problems = []
    if j.get("cred"):
        try:
            import winsecret
            winsecret.cred_delete(j["cred"])
        except OSError as e:
            if getattr(e, "winerror", None) != 1168 and not (e.args and e.args[0] == 1168):    # not found: fine
                problems.append(f"test key: {e}")
    for f, what in ((j.get("appdata"), "the check's own test folder in AppData"),
                    (j.get("base"), "the check's own temporary folder")):
        if f and os.path.lexists(f) and not is_link(f):
            shutil.rmtree(f, ignore_errors=True)
            if os.path.exists(f):
                problems.append(f"{what} could not be removed")
    return problems


def replay_selfcheck(state_base, turns_sid: str) -> dict | None:
    """A journal left by a self-check that did not finish: put everything back and remove it. Claimed first (renamed),
    so two processes never replay it at once. If something could not be put back the journal is kept for the next
    try. None = there was none; else {"problems": [...], "notes": [...]}."""
    jp = journal_path(state_base)
    if not jp.is_file():
        return None
    mine = jp.with_name(f"{jp.name}.{os.getpid()}.replay")
    try:
        os.replace(jp, mine)
    except OSError:
        return None                                       # another process claimed it
    j = read_json(mine)
    problems, notes = restore_selfcheck(j, j.get("turns") or turns_sid)
    problems += cleanup_selfcheck(j)
    try:
        if problems:
            os.replace(mine, jp)                          # kept: tried again next time
        else:
            mine.unlink()
    except OSError as e:
        problems.append(f"the self-check's undo record: {e}")
    return {"problems": problems, "notes": notes}
