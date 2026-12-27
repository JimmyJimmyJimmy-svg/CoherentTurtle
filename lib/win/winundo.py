"""winundo.py — remove the access entries and labels Turtle added to the person's folders (Windows plan W9,
owner: "uninstall that removes Turtle's access entries"). Called by `organism turtle uninstall` on Windows
(core/turtle/turtle.py) and by the machine report's confinement self-check (core/turtle/hwcheck.py) to undo exactly
what it did.

What Turtle adds (core/turtle/winturn.py grants(), lib/win/winjail.py):
  given folders    (the organism's folder, folders the person added) an explicit allow for the organism's turn SID,
                   right after it an explicit deny of every turn (TURNS_SID), and a Low label (ML;OICI;NW;;;LW).
                   Recorded in the turtle's state folder (win-turn-grants.json: {turn SID: {folder: []}}).
  PRIVATE places   an explicit inheritable deny of every turn (TURNS_SID); except libraries and app containers also a
                   Medium no-read-up label (ML;OICI;NRNW;;;ME), on a file entry (ML;;NRNW;;;ME).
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
The SDDL parsing is plain Python (tested on every OS); the security calls run on Windows only.
"""
from __future__ import annotations

import os
import re

ACE = re.compile(r"\([^()]*\)")
PRIVATE_LABEL = "(ML;OICI;NRNW;;;ME)"        # winjail.set_private_label (a folder)
PRIVATE_FILE_LABEL = "(ML;;NRNW;;;ME)"       # winjail.set_private_label (a file: no inherit flags)
LOW_LABEL = "(ML;OICI;NW;;;LW)"              # winjail.set_low_label (inherit=True)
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
              keys: list | tuple = ()) -> dict:
    """Remove every entry and label Turtle added on this PC for this person: first the folders in each organism's
    record (state_base/<org id>/turtle/win-turn-grants.json), then the PRIVATE places and the AppData places
    (`places`: [(folder, _)], as winturn.private_dirs and closed_places give them) and the folders below them down to
    `depth` levels (a folder given inside one whose record was lost), then the registry `keys` (winturn.REG_LOW).
    Records whose folders were all undone are deleted. Returns what was done."""
    import json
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
            try:
                rec = json.loads(rp.read_text(encoding="utf-8"))
                rec = rec if isinstance(rec, dict) else {}
            except (OSError, ValueError):
                rec = {}
            recs.append((rp, rec))
            known |= {k for k in rec if isinstance(k, str) and SID_RE.match(k)}
    res: dict = {"changed": [], "skipped": [], "errors": [], "left": [], "records_removed": 0, "scanned": 0,
                 "capped": False}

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

    for rp, rec in recs:
        ok = True
        for ts, folders in rec.items():
            if not isinstance(folders, dict):
                continue
            for f in folders:
                ok = note(undo_item(f, known, turns_sid, {"low", "low!"}, expect_real=f)) and ok
        if ok:
            try:
                rp.unlink()
                res["records_removed"] += 1
            except OSError as e:
                res["errors"].append({"path": str(rp), "error": str(e)})
    seen = set()
    for place, _secret in places:
        if _norm(place) in seen:
            continue
        seen.add(_norm(place))
        res["scanned"] += 1
        note(undo_item(place, known, turns_sid, {"private"}))
        subs, capped = subdirs(place, depth, cap)
        res["capped"] = res["capped"] or capped
        for sd in subs:
            res["scanned"] += 1
            note(undo_item(sd, known, turns_sid, {"low"}))
    for k in keys:
        res["scanned"] += 1
        note(undo_key(k, turns_sid))
    return res
