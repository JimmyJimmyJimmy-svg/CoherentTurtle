#!/usr/bin/env python3
"""organism wall — routine handoffs between members (walls/<from>-to-<to>/<utc_stamp>_<TYPE>.json).

  organism wall write --from A --to B --type TYPE --cite "F-CT-12: ..." [--cite ...]
                      --anti-binder "rejected option" --why-rejected "..." --resurrection "..."
                      [--payload-json '{...}' | --payload-file F | --message "text"] [--status PENDING]
  organism wall list [--to B] [--from A] [--status S] [--json]
  organism wall show <file> [--json]
  organism wall ack <file> --status ACCEPTED|IN_PROGRESS|COMPLETED|FAILED|RETRY|ESCALATED [--by ID] [--result "..."]
  organism wall check            exit 1 listing every live wall missing anti_binder / citations (F-DRIFT-3, F-DRIFT-5)

Lifecycle: PENDING -> ACCEPTED -> IN_PROGRESS -> COMPLETED | FAILED -> RETRY (max 3) -> ESCALATED. Every transition is
appended to the wall's `history` with a timestamp. Endpoints are registry members, `owner`, or `all`.
A wall in an owner-to-* channel that the owner did not write (no owner seal) is marked NOT FROM THE OWNER in `list`
and `show` ("not_from_owner": true with --json), in every run mode.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pil  # noqa: E402
from pil import oc  # noqa: E402
import organism_events as events  # noqa: E402


def write_wall(root: Path, src: str, dst: str, typ: str, payload: dict, citations: list[str], ab: dict,
               status: str = "PENDING", extra: dict | None = None) -> Path:
    eps = pil.endpoints(root)
    for e in (src, dst):
        if e not in eps:
            oc.die(f"unknown wall endpoint '{e}' (members: {', '.join(sorted(eps))})")
    if src == dst:
        oc.die("a wall needs two different endpoints")
    if src == "owner":
        _owner_seal().in_session() and oc.die("a wall from the owner is written from the owner's own shell or the app, "
                                              "not from inside a member session or turn", 3)
    if not pil.TYPE_RX.match(typ):
        oc.die(f"type must be UPPER_SNAKE (got {typ!r})")
    if not citations:
        oc.die("at least one --cite is required (F-DRIFT-3)")
    if not pil.anti_binder_ok(ab):
        oc.die("--anti-binder, --why-rejected and --resurrection are all required (F-DRIFT-5)")
    if typ == "OWNER_ADJUDICATION_RESPONSE":
        oc.die("OWNER_ADJUDICATION_RESPONSE walls are written only by `organism decide` (the owner's answer)")
    if typ == "OWNER_ADJUDICATION":
        import adjudication
        if dst != "owner":
            oc.die("an OWNER_ADJUDICATION wall goes to 'owner' (--to owner)")
        probs = adjudication.payload_problems(payload)
        if probs:
            oc.die("OWNER_ADJUDICATION payload: " + "; ".join(probs) + " (see `organism decide --help`)")
        status = "PENDING"
    stamp, now = oc.utc_stamp(), oc.utc_now()
    p = pil.unique_path(root / "walls" / f"{src}-to-{dst}", f"{stamp}_{typ}")
    w = {"id": f"{src}-to-{dst}_{p.stem}", "source": src, "target": dst, "type": typ, "status": status,
         "created_at": now, "citations": citations, "payload": payload, "result": None, "anti_binder": ab,
         "history": [{"status": status, "at": now, "by": src, **_via()}]}
    if extra:
        w.update(extra)
    if src == "owner":       # sealed before the file appears, so the turtle never reads it unsealed (review M10)
        if not _owner_seal().seal_wall(root, p, w):
            print("organism wall: warning: this wall could not be recorded as yours (private state not writable); "
                  "the turtle will treat it as an ordinary message", file=sys.stderr)
    pil.write_json(p, w)
    events.emit(root, "wall_written", path=str(p.relative_to(root)), source=src, target=dst, type=typ, status=status,
                urgency=(payload.get("urgency") if typ == "OWNER_ADJUDICATION" else None))
    return p


def _owner_seal():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "turtle"))
    import owner_seal
    return owner_seal


def _forged(root: Path, f: Path, w, ledger: dict | None = None) -> bool:
    try:
        rel = str(Path(f).resolve().relative_to(root.resolve()))
    except ValueError:
        return False
    return _owner_seal().forged_owner_wall(root, rel, w, ledger)


def _via() -> dict:
    """History entries made through the console or the concierge say so (plain CLI entries stay as before)."""
    import os
    v = os.environ.get("ORGANISM_VIA")
    out = {"via": v} if v and v != "cli" else {}
    t = os.environ.get("ORGANISM_TURN") or os.environ.get("ORGANISM_FROM_TURN") or ""
    if "/" in t:           # written inside a turtle turn: which one (Abandon Task skips walls of an abandoned task)
        out["turn"] = t.split("/", 1)[1]
    return out


def ack(path: Path, status: str, by: str | None, result: str | None, _decide: bool = False) -> dict:
    w = pil.read_json(path)
    if not isinstance(w, dict):
        oc.die(f"{path} is not a readable wall")
    if status in pil.DECIDE_ONLY and not _decide:
        oc.die(f"{status} is set only by `organism decide` (the owner's answer to an OWNER_ADJUDICATION wall)")
    if w.get("type") == "OWNER_ADJUDICATION" and not _decide:
        oc.die("an OWNER_ADJUDICATION wall changes only through `organism decide` (answer, --defer or --withdraw), "
               "so a decision cannot leave the owner's inbox without the owner")
    cur = w.get("status", "PENDING")
    if status not in pil.WALL_FLOW.get(cur, set()):
        oc.die(f"{cur} -> {status} is not an allowed transition (allowed: {sorted(pil.WALL_FLOW.get(cur, []))})")
    if status == "RETRY":
        w["retry_count"] = int(w.get("retry_count", 0)) + 1
        if w["retry_count"] > pil.MAX_RETRY:
            oc.die(f"retry limit {pil.MAX_RETRY} reached: set ESCALATED instead (CS-7)")
    now = oc.utc_now()
    w["status"] = status
    w["updated_at"] = now
    if result is not None:
        w["result"] = result
    w.setdefault("history", []).append({"status": status, "at": now, "by": by or w.get("target"), **_via()})
    pil.write_json(path, w)
    try:
        rel = str(Path(path).resolve().relative_to(oc.org_root().resolve()))
    except ValueError:
        rel = str(path)
    events.emit(oc.org_root(), "wall_status", path=rel, status=status, previous=cur, type=w.get("type"),
                by=by or w.get("target"))
    return w


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    root = oc.org_root()
    cmd, rest = argv[0], argv[1:]
    if cmd == "write":
        ap = argparse.ArgumentParser(prog="organism wall write")
        ap.add_argument("--from", dest="src", required=True)
        ap.add_argument("--to", dest="dst", required=True)
        ap.add_argument("--type", required=True)
        ap.add_argument("--cite", action="append", default=[])
        ap.add_argument("--anti-binder", default="")
        ap.add_argument("--why-rejected", default="")
        ap.add_argument("--resurrection", default="")
        ap.add_argument("--payload-json")
        ap.add_argument("--payload-file")
        ap.add_argument("--message")
        ap.add_argument("--status", default="PENDING", choices=["PENDING", "COMPLETED"])
        a = ap.parse_args(rest)
        if a.payload_json:
            payload = json.loads(a.payload_json)
        elif a.payload_file:
            payload = json.loads(Path(a.payload_file).read_text())
        else:
            payload = {}
        if a.message:
            payload["message"] = a.message
        p = write_wall(root, a.src, a.dst, a.type, payload, a.cite,
                       {"statement": a.anti_binder, "why_rejected": a.why_rejected,
                        "resurrection_condition": a.resurrection}, a.status)
        print(p.relative_to(root))
        return 0
    if cmd == "list":
        ap = argparse.ArgumentParser(prog="organism wall list")
        ap.add_argument("--to", dest="dst")
        ap.add_argument("--from", dest="src")
        ap.add_argument("--status")
        ap.add_argument("--json", action="store_true")
        a = ap.parse_args(rest)
        rows = []
        led = None
        for ch, f, w in pil.iter_walls(root):
            src, _, dst = ch.partition("-to-")
            if (a.dst and dst != a.dst) or (a.src and src != a.src):
                continue
            st = (w or {}).get("status", "MALFORMED") if isinstance(w, dict) else "MALFORMED"
            if a.status and st != a.status:
                continue
            row = {"file": str(f.relative_to(root)), "status": st,
                   "type": w.get("type") if isinstance(w, dict) else None,
                   "age_h": pil.age_hours(w.get("created_at") if isinstance(w, dict) else None)}
            if src == "owner":
                if led is None:
                    led = _owner_seal().ledger(root)
                if _forged(root, f, w, led):
                    # an organism that has never sealed an owner wall (walls written before seals existed, normal
                    # run mode): unverified, not forged (review m9)
                    row["owner_unverified" if not led else "not_from_owner"] = True
            rows.append(row)
        if a.json:
            print(json.dumps(rows, indent=2))
        else:
            for r in rows:
                print(f"{r['status']:<12} {str(r['age_h']) + 'h':>8}  {r['file']}"
                      + ("  (NOT FROM THE OWNER)" if r.get("not_from_owner") else "")
                      + ("  (owner not verified: this organism has no owner seals)" if r.get("owner_unverified") else ""))
            if any(r.get("not_from_owner") for r in rows):
                print("NOT FROM THE OWNER: " + _owner_seal().NOT_FROM_OWNER.split(": ", 1)[1])
        return 0
    if cmd == "show":
        ap = argparse.ArgumentParser(prog="organism wall show")
        ap.add_argument("file")
        ap.add_argument("--json", action="store_true")
        a = ap.parse_args(rest)
        p = Path(a.file)
        if not p.is_absolute() and not p.exists():
            p = root / p
        w = pil.read_json(p)
        if not isinstance(w, dict):
            oc.die(f"{p} is not a readable wall")
        forged = _forged(root, p, w)
        legacy = forged and not _owner_seal().ledger(root)      # no owner seals in this organism yet (review m9)
        if a.json:
            print(json.dumps(dict(w, **({"owner_unverified": True} if legacy else {"not_from_owner": True}))
                             if forged else w, indent=2, ensure_ascii=False))
        else:
            if legacy:
                print("NOTE: this owner wall cannot be verified: this organism has no owner seals yet (walls the owner "
                      "writes from now on are sealed).\n")
            elif forged:
                print(f"WARNING: {_owner_seal().NOT_FROM_OWNER}\n")
            print(json.dumps(w, indent=2, ensure_ascii=False))
        return 0
    if cmd == "ack":
        ap = argparse.ArgumentParser(prog="organism wall ack")
        ap.add_argument("file")
        ap.add_argument("--status", required=True, choices=sorted(set(pil.WALL_FLOW) - pil.DECIDE_ONLY))
        ap.add_argument("--by")
        ap.add_argument("--result")
        a = ap.parse_args(rest)
        p = Path(a.file)
        if not p.is_absolute() and not p.exists():
            p = root / p
        w = ack(p, a.status, a.by, a.result)
        print(f"{p.name}: {w['status']}")
        return 0
    if cmd == "check":
        bad = 0
        for ch, f, w in pil.iter_walls(root):
            probs = pil.wall_problems(w)
            if probs:
                bad += 1
                print(f"{f.relative_to(root)}: {'; '.join(probs)}")
        print(f"walls: {'OK' if not bad else f'{bad} malformed'}")
        return 1 if bad else 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
