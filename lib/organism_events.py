"""organism_events — the organism's event journal: .organism/events.jsonl (append-only, one JSON object per line).

Every kit command that changes the organism appends one event (wall written or acked, decision, urgent sent, member
watered / refused / exited / stopped, speciation, surprise filed or triaged, patch applied). The console streams the
journal and the concierge uses it for "what changed since X". The journal is a record, not the truth: the files
it points at are. Deleting it loses history, not state.

Event: {"ts", "kind", "by", "via", ...kind fields}. "by" = $ORGANISM_MEMBER inside a member session, else
$ORGANISM_ACTOR (set by the gateway, e.g. "owner"), else "cli". "via" = $ORGANISM_VIA (console | concierge | mcp) or
"cli". An event's id is the byte offset of its line, assigned when read (stable because the file is append-only).
Stdlib only.
"""
from __future__ import annotations

import errno
import fcntl
import json
import os
import stat
from datetime import datetime, timezone
from pathlib import Path

KINDS = {
    "wall_written", "wall_status", "decision", "urgent_sent", "watered", "water_refused", "session_exited",
    "stop_requested", "stopped", "speciated", "surprise_filed", "surprise_triaged", "patch_applied",
    "patch_rejected", "member_changed", "file_changed", "action_proposed", "action_confirmed", "action_rejected",
    "turn_started", "turn_ended", "turn_queued", "turtle_notice", "turtle_control", "turtle_mode", "turtle_started",
    "turtle_stopped",
}


PLUMBING = (".organism", "logs", "walls", "patches", "surprises", "archive")


def unlink_dir_links(path) -> None:
    """Remove symlinks at the folders between the organism root and `path` when `path` is in the organism's own
    plumbing (.organism, logs, walls, patches, surprises, archive), so a write there cannot land elsewhere (review M10
    recheck). Member folders are never touched (an owner may link those on purpose)."""
    p = Path(os.path.abspath(path))
    root = next((a for a in p.parents if os.path.lexists(a / ".organism")), None)
    if root is None:
        return
    parts = p.relative_to(root).parts
    if not parts or parts[0] not in PLUMBING:
        return
    cur = root
    for part in parts[:-1]:
        cur = cur / part
        if cur.is_symlink():
            os.unlink(cur)


def open_append(path, mode: int = 0o644):
    """Open a file in an organism folder for appending, never through a link a task left there (review M10 recheck).
    Tasks can write the organism folder; the processes that append here (the turtle, the kit's commands, the service)
    run outside the task sandbox, so a symlink or hard link here could make them write into the turtle's private state.
    A symlink at the file or at a folder between the organism root and it is removed; a file with more than one hard
    link is replaced by a new one. Text mode, utf-8."""
    p = Path(os.path.abspath(path))
    unlink_dir_links(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(3):
        try:
            fd = os.open(p, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, mode)
        except OSError as e:
            if e.errno in (errno.ELOOP, errno.EMLINK) and os.path.islink(p):
                os.unlink(p)
                continue
            raise
        st = os.fstat(fd)
        if stat.S_ISREG(st.st_mode) and st.st_nlink <= 1:
            return os.fdopen(fd, "a", encoding="utf-8")
        os.close(fd)
        os.unlink(p)
    raise OSError(f"cannot open {p} for appending without a link")


def journal_path(root: Path) -> Path:
    return Path(root) / ".organism" / "events.jsonl"


def actor() -> str:
    return os.environ.get("ORGANISM_MEMBER") or os.environ.get("ORGANISM_ACTOR") or "cli"


def emit(root: Path, kind: str, **fields) -> dict:
    """Append one event. Never raises on a write problem (a missing journal must not break the command)."""
    ev = {"ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "kind": kind,
          "by": fields.pop("by", None) or actor(), "via": fields.pop("via", None) or os.environ.get("ORGANISM_VIA", "cli")}
    ev.update({k: v for k, v in fields.items() if v is not None})
    line = json.dumps(ev, ensure_ascii=False, separators=(",", ":")) + "\n"
    p = journal_path(root)
    try:
        with open_append(p) as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            fh.write(line)
            fh.flush()
            fcntl.flock(fh, fcntl.LOCK_UN)
    except OSError:
        pass
    return ev


def read(root: Path, since: int = -1, limit: int = 500) -> tuple[list[dict], int]:
    """Events with id > since (oldest first), at most `limit`. Returns (events, end_offset)."""
    p = journal_path(root)
    out: list[dict] = []
    try:
        size = p.stat().st_size
    except OSError:
        return [], 0
    start = since + 1 if since >= 0 else 0
    if start > size:      # an id from a journal that was since replaced: nothing newer here; restart with since=-1
        return [], size
    with open(p, "rb") as fh:
        if start:
            fh.seek(start - 1)
            if fh.read(1) != b"\n":       # since was not a line start: skip to the next whole line
                fh.readline()
        while len(out) < limit:
            off = fh.tell()
            raw = fh.readline()
            if not raw or not raw.endswith(b"\n"):
                break
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            if isinstance(ev, dict):
                ev["id"] = off
                out.append(ev)
        end = fh.tell()
    return out, end


def tail(root: Path, n: int = 50) -> list[dict]:
    """The last n events (oldest first)."""
    p = journal_path(root)
    try:
        size = p.stat().st_size
    except OSError:
        return []
    back = min(size, max(4096, n * 400))
    while True:
        evs, _ = read(root, since=size - back - 1 if back < size else -1, limit=10 ** 6)
        if len(evs) >= n or back >= size:
            return evs[-n:]
        back = min(size, back * 4)
