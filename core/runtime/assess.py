#!/usr/bin/env python3
"""assess.py: "done" needs evidence for every requirement, judged by a different session than the one that gathered it.

Design imported from NVIDIA NOCA's assessor (planner -> typed steps -> executor -> an assessor that checks every
requirement against evidence before "done"; github.com/NVIDIA/NOCA, Apache-2.0; design only, no code copied).
Used by the browser assessor (`organism browser assess`) and the video skill (`organism video ...`), and by any part
check that wants it.

  organism assess new <dir> --task TEXT --req "ID|what must be true|dom|visual|both" [--req ...]
        start a requirement list (dir/requirements.json). "dom": a machine check decides (evidence with ok true/false);
        "visual": a separate session must look at the evidence and say pass; "both": a machine check AND a look.
  organism assess add <dir> --req ID --kind dom|screenshot|frame|file|request|command --fact TEXT
        [--file PATH]
        add one piece of evidence (dir/evidence.json). --file is copied into dir/evidence/ with its sha256 (pictures,
        frames, logs). Each item is stamped with the session that added it. Machine results (pass/fail) are recorded
        only by Turtle's own checks (`organism browser assess`, `organism video check`; a mark that stops mistakes
        and shortcuts, not a wall); evidence added here is looked at by a different session, which gives the verdict.
  organism assess verdict <dir> --file VERDICT.json
        the checker's answer: {"per_req": [{"req": "ID", "pass": true|false, "evidence": ["e1", ...], "why": "..."}]}.
        Refused if this session added any of the evidence (a builder never judges its own work), or if it cites
        evidence that does not exist or belongs to another requirement.
  organism assess check <dir> [--json]
        done (exit 0) only if: every requirement has evidence; no machine check failed; every visual/both requirement
        (and every requirement with an undecided item) has a passing verdict from another session that cites its
        evidence; every cited file is unchanged. Otherwise exit 1 and the open items in plain words.

Like the design review gate, the session check stops mistakes and shortcuts, not a session that sets out to fake a
checker (docs/APP_DESIGN.md). Stdlib only.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "lib"))

HOW = ("dom", "visual", "both")
KINDS = ("dom", "screenshot", "frame", "file", "request", "command")
# only Turtle's own checks record a machine result (ok yes/no); evidence a session adds by hand is judged by another
# session (check 018 M1: "--ok yes" by hand made a dom requirement pass with no check run)
TOOLS = ("browser-assess", "video")
MAX_FILE = 64 * 1024 * 1024
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


class Refused(Exception):
    pass


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _read(p: Path, default):
    try:
        return json.loads(p.read_text())
    except FileNotFoundError:
        return default
    except (OSError, ValueError):
        raise Refused(f"{p.name} can't be read: fix or remove it")


def _write(p: Path, obj) -> None:
    if p.is_symlink() or p.parent.is_symlink():
        raise Refused(f"{p} is a link: nothing written")
    tmp = p.with_name(p.name + ".tmp")
    if tmp.is_symlink() or tmp.exists():
        tmp.unlink()
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(obj, indent=1) + "\n")
    os.replace(tmp, p)


def who() -> str:
    """The session running this command (the same identity the design review uses)."""
    import organism_common as oc
    if os.environ.get("ASSESS_SESSION_FOR_TESTS") and os.environ.get("ASSESS_TEST_MODE") == "1" \
            and not os.environ.get("ORGANISM_TURN") and not oc.member_session():   # tests only; never in a session
        return os.environ["ASSESS_SESSION_FOR_TESTS"]
    import app_review
    root = None
    import contextlib
    import io
    try:
        with contextlib.redirect_stderr(io.StringIO()):   # outside an organism: no false error line
            root = oc.org_root()
    except (Exception, SystemExit):      # noqa: BLE001
        pass
    tag = app_review.session_tag(root)
    # app_review's last fallback names the parent shell, which changes with every command: two commands of one
    # session would look like two sessions (check 018 M2). Without a session runner above us, refuse.
    if tag == f"session {os.environ.get('ORGANISM_MEMBER', '?')}-{os.getppid()}":
        raise Refused("can't tell which session runs this (no session runner above it): run it inside a Turtle or "
                      "organism session, or from your own Terminal")
    return tag


# ------------------------------------------------------------------ requirement list

def parse_req(spec: str) -> dict:
    parts = spec.split("|")
    if len(parts) != 3:
        raise Refused(f"a requirement is ID|what must be true|dom, visual or both: {spec!r}")
    rid, says, how = (x.strip() for x in parts)
    if not ID.fullmatch(rid):
        raise Refused(f"requirement id {rid!r}: letters, digits, '.', '_' or '-'")
    if not says:
        raise Refused(f"requirement {rid} says nothing")
    if how not in HOW:
        raise Refused(f"requirement {rid}: how is dom, visual or both")
    return {"id": rid, "says": says, "how": how}


def new(d: Path, task: str, reqs: list[dict]) -> dict:
    d.mkdir(parents=True, exist_ok=True)
    if (d / "requirements.json").exists():
        raise Refused(f"{d} already has a requirement list: use a new folder")
    ids = [r["id"] for r in reqs]
    if not reqs or len(set(ids)) != len(ids):
        raise Refused("give at least one requirement, each with its own id")
    doc = {"task": task, "requirements": reqs, "made": _now(), "made_by": who()}
    _write(d / "requirements.json", doc)
    return doc


def requirements(d: Path) -> dict:
    doc = _read(d / "requirements.json", None)
    if not isinstance(doc, dict) or not isinstance(doc.get("requirements"), list):
        raise Refused(f"{d} has no requirement list (organism assess new)")
    return doc


# ------------------------------------------------------------------ evidence

def add(d: Path, req: str, kind: str, fact: str, file: str | None = None, ok: bool | None = None,
        tool: str | None = None) -> dict:
    if ok is not None and tool not in TOOLS:
        raise Refused("a pass/fail is recorded only by Turtle's own checks; add the evidence without it and a "
                      "different session will look at it")
    rq = {r["id"]: r for r in requirements(d)["requirements"]}
    if req not in rq:
        raise Refused(f"no requirement {req} in {d}")
    if kind not in KINDS:
        raise Refused(f"evidence kind is one of {', '.join(KINDS)}")
    if not fact.strip():
        raise Refused("say what the evidence shows (--fact)")
    ev = _read(d / "evidence.json", {"items": []})
    item = {"id": f"e{len(ev['items']) + 1}", "req": req, "kind": kind, "fact": fact.strip()[:2000], "ok": ok,
            "made_by": who(), "at": _now(), "tool": tool if tool in TOOLS else None}
    if file:
        src = Path(file)
        if src.is_symlink() or not src.is_file():
            raise Refused(f"{file} is not a regular file")
        if src.stat().st_size > MAX_FILE:
            raise Refused(f"{file} is larger than {MAX_FILE >> 20} MB")
        if (d / "evidence").is_symlink():
            raise Refused(f"{d / 'evidence'} is a link: nothing copied")
        (d / "evidence").mkdir(exist_ok=True)
        dst = d / "evidence" / f"{item['id']}_{re.sub(r'[^A-Za-z0-9._-]', '_', src.name)[:80]}"
        shutil.copyfile(src, dst)
        item["path"] = str(dst.relative_to(d))
        item["sha256"] = _sha(dst)
    ev["items"].append(item)
    _write(d / "evidence.json", ev)
    return item


# ------------------------------------------------------------------ verdict

def verdict(d: Path, v: dict) -> dict:
    rq = {r["id"] for r in requirements(d)["requirements"]}
    ev = _read(d / "evidence.json", {"items": []})["items"]
    by_id = {e["id"]: e for e in ev}
    me = who()
    makers = {e.get("made_by") for e in ev}
    if me in makers:
        raise Refused("this session gathered evidence here, so it can't judge it: a different session gives the verdict")
    per = v.get("per_req") if isinstance(v, dict) else None
    if not isinstance(per, list) or not per:
        raise Refused('a verdict is {"per_req": [{"req", "pass", "evidence": [...], "why"}]}')
    for p in per:
        if not isinstance(p, dict) or p.get("req") not in rq or not isinstance(p.get("pass"), bool):
            raise Refused(f"verdict entry {p!r}: needs a known req and pass true/false")
        cited = p.get("evidence")
        if not isinstance(cited, list) or not cited:
            raise Refused(f"verdict for {p['req']} cites no evidence")
        for c in cited:
            if c not in by_id or by_id[c]["req"] != p["req"]:
                raise Refused(f"verdict for {p['req']} cites {c}, which is not evidence for it")
        if not str(p.get("why", "")).strip():
            raise Refused(f"verdict for {p['req']} gives no reason")
    doc = {"per_req": per, "made_by": me, "at": _now(),
           "cited_sha": {c: by_id[c].get("sha256") for p in per for c in p["evidence"]}}
    _write(d / "verdict.json", doc)
    return doc


# ------------------------------------------------------------------ the gate

def judge(d: Path) -> dict:
    """{'done': bool, 'open': [plain sentences], 'per_req': {id: 'pass'|'open'}}. Pure reading; no session check."""
    doc = requirements(d)
    ev = _read(d / "evidence.json", {"items": []})["items"]
    vd = _read(d / "verdict.json", None)
    makers = {e.get("made_by") for e in ev}
    vper = {}
    if vd:
        if vd.get("made_by") in makers:
            vd = None
            open_note = "the verdict was given by a session that also gathered evidence"
        else:
            vper = {p["req"]: p for p in vd.get("per_req", []) if isinstance(p, dict)}
            open_note = None
    else:
        open_note = None
    out, state = [], {}
    if open_note:
        out.append(open_note)
    for r in doc["requirements"]:
        mine = [e for e in ev if e.get("req") == r["id"]]
        why = None
        if not mine:
            why = "no evidence yet"
        elif any(e.get("ok") is False for e in mine):
            bad = next(e for e in mine if e.get("ok") is False)
            why = f"a check failed: {bad['fact'][:160]}"
        elif r["how"] == "dom" and all(e.get("ok") is True and e.get("tool") in TOOLS for e in mine):
            why = None
        else:
            p = vper.get(r["id"])
            if not p:
                why = "waiting for another session to look at the evidence"
            elif not p.get("pass"):
                why = f"the checker said no: {str(p.get('why', ''))[:160]}"
            else:
                for c in p.get("evidence", []):
                    e = next((x for x in ev if x["id"] == c and x["req"] == r["id"]), None)
                    if not e:
                        why = f"the verdict cites {c}, which is not evidence for it"
                        break
                    if e.get("path"):
                        rel = Path(e["path"])
                        if rel.is_absolute() or ".." in rel.parts:
                            why = f"{e['path']} is not inside the folder"
                            break
                        f = d / rel
                        if f.is_symlink() or not f.is_file() or _sha(f) != e.get("sha256") \
                                or (vd.get("cited_sha") or {}).get(c) != e.get("sha256"):
                            why = f"{e['path']} changed after it was judged"
                            break
                if why is None and r["how"] == "both" and not any(e.get("ok") is True and e.get("tool") in TOOLS
                                                                   for e in mine):
                    why = "a machine check is needed as well as the look"
        state[r["id"]] = "open" if why else "pass"
        if why:
            out.append(f"{r['id']} ({r['says'][:80]}): {why}")
    return {"done": not out, "open": out, "per_req": state, "task": doc.get("task", "")}


# ------------------------------------------------------------------ CLI

def main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="organism assess", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("new")
    n.add_argument("dir")
    n.add_argument("--task", required=True)
    n.add_argument("--req", action="append", required=True)
    a = sub.add_parser("add")
    a.add_argument("dir")
    a.add_argument("--req", required=True)
    a.add_argument("--kind", required=True)
    a.add_argument("--fact", required=True)
    a.add_argument("--file")
    a.add_argument("--ok", choices=("yes", "no"), help=argparse.SUPPRESS)
    a.add_argument("--tool", choices=TOOLS, help=argparse.SUPPRESS)    # Turtle's own checks only
    v = sub.add_parser("verdict")
    v.add_argument("dir")
    v.add_argument("--file", required=True)
    c = sub.add_parser("check")
    c.add_argument("dir")
    c.add_argument("--json", action="store_true")
    o = ap.parse_args(argv)
    d = Path(o.dir)
    try:
        if o.cmd == "new":
            out = new(d, o.task, [parse_req(s) for s in o.req])
        elif o.cmd == "add":
            out = add(d, o.req, o.kind, o.fact, o.file, None if o.ok is None else o.ok == "yes", o.tool)
        elif o.cmd == "verdict":
            vf = Path(o.file)
            try:
                vdoc = json.loads(vf.read_text())
            except (OSError, ValueError) as e:
                raise Refused(f"{o.file} can't be read as JSON ({type(e).__name__})")
            out = verdict(d, vdoc)
        else:
            out = judge(d)
            if o.json:
                print(json.dumps(out, indent=1))
            else:
                print("done: every requirement has evidence and passed" if out["done"] else
                      "not done:\n" + "\n".join("  - " + x for x in out["open"]))
            return 0 if out["done"] else 1
    except Refused as e:
        print(f"assess: {e}", file=sys.stderr)
        return 2
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
