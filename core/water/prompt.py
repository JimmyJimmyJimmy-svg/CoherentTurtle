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
    try:      # the same window as the OpenCode config's lean start (context_budget.lean_start), so prompt and harness
        sys.path.insert(0, str(KIT / "lib"))     # never disagree (review 2026-12-21: endpoint 64K + engine at 8K)
        import context_budget as cb
        return cb.lean_start(cb.budget(root, pipe))
    except Exception:          # noqa: BLE001  the budget reader failed: the endpoint's setting, as before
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
        sys.path.insert(0, str(KIT / "lib"))
        import cost
        from open_limits import output_cap
        import context_budget
        env = dict(os.environ)
        _n, ep = cost.endpoint(root, pipe, env)
        return output_cap(ep, ep.get("base_url") or env.get(ep.get("base_url_env") or "", ""),
                          context_budget.budget(root, pipe)["budget"])
    except Exception:
        return None


def parts_line(cap: int | None) -> list[str]:
    """Write long files in parts: one answer of a local model stops at its output limit (owner 2026-12-14, Snake)."""
    if not cap:
        return []
    return [f"- One answer of this model stops at about {cap} tokens. Write a long file in parts: create it with the "
            "first part, then add the rest with further edits, each part well under that."]


def context_lines(root: Path, mid: str, pipe: str | None, lean: bool = False) -> list[str]:
    """The session's context budget and how to size work to it (owner 2026-12-14). From the model that serves the
    session (lib/context_budget.py), the same in both run modes. Splitting follows the organism's canon: SA-2 (ii)
    context trigger, SA-4 shared core first, SA-1 disjoint units with their own check, the seeding bounds (N<=5
    children, depth<=3, disjoint owns, walls between members), HANDOFF.md continuity."""
    try:
        sys.path.insert(0, str(KIT / "lib"))
        import context_budget as cb
        b = cb.budget(root, pipe or "claude")
    except Exception:          # noqa: BLE001  a prompt is never lost over the budget reader
        return []
    start = cb.measured_start(root, pipe)    # what the harness itself takes, measured on earlier sessions
    too_small = bool(start) and cb.session_marks(b, start)["too_small"]
    room = max(0, b["budget"] - (start or 0))
    kb = max(8, room * 2 // 1000)            # about half the room, in KB of text (~4 characters a token)
    head = (f"- CONTEXT BUDGET for this session: {cb.line(b)}"
            + (f"; the harness's own prompt and tools take about {start:,} of it (measured), so about {room:,} are "
               "left for the work" if start else "") + ". Prompt, every file you read, every tool output and "
            "every answer count. "
            + ("When most of the room left after your start is used, you are told (URGENT) to write your handoff "
               "and end; a little later the session is ended between two steps and the next session continues from "
               ".swarms/HANDOFF.md. " if b.get("metered", True) and not too_small else "")
            + "Keep HANDOFF.md current as you go (`organism context` shows the budget).")
    plan = [f"- PLAN (the harness holds it; 0.1.7): the first thing you write, in {HANDOFF_REL} under a heading `## Plan`. "
            f"Either `One session: <why>` when the job fits this session (about ~{kb} KB of reading and writing), or "
            "2-5 parts, one line each: `- <name>: owns <files or folder/**>; <what to build>; check <command that "
            "proves it works>` (paths from the organism folder; the check last), with a line `Shared core: <files>` "
            "above them (data shapes, function names; you write these files yourself now). Each file belongs to one "
            "part. The harness measures each part against this "
            "model's room, makes one member per part and runs each in its own fresh session, runs each check, and "
            "gives you the join at the end. So: write the plan and the shared core, then end; do not build the parts "
            "yourself. A plan it refuses comes back with the reason."]
    try:
        sys.path.insert(0, str(KIT / "lib"))
        import plan_gate
        plan += plan_gate.plan_lines(root, mid)
    except Exception:          # noqa: BLE001
        pass
    if lean:
        return [head, *plan, "- Read files in parts; search before reading. Keep HANDOFF.md short: the ## Plan, then "
                             "three lines Done / Next / Open."]
    return [head,
            "- SIZE THE WORK TO THE BUDGET (canon SA-2 (ii) context trigger): read files in parts and search before "
            f"reading. If the job needs more than about half of the budget (more than ~{kb} KB of files to read and "
            "write, or several parts of an app), do not do it all in one session: plan parts by domain (e.g. game "
            "logic / user interface / tests) with disjoint files and their own check (SA-1), shared core first "
            "(SA-4), at most 5 parts per member, depth 3. Parts report back by wall; you join and check the result.",
            *plan]


def picture_lines(root: Path) -> list[str]:
    """How to ask for a picture (core/model/image.py ask_hint), the same in both run modes (audit: it was turtle-only)."""
    try:
        sys.path.insert(0, str(KIT / "core" / "model"))
        import image
        h = image.ask_hint(root)
    except (Exception, SystemExit):      # noqa: BLE001
        h = None
    return ([f"- {h}"] if h else []) + skill_lines()


def skill_lines() -> list[str]:
    """0.1.8 E1/E2: one pointer each (read only when the task needs it), the same in both run modes."""
    out = []
    if (KIT / "docs" / "VIDEO.md").is_file():
        out.append(f"- Making a video: follow {KIT / 'docs' / 'VIDEO.md'} (script, storyboard, frames checked by another "
                   "session, then render; `organism video --help`).")
    if (KIT / "integrations" / "browser" / "lib" / "assess.mjs").is_file():
        out.append("- Before saying browser or app work is done, prove each requirement: `organism browser assess` "
                   f"(section 'Assess' of {KIT / 'docs' / 'BROWSER.md'}).")
    return out


def app_lines(root: Path) -> list[str]:
    """How apps a session builds use Turtle's own parts + the 'Main result:' line (core/runtime/runtime.py build_hint),
    the same in both run modes."""
    try:
        sys.path.insert(0, str(KIT / "core" / "runtime"))
        import runtime as app_runtime
        return app_runtime.build_hint(root)
    except (Exception, SystemExit):      # noqa: BLE001
        return []


def build_lean(root: Path, mid: str, task: str, pipe: str | None = None) -> str:
    """Task first, then the few commands a member needs; charters and rules are referenced, not repeated (the agent
    CLI already loads the member's charter, which carries the rules block). For small context windows (~2 KB)."""
    r = reg.load(root)
    m = reg.must_get(r, mid)
    d = reg.member_dir(root, m)
    parent = m.get("parent") or "owner"
    ho = d / ".swarms" / "HANDOFF.md"
    if tiny_context(root, pipe):
        return build_tiny(root, mid, m, d, ho, task, pipe)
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
    ] + parts_line(answer_cap(root, pipe)) + context_lines(root, mid, pipe, lean=True) + picture_lines(root) \
        + app_lines(root)
    if name_turtle(root):
        lines += ["", "You are the only session running: never wait or poll for replies. Write the wall and END the "
                      "session. Another turn later: organism turtle again --why \"...\". `organism water` only queues. "
                      "Never start another AI tool. Limits: " + os.environ.get("ORGANISM_TURTLE_LIMITS", "see task") + "."]
    return "\n".join(lines) + "\n"


