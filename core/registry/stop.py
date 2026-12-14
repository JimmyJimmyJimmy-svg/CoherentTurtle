#!/usr/bin/env python3
"""organism stop <member-id> [--grace SECONDS] [--message "..."] [--from ID]

Explicitly stops a member's live session:
  1. sends a signed wind-down URGENT (finish the current step, write HANDOFF.md, close);
  2. waits up to --grace seconds (default $ORGANISM_STOP_GRACE_SEC or 120) for the session to end by itself;
  3. otherwise terminates the session's process group (TERM, then KILL after 10 s).
Either way the outcome is recorded: logs/water_audit.jsonl (`stopped`), .organism/events.jsonl (`stop_requested`,
`stopped`), and an undelivered wind-down signal is withdrawn so the member's NEXT session does not start by winding
down. A member with no live session: nothing is sent; the outcome `not_running` is recorded.
The claude pipe's hook and the open pipe's OpenCode plugin deliver the wind-down; on other pipes the grace period
simply runs out.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(KIT / "lib"), str(HERE), str(KIT / "core" / "pillars")]
import organism_common as oc  # noqa: E402
import organism_events as events  # noqa: E402
import organism_proc as proc  # noqa: E402
import reg  # noqa: E402
import sessions  # noqa: E402


def _audit(root: Path, member: str, outcome: str, pids: list) -> None:
    (root / "logs").mkdir(exist_ok=True)
    with oc.open_append(root / "logs" / "water_audit.jsonl") as fh:
        fh.write(json.dumps({"ts": oc.utc_now(), "event": "stopped", "member": member, "outcome": outcome,
                             "pids": pids, "by": events.actor(), "via": os.environ.get("ORGANISM_VIA", "cli")}) + "\n")


def _signal_group(pid: int, sig: int) -> None:
    try:
        if os.getpgid(pid) == pid:
            os.killpg(pid, sig)
            return
    except OSError:
        pass
    try:
        os.kill(pid, sig)
    except OSError:
        pass


def _group_members(pgid: int) -> list[int]:
    return [p for p, q in proc.procs(all_users=True).items() if q["pgid"] == pgid]


def _kill_agent(pid: int) -> None:
    """SIGKILL every process in the session's group except the session runner (pid), which then records the exit."""
    for p in _group_members(pid):
        if p != pid:
            try:
                os.kill(p, signal.SIGKILL)
            except OSError:
                pass


def _close_records(root: Path, member: str, pid: int) -> None:
    """Last resort when the runner itself had to be killed: write the exit records it would have written."""
    hb = root / ".organism" / "run" / "heartbeats" / f"{member}.json"
    now = oc.utc_now()
    try:
        cur = json.loads(hb.read_text())
    except (OSError, ValueError):
        cur = {}
    if cur.get("running") and cur.get("pid") == pid:
        cur.update(running=False, ended_at=now, rc=137, last_pulse=now)
        oc.atomic_write(hb, json.dumps(cur) + "\n")
        with oc.open_append(root / "logs" / "usage.jsonl") as fh:
            fh.write(json.dumps({"ts": now, "member": member, "pipe": cur.get("pipe"), "started_at":
                                 cur.get("started_at"), "ended_at": now, "seconds": None, "rc": 137,
                                 "usage_source": None, "note": "killed by organism stop; runner killed too"}) + "\n")
        events.emit(root, "session_exited", member=member, pid=pid, rc=137, by=member, via="stop")


def _wait_gone(root: Path, member: str, secs: float) -> bool:
    end = time.time() + secs
    while time.time() < end:
        if not sessions.alive(root, member):
            return True
        time.sleep(0.5)
    return not sessions.alive(root, member)


def stop(root: Path, member: str, grace: float, message: str, src: str) -> str:
    r = reg.load(root)
    reg.must_get(r, member)
    live = sessions.alive(root, member)
    # a stopped member is not continued by its session runner after a full context budget (review B1); written even
    # when nothing runs now, so a continuation about to start (between two sessions) sees it too (re-check N7)
    oc.atomic_write(root / ".organism" / "run" / "stopped" / member,
                    json.dumps({"t": time.time(), "by": src, "pids": [int(e["pid"]) for e in live]}) + "\n")
    if not live:
        _audit(root, member, "not_running", [])
        events.emit(root, "stopped", member=member, outcome="not_running")
        return "not_running"
    pids = [int(e["pid"]) for e in live]
    import urgent
    import pil
    sig = urgent.sign(root, {"type": "URGENT", "target": member, "source": src, "created_at": oc.utc_now(),
                             "action": "WIND_DOWN", "message": message})
    up = root / "walls" / f"URGENT_{member}.json"
    pil.write_json(up, sig)
    events.emit(root, "stop_requested", member=member, grace_sec=grace, pids=pids)
    outcome = "wound_down"
    if not _wait_gone(root, member, grace):
        outcome = "terminated"
        for p in pids:
            _signal_group(p, signal.SIGTERM)
        if not _wait_gone(root, member, 10):
            outcome = "killed"
            for p in pids:
                _kill_agent(p)
            if not _wait_gone(root, member, 10):
                for p in pids:
                    _signal_group(p, signal.SIGKILL)
                    _wait_gone(root, member, 3)
                    _close_records(root, member, p)
    # withdraw our wind-down if it was never delivered (same signature = same signal)
    cur = pil.read_json(up)
    if isinstance(cur, dict) and cur.get("_hmac") == sig["_hmac"]:
        dest = root / "walls" / "consumed" / f"{oc.utc_stamp()}_withdrawn_URGENT_{member}.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(up), str(dest))
    _audit(root, member, outcome, pids)
    events.emit(root, "stopped", member=member, outcome=outcome, pids=pids)
    return outcome


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    ap = argparse.ArgumentParser(prog="organism stop")
    ap.add_argument("member")
    ap.add_argument("--grace", type=float, default=float(os.environ.get("ORGANISM_STOP_GRACE_SEC", "120") or 120))
    ap.add_argument("--message", default="Stop requested: finish the current step, write .swarms/HANDOFF.md, "
                                         "update state.json, then end the session.")
    ap.add_argument("--from", dest="src", default="root")
    a = ap.parse_args(argv)
    if a.grace < 0:
        oc.die("--grace must be >= 0")
    root = oc.org_root()
    out = stop(root, a.member, a.grace, a.message, a.src)
    print(f"stop: {a.member} {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
