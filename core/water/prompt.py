#!/usr/bin/env python3
"""prompt.py <member-id> <task-file> [--no-rules] [--pipe P] [--full] — print the dispatch prompt for a member.
On an open-pipe endpoint with a context of 32k or less the lean prompt is used (task first, ~2 KB; --full overrides).

Order: identity -> reading order (root charter -> ancestor charters -> member charter -> CANON.md -> HANDOFF.md ->
state.json) -> channels -> canon pre-flight -> standing rules (rules/generated/standing.txt, SW-7) -> task.
A task longer than 48 KB is written to .organism/run/tasks/ and referenced by path (argv strings are capped).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(KIT / "lib"), str(KIT / "core" / "registry")]
import organism_common as oc  # noqa: E402
import reg  # noqa: E402

TASK_INLINE_MAX = 48_000


TURTLE_BLOCK = """HOW THIS ORGANISM RUNS (Coherent Turtle): you are the only AI session running. No other member works
while you do, so never wait, sleep or poll for a reply inside this session. Where a charter says "wait for the
answer", write the wall and END the session: you are started again when the answer arrives. When your task is done
or the limits below are near, keep .swarms/HANDOFF.md and .swarms/state.json current, then end.
- Another turn later: organism turtle again --why "what is left"   (one per turn)
- To ask the owner: an OWNER_ADJUDICATION wall; only that piece waits, your other work continues.
- `organism water <member>` queues a turn for that member; it does not start it now. Never start another AI tool
  (claude, codex, gemini, opencode, agy) from your shell: it is stopped and recorded.
- Limits for this turn: {limits} (minutes / model steps)."""


def name_turtle(root: Path) -> bool:
    try:
        return json.loads((root / ".organism" / "organism.json").read_text()).get("run_mode") == "turtle"
    except (OSError, ValueError):
        return False


def small_context(root: Path, pipe: str | None) -> bool:
    """An open-pipe endpoint with a context window of 32k or less (small local models): use the lean prompt. The
    engine decides, never the run mode: a session on the same model gets the same prompt whether the turtle or the
    organism runs it (owner 2026-12-14: the only difference is one session at a time; audit D1)."""
    if not pipe or not pipe.startswith("open"):
        return False
    try:
        sys.path.insert(0, str(KIT / "core" / "turtle"))
        import cost
        _n, ep = cost.endpoint(root, pipe, dict(os.environ))
        return int(ep.get("context") or 0) <= 32768
    except Exception:
        return False


def answer_cap(root: Path, pipe: str | None) -> int | None:
    """How long one answer of this session's model may be (open pipe: lib/pipes/open_limits.py), else None."""
    if not pipe or not pipe.startswith("open"):
        return None
    try:
        sys.path.insert(0, str(KIT / "core" / "turtle"))
        sys.path.insert(0, str(KIT / "lib" / "pipes"))
        import cost
        from open_limits import output_cap
        env = dict(os.environ)
        _n, ep = cost.endpoint(root, pipe, env)
        return output_cap(ep, ep.get("base_url") or env.get(ep.get("base_url_env") or "", ""))
    except Exception:
        return None


def parts_line(cap: int | None) -> list[str]:
    """Write long files in parts: one answer of a local model stops at its output limit (owner 2026-12-14, Snake)."""
    if not cap:
        return []
    return [f"- One answer of this model stops at about {cap} tokens. Write a long file in parts: create it with the "
            "first part, then add the rest with further edits, each part well under that. If an answer is cut off, "
            "you are started again to continue."]


def build_lean(root: Path, mid: str, task: str, pipe: str | None = None) -> str:
    """Task first, then the few commands a member needs; charters and rules are referenced, not repeated (the agent
    CLI already loads the member's charter, which carries the rules block). For small context windows (~2 KB)."""
    r = reg.load(root)
    m = reg.must_get(r, mid)
    d = reg.member_dir(root, m)
    parent = m.get("parent") or "owner"
    ho = d / ".swarms" / "HANDOFF.md"
    lines = [
        f"You are '{mid}' in this organism. Purpose: {m['binder']}",
        "",
        "YOUR TASK (do it directly; read only the files it names):",
        task.rstrip(),
        "",
        "HOW TO ACT (run these commands; ORGANISM_ROOT is set):",
        f"- When you finished a wall SENT TO YOU (walls/*-to-{mid}/): organism wall ack <file> --status COMPLETED "
        f"--by {mid} --result \"...\". Never ack walls you sent; the receiver does.",
        f"- Send a wall: organism wall write --from {mid} --to <member> --type DIRECTIVE|REPORT --message \"...\" "
        "--cite \"F-CT-7: why\" --anti-binder \"option you rejected\" --why-rejected \"why\" --resurrection \"when to revisit\"",
        f"- Change files only under {', '.join(m.get('owns', []))}; your folder: {d}",
        f"- Before you end: one short line in {d}/.swarms/HANDOFF.md saying what is done and what is next"
        + (f" (it exists: {ho})" if ho.exists() else "") + ".",
        f"- Your charter (rules included) is your AGENTS.md / CLAUDE.md; CANON.md holds what is known: {d}/CANON.md",
        "  Read CANON.md before any design or fix (F-CT-14); add what you learned to it before you end.",
        f"- Unforeseen disturbance: organism surprise file --originator {mid} --direction \"...\" --anti-binder \"...\"",
        "- A change to files you do not own: a wall to their owner, or a patch bundle (organism patch create).",
        f"- A decision only the owner can make: organism wall write --from {mid} --to owner --type OWNER_ADJUDICATION "
        "--payload-file F --cite \"...\" --anti-binder \"...\" --why-rejected \"...\" --resurrection \"...\" "
        "(schema: organism decide --help)",
        f"- URGENT signals for you arrive in {root}/walls/URGENT_{mid}.json; act on them first.",
    ] + parts_line(answer_cap(root, pipe))
    if name_turtle(root):
        lines += ["", "You are the only session running: never wait or poll for replies. Write the wall and END the "
                      "session. Another turn later: organism turtle again --why \"...\". `organism water` only queues. "
                      "Never start another AI tool. Limits: " + os.environ.get("ORGANISM_TURTLE_LIMITS", "see task") + "."]
    return "\n".join(lines) + "\n"


