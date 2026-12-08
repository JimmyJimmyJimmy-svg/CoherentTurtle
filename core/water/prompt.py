#!/usr/bin/env python3
"""prompt.py <member-id> <task-file> [--no-rules] — print the full dispatch prompt for a member.

Order: identity -> reading order (root charter -> ancestor charters -> member charter -> CANON.md -> HANDOFF.md ->
state.json) -> channels -> canon pre-flight -> standing rules (rules/generated/standing.txt, SW-7) -> task.
A task longer than 48 KB is written to .organism/run/tasks/ and referenced by path (argv strings are capped).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(KIT / "lib"), str(KIT / "core" / "registry")]
import organism_common as oc  # noqa: E402
import reg  # noqa: E402

TASK_INLINE_MAX = 48_000


def build(root: Path, mid: str, task: str, rules: bool = True) -> str:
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
        "",
        "CANON PRE-FLIGHT (F-CT-14): read CANON.md before any design or fix. If your action contradicts it, stop and",
        "check (F-DRIFT-1). Before you close: add new findings (with tier), decisions and deprecations to CANON.md,",
        "write .swarms/HANDOFF.md, and update .swarms/state.json.",
    ]
    if rules:
        std = KIT / "rules" / "generated" / "standing.txt"
        lines += ["", std.read_text(encoding="utf-8").rstrip() if std.exists() else "(standing rules missing: run "
                                                                                      "`organism rules render --kit`)"]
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
    sys.stdout.write(build(root, argv[0], task, "--no-rules" not in argv))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
