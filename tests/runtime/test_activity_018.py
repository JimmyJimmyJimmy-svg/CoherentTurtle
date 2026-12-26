#!/usr/bin/env python3
# test-timeout: 300
"""0.1.8-test.5 (owner 2026-12-23): what the Turtle is doing, in the person's words (core/turtle/activity.py).

The owner saw "working on: a message from root (+1 more)". Every state the panel, the Watch window, the feed and the
notifications can show is built here from a real temporary organism and checked to (a) name the actual work and
(b) carry no internal vocabulary (root, member, sub-root, wall, handoff, seed) and no member id:

  your task, its continuation, a scheduled task, a step of a plan (seed wall and re-queued), the result of a step
  coming back, putting the steps together, a progress report, a note from another part, your answer, recovering,
  a due follow-up, the periodic review, new work that is not a plan, a plan's progress in the feed, finished and
  failed results (notification titles), the command-line status line, and an old record with no activity.

Hermetic: temp organism + private state dir, no session, no network.  python3 tests/runtime/test_activity_018.py
"""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
W = Path(tempfile.mkdtemp(prefix="test-activity-")).resolve()
os.environ["XDG_STATE_HOME"] = str(W / "state")
os.environ.pop("ORGANISM_TURN", None)
os.environ.pop("ORGANISM_MEMBER", None)
sys.path[:0] = [str(KIT / "core" / "turtle"), str(KIT / "lib"), str(KIT / "core" / "registry")]
FAILS: list[str] = []
N = 0
BAD = re.compile(r"\b(root|sub-?roots?|members?|walls?|handoffs?|seed|speciat\w*)\b|spending-table|totals-chart|"
                 r"\(\+\d+ more\)|a message from", re.I)


def check(name: str, cond: bool, detail="") -> None:
    global N
    N += 1
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f"\n       {str(detail)[:900]}"))
    if not cond:
        FAILS.append(name)


def plain(name: str, a: dict, want: str) -> None:
    """The line starts with `want` and no line of the activity shows internal words."""
    texts = [a.get("line") or "", a.get("what") or ""] + list(a.get("items") or [])
    check(f"{name}: '{a.get('line')}'", (a.get("line") or "").startswith(want), a)
    leak = [t for t in texts if BAD.search(t)]
    check(f"{name}: no internal words", not leak, leak)


def organism(*args, root=None) -> subprocess.CompletedProcess:
    env = dict(os.environ, ORGANISM_ROOT=str(root)) if root else dict(os.environ)
    return subprocess.run([*organism_cmd.organism(KIT), *args], env=env, capture_output=True, text=True,
                          cwd=str(root or W), timeout=120)