def build(root: Path, mid: str, task: str, rules: bool = True, pipe: str | None = None) -> str:
    r = reg.load(root)
    m = reg.must_get(r, mid)
    name = (json.loads((root / ".organism" / "organism.json").read_text()) or {}).get("name", "")
    d = reg.member_dir(root, m)
    chain = [a for a in reversed(reg.ancestors(r, mid))]
    reading = []
    for x in [*chain, m]:
        p = reg.member_dir(root, x) / "CLAUDE.md"
        if p not in reading:
            reading.append(p)
    reading += [d / "CANON.md"]
    if (d / ".swarms" / "HANDOFF.md").exists():
        reading.append(d / ".swarms" / "HANDOFF.md")
    reading.append(d / ".swarms" / "state.json")
    parent = m.get("parent") or "owner"
    lines = [
        f"You are member '{mid}' ({m['kind']}, level {m['level']}) of the organism '{name}'.",
        f"Organism root: {root}   Your directory: {d}   Parent: {parent}",
        f"Binder: {m['binder']}",
        "",
        "READING ORDER (read these before acting; later files add to earlier ones):",
        *[f"{i}. {p}" for i, p in enumerate(reading, 1)],
        "",
        "CHANNELS (use the `organism` tool; ORGANISM_ROOT is set for you):",
        f"- Inbox: {root}/walls/*-to-{mid}/ — read PENDING walls first: organism wall list --to {mid} --status PENDING",
        f"- Mark progress: organism wall ack <file> --status ACCEPTED|IN_PROGRESS|COMPLETED|FAILED --by {mid}",
        f"- Report: organism wall write --from {mid} --to {parent} --type REPORT --cite \"...\" "
        "--anti-binder \"...\" --why-rejected \"...\" --resurrection \"...\" --message \"...\"",
        f"- Unforeseen disturbance: organism surprise file --originator {mid} --direction \"...\" --anti-binder \"...\"",
        f"- URGENT signals for you arrive through the hook ({root}/walls/URGENT_{mid}.json); act on them first.",
        f"- Change files only inside what you own: {', '.join(m.get('owns', []))}. The channels above are written with",
        "  the tool. For any other path, write a wall to its owner or a patch bundle (organism patch create).",
        f"- Deliverables others should see go in {d}/outputs/ (shown by `organism artifact list {mid}` and the console).",
        "- A decision only the owner can make: organism wall write --to owner --type OWNER_ADJUDICATION --payload-file F",
        "  (schema: organism decide --help). Only the owner answers; never write the answer yourself.",
    ] + parts_line(answer_cap(root, pipe)) + [
        "",
        "CANON PRE-FLIGHT (F-CT-14): read CANON.md before any design or fix. If your action contradicts it, stop and",
        "check (F-DRIFT-1). Before you close: add new findings (with tier), decisions and deprecations to CANON.md,",
        "write .swarms/HANDOFF.md, and update .swarms/state.json.",
    ]
    if rules:
        std = KIT / "rules" / "generated" / "standing.txt"
        lines += ["", std.read_text(encoding="utf-8").rstrip() if std.exists() else "(standing rules missing: run "
                                                                                      "`organism rules render --kit`)"]
    if name_turtle(root):
        lines += ["", TURTLE_BLOCK.format(limits=os.environ.get("ORGANISM_TURTLE_LIMITS", "the turtle's limits"))]
    if len(task.encode()) > TASK_INLINE_MAX:
        tp = root / ".organism" / "run" / "tasks" / f"{oc.utc_stamp()}_{mid}.md"
        oc.atomic_write(tp, task)
        task = f"The task is long; read it in full from {tp}"
    lines += ["", "YOUR TASK:", task.rstrip()]
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv and argv[0] in ("-h", "--help") else 2
    root = oc.org_root()
    task = Path(argv[1]).read_text(encoding="utf-8")
    pipe = argv[argv.index("--pipe") + 1] if "--pipe" in argv else None
    if small_context(root, pipe) and "--full" not in argv:
        sys.stdout.write(build_lean(root, argv[0], task, pipe))
        return 0
    sys.stdout.write(build(root, argv[0], task, "--no-rules" not in argv, pipe))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
