#!/usr/bin/env python3
"""organism decide — the owner answers an OWNER_ADJUDICATION wall.

  organism decide list [--json]                           pending owner decisions (oldest-most-urgent first)
  organism decide show <wall>                             the question, options and recommendation
  organism decide <wall> --option ID [--option ID ...]    single-select / multi-select
  organism decide <wall> --rank ID,ID,ID                  rank-order (every option, best first)
  organism decide <wall> --yes | --no                     yes-no
  organism decide <wall> --approve | --reject             approve-with-notes
  organism decide <wall> --text "..."                     free-text
  organism decide <wall> --defer                          not now (the member is told; decide later)
  organism decide <wall> --withdraw                       close it without an answer (the member is told)
  common: [--notes "..."]

The answer is a new wall walls/owner-to-<sender>/<stamp>_OWNER_ADJUDICATION_RESPONSE.json (status PENDING, so the
member sees it in its inbox on its next run); the request wall only gets a history entry and its status DECIDED or
DEFERRED. Only the owner decides: this command refuses to run inside a member session ($ORGANISM_MEMBER set), the
pre-tool hook denies it to agents, and the console exposes it to the owner's token only, never as an agent tool
(F-CT-6; SW-11 a gate, not text).

Asking (any member):  organism wall write --from <me> --to owner --type OWNER_ADJUDICATION --payload-file q.json ...
  q.json: {"question": "...", "context": {"background": "...", "wall_references": [{"path": "walls/...", "label": "..."}],
           "canon_citations": ["F-CT-6"]},
           "options": [{"id": "a", "label": "...", "description": "...", "recommended": true,
                        "custom_element": {"kind": "markdown|code|image|svg-inline|color-swatch", "content": "..."}}],
           "input_type": "single-select|multi-select|free-text|yes-no|rank-order|approve-with-notes",
           "urgency": "routine|elevated|critical", "recommendation": "...", "blocked_dispatches": ["..."]}
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pil  # noqa: E402
from pil import oc  # noqa: E402
import organism_events as events  # noqa: E402

INPUT_TYPES = ("single-select", "multi-select", "free-text", "yes-no", "rank-order", "approve-with-notes")
NEEDS_OPTIONS = ("single-select", "multi-select", "rank-order")
ELEMENT_KINDS = ("svg-inline", "image", "color-swatch", "code", "markdown")
OPT_ID_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$")
URGENCY_ORDER = {"critical": 0, "elevated": 1, "routine": 2}
MAX_TEXT = 20_000


def _s(x) -> bool:
    return isinstance(x, str) and bool(x.strip())


def payload_problems(p) -> list[str]:
    """Problems with an OWNER_ADJUDICATION payload (empty = valid)."""
    if not isinstance(p, dict):
        return ["payload must be an object"]
    probs = []
    if not _s(p.get("question")):
        probs.append("'question' is required")
    ctx = p.get("context")
    if not isinstance(ctx, dict) or not _s(ctx.get("background")):
        probs.append("'context.background' is required")
    else:
        for r in ctx.get("wall_references") or []:
            if not isinstance(r, dict) or not _s(r.get("path")):
                probs.append("each context.wall_references entry needs 'path'")
            elif r["path"].startswith("/") or ".." in r["path"].split("/"):
                probs.append(f"wall reference '{r['path']}' must be relative to the organism, without '..'")
        if not isinstance(ctx.get("canon_citations", []), list):
            probs.append("context.canon_citations must be a list")
    it = p.get("input_type")
    if it not in INPUT_TYPES:
        probs.append(f"'input_type' must be one of {', '.join(INPUT_TYPES)}")
    if p.get("urgency") not in URGENCY_ORDER:
        probs.append("'urgency' must be routine, elevated or critical")
    opts = p.get("options", [])
    if not isinstance(opts, list):
        probs.append("'options' must be a list")
        opts = []
    ids = []
    for o in opts:
        if not isinstance(o, dict) or not _s(o.get("label")) or not isinstance(o.get("id"), str) \
                or not OPT_ID_RX.match(o["id"]):
            probs.append("each option needs 'id' (letters, digits, . _ -) and 'label'")
            continue
        ids.append(o["id"])
        ce = o.get("custom_element")
        if ce is not None and (not isinstance(ce, dict) or ce.get("kind") not in ELEMENT_KINDS
                               or not isinstance(ce.get("content"), str)):
            probs.append(f"option {o['id']}: custom_element needs kind ({', '.join(ELEMENT_KINDS)}) and content")
    if len(ids) != len(set(ids)):
        probs.append("option ids must be unique")
    if it in NEEDS_OPTIONS and len(ids) < 2:
        probs.append(f"input_type {it} needs at least 2 options")
    if not isinstance(p.get("blocked_dispatches", []), list):
        probs.append("blocked_dispatches must be a list")
    return probs


def request_problems(w: dict) -> list[str]:
    probs = [f"OWNER_ADJUDICATION: {x}" for x in payload_problems(w.get("payload"))]
    if w.get("target") != "owner":
        probs.append("OWNER_ADJUDICATION: target must be owner")
    return probs


def _check_answer(p: dict, a: argparse.Namespace) -> tuple[str, list[str], list[str]]:
    """(decision, selected_option_ids, rank_order) from the CLI/HTTP answer, or die."""
    it = p["input_type"]
    ids = [o["id"] for o in p.get("options", [])]
    chosen = list(a.option or [])
    rank = [x.strip() for x in (a.rank or "").split(",") if x.strip()]
    flags = {k for k in ("yes", "no", "approve", "reject") if getattr(a, k, False)}
    text = (a.text or "").strip()
    for c in chosen + rank:
        if c not in ids:
            oc.die(f"unknown option '{c}' (options: {', '.join(ids) or 'none'})")
    if it == "single-select":
        if len(chosen) != 1:
            oc.die("single-select: give exactly one --option")
        return chosen[0], chosen, []
    if it == "multi-select":
        if not chosen:
            oc.die("multi-select: give one or more --option")
        if len(set(chosen)) != len(chosen):
            oc.die("multi-select: an option is repeated")
        return ",".join(chosen), chosen, []
    if it == "rank-order":
        if sorted(rank) != sorted(ids):
            oc.die(f"rank-order: --rank must list every option once ({', '.join(ids)})")
        return " > ".join(rank), [], rank
    if it == "yes-no":
        if len(flags & {"yes", "no"}) != 1:
            oc.die("yes-no: give --yes or --no")
        v = "yes" if "yes" in flags else "no"
        return v, [v] if v in ids else [], []
    if it == "approve-with-notes":
        if len(flags & {"approve", "reject"}) != 1:
            oc.die("approve-with-notes: give --approve or --reject (and --notes)")
        return ("approve" if "approve" in flags else "reject"), [], []
    if not text:
        oc.die("free-text: give --text")
    if len(text) > MAX_TEXT:
        oc.die(f"--text is longer than {MAX_TEXT} characters")
    return text, [], []


def _member_session_refusal() -> None:
    oc.refuse_in_member_session("organism decide")


def resolve_request(root: Path, ref: str) -> Path:
    p = Path(ref)
    if not p.is_absolute():
        p = root / ref
    try:
        rel = p.resolve().relative_to((root / "walls").resolve())
    except ValueError:
        oc.die(f"{ref} is not a wall in this organism")
    if len(rel.parts) != 2 or not rel.parts[0].endswith("-to-owner") or not p.is_file():
        oc.die(f"{ref} is not a wall addressed to the owner (walls/<member>-to-owner/<file>.json)")
    return p


def decide(root: Path, ref: str, a: argparse.Namespace, by: str = "owner") -> tuple[Path, dict]:
    """Write the response wall and mark the request. Returns (response path, response object)."""
    import wall
    _member_session_refusal()
    p = resolve_request(root, ref)
    lock = root / ".organism" / "run" / "decide.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        w = pil.read_json(p)
        if not isinstance(w, dict) or w.get("type") != "OWNER_ADJUDICATION":
            oc.die(f"{p.name} is not an OWNER_ADJUDICATION wall")
        probs = request_problems(w)
        if probs:
            oc.die("the request is malformed, so it cannot be answered: " + "; ".join(probs))
        if w.get("status") not in ("PENDING", "DEFERRED"):
            oc.die(f"{p.name} is {w.get('status')}; only PENDING or DEFERRED requests can be decided")
        payload = w["payload"]
        notes = (a.notes or "").strip()
        if len(notes) > MAX_TEXT:
            oc.die(f"--notes is longer than {MAX_TEXT} characters")
        if getattr(a, "withdraw", False):
            decision, sel, rank, status = "WITHDRAWN", [], [], "COMPLETED"
        elif a.defer:
            if w.get("status") == "DEFERRED":
                oc.die(f"{p.name} is already DEFERRED")
            decision, sel, rank, status = "DEFERRED", [], [], "DEFERRED"
        else:
            decision, sel, rank = _check_answer(payload, a)
            status = "DECIDED"
        now = oc.utc_now()
        via = os.environ.get("ORGANISM_VIA", "cli")
        rel = str(p.relative_to(root))
        src = w.get("source")
        if src not in pil.endpoints(root) - {"owner", "all"}:
            oc.die(f"the request's sender '{src}' is not a member any more; mark it with `organism wall ack` instead")
        response = {"decision": decision, "notes": notes or None, "selected_option_ids": sel, "rank_order": rank,
                    "decided_at": now, "decided_by": by, "via": via}
        out = _write_response(root, src, rel, w, response)
        wall.ack(p, status, by, f"{decision}" + (f" (notes: {notes})" if notes else ""), _decide=True)
    events.emit(root, "decision", path=rel, response_path=str(out.relative_to(root)), member=src, decision=decision,
                status=status, by=by)
    return out, response


def _write_response(root: Path, src: str, rel: str, w: dict, response: dict) -> Path:
    stamp, now = oc.utc_stamp(), oc.utc_now()
    p = pil.unique_path(root / "walls" / f"owner-to-{src}", f"{stamp}_OWNER_ADJUDICATION_RESPONSE")
    body = {"id": f"owner-to-{src}_{p.stem}", "source": "owner", "target": src, "type": "OWNER_ADJUDICATION_RESPONSE",
            "status": "PENDING", "created_at": now, "in_reply_to": rel,
            "citations": ["F-CT-6: the owner is the binder on this decision"],
            "payload": {"request": rel, "request_id": w.get("id"), "question": w["payload"]["question"],
                        "input_type": w["payload"]["input_type"], "response": response,
                        "message": f"The owner answered your question: {response['decision']}"
                                   + (f". Notes: {response['notes']}" if response.get("notes") else "")
                                   + ". Act on it, then mark this wall COMPLETED with organism wall ack."},
            "result": None,
            "anti_binder": {"statement": "the member decides for the owner when no answer comes",
                            "why_rejected": "the owner is the binder on decisions they were asked to make",
                            "resurrection_condition": "an explicit, scoped, revocable owner policy delegating this kind "
                                                      "of decision"},
            "history": [{"status": "PENDING", "at": now, "by": response["decided_by"], "via": response["via"]}]}
    import wall
    if not wall._owner_seal().seal_wall(root, p, body):     # the owner's answer, sealed before the file appears (M10)
        print("organism decide: warning: this answer could not be recorded as yours (private state not writable); "
              "the turtle will treat it as an ordinary message", file=sys.stderr)
    pil.write_json(p, body)
    events.emit(root, "wall_written", path=str(p.relative_to(root)), source="owner", target=src,
                type="OWNER_ADJUDICATION_RESPONSE", status="PENDING", by=response["decided_by"])
    return p


def pending(root: Path) -> list[dict]:
    """Every PENDING (or DEFERRED) wall addressed to the owner: decisions first (urgency, then oldest), FYI after.
    One source with the console's inbox (core/registry/snapshot.py)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "registry"))
    import snapshot
    return snapshot._pending_from_rows(snapshot.scan_walls(root))


