#!/usr/bin/env python3
"""organism archive [--member ID] — snapshot every member's CANON.md that changed since its last snapshot.

Snapshot: archive/<member-id>/<utc_stamp>_<sha8>/CANON.md, plus one line in archive/index.jsonl:
{member, stamp, sha256, lines, lines_added, lines_removed, rule_citations, rule_citation_delta}.
Append-only: nothing in archive/ is ever rewritten. Cheap when nothing changed (content hash compare).
"""
from __future__ import annotations

import difflib
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pil  # noqa: E402
from pil import oc  # noqa: E402


def last_snapshots(root: Path) -> dict:
    last = {}
    idx = root / "archive" / "index.jsonl"
    if idx.exists():
        for line in idx.read_text().splitlines():
            try:
                e = json.loads(line)
                last[e["member"]] = e
            except (ValueError, KeyError):
                continue
    return last


def snapshot(root: Path, only: str | None = None) -> list[dict]:
    reg = pil.read_json(root / ".organism" / "registry.json") or {}
    last = last_snapshots(root)
    made = []
    for m in reg.get("members", []):
        if only and m["id"] != only:
            continue
        canon = root / m.get("dir", ".") / "CANON.md"
        if not canon.is_file():
            continue
        text = canon.read_text(encoding="utf-8", errors="replace")
        sha = hashlib.sha256(text.encode()).hexdigest()
        prev = last.get(m["id"])
        if prev and prev.get("sha256") == sha:
            continue
        prev_text = ""
        if prev:
            pp = root / "archive" / m["id"] / f"{prev['stamp']}_{prev['sha256'][:8]}" / "CANON.md"
            prev_text = pp.read_text(encoding="utf-8", errors="replace") if pp.exists() else ""
        added = removed = 0
        for d in difflib.ndiff(prev_text.splitlines(), text.splitlines()):
            added += d.startswith("+ ")
            removed += d.startswith("- ")
        stamp = oc.utc_stamp()
        dest = root / "archive" / m["id"] / f"{stamp}_{sha[:8]}"
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "CANON.md").write_text(text, encoding="utf-8")
        cites = len(pil.RULE_ID_RX.findall(text))
        e = {"member": m["id"], "stamp": stamp, "sha256": sha, "lines": len(text.splitlines()),
             "lines_added": added, "lines_removed": removed, "rule_citations": cites,
             "rule_citation_delta": cites - (prev or {}).get("rule_citations", 0)}
        with oc.open_append(root / "archive" / "index.jsonl") as fh:
            fh.write(json.dumps(e) + "\n")
        made.append(e)
    return made


def main(argv: list[str]) -> int:
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    only = argv[argv.index("--member") + 1] if "--member" in argv else None
    root = oc.org_root()
    made = snapshot(root, only)
    for e in made:
        print(f"archive: {e['member']} {e['stamp']}_{e['sha256'][:8]} (+{e['lines_added']} -{e['lines_removed']})")
    print(f"archive: {len(made)} snapshot(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
