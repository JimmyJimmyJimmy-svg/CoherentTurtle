#!/usr/bin/env python3
"""organism speciate — grow a new member, or certify one.

  organism speciate steward <name> --binder "one sentence" [--pipe P] [--owns GLOB ...] [--anti-binder "..."]
        id steward-<name>, directory stewards/<name>/, parent root, level 1
  organism speciate subroot <name> --parent <member-id> --binder "one sentence" [--pipe P] [--owns GLOB ...]
                            [--anti-binder "..."] [--task "first task for the seed wall"]
        id <name>, directory <parent dir>/sub-roots/<name>/, level = parent level + 1
  organism speciate certify request <member-id> --pattern "<pattern id from theory/CANON_INDEX.md>"
                            --evidence "why this member is needed (state that must persist across sessions)"
  organism speciate certify grant|reject <request-wall-file> [--by ID] [--note "..."]

Every new member gets: CLAUDE.md (+ AGENTS.md -> CLAUDE.md), CANON.md, .swarms/state.json, .swarms/HANDOFF.md,
.claude/settings.json (hooks), a seed wall walls/<parent>-to-<id>/<stamp>_SEED.json, the reply channel
walls/<id>-to-<parent>/, and a registry entry. Default owns: the member's own directory (<dir>/**).

Bounds (refused unless overridden): level <= 3, at most 5 active children per parent, owns globs inside the parent's
owns and disjoint from every non-ancestor member, id is a kebab slug (2-24 chars, not reserved, unique). Override
with ORGANISM_MAX_DEPTH / ORGANISM_MAX_CHILDREN plus ORGANISM_BOUNDS_REASON="..." (recorded in the entry).

Certification (SW-12): `request` writes a wall from the member's parent to the certifier (member `steward-canon` if
it exists, else `root`), checked against the pattern index; `grant` / `reject` writes the answer wall and, on grant,
records it in the registry entry's `certification`.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(KIT / "lib"), str(HERE), str(KIT / "core" / "registry"), str(KIT / "core" / "pillars"),
                str(KIT / "core" / "hooks")]
import organism_common as oc  # noqa: E402
import reg  # noqa: E402
import scaffold  # noqa: E402
import wall  # noqa: E402
import pil  # noqa: E402

CANON_INDEX_DEFAULT = KIT / "theory" / "CANON_INDEX.md"


def _new_member(kind: str, mid: str, parent_id: str, binder: str, pipe: str, owns: list[str] | None,
                anti_binder: str, task: str) -> int:
    root = oc.org_root()
    if not oc.slug_ok(mid):
        oc.die(f"'{mid}' is not a valid id: lowercase kebab-case, 2-24 chars, starts with a letter, not reserved")
    if not binder.strip() or len(binder) > 300:
        oc.die("--binder must be one sentence (1-300 chars)")
    if not reg.pipe_ok(pipe):
        oc.die(f"unknown pipe '{pipe}' (one of {', '.join(reg.PIPES)}, or open:<endpoint>)")
    max_d, max_c, reason = reg.bounds()
    overridden = (max_d, max_c) != (reg.DEFAULT_MAX_DEPTH, reg.DEFAULT_MAX_CHILDREN)
    if overridden and not reason:
        oc.die("ORGANISM_MAX_DEPTH / ORGANISM_MAX_CHILDREN override needs ORGANISM_BOUNDS_REASON=\"why\"")
    with reg.locked(root):
        r = reg.load(root)
        if reg.get(r, mid):
            oc.die(f"member '{mid}' already exists")
        parent = reg.must_get(r, parent_id)
        if parent.get("status") == "RETIRED":
            oc.die(f"parent '{parent_id}' is retired")
        level = parent["level"] + 1
        if level > max_d:
            oc.die(f"depth bound: {mid} would be at level {level}, max {max_d} (speciation bounds)")
        n = len(reg.children(r, parent_id))
        if n >= max_c:
            oc.die(f"children bound: {parent_id} already has {n} active children, max {max_c}")
        pdir = parent["dir"].rstrip("/")
        d = f"stewards/{mid[len('steward-'):]}" if kind == "steward" else \
            (f"{pdir}/sub-roots/{mid}" if pdir != "." else f"sub-roots/{mid}")
        if (root / d).exists() and any((root / d).iterdir()):
            oc.die(f"directory {d} already exists and is not empty")
        # "a/**,b/**" or "a/** b/**" in one --owns is several globs (seen live 2026-12-14: a member's owns became the
        # single glob 'games/snake/**,outputs/snake-qa/**', which matches nothing)
        owns = [g for o in (owns or []) for g in re.split(r"[,\s]+", o) if g] or [f"{d}/**"]
        probs = reg.owns_conflicts(r, owns, parent_id)
        if probs:
            oc.die("ownership: " + "; ".join(probs))
        now = oc.utc_now()
        m = {"id": mid, "kind": kind, "dir": d, "parent": parent_id, "level": level, "pipe": pipe,
             "binder": binder, "owns": owns, "created_at": now, "status": "ACTIVE", "certification": None}
        if overridden and (level > reg.DEFAULT_MAX_DEPTH or n + 1 > reg.DEFAULT_MAX_CHILDREN):
            m["bounds_override"] = {"max_depth": max_d, "max_children": max_c, "reason": reason, "at": now}
        if kind == "steward":
            m["cluster"] = []
        r["members"].append(m)
        pclaude = os.path.relpath(root / pdir / "CLAUDE.md", root / d)
        scaffold.write_member(root, m, name=(pil.read_json(root / ".organism" / "organism.json") or {}).get("name", ""),
                              anti_binder=anti_binder or "Not yet named: name the failure mode most likely in this "
                                                         "scope in the first session.", parent_claude=pclaude)
        reg.save(r, root)
        if kind == "subroot" and parent.get("kind") == "steward":
            for pm in r["members"]:
                if pm["id"] == parent_id and mid not in pm.setdefault("cluster", []):
                    pm["cluster"].append(mid)
            reg.save(r, root)
    import install as hooks_install
    hooks_install.install(root, [root / d])
    (root / "walls" / f"{mid}-to-{parent_id}").mkdir(parents=True, exist_ok=True)
    (root / "walls" / f"{mid}-to-{parent_id}" / ".keep").touch()
    seed = wall.write_wall(root, parent_id, mid, "SEED", {
        "binder": binder, "owns": owns, "dir": d, "pipe": pipe, "level": level,
        "first_task": task or "Read your charter, CANON.md and state.json; write a handshake wall to your parent "
                              "(binder, owned paths, anti-binder); then wait for work.",
        "success_criteria": "state.json has a non-trivial anti_binder; handshake wall written in the first session."},
        ["F-CT-10: disjoint ownership so budgets add", "F-CT-5: speciation is a keep-or-kill decision",
         "SW-12: promotion by deliberate speciation"],
        {"statement": f"keep this work inside {parent_id}",
         "why_rejected": "the parent cannot hold this scope in one context alongside its own work",
         "resurrection_condition": "the member stays idle or its scope merges back within a few cycles"})
    pil.events.emit(root, "speciated", member=mid, member_kind=kind, parent=parent_id, dir=d)
    print(f"speciate: {kind} '{mid}' at {d} (level {level}, parent {parent_id}, pipe {pipe})")
    print(f"speciate: seed wall {seed.relative_to(root)}")
    print(f"next: organism water {mid} --task \"...\"   (certify: organism speciate certify request {mid} ...)")
    return 0


def _index_has(pattern: str) -> tuple[bool, Path]:
    idx = Path(os.environ.get("ORGANISM_CANON_INDEX", CANON_INDEX_DEFAULT))
    if not idx.is_file():
        oc.die(f"pattern index not found at {idx} (set ORGANISM_CANON_INDEX to use another)")
    rx = re.compile(r"(?<![\w-])" + re.escape(pattern) + r"(?![\w-])", re.I)
    return bool(rx.search(idx.read_text(encoding="utf-8", errors="replace"))), idx


def _certifier(r: dict) -> str:
    return "steward-canon" if reg.get(r, "steward-canon") else "root"


def _elements(root: Path, m: dict) -> dict:
    d = root / m["dir"]
    st = pil.read_json(d / ".swarms" / "state.json") or {}
    return {"binder": bool(m.get("binder", "").strip()), "charter": (d / "CLAUDE.md").is_file(),
            "canon": (d / "CANON.md").is_file(),
            "walls": (root / "walls" / f"{m['parent']}-to-{m['id']}").is_dir()
                     and (root / "walls" / f"{m['id']}-to-{m['parent']}").is_dir(),
            "anti_binder": bool((st.get("anti_binder") or {}).get("statement", "").strip()),
            "loop_state": isinstance(st.get("active_loops"), list) and isinstance(st.get("decision_log"), list)}


def certify(argv: list[str]) -> int:
    if not argv or argv[0] not in ("request", "grant", "reject"):
        oc.die("usage: organism speciate certify request <member-id> --pattern P --evidence E | "
               "certify grant|reject <request-wall-file>")
    root = oc.org_root()
    r = reg.load(root)
    if argv[0] == "request":
        ap = argparse.ArgumentParser(prog="organism speciate certify request")
        ap.add_argument("member")
        ap.add_argument("--pattern", required=True)
        ap.add_argument("--evidence", required=True)
        a = ap.parse_args(argv[1:])
        m = reg.must_get(r, a.member)
        if m["kind"] == "root":
            oc.die("root is not certified")
        found, idx = _index_has(a.pattern)
        if not found:
            oc.die(f"pattern '{a.pattern}' is not in {idx}; pick a listed pattern or add one to your canon first")
        el = _elements(root, m)
        cert = _certifier(r)
        src = m["parent"] if m["parent"] != cert else a.member
        p = wall.write_wall(root, src, cert, "SPECIATION_CERTIFICATION_REQUEST", {
            "member": a.member, "pattern": a.pattern, "pattern_index": str(idx), "evidence": a.evidence,
            "elements_present": el, "missing": [k for k, v in el.items() if not v]},
            ["SW-12: promotion needs a deliberate check", "F-CT-5: the member must be worth its coordination cost",
             "F-CT-12: elements checked on disk"],
            {"statement": "leave the member uncertified and treat it as permanent",
             "why_rejected": "uncertified members accumulate and nobody checks they still earn their cost",
             "resurrection_condition": "certification costs more attention than the members it screens"})
        print(p.relative_to(root))
        return 0
    ap = argparse.ArgumentParser(prog=f"organism speciate certify {argv[0]}")
    ap.add_argument("request")
    ap.add_argument("--by")
    ap.add_argument("--note", default="")
    a = ap.parse_args(argv[1:])
    rp = (Path(a.request) if Path(a.request).exists() else root / a.request).resolve()
    req = pil.read_json(rp)
    if not isinstance(req, dict) or req.get("type") != "SPECIATION_CERTIFICATION_REQUEST":
        oc.die(f"{rp} is not a certification request wall")
    if req.get("status") not in ("PENDING", "ACCEPTED", "IN_PROGRESS"):
        oc.die(f"request already {req.get('status')}")
    mid = req["payload"]["member"]
    m = reg.must_get(r, mid)
    by = a.by or req["target"]
    grant = argv[0] == "grant"
    if grant and req["payload"].get("missing"):
        el = _elements(root, m)
        still = [k for k, v in el.items() if not v]
        if still:
            oc.die(f"cannot grant: elements still missing for {mid}: {', '.join(still)}")
    ans = wall.write_wall(root, by, req["source"], "SPECIATION_CERTIFICATION", {
        "member": mid, "pattern": req["payload"]["pattern"], "verdict": "CERTIFIED" if grant else "REJECTED",
        "request": str(rp.relative_to(root)), "note": a.note},
        ["SW-12: promotion decision recorded", "F-CT-5: verdict on worth versus coordination cost"],
        {"statement": "REJECT" if grant else "CERTIFY",
         "why_rejected": a.note or ("the evidence and elements support a persistent member" if grant else
                                    "the evidence does not show state that must persist across sessions"),
         "resurrection_condition": "the member's scope or evidence changes materially"}, status="COMPLETED")
    wall.ack(rp, "COMPLETED", by, f"{'CERTIFIED' if grant else 'REJECTED'}: {ans.relative_to(root)}")
    if grant:
        with reg.locked(root):
            r = reg.load(root)
            reg.must_get(r, mid)["certification"] = str(ans.relative_to(root))
            reg.save(r, root)
    print(ans.relative_to(root))
    return 0


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    kind, rest = argv[0], argv[1:]
    if kind == "certify":
        return certify(rest)
    if kind not in ("steward", "subroot"):
        oc.die(f"unknown speciate kind '{kind}' (steward | subroot | certify)")
    ap = argparse.ArgumentParser(prog=f"organism speciate {kind}")
    ap.add_argument("name")
    ap.add_argument("--binder", required=True)
    ap.add_argument("--pipe", default="default", help="claude|codex|gemini|antigravity|open[:endpoint], or default "
                    "(follow the organism default; organism pipe)")
    ap.add_argument("--owns", action="append")
    ap.add_argument("--anti-binder", default="")
    ap.add_argument("--task", default="")
    if kind == "subroot":
        ap.add_argument("--parent", required=True)
    a = ap.parse_args(rest)
    if kind == "steward":
        name = a.name[len("steward-"):] if a.name.startswith("steward-") else a.name
        if not oc.slug_ok(name):
            oc.die(f"'{name}' is not a valid steward name: lowercase kebab-case, starts with a letter, not reserved")
        return _new_member("steward", f"steward-{name}", "root", a.binder, a.pipe, a.owns, a.anti_binder, a.task)
    return _new_member("subroot", a.name, a.parent, a.binder, a.pipe, a.owns, a.anti_binder, a.task)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
