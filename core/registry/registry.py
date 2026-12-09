#!/usr/bin/env python3
"""registry.py — read the member registry.

  organism registry validate          exit 1 and list problems if the registry breaks a rule
  organism registry list              one line per member
  organism registry get <id> [field]  JSON of a member (or one field)
  organism status [<id>] [--json]     members, live sessions and pending inbound walls (--json: full member views)
  organism snapshot                   the whole-organism snapshot the console shows (JSON)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "lib"), str(HERE)]
import organism_common as oc  # noqa: E402
import reg  # noqa: E402
import sessions  # noqa: E402


def pending_inbound(root: Path, mid: str) -> int:
    n = 0
    for d in (root / "walls").glob(f"*-to-{mid}"):
        for f in d.glob("*.json"):
            try:
                if json.loads(f.read_text()).get("status") in ("PENDING", "RETRY"):
                    n += 1
            except (OSError, ValueError):
                continue
    return n


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    root = oc.org_root()
    r = reg.load(root)
    cmd = argv[0]
    if cmd == "validate":
        probs = reg.validate(r, root)
        for p in probs:
            print(f"registry: {p}")
        print("registry: OK" if not probs else f"registry: {len(probs)} problem(s)")
        return 1 if probs else 0
    if cmd == "list":
        for m in r["members"]:
            print(f"{m['id']:<24} {m['kind']:<8} L{m['level']} pipe={reg.effective_pipe(r, m):<12} {m['status']:<8} {m['dir']}")
        return 0
    if cmd == "get" and len(argv) >= 2:
        m = reg.must_get(r, argv[1])
        if len(argv) > 2:
            v = m.get(argv[2])
            print(v if isinstance(v, str) else json.dumps(v))
        else:
            print(json.dumps(dict(m, pipe_effective=reg.effective_pipe(r, m)), indent=2))
        return 0
    if cmd == "snapshot":
        import snapshot
        import organism_events as events
        last = events.tail(root, 1)
        print(json.dumps(snapshot.organism_snapshot(root, last_event_id=last[-1]["id"] if last else None), indent=2))
        return 0
    if cmd == "status" and "--json" in argv:
        import snapshot
        want = next((a for a in argv[1:] if not a.startswith("--")), None)
        snap = snapshot.organism_snapshot(root)
        ms = [m for m in snap["members"] if not want or m["id"] == want]
        if want and not ms:
            reg.must_get(r, want)
        print(json.dumps(ms[0] if want else ms, indent=2))
        return 0
    if cmd == "status":
        want = argv[1] if len(argv) > 1 else None
        live = sessions.alive(root)
        for m in r["members"]:
            if want and m["id"] != want:
                continue
            pids = [str(e["pid"]) for e in live if e["member"] == m["id"]]
            print(f"{m['id']:<24} {m['status']:<8} pipe={reg.effective_pipe(r, m):<12} live={','.join(pids) or '-':<10} "
                  f"pending_walls={pending_inbound(root, m['id'])}"
                  f"{'' if m.get('certification') or m['kind'] == 'root' else '  uncertified'}")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
