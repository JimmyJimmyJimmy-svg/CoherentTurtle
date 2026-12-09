"""reg.py — read, check and update .organism/registry.json (the one list of members). Stdlib only.

Imported by every runtime script:  sys.path[:0] = [KIT/"lib", KIT/"core/registry"]; import reg
"""
from __future__ import annotations

import fcntl
import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import organism_common as oc  # noqa: E402

KINDS = ("root", "steward", "subroot")
PIPES = ("claude", "codex", "gemini", "antigravity", "open")
STATUSES = ("ACTIVE", "DORMANT", "RETIRED")
DEFAULT_MAX_DEPTH = 3
DEFAULT_MAX_CHILDREN = 5


FOLLOW = "default"     # a member whose pipe is "default" uses the organism's default pipe


def pipe_ok(p: str, allow_follow: bool = True) -> bool:
    if p == FOLLOW:
        return allow_follow
    base = (p or "").split(":", 1)[0]
    return base in PIPES and (":" not in p or base == "open")


def default_pipe(reg: dict) -> str:
    """The organism's default pipe (registry `default_pipe`; claude when unset)."""
    d = reg.get("default_pipe")
    return d if isinstance(d, str) and pipe_ok(d, allow_follow=False) else "claude"


def effective_pipe(reg: dict, m: dict) -> str:
    """The pipe a member's sessions run on: its own choice, or the organism default when it follows it."""
    p = m.get("pipe") or FOLLOW
    return default_pipe(reg) if p == FOLLOW else p


def load(root: Path | None = None) -> dict:
    root = root or oc.org_root()
    p = root / ".organism" / "registry.json"
    try:
        return json.loads(p.read_text())
    except FileNotFoundError:
        oc.die(f"no registry at {p} (run 'organism init')")
    except ValueError as e:
        oc.die(f"registry does not parse: {e}")
    raise SystemExit(1)


def save(reg: dict, root: Path | None = None) -> None:
    root = root or oc.org_root()
    oc.atomic_write(root / ".organism" / "registry.json", json.dumps(reg, indent=2) + "\n")


@contextmanager
def locked(root: Path | None = None):
    """Exclusive lock for read-modify-write of the registry."""
    root = root or oc.org_root()
    lock = root / ".organism" / "run" / "registry.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def members(reg: dict) -> list[dict]:
    return list(reg.get("members", []))


def get(reg: dict, mid: str) -> dict | None:
    return next((m for m in reg.get("members", []) if m.get("id") == mid), None)


def must_get(reg: dict, mid: str) -> dict:
    m = get(reg, mid)
    if m is None:
        ids = ", ".join(x["id"] for x in reg.get("members", []))
        oc.die(f"no member '{mid}' in the registry (members: {ids})")
    return m


def children(reg: dict, mid: str, active_only: bool = True) -> list[dict]:
    return [m for m in reg.get("members", []) if m.get("parent") == mid
            and (not active_only or m.get("status", "ACTIVE") != "RETIRED")]


def ancestors(reg: dict, mid: str) -> list[dict]:
    """Parent chain, nearest first (excludes the member itself)."""
    out, seen = [], {mid}
    m = get(reg, mid)
    while m and m.get("parent"):
        p = get(reg, m["parent"])
        if p is None or p["id"] in seen:
            break
        out.append(p)
        seen.add(p["id"])
        m = p
    return out


def member_dir(root: Path, m: dict) -> Path:
    return (root / m.get("dir", ".")).resolve()


def member_for_path(reg: dict, root: Path, path: Path) -> dict | None:
    """Deepest member whose directory contains path."""
    path = path.resolve()
    best, best_len = None, -1
    for m in reg.get("members", []):
        d = member_dir(root, m)
        if path == d or d in path.parents:
            if len(d.parts) > best_len:
                best, best_len = m, len(d.parts)
    return best


# ---------------------------------------------------------------- ownership globs
def _static_prefix(glob: str) -> list[str]:
    """Path parts before the first wildcard. 'a/b/**' -> ['a','b']; '**' -> []."""
    parts = []
    for part in glob.strip("/").split("/"):
        if any(c in part for c in "*?["):
            return parts
        parts.append(part)
    return parts


def _is_exact(glob: str) -> bool:
    return not any(c in glob for c in "*?[")


def globs_overlap(a: str, b: str) -> bool:
    """Conservative: two globs overlap when one static prefix is a prefix of the other (and, for exact paths,
    when the exact path lies under the other's prefix). False positives are possible; false negatives are not
    for the 'dir/**' and exact-path shapes the toolkit writes."""
    pa, pb = _static_prefix(a), _static_prefix(b)
    if _is_exact(a) and _is_exact(b):
        return pa == pb or pa[:len(pb)] == pb or pb[:len(pa)] == pa
    n = min(len(pa), len(pb))
    return pa[:n] == pb[:n]


def glob_within(child: str, parent: str) -> bool:
    """child's matches lie inside parent (parent ends with '**' and child's prefix starts with parent's prefix)."""
    if parent.strip("/") == "**":
        return True
    pp, cp = _static_prefix(parent), _static_prefix(child)
    if parent.rstrip("/").endswith("**"):
        return cp[:len(pp)] == pp and len(cp) >= len(pp)
    return child == parent


