"""sessions.py — live-session tracking in .organism/run/active.json (who is running now). Stdlib only.

An entry: {"pid", "member", "pipe", "started_at", "log", "proc_start"}. proc_start is the process start time (field 22
of /proc/<pid>/stat on Linux; seconds.microseconds from the kernel on macOS), so a recycled pid is not mistaken for the
session (F-CT-12: check the process, not the record).
CLI (used by water.sh):  sessions.py alive <member> | register <member> <pid> <pipe> <log> | prune | count
"""
from __future__ import annotations

import fcntl
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import organism_common as oc  # noqa: E402
import organism_proc as proc  # noqa: E402


def _file(root: Path) -> Path:
    return root / ".organism" / "run" / "active.json"


def proc_start(pid: int) -> str | None:
    return proc.start_token(pid)


def group_alive(pgid: int) -> bool:
    """Any live (non-zombie) process in process group pgid? A session runner is its group's leader (setsid), so a
    killed runner whose agent survived is still a live session."""
    return bool(proc.group_members(pgid))


def is_alive(e: dict) -> bool:
    pid = int(e.get("pid", 0) or 0)
    if pid <= 0:
        return False
    if proc.state(pid) == "Z":
        # exited but not yet reaped (e.g. adopted by the turtle loop, a child subreaper): a zombie keeps its start
        # token, so it used to count as live and the loop waited on it for ever ("a session of root is registered as
        # live", seen 2026-12-21 after a killed turn). Live only if something of its group still runs.
        return group_alive(pid)
    st = proc_start(pid)
    if st is None:
        return bool(e.get("proc_start")) and group_alive(pid)
    return e.get("proc_start") in (None, st) or group_alive(pid)


def _rw(root: Path, fn):
    f = _file(root)
    f.parent.mkdir(parents=True, exist_ok=True)
    with open(f.with_suffix(".lock"), "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            data = json.loads(f.read_text()) if f.exists() else []
        except ValueError:
            data = []
        data, out = fn(data)
        oc.atomic_write(f, json.dumps(data, indent=2) + "\n")
        return out


def prune(root: Path) -> list[dict]:
    return _rw(root, lambda d: ([e for e in d if is_alive(e)],) * 2)


def alive(root: Path, member: str | None = None) -> list[dict]:
    live = prune(root)
    return [e for e in live if member is None or e.get("member") == member]


def alive_readonly(root: Path, member: str | None = None) -> list[dict]:
    """Like alive() but never rewrites active.json (readers such as the console must not create file churn)."""
    try:
        data = json.loads(_file(root).read_text())
    except (OSError, ValueError):
        return []
    return [e for e in data if isinstance(e, dict) and is_alive(e) and (member is None or e.get("member") == member)]


def register(root: Path, member: str, pid: int, pipe: str, log: str) -> None:
    entry = {"pid": pid, "member": member, "pipe": pipe, "started_at": oc.utc_now(), "log": log,
             "proc_start": proc_start(pid)}
    _rw(root, lambda d: ([e for e in d if is_alive(e)] + [entry], None))


def main(argv: list[str]) -> int:
    root = oc.org_root()
    if not argv:
        print(__doc__)
        return 2
    cmd = argv[0]
    if cmd == "alive":
        live = alive(root, argv[1] if len(argv) > 1 else None)
        print(",".join(str(e["pid"]) for e in live))
        return 0
    if cmd == "register" and len(argv) == 5:
        register(root, argv[1], int(argv[2]), argv[3], argv[4])
        return 0
    if cmd == "prune":
        prune(root)
        return 0
    if cmd == "count":
        print(len(alive(root)))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
