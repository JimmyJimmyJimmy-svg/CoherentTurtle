#!/usr/bin/env python3
"""organism surprise — disturbances nobody planned for (surprises/<originator>/<utc_stamp>_<desc>.json).

  organism surprise file --originator ID --direction "what appeared" --urgency routine|elevated|critical
                         --affects "who/what" --anti-binder "..." [--why-rejected "..."] [--resurrection "..."]
                         [--evidence PATH ...] [--justification "why this was not foreseen"] [--response "..."]
                         [--desc short-slug] [--cite ID ...] [--key dedupe-key]
  organism surprise list [--all] [--json]          open ones, critical -> elevated -> routine, oldest first
  organism surprise triage <file> --status ACKNOWLEDGED|INTEGRATED|DEFERRED [--by ID] [--note "..."]

Lifecycle: REPORTED -> ACKNOWLEDGED -> INTEGRATED | DEFERRED. With --key, an open surprise with the same key is
updated (count, last_seen) instead of filing a new one, so a recurring condition stays one item.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pil  # noqa: E402
from pil import oc  # noqa: E402

OPEN = {"REPORTED", "ACKNOWLEDGED", "DEFERRED"}


def iter_surprises(root: Path):
    for f in sorted((root / "surprises").glob("*/*.json")):
        s = pil.read_json(f)
        if isinstance(s, dict) and s.get("type") == "surprise":
            yield f, s


def file_surprise(root: Path, originator: str, direction: str, urgency: str, affects: str, ab: dict,
                  evidence=(), justification: str = "", response: str = "", desc: str = "",
                  citations=(), key: str = "") -> Path:
    if originator not in pil.endpoints(root) and not oc.slug_ok(originator):
        oc.die(f"originator '{originator}' is neither a member nor a valid slug")
    if urgency not in pil.URGENCY:
        oc.die(f"urgency must be one of {pil.URGENCY}")
    if not direction.strip():
        oc.die("--direction is required")
    if not ab.get("statement", "").strip():
        oc.die("--anti-binder is required (F-DRIFT-5)")
    now = oc.utc_now()
    if key:
        for f, s in iter_surprises(root):
            if s.get("key") == key and s.get("status") in OPEN:
                s["count"] = int(s.get("count", 1)) + 1
                s["last_seen"] = now
                if pil.URGENCY.index(urgency) > pil.URGENCY.index(s.get("urgency", "routine")):
                    s["urgency"] = urgency
                s["payload"]["disturbance_direction"] = direction
                pil.write_json(f, s)
                pil.events.emit(root, "surprise_filed", path=str(f.relative_to(root)), originator=originator,
                                urgency=s["urgency"], count=s["count"])
                return f
    desc = desc or re.sub(r"[^a-z0-9]+", "-", direction.lower()).strip("-")[:40] or "surprise"
    p = pil.unique_path(root / "surprises" / originator, f"{oc.utc_stamp()}_{desc}")
    s = {"id": f"{originator}_{p.stem}", "originator": originator, "type": "surprise", "status": "REPORTED",
         "created_at": now, "last_seen": now, "count": 1, "key": key or None, "urgency": urgency,
         "citations": list(citations) or ["F-CT-4: an uncaptured disturbance direction (A9)"],
         "payload": {"disturbance_direction": direction, "evidence_paths": list(evidence), "affects": affects,
                     "prior_unknown_justification": justification, "proposed_response": response},
         "anti_binder": {"statement": ab.get("statement", ""),
                         "why_rejected": ab.get("why_rejected") or "absorbing it silently would hide a new disturbance",
                         "resurrection_condition": ab.get("resurrection_condition") or "the same condition recurs after integration"},
         "history": [{"status": "REPORTED", "at": now, "by": originator}]}
    pil.write_json(p, s)
    pil.events.emit(root, "surprise_filed", path=str(p.relative_to(root)), originator=originator, urgency=urgency,
                    count=1)
    return p


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    root = oc.org_root()
    cmd, rest = argv[0], argv[1:]
    if cmd == "file":
        ap = argparse.ArgumentParser(prog="organism surprise file")
        ap.add_argument("--originator", required=True)
        ap.add_argument("--direction", required=True)
        ap.add_argument("--urgency", default="routine", choices=pil.URGENCY)
        ap.add_argument("--affects", default="")
        ap.add_argument("--anti-binder", required=True)
        ap.add_argument("--why-rejected", default="")
        ap.add_argument("--resurrection", default="")
        ap.add_argument("--evidence", action="append", default=[])
        ap.add_argument("--justification", default="")
        ap.add_argument("--response", default="")
        ap.add_argument("--desc", default="")
        ap.add_argument("--cite", action="append", default=[])
        ap.add_argument("--key", default="")
        a = ap.parse_args(rest)
        p = file_surprise(root, a.originator, a.direction, a.urgency, a.affects,
                          {"statement": a.anti_binder, "why_rejected": a.why_rejected,
                           "resurrection_condition": a.resurrection},
                          a.evidence, a.justification, a.response, a.desc, a.cite, a.key)
        print(p.relative_to(root))
        return 0
    if cmd == "list":
        show_all = "--all" in rest
        rows = []
        for f, s in iter_surprises(root):
            if not show_all and s.get("status") not in OPEN:
                continue
            rows.append({"file": str(f.relative_to(root)), "status": s.get("status"), "urgency": s.get("urgency"),
                         "count": s.get("count", 1), "age_h": pil.age_hours(s.get("created_at")),
                         "direction": s.get("payload", {}).get("disturbance_direction", "")})
        rows.sort(key=lambda r: (-pil.URGENCY.index(r["urgency"] if r["urgency"] in pil.URGENCY else "routine"),
                                 -(r["age_h"] or 0)))
        if "--json" in rest:
            print(json.dumps(rows, indent=2))
        else:
            for r in rows:
                print(f"{r['urgency']:<9} {r['status']:<12} x{r['count']:<3} {str(r['age_h']) + 'h':>8}  "
                      f"{r['file']}  {r['direction'][:70]}")
        return 0
    if cmd == "triage":
        ap = argparse.ArgumentParser(prog="organism surprise triage")
        ap.add_argument("file")
        ap.add_argument("--status", required=True, choices=["ACKNOWLEDGED", "INTEGRATED", "DEFERRED"])
        ap.add_argument("--by", default="root")
        ap.add_argument("--note", default="")
        a = ap.parse_args(rest)
        p = Path(a.file) if Path(a.file).exists() else root / a.file
        s = pil.read_json(p)
        if not isinstance(s, dict):
            oc.die(f"{p} is not a readable surprise")
        if a.status not in pil.SURPRISE_FLOW.get(s.get("status"), set()):
            oc.die(f"{s.get('status')} -> {a.status} is not an allowed transition")
        now = oc.utc_now()
        s["status"] = a.status
        s["updated_at"] = now
        s.setdefault("history", []).append({"status": a.status, "at": now, "by": a.by, "note": a.note})
        pil.write_json(p, s)
        try:
            rel = str(p.resolve().relative_to(root.resolve()))
        except ValueError:
            rel = str(p)
        pil.events.emit(root, "surprise_triaged", path=rel, status=a.status, by=a.by)
        print(f"{p.name}: {a.status}")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