def owns_conflicts(reg: dict, new_owns: list[str], parent_id: str, exclude: str | None = None) -> list[str]:
    """Problems with a new member's 'owns' list: each glob must lie within the parent's owns, and must not
    overlap the owns of any member that is not an ancestor of the new member."""
    probs = []
    parent = get(reg, parent_id)
    anc = {parent_id} | {a["id"] for a in ancestors(reg, parent_id)}
    for g in new_owns:
        if g.startswith("/") or ".." in g.split("/"):
            probs.append(f"owns glob '{g}' must be relative to the organism and must not contain '..'")
            continue
        if parent and not any(glob_within(g, pg) for pg in parent.get("owns", [])):
            probs.append(f"owns glob '{g}' is not inside parent {parent_id}'s owns {parent.get('owns')}")
        for m in reg.get("members", []):
            if m["id"] in anc or m["id"] == exclude or m.get("status") == "RETIRED":
                continue
            for og in m.get("owns", []):
                if globs_overlap(g, og):
                    probs.append(f"owns glob '{g}' overlaps {m['id']}'s '{og}'")
    return probs


# ---------------------------------------------------------------- validation
def bounds() -> tuple[int, int, str]:
    def _int(name: str, default: int) -> int:
        raw = os.environ.get(name, str(default)).strip()
        if not raw.isdigit():
            oc.die(f"{name} must be a whole number, got '{raw}'")
        return int(raw)
    d = _int("ORGANISM_MAX_DEPTH", DEFAULT_MAX_DEPTH)
    c = _int("ORGANISM_MAX_CHILDREN", DEFAULT_MAX_CHILDREN)
    return d, c, os.environ.get("ORGANISM_BOUNDS_REASON", "").strip()


def validate(reg: dict, root: Path | None = None) -> list[str]:
    """All problems found in the registry (empty list = valid)."""
    probs = []
    if reg.get("schema") != 1:
        probs.append("schema must be 1")
    if "default_pipe" in reg and not pipe_ok(str(reg.get("default_pipe") or ""), allow_follow=False):
        probs.append(f"default_pipe: unknown pipe '{reg.get('default_pipe')}'")
    ms = reg.get("members")
    if not isinstance(ms, list) or not ms:
        return probs + ["members must be a non-empty list"]
    ids = [m.get("id") for m in ms]
    if len(ids) != len(set(ids)):
        probs.append("duplicate member ids")
    roots = [m for m in ms if m.get("kind") == "root"]
    if len(roots) != 1 or roots[0].get("id") != "root":
        probs.append("exactly one member with kind root and id 'root' is required")
    max_d, max_c, _ = bounds()
    for m in ms:
        mid = m.get("id", "?")
        for k in ("id", "kind", "dir", "level", "pipe", "binder", "owns", "status"):
            if k not in m:
                probs.append(f"{mid}: missing field '{k}'")
        if m.get("kind") not in KINDS:
            probs.append(f"{mid}: kind must be one of {KINDS}")
        if m.get("kind") != "root" and not oc.slug_ok(mid):
            probs.append(f"{mid}: id is not a valid slug")
        if not pipe_ok(m.get("pipe", "")):
            probs.append(f"{mid}: unknown pipe '{m.get('pipe')}'")
        if m.get("status", "ACTIVE") not in STATUSES:
            probs.append(f"{mid}: status must be one of {STATUSES}")
        if m.get("kind") != "root":
            p = get(reg, m.get("parent") or "")
            if p is None:
                probs.append(f"{mid}: parent '{m.get('parent')}' is not a member")
            elif m.get("level") != p.get("level", 0) + 1:
                probs.append(f"{mid}: level {m.get('level')} != parent level + 1")
            lvl_ok = m.get("level", 0) <= max_d or m.get("bounds_override")
            if not lvl_ok:
                probs.append(f"{mid}: level {m.get('level')} exceeds max depth {max_d}")
        n = len(children(reg, mid))
        if n > max_c and not any(c.get("bounds_override") for c in children(reg, mid)):
            probs.append(f"{mid}: {n} children exceeds max {max_c}")
        if root is not None and not (root / m.get("dir", ".")).is_dir():
            probs.append(f"{mid}: directory {m.get('dir')} is missing")
    for m in ms:
        if m.get("kind") == "root" or m.get("status") == "RETIRED":
            continue
        for g in m.get("owns", []):
            for o in ms:
                if o is m or o.get("status") == "RETIRED":
                    continue
                if o["id"] in {a["id"] for a in ancestors(reg, m["id"])}:
                    continue
                if m["id"] in {a["id"] for a in ancestors(reg, o["id"])}:
                    continue
                for og in o.get("owns", []):
                    if globs_overlap(g, og) and m["id"] < o["id"]:
                        probs.append(f"owns overlap: {m['id']} '{g}' and {o['id']} '{og}'")
    return probs
