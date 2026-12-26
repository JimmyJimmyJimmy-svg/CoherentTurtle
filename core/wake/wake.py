#!/usr/bin/env python3
"""organism wake [--apply] [--json] — bounded waker for members that have old, unanswered walls and no live session.

A member is woken when ALL hold (constants are CONVENTIONS, override with env):
  - it is not root, not RETIRED, and has no live session (.organism/run/active.json, process checked);
  - walls/<x>-to-<member>/ holds a PENDING or RETRY wall older than ORGANISM_WAKE_MIN_AGE_MIN (default 100 minutes:
    one coordination round trip) and younger than ORGANISM_WAKE_MAX_AGE_DAYS (default 30; older ones are left for
    a human);
  - it was not woken in the last 24 h, and fewer than ORGANISM_WAKE_PER_DAY (default 6) wakes happened organism-wide.
Dry run by default: prints and logs the would-wake list (logs/wake.jsonl). --apply starts each member with
`organism water <member> --task "<process these walls>"`. Run a few days of dry runs before enabling --apply.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(KIT / "lib"), str(KIT / "core" / "registry"), str(KIT / "core" / "pillars")]
import organism_common as oc  # noqa: E402
import launch  # noqa: E402 - how to start the organism command on this OS (lib/launch.py)
import reg  # noqa: E402
import sessions  # noqa: E402
import pil  # noqa: E402


def cfg() -> dict:
    return {"min_age_h": float(os.environ.get("ORGANISM_WAKE_MIN_AGE_MIN", 100)) / 60,
            "max_age_h": float(os.environ.get("ORGANISM_WAKE_MAX_AGE_DAYS", 30)) * 24,
            "per_day": int(os.environ.get("ORGANISM_WAKE_PER_DAY", 6))}


def plan(root: Path) -> tuple[list[dict], dict]:
    c = cfg()
    r = reg.load(root)
    live = {e["member"] for e in sessions.alive(root)}
    st_path = root / ".organism" / "run" / "wake_state.json"
    state = pil.read_json(st_path) or {"last_wake": {}}
    now = time.time()
    recent = [t for t in state["last_wake"].values() if now - t < 86400]
    budget = c["per_day"] - len(recent)
    out = []
    for m in r["members"]:
        mid = m["id"]
        if m["kind"] == "root" or m.get("status") == "RETIRED" or mid in live:
            continue
        if now - state["last_wake"].get(mid, 0) < 86400:
            continue
        walls = []
        for ch, f, w in pil.iter_walls(root):
            if not ch.endswith(f"-to-{mid}") or not isinstance(w, dict) or w.get("status") not in ("PENDING", "RETRY"):
                continue
            age = pil.age_hours(w.get("created_at"))
            if age is not None and c["min_age_h"] <= age <= c["max_age_h"]:
                walls.append(str(f.relative_to(root)))
        if walls:
            out.append({"member": mid, "walls": walls})
    return out[:max(budget, 0)], state


def main(argv: list[str]) -> int:
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    apply = "--apply" in argv
    root = oc.org_root()
    if (pil.read_json(root / ".organism" / "organism.json") or {}).get("run_mode") == "turtle":
        print("wake: not used in turtle mode (the turtle loop runs members with pending walls)")
        return 0
    todo, state = plan(root)
    (root / "logs").mkdir(exist_ok=True)
    for t in todo:
        ev = {"ts": oc.utc_now(), "member": t["member"], "walls": t["walls"], "applied": apply}
        if apply:
            task = ("You were woken because these walls addressed to you are still PENDING. Process them (oldest "
                    "first), mark each with `organism wall ack`, then close:\n" + "\n".join(f"- {w}" for w in t["walls"]))
            rc = subprocess.run([*launch.organism(KIT), "water", t["member"], "--task", task],
                                capture_output=True, text=True)
            ev["rc"] = rc.returncode
            ev["out"] = (rc.stdout + rc.stderr).strip()[-300:]
            if rc.returncode == 0:
                state["last_wake"][t["member"]] = time.time()
        with oc.open_append(root / "logs" / "wake.jsonl") as fh:
            fh.write(json.dumps(ev) + "\n")
        print(f"wake: {'started' if apply else 'would start'} {t['member']} ({len(t['walls'])} wall(s))")
    if apply:
        pil.write_json(root / ".organism" / "run" / "wake_state.json", state)
    if "--json" in argv:
        print(json.dumps(todo, indent=2))
    print(f"wake: {len(todo)} member(s){'' if apply else ' (dry run)'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
