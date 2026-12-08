#!/usr/bin/env python3
"""organism usage [--member ID] [--since 2026-12-01T00:00:00Z] [--json] — what sessions cost, per member.

Reads logs/usage.jsonl (one line per finished session, written by `organism water`'s session runner): seconds always;
tokens and cost only where the pipe reports them (claude reports tokens and a cost estimate; codex a token total;
others nothing yet: shown as unknown, never guessed).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "lib")]
import organism_common as oc  # noqa: E402

NUM = ("seconds", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "total_tokens",
       "cost_usd_reported")


def rows(root: Path, member: str | None = None, since: str | None = None) -> list[dict]:
    out = []
    try:
        lines = (root / "logs" / "usage.jsonl").read_text().splitlines()
    except OSError:
        return out
    for l in lines:
        try:
            r = json.loads(l)
        except ValueError:
            continue
        if not isinstance(r, dict) or (member and r.get("member") != member) or (since and (r.get("ts") or "") < since):
            continue
        out.append(r)
    return out


def summary(root: Path, member: str | None = None, since: str | None = None) -> dict:
    per: dict = {}
    for r in rows(root, member, since):
        s = per.setdefault(r.get("member") or "?", {"sessions": 0, "failed": 0, "unreported_sessions": 0,
                                                    **{k: 0 for k in NUM}})
        s["sessions"] += 1
        s["failed"] += 1 if r.get("rc") not in (0, None) else 0
        if not r.get("usage_source"):
            s["unreported_sessions"] += 1
        for k in NUM:
            if isinstance(r.get(k), (int, float)):
                s[k] = round(s[k] + r[k], 4)
    tot = {"sessions": 0, "failed": 0, "unreported_sessions": 0, **{k: 0 for k in NUM}}
    for s in per.values():
        for k in tot:
            tot[k] = round(tot[k] + s[k], 4)
    return {"since": since, "members": per, "total": tot,
            "note": "tokens/cost only where the pipe reports them; cost_usd_reported is the pipe's own estimate"}


def main(argv: list[str]) -> int:
    import argparse
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    ap = argparse.ArgumentParser(prog="organism usage")
    ap.add_argument("--member")
    ap.add_argument("--since")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    s = summary(oc.org_root(), a.member, a.since)
    if a.json:
        print(json.dumps(s, indent=2))
        return 0
    for mid, x in sorted(s["members"].items()):
        print(f"{mid:<24} sessions={x['sessions']:<4} failed={x['failed']:<3} time={x['seconds']}s "
              f"in={x['input_tokens']} out={x['output_tokens']} cost~${x['cost_usd_reported']}"
              f"{'  (' + str(x['unreported_sessions']) + ' without usage data)' if x['unreported_sessions'] else ''}")
    t = s["total"]
    print(f"usage: {t['sessions']} session(s), {t['seconds']}s, reported cost ~${t['cost_usd_reported']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
