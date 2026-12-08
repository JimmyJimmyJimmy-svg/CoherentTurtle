#!/usr/bin/env python3
"""organism events [--since ID] [--limit N] [--kind K] [--follow] [--json]

The organism's event journal (.organism/events.jsonl): every wall written or acked, decision, urgent signal,
watering, session exit, stop, speciation, surprise and patch outcome, with who did it and through what (cli, console,
concierge, mcp). An event's id is its byte offset; pass the last id you saw as --since to get only newer ones.
--follow keeps printing new events until interrupted.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "lib")]
import organism_common as oc  # noqa: E402
import organism_events as events  # noqa: E402


def fmt(e: dict) -> str:
    skip = {"id", "ts", "kind", "by", "via"}
    rest = " ".join(f"{k}={v}" for k, v in e.items() if k not in skip)
    return f"{e['id']:>8}  {e.get('ts')}  {e.get('kind'):<16} by={e.get('by')} via={e.get('via')}  {rest}"


def main(argv: list[str]) -> int:
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    ap = argparse.ArgumentParser(prog="organism events")
    ap.add_argument("--since", type=int, default=None)
    ap.add_argument("--limit", type=int, default=50)
    ap.add_argument("--kind")
    ap.add_argument("--follow", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    root = oc.org_root()
    if a.since is None:
        evs = events.tail(root, a.limit if not a.kind else 10 ** 6)
        last = evs[-1]["id"] if evs else -1
    else:
        evs, _ = events.read(root, since=a.since, limit=a.limit if not a.kind else 10 ** 6)
        last = evs[-1]["id"] if evs else a.since
    if a.kind:
        evs = [e for e in evs if e.get("kind") == a.kind][-a.limit:]
    for e in evs:
        print(json.dumps(e) if a.json else fmt(e))
    while a.follow:
        time.sleep(1)
        new, _ = events.read(root, since=last, limit=1000)
        for e in new:
            last = e["id"]
            if not a.kind or e.get("kind") == a.kind:
                print(json.dumps(e) if a.json else fmt(e), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