def answer_namespace(**kw) -> argparse.Namespace:
    """Build the answer object the HTTP/registry surface passes to decide()."""
    d = {"option": None, "rank": None, "yes": False, "no": False, "approve": False, "reject": False, "text": None,
         "notes": None, "defer": False, "withdraw": False}
    d.update({k: v for k, v in kw.items() if k in d})
    if isinstance(d["rank"], list):
        d["rank"] = ",".join(d["rank"])
    return argparse.Namespace(**d)


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    root = oc.org_root()
    if argv[0] == "list":
        rows = pending(root)
        if "--json" in argv:
            print(json.dumps(rows, indent=2))
        else:
            for r in rows:
                print(f"{r['lane']:<8} {(r['urgency'] or '-'):<8} {r['status']:<8} {r['path']}  {r['summary'] or ''}")
            print(f"decide: {sum(r['lane'] == 'decision' for r in rows)} decision(s), "
                  f"{sum(r['lane'] == 'fyi' for r in rows)} for your information")
        return 0
    if argv[0] == "show" and len(argv) > 1:
        p = resolve_request(root, argv[1])
        w = pil.read_json(p) or {}
        print(json.dumps(w.get("payload"), indent=2, ensure_ascii=False))
        return 0
    ap = argparse.ArgumentParser(prog="organism decide")
    ap.add_argument("wall")
    ap.add_argument("--option", action="append")
    ap.add_argument("--rank")
    for f in ("yes", "no", "approve", "reject", "defer", "withdraw"):
        ap.add_argument(f"--{f}", action="store_true")
    ap.add_argument("--text")
    ap.add_argument("--notes")
    a = ap.parse_args(argv)
    out, resp = decide(root, a.wall, a, by=os.environ.get("ORGANISM_ACTOR") or "owner")
    print(out.relative_to(root))
    print(f"decided: {resp['decision']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