def main() -> int:
    root = W / "org"
    cp = organism("init", str(root))
    if cp.returncode:
        print(cp.stdout, cp.stderr)
        return 1
    import turtle as T
    import sense
    import activity
    import plan_gate

    # ---- your own task
    T.enqueue(root, "root", "owner_input", why="Make a budget app with a spending table and a chart", by="owner")
    cfg = T.cfg_of(root)
    cands, _ = sense.candidates(root, cfg, {})
    c = next(x for x in cands if x["member"] == "root")
    a = activity.describe(root, "root", c["items"])
    plain("your task", a, "Working on your task: Make a budget app")
    check("your task: what = your words", a["what"].startswith("Make a budget app"), a)
    check("explain() still names the member for the log (internal line kept)", c["why"].startswith("root"), c["why"])

    # ---- the task continues in a later session
    f = next(iter(sense.owner_requests_dir(root).glob("*.json")))
    q = json.loads(f.read_text())
    f.write_text(json.dumps({**q, "waiting_on": "continue", "continuations": 1, "continue_kind": "context"}))
    c = next(x for x in sense.candidates(root, cfg, {})[0] if x["member"] == "root")
    plain("continuation", activity.describe(root, "root", c["items"]), "Continuing your task: Make a budget app")

    # ---- the planner splits it: three parts, each its own sub-member with a seed wall
    parts = [("totals", "work out monthly totals"), ("spending-table", "write the spending table"),
             ("totals-chart", "draw the totals chart")]
    for sid, task in parts:
        cp = organism("speciate", "subroot", sid, "--parent", "root", "--binder", task, "--task",
                      f"You build one part of root's plan: {task}", "--owns", f"app/{sid}.js", root=root)
        check(f"speciate {sid}", cp.returncode == 0, cp.stderr)
    rec = {"member": "root", "status": "parts", "core": [], "applied_at": "2026-12-23T05:00:00Z",
           "parts": [{"name": sid.replace("-", " "), "member": sid, "task": task, "owns": [f"app/{sid}.js"],
                      "check": "true", "status": "open"} for sid, task in parts]}
    plan_gate.save(root, "root", rec)
    cands = {x["member"]: x for x in sense.candidates(root, cfg, {})[0]}
    a = activity.describe(root, "spending-table", cands["spending-table"]["items"])
    plain("step from its seed wall", a, "Step 2 of 3: write the spending table")
    check("step: step/steps numbers", (a["step"], a["steps"]) == (2, 3), a)
    check("step: the task it serves is listed", any(i.startswith("For your task: Make a budget app")
                                                    for i in a["items"]), a)
    old = cands["spending-table"]["why"]
    check("the old line was the cryptic one (shows what is replaced)", "a message from root" in old, old)

    # ---- a reopened part gets its task through the queue (turtle enqueue --by turtle)
    T.enqueue(root, "totals", "water", task="You build one part of root's plan: work out monthly totals",
              why="turtle asked: You build one part of root's plan: work out monthly totals", by="turtle")
    cands = {x["member"]: x for x in sense.candidates(root, cfg, {})[0]}
    plain("re-queued step", activity.describe(root, "totals", cands["totals"]["items"]), "Step 1 of 3: work out")

    # ---- a step's result comes back to the planner
    d = root / "walls" / "spending-table-to-root"
    d.mkdir(parents=True, exist_ok=True)
    (d / "2026-12-23T05-10-00Z_REPORT.json").write_text(json.dumps({
        "id": "x", "type": "REPORT", "status": "PENDING", "created_at": "2026-12-23T05:10:00Z",
        "payload": {"summary": "table done, handoff to root"}}))
    cands = {x["member"]: x for x in sense.candidates(root, cfg, {})[0]}
    a = activity.describe(root, "root", cands["root"]["items"])
    check("planner with your task + a step's result: your task leads",
          a["line"].startswith("Continuing your task"), a)
    check("the step's result is listed by what it is",
          "Checking the result of step 2 of 3 (write the spending table)" in a["items"], a)
    plain("result of a step (alone)", activity.describe(root, "root", [it for it in cands["root"]["items"]
                                                                        if it["kind"] == "reports"]),
          "Checking the result of step 2 of 3")

    # ---- a note from a part that is not a step result, with internal words in its title
    d = root / "walls" / "totals-to-spending-table"
    d.mkdir(parents=True, exist_ok=True)
    (d / "2026-12-23T05-11-00Z_NOTE.json").write_text(json.dumps({
        "type": "QUESTION", "status": "PENDING", "created_at": "2026-12-23T05:11:00Z",
        "payload": {"summary": "the monthly totals are in app/totals.js"}}))
    (d / "2026-12-23T05-12-00Z_NOTE.json").write_text(json.dumps({
        "type": "REQUEST", "status": "PENDING", "created_at": "2026-12-23T05:12:00Z",
        "payload": {"summary": "root wall handoff for member"}}))
    cands = {x["member"]: x for x in sense.candidates(root, cfg, {})[0]}
    a = activity.describe(root, "spending-table", cands["spending-table"]["items"])
    plain("step with notes", a, "Step 2 of 3: write the spending table")
    check("the note is listed by its subject", "Reading a note: \u201cthe monthly totals are in app/totals.js\u201d" in a["items"],
          a)
    msg = [it for it in cands["spending-table"]["items"] if it["ref"] and "05-12-00Z" in it["ref"]]
    plain("a note whose subject is internal words", activity.describe(root, "totals", msg), "Reading a note")

    # ---- all steps ended: the planner joins
    rec["status"] = "join"
    for p in rec["parts"]:
        p["status"] = "done"
    plan_gate.save(root, "root", rec)
    T.enqueue(root, "root", "again", by="turtle", why="the parts of your plan have ended ... HANDOFF.md",
              extra={"continuation": True, "plan_join": True})
    cands = {x["member"]: x for x in sense.candidates(root, cfg, {})[0]}
    join = [it for it in cands["root"]["items"] if it["kind"] == "request"]
    a = activity.describe(root, "root", join)
    plain("putting the steps together", a, "Checking the 3 steps' results and putting them together")
    check("join: what names the task", a["what"].startswith("Putting the 3 steps together: Make a budget app"), a)

    # ---- the other reasons a turn is picked
    for name, it, want in [
        ("your answer to a question", {"kind": "owner", "text": "your answer is waiting"}, "Reading your answer"),
        ("your message", {"kind": "owner", "text": "your message is waiting"}, "Reading your message"),
        ("recovering", {"kind": "recover", "text": "its last session ended before it finished"},
         "Picking up where the last session stopped"),
        ("follow-up", {"kind": "loop_due", "text": "its open loop 'x' is due", "ref": "loop:root:x:1"},
         "Following up on an earlier step"),
        ("review", {"kind": "root_plan", "text": "read the last 4 result(s) and plan"},
         "Reviewing the last 4 results and deciding what comes next"),
        ("a member's own request", {"kind": "request", "text": "asked for another turn"}, "Working on your task"),
    ]:
        plain(name, activity.describe(root, "root", [it]), want)
    T.enqueue(root, "root", "owner_loop", why="Summarise new receipts", by="owner", extra={"loop_id": "l1"})
    lp = [it for it in {x["member"]: x for x in sense.candidates(root, cfg, {})[0]}["root"]["items"]
          if it["kind"] == "scheduled"]
    plain("scheduled task", activity.describe(root, "root", lp), "Scheduled task: Summarise new receipts")

    # ---- a member that is not a step and has no task of yours
    cp = organism("speciate", "subroot", "inbox-sorter", "--parent", "root", "--binder", "sort the shared inbox",
                  "--task", "sort it", "--owns", "inbox/**", root=root)
    for f in sense.owner_requests_dir(root).glob("*.json"):       # no open task of yours any more
        f.unlink()
    cands = {x["member"]: x for x in sense.candidates(root, cfg, {})[0]}
    plain("new work outside a plan", activity.describe(root, "inbox-sorter", cands["inbox-sorter"]["items"]),
          "Starting new work: sort the shared inbox")
    plain("nothing known", activity.describe(root, "nobody", []), "Working on the next step")
    plain("never raises on junk", activity.describe(root, "root", [{"kind": None}, "x", {"ref": 5}]), "Working on")
    check("an unset placeholder purpose is never shown", "REPLACE" not in activity.describe(root, "root", [])["line"],
          activity.describe(root, "root", []))

    # ---- the feed: a task that runs as a plan shows how far it is
    rec["status"] = "parts"
    rec["parts"][0]["status"] = "done"
    rec["parts"][1]["status"] = "open"
    rec["parts"][2]["status"] = "open"
    plan_gate.save(root, "root", rec)
    pp = activity.plan_progress(root, "root")
    check("plan progress line", pp and pp["line"] == "Split into 3 steps: 1 done; next: step 2 (write the spending "
          "table)", pp)
    T.enqueue(root, "root", "owner_input", why="Make a budget app", by="owner")
    f = next(iter(sense.owner_requests_dir(root).glob("*.json")))
    q = json.loads(f.read_text())
    f.write_text(json.dumps({**q, "waiting_on": "continue", "continue_kind": "parts", "reason": "parts running"}))
    rows = T.feed(root, {"now": None}, None)
    row = next(r for r in rows if r["id"] == f.stem)
    check("feed row of a task in steps carries its progress", row.get("detail", "").startswith("Split into 3 steps"),
          row)

    # ---- results (the notification body/title) and the status line
    tp = T.turns_path(root)
    tp.parent.mkdir(parents=True, exist_ok=True)
    act = activity.describe(root, "spending-table", cands.get("spending-table", {}).get("items") or
                            [{"kind": "inbox", "src": "root"}])
    recs = [
        {"turn_id": "t1", "member": "spending-table", "outcome": "ok", "why": "spending-table — a message from root "
         "(+1 more)", "activity": act, "ended_at": "2026-12-23T05:20:00Z", "seconds": 60},
        {"turn_id": "t2", "member": "spending-table", "outcome": "failed", "reason": "the check failed",
         "why": "spending-table — a message from root", "activity": act, "ended_at": "2026-12-23T05:21:00Z"},
        {"turn_id": "t3", "member": "root", "outcome": "ok", "why": "root — your message is waiting",
         "ended_at": "2026-12-23T05:22:00Z"},
    ]
    with open(tp, "a") as fh:
        for r in recs:
            fh.write(json.dumps(r) + "\n")
    res = {r["turn_id"]: r for r in T.results(root, 10)}
    check("finished step: title names the step", res["t1"]["title"].startswith("Done: Step 2 of 3: write the "
          "spending table") or "Step 2 of 3" in res["t1"]["title"], res["t1"])
    check("finished step: body names the step", res["t1"]["asked"].startswith("Step 2 of 3"), res["t1"])
    check("failed step: title names the step", res["t2"]["title"].startswith("Did not finish: Step 2 of 3"),
          res["t2"]["title"])
    for k in ("t1", "t2"):
        check(f"result {k}: no internal words", not BAD.search(res[k]["title"] + " " + res[k]["asked"]), res[k])
    check("an old record keeps its old words (no activity recorded)", res["t3"]["asked"] == "your message is waiting",
          res["t3"])
    check("label() fallback", activity.label({}, "x") == ("x", "x") and activity.label({"activity": act})[0] ==
          act["line"])
    check("Try Again on a failed step sends nothing (no step label as a new task)", res["t2"].get("again") is None,
          res["t2"])
    check("Try Again on an old record keeps its old words", res["t3"].get("again") == "your message is waiting",
          res["t3"])

    # ---- the REAL paths the app reads: status() -> app_state()["now"], live(), the CLI status line
    cur = {"turn_id": "t9", "member": "spending-table", "status": "RUNNING", "started_at": "2026-12-23T05:30:00Z",
           "why": "spending-table — a message from root (+1 more)", "activity": act, "refs": []}
    T.save_cur(root, cur)
    now = T.app_state(root)["now"]
    check("app_state now carries the activity (panel headline + Details)", (now.get("activity") or {}).get("line")
          == act["line"], now)
    lv = T.live(root)
    check("live() carries the activity (Watch title + Details)", (lv.get("activity") or {}).get("line") == act["line"],
          lv)
    cp = organism("turtle", "status", root=root)
    check("CLI status line names the step", "now: Step 2 of 3: write the spending table" in cp.stdout, cp.stdout[-600:])
    check("CLI status line has no internal words", not BAD.search(next((l for l in cp.stdout.splitlines()
                                                                        if l.startswith("now:")), "")), cp.stdout)

    # ---- planning: the session has written a plan into its HANDOFF.md that is not applied yet
    plan_gate.save(root, "root", {"status": "one"})       # (while an earlier plan's steps run, the steps speak)
    T.enqueue(root, "root", "owner_input", why="Make a recipe site", by="owner")
    ref = sense.OWNER_REF + sorted(sense.owner_requests_dir(root).glob("*.json"))[-1].name
    tact = activity.describe(root, "root", [{"kind": "owner", "ref": ref, "text": "Make a recipe site"}])
    plain("task picked by its own ref", tact, "Working on your task: Make a recipe site")
    T.save_cur(root, {**cur, "member": "root", "activity": tact})
    (root / ".swarms").mkdir(exist_ok=True)
    (root / ".swarms" / "HANDOFF.md").write_text("# Handoff\n## Plan\nShared core: site/API.md\n"
                                                  "- pages: owns site/*.html; the recipe pages; check test -s site/a.html\n"
                                                  "- style: owns site/style.css; the look; check test -s site/style.css\n")
    now = T.app_state(root)["now"]["activity"]
    plain("planning (plan written, not yet applied)", now, "Planning: splitting your task into 2 steps")
    check("planning lists the steps", now["items"][:2] == ["Step 1: the recipe pages", "Step 2: the look"], now)
    lv = T.live(root)["activity"]
    check("Watch shows the same planning line", lv["line"] == now["line"], lv)
    rec2 = plan_gate.load(root, "root") or {}
    plan_gate.save(root, "root", {**rec2, "hash": plan_gate.parse((root / ".swarms" / "HANDOFF.md").read_text())["hash"]})
    check("once applied the planning line goes (the steps take over)",
          T.app_state(root)["now"]["activity"]["line"].startswith("Working on your task"), T.app_state(root)["now"])
    T.save_cur(root, {"status": "ENDED"})

    # ---- two open tasks: a step names the task that runs as the plan, not the newest one
    plan_gate.save(root, "root", rec)                     # the 3-step plan runs again
    for f in sense.owner_requests_dir(root).glob("*.json"):
        f.unlink()
    T.enqueue(root, "root", "owner_input", why="Task A: make the budget app", by="owner")
    fa = sorted(sense.owner_requests_dir(root).glob("*.json"))[-1]
    qa = json.loads(fa.read_text())
    fa.write_text(json.dumps({**qa, "waiting_on": "continue", "continue_kind": "parts"}))
    T.enqueue(root, "root", "owner_input", why="Task B: write a poem", by="owner")
    a = activity.describe(root, "spending-table", [{"kind": "inbox", "src": "root"}])
    check("step attributed to the task that runs as the plan (not the newest task)",
          a["task"] == "Task A: make the budget app" and "For your task: Task A: make the budget app" in a["items"], a)

    # ---- one turn for a new task B plus the continuation note of a cut task A (re-check M2)
    for f in sense.owner_requests_dir(root).glob("*.json"):
        f.unlink()
    plan_gate.save(root, "root", {"status": "one"})
    T.enqueue(root, "root", "owner_input", why="Task A: summarise the reports", by="owner")
    fa = sorted(sense.owner_requests_dir(root).glob("*.json"))[-1]
    qa = json.loads(fa.read_text())
    fa.write_text(json.dumps({**qa, "waiting_on": "continue", "continuations": 1, "continue_kind": "length"}))
    T.enqueue(root, "root", "owner_input", why="Task B: rename the photos", by="owner")
    fb = sorted(sense.owner_requests_dir(root).glob("*.json"))[-1]
    cont = T.enqueue(root, "root", "again", by="turtle", why="your last answer was cut off ...",
                     extra={"continuation": True})
    items = [{"kind": "owner", "ref": sense.OWNER_REF + fb.name, "text": "x"},
             {"kind": "request", "ref": str(cont.relative_to(root)), "text": "your last answer was cut off"}]
    a = activity.describe(root, "root", items)
    check("two tasks in one turn: headline, task and Try Again all name B",
          a["line"] == "Working on your task: Task B: rename the photos" and a["task"] == "Task B: rename the photos"
          and a["again"] == "Task B: rename the photos", a)
    a = activity.describe(root, "root", items[1:])
    check("the continuation note alone belongs to the cut task A",
          a["line"] == "Continuing your task: Task A: summarise the reports" and
          a["again"] == "Task A: summarise the reports", a)

    # ---- bad files never break the app state
    (plan_gate._dir(root) / "root.json").write_text("[1, 2]")
    check("plan_progress on a non-dict plan file -> None", activity.plan_progress(root, "root") is None)
    plan_gate.save(root, "root", {"status": "parts", "parts": [1, {"member": "x", "status": "open", "task": "do x"}]})
    check("plan_progress skips non-dict parts", (activity.plan_progress(root, "root") or {}).get("steps") == 1)
    try:
        T.app_state(root)
        ok = True
    except Exception as e:      # noqa: BLE001
        ok = repr(e)
    check("app_state survives a bad plan file", ok is True, ok)
    plan_gate.save(root, "root", {"status": "parts", "parts": [{"member": "spending-table", "status": "open",
                                                                 "name": "ui", "task": "build root's member wall UI"}]})
    a = activity.describe(root, "spending-table", [{"kind": "inbox", "src": "root"}])
    plain("a planner's step text with internal words is not shown", a, "Step 1 of 1: ui")
    print(f"\n{N - len(FAILS)}/{N} passed" + (f"; FAILED: {FAILS}" if FAILS else ""))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
