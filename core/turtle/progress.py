"""progress.py — what a turn changed, measured by the turtle from the files (F-CT-12), never self-reported.

before = snap(root, member) is taken just before the session starts; diff(root, member, before) right after it ends.
Progress = files changed in the member's owned WORK paths (not .swarms/, CANON.md, HANDOFF.md, logs, caches), a wall
it received closed (COMPLETED / FAILED), a wall written that is not a plain report, a decision asked, a surprise or
patch filed, a member grown. Report walls and HANDOFF / state / canon edits alone are not progress: every compliant
turn makes those, so counting them would hide a member that only talks (review F8).
"""
from __future__ import annotations

import json
import os
import sys
from fnmatch import fnmatch
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "lib"), str(KIT / "core" / "registry"), str(KIT / "core" / "pillars")]
import reg  # noqa: E402

SKIP_DIRS = {".git", "node_modules", ".organism", "logs", "__pycache__", ".venv", "venv", ".next", "dist", "build",
             ".cache", "walls", "surprises", "patches", "archive"}
NOISE_PREFIX = (".swarms/",)
NOISE_NAMES = {"CANON.md", "HANDOFF.md"}
REPORT_TYPES = ("REPORT", "ACK", "INFO", "HANDSHAKE", "STATUS", "PROGRESS", "HEARTBEAT")
MAX_FILES = 20000


def _files(root: Path, member: dict) -> dict[str, tuple[int, int]]:
    """rel path -> (mtime_ns, size) for files in the member's owned paths (bounded scan)."""
    d = reg.member_dir(root, member)
    owns = member.get("owns") or []
    out: dict[str, tuple[int, int]] = {}
    base = root if "**" in owns else d
    others = []
    if member.get("kind") == "root":   # root owns everything but its members' directories are theirs
        others = [str(reg.member_dir(root, m).relative_to(root)) for m in reg.load(root).get("members", [])
                  if m.get("id") != member.get("id") and m.get("dir") not in (None, ".")]
    for dp, dns, fns in os.walk(base):
        rd = os.path.relpath(dp, root)
        dns[:] = [n for n in dns if n not in SKIP_DIRS and
                  not any(os.path.normpath(os.path.join(rd, n)) == o for o in others)]
        for fn in fns:
            rel = os.path.normpath(os.path.join(rd, fn))
            mrel = os.path.relpath(os.path.join(dp, fn), d)
            if ".tmp." in fn or fn in NOISE_NAMES or mrel.startswith(NOISE_PREFIX) or rel.startswith(NOISE_PREFIX) \
                    or "/.swarms/" in rel:
                continue
            if owns and "**" not in owns and not any(fnmatch(rel, g) for g in owns):
                continue
            try:
                st = os.stat(os.path.join(dp, fn))
            except OSError:
                continue
            out[rel] = (st.st_mtime_ns, st.st_size)
            if len(out) >= MAX_FILES:
                return out
    return out


def _walls(root: Path) -> dict[str, tuple[str, int, str]]:
    """wall rel path -> (status, history length, type) for every live wall (unparseable walls: status '?')."""
    out = {}
    wd = root / "walls"
    for ch in wd.glob("*-to-*"):
        if not ch.is_dir():
            continue
        for f in ch.glob("*.json"):
            try:
                w = json.loads(f.read_text())
                out[str(f.relative_to(root))] = (str(w.get("status")), len(w.get("history") or []), str(w.get("type")))
            except (OSError, ValueError, AttributeError):
                out[str(f.relative_to(root))] = ("?", 0, "?")
    return out


def _count(p: Path, pat: str) -> int:
    return sum(1 for _ in p.glob(pat)) if p.is_dir() else 0


def _queued(root: Path, mid: str) -> set[str]:
    """Turns this member asked for OTHER members (`organism water <other>` queues a request in turtle mode). Found live in
    the first real Claude run: root delegating by queueing was scored as 'changed nothing'."""
    out = set()
    d = root / ".organism" / "turtle" / "requests"     # open requests only: done/ is history (review S4, S19)
    try:
        active = {m["id"] for m in reg.load(root).get("members", []) if m.get("status", "ACTIVE") == "ACTIVE"}
    except SystemExit:
        active = set()
    for f in d.glob("*_water_*.json"):
        try:
            q = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(q, dict) and q.get("by") == mid and q.get("member") != mid and q.get("member") in active:
            out.add(f.name)
    return out