HANDOFF_REL = ".swarms/HANDOFF.md"
TINY_BUDGET = 12000      # tokens: an 8K window (budget 7,372) and anything up to ~13K


def tiny_context(root: Path, pipe: str | None) -> bool:
    """A budget this small cannot carry the full command list next to the work (owner 2026-12-21: an 8K model 'fails
    over and over'; measured 0.1.6.1 start 8,388 tokens). Keyed on the model's budget, the same in both run modes."""
    try:
        sys.path.insert(0, str(KIT / "lib"))
        import context_budget as cb
        return 0 < cb.budget(root, pipe or "claude")["budget"] < TINY_BUDGET
    except Exception:          # noqa: BLE001
        return False


def build_tiny(root: Path, mid: str, m: dict, d: Path, ho: Path, task: str, pipe: str | None) -> str:
    """build_lean for the smallest windows: the same task, folder, handoff, URGENT, answer-size and budget lines; the
    organism's other verbs and the app/design guides become one-line pointers the session reads only when the task
    needs them (their full text is in the docs and in `organism <verb> --help`)."""
    app = app_lines(root)
    main_line = [x for x in app if x.startswith("- End your last message")]
    guides = [g for g in (KIT / "docs" / "APP_RUNTIME.md", KIT / "docs" / "APP_DESIGN.md") if g.is_file()]
    lines = [
        f"You are '{mid}' in this organism. Purpose: {m['binder']}",
        "",
        "YOUR TASK (do it directly; read only the files it names):",
        task.rstrip(),
        "",
        "HOW TO ACT (ORGANISM_ROOT is set):",
        f"- Change files only under {', '.join(m.get('owns', []))}; your folder: {d}",
        f"- Before you end: one short line in {ho} saying what is done and what is next"
        + (" (it exists: read it first, it may hold work from an earlier session)" if ho.exists() else "") + ".",
        f"- What this organism knows: {d}/CANON.md (grep it before a design or fix; add what you learned).",
        f"- Walls (a wall sent to you: ack it when done; or send one), surprises, patches, owner decisions: only when "
        "the task needs them; `organism wall --help`, `organism surprise --help`, `organism decide --help`.",
        f"- URGENT signals for you arrive in {root}/walls/URGENT_{mid}.json; act on them first.",
    ] + parts_line(answer_cap(root, pipe)) + context_lines(root, mid, pipe, lean=True) + picture_lines(root)
    if guides:
        lines.append("- Building an app or a page: read only the part you need of " + " and ".join(str(g) for g in guides)
                     + " (grep first).")
    lines += main_line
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
    ] + parts_line(answer_cap(root, pipe)) + context_lines(root, mid, pipe) + picture_lines(root) + app_lines(root) + [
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
