#!/usr/bin/env python3
"""A session runner that has exited but is not yet reaped is not a live session (2026-12-21: after a killed turn the
turtle loop, a child subreaper, kept an unreaped runner; its start token still matched active.json, so the loop waited
for ever: "a session of root is registered as live").

  - an unreaped exited runner whose process group is empty: not live, and busy_reason() is free
  - an unreaped exited runner whose group still has a live process (its agent survived): live
  - a running runner: live

Hermetic: plain processes, a temp organism; no AI session.  python3 tests/runtime/test_session_zombie.py
"""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
W = Path(tempfile.mkdtemp(prefix="test-session-zombie-")).resolve()
FAILS: list[str] = []
N = 0


def check(name: str, cond: bool, detail="") -> None:
    global N
    N += 1
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f"\n       {str(detail)[:600]}"))
    if not cond:
        FAILS.append(name)


def wait_state(pid: int, want: str, proc) -> bool:
    for _ in range(100):
        if proc.state(pid) == want:
            return True
        time.sleep(0.05)
    return False


def main() -> int:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ORGANISM_", "WATERING_", "TURTLE_"))}
    env.update({"HOME": str(W / "home"), "SEEDLING_DATA_HOME": str(W / "data"), "XDG_STATE_HOME": str(W / "state"),
                "ORGANISM_MACHINE_DIR": str(W / "state" / "m")})
    (W / "home").mkdir()
    root = W / "org"
    assert subprocess.run([*organism_cmd.organism(KIT), "init", str(root)], env=env,
                          capture_output=True).returncode == 0
    # organism scope: in box scope busy_reason() also sees other organisms' turns on this machine (a benchmark, the
    # owner's own Turtle), which is right for the loop but not what this test is about (review 2026-12-21)
    assert subprocess.run([*organism_cmd.organism(KIT), "turtle", "set", "slot_scope", "organism"], env=env,
                          cwd=root, capture_output=True).returncode == 0
    os.environ.clear()
    os.environ.update(env)
    for d in ("lib", "core/registry", "core/turtle"):
        sys.path.insert(0, str(KIT / d))
    import organism_proc as proc
    import sessions
    import slot

    dead = subprocess.Popen(["true"], start_new_session=True)            # exits at once; never waited for here
    kept = subprocess.Popen(["sh", "-c", "sleep 30 & exit 0"], start_new_session=True)   # leader exits, sleep stays
    live = subprocess.Popen(["sleep", "30"], start_new_session=True)
    try:
        check("setup: the exited runners are zombies", wait_state(dead.pid, "Z", proc) and wait_state(kept.pid, "Z", proc),
              (proc.state(dead.pid), proc.state(kept.pid)))
        entries = [{"pid": p.pid, "member": "root", "pipe": "open", "started_at": "x", "log": "x",
                    "proc_start": sessions.proc_start(p.pid)} for p in (dead, kept, live)]
        check("setup: zombies keep their start token (why the old check counted them)",
              entries[0]["proc_start"] is not None, entries[0])
        check("an exited, unreaped runner with an empty group is not live", not sessions.is_alive(entries[0]))
        check("an exited runner whose agent still runs in its group is live", sessions.is_alive(entries[1]))
        check("a running runner is live", sessions.is_alive(entries[2]))
        f = root / ".organism" / "run" / "active.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps([entries[0]]))
        check("busy_reason: a zombie runner does not block the next turn", slot.busy_reason(root) is None,
              slot.busy_reason(root))
        f.write_text(json.dumps([entries[2]]))
        check("busy_reason: a running runner still blocks it", "registered as live" in (slot.busy_reason(root) or ""),
              slot.busy_reason(root))
    finally:
        for p in (kept, live):
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                pass
        for p in (dead, kept, live):
            p.wait()
    print(f"\n{N - len(FAILS)}/{N} passed" + (f"; FAILED: {FAILS}" if FAILS else ""))
    shutil.rmtree(W, ignore_errors=True)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