def snap(root: Path, mid: str) -> dict:
    # resolved like reg.member_dir: an organism reached through a symlink (macOS /var -> /private/var) otherwise breaks
    # relative_to/relpath below (the loop's ValueError, found once test_turtle got past mac-app's dry-run crash)
    root = Path(root).resolve()
    r = reg.load(root)
    m = reg.must_get(r, mid)
    return {"files": _files(root, m), "walls": _walls(root), "members": len(r.get("members", [])),
            "surprises": _count(root / "surprises" / mid, "*.json"),
            "queued": sorted(_queued(root, mid)),
            "patches": sum(_count(p, "*") for p in (root / "patches").glob(f"{mid}-to-*")) if (root / "patches").is_dir() else 0}


def outside_changes(root: Path, folder_changes, folders=None) -> list[str]:
    """Absolute paths changed in the turtle's added folders (`turtle folders add`), outside the organism folder (that
    part is measured by snap/diff with the member's owns) and without the same bookkeeping noise (.swarms/, HANDOFF.md,
    CANON.md, temp files). folder_changes: [(path, created|edited)] from turtle_files.changed_since."""
    root = Path(root).resolve()
    fs = sorted({Path(os.path.realpath(f)) for f in folders or []}, key=lambda x: -len(x.parts))
    out = []
    for item in folder_changes or []:
        p = item[0] if isinstance(item, (list, tuple)) else item
        if not isinstance(p, str):
            continue
        rp = Path(os.path.realpath(p))
        if rp == root or root in rp.parents:
            continue
        # judged below the folder it was given in (a folder may itself sit under a dot-folder): hidden files and
        # folders (Finder's .DS_Store, .swarms), editor backups, temp files, tool output folders, bookkeeping notes
        base = next((f for f in fs if f == rp or f in rp.parents), None)
        rel = rp.relative_to(base).parts if base else (rp.name,)
        if ".tmp." in rp.name or rp.name in NOISE_NAMES or rp.name.endswith("~") \
                or any(part.startswith(".") or part in SKIP_DIRS for part in rel):
            continue
        out.append(str(rp))
    return sorted(set(out))


def diff(root: Path, mid: str, before: dict, folder_changes=None, folders=None) -> dict:
    """folder_changes: what changed in the added folders (paths in `folders`) this turn (see outside_changes); counted
    as work."""
    root = Path(root).resolve()
    after = snap(root, mid)
    m = reg.must_get(reg.load(root), mid)
    mdir = str(reg.member_dir(root, m).relative_to(root)) if m.get("dir") not in (None, ".") else "."
    changed = sorted(k for k, v in after["files"].items() if before["files"].get(k) != v)
    deleted = sorted(k for k in before["files"] if k not in after["files"])
    changed += outside_changes(root, folder_changes, folders)
    new_walls = [k for k in after["walls"] if k not in before["walls"]]
    written = [k for k in new_walls if Path(k).parent.name.startswith(f"{mid}-to-")]
    bad = [k for k in written if after["walls"][k][0] == "?"]
    good = [k for k in written if k not in bad]
    reports = [k for k in good if any(t in after["walls"][k][2].upper() for t in REPORT_TYPES)]
    acked = [k for k, v in after["walls"].items() if k in before["walls"] and before["walls"][k] != v and v[0] != "?"]
    closed = [k for k in acked if after["walls"][k][0] in ("COMPLETED", "FAILED", "DECIDED")
              and before["walls"][k][0] not in ("COMPLETED", "FAILED", "DECIDED")]
    out = {
        "work_files_changed": len(changed) + len(deleted),
        "walls_written": len(good),
        "report_walls": len(reports),
        "walls_unparseable": bad,
        "walls_status_changed": len(acked),
        "requests_closed": len(closed),
        "decisions_asked": sum(1 for k in good if Path(k).parent.name == f"{mid}-to-owner"
                               and "OWNER_ADJUDICATION" in Path(k).name),
        "surprises_filed": after["surprises"] - before["surprises"],
        "patches_filed": after["patches"] - before["patches"],
        "members_added": after["members"] - before["members"],
        "turns_queued": len(set(after.get("queued", [])) - set(before.get("queued", []))),
        "sample": (changed + deleted)[:8],
    }
    out["progress"] = bool(out["work_files_changed"] or out["requests_closed"] or (len(good) - len(reports)) > 0
                           or out["decisions_asked"] or out["surprises_filed"] > 0 or out["patches_filed"] > 0
                           or out["members_added"] > 0 or out["turns_queued"] > 0)
    return out
