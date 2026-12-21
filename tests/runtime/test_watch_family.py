#!/usr/bin/env python3
"""Per-machine slot scope (box): the nested-session guard (core/turtle/watch.py) counts a turn of ANOTHER organism only
when that organism shares this machine dir (slot pins). An organism with its own machine dir (a test suite, the quality
benchmark) has its own slot, so its running AI session is never ended by this turtle (found 2026-12-21: the suites'
stub turns SIGTERMed benchmark sessions on the same box).

Hermetic: a stand-in 'opencode' process (sleep with that name) carrying a turn marker; no AI session.
python3 tests/runtime/test_watch_family.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
W = Path(tempfile.mkdtemp(prefix="test-watch-family-")).resolve()
FAILS: list[str] = []
N = 0


def check(name: str, cond: bool, detail="") -> None:
    global N
    N += 1
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f"\n       {str(detail)[:600]}"))
    if not cond:
        FAILS.append(name)


def main() -> int:
    if not Path("/proc/self/environ").exists():
        print("  (no /proc: Linux only)")
        return 0
    for k in [k for k in os.environ if k.startswith(("ORGANISM_", "WATERING_", "TURTLE_"))]:
        os.environ.pop(k)
    os.environ["ORGANISM_MACHINE_DIR"] = str(W / "machine")
    sys.path[:0] = [str(KIT / "core" / "turtle"), str(KIT / "lib")]
    import slot
    import watch
    root = W / "org"
    (root / ".organism").mkdir(parents=True)
    (root / ".organism" / "organism.json").write_text(json.dumps({"id": "aaaaaaaaaaaa", "name": "t"}))
    me = slot.org_id(root)
    other = W / "elsewhere"
    other.mkdir()
    os.environ.pop("HOME", None)
    def run(machine_env: dict) -> bool:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("ORGANISM_", "WATERING_"))}
        env.update(machine_env, ORGANISM_TURN="bbbbbbbbbbbb/2026-12-21T00-00-00Z_root_x")
        p = subprocess.Popen(["bash", "-c", "exec -a opencode sleep 60"], env=env, cwd=str(other))
        try:
            time.sleep(0.5)
            return p.pid in {h["pid"] for h in watch.scan(root, me, box=True)}
        finally:
            p.kill()
            p.wait()
    check("box scope: a turn of an organism with its own machine dir (ORGANISM_MACHINE_DIR) is not ours",
          not run({"ORGANISM_MACHINE_DIR": str(W / "other-machine")}))
    check("box scope: a turn with its own HOME (the benchmark) is not ours", not run({"HOME": str(W / "bench-home")}))
    check("box scope: a turn sharing this machine dir still counts (one session per machine)",
          run({"ORGANISM_MACHINE_DIR": str(W / "machine")}))
    check("box scope: a turn whose machine dir cannot be told still counts (fails closed)", run({}))
    print(f"{N - len(FAILS)}/{N} passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
