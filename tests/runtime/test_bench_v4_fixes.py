#!/usr/bin/env python3
"""0.1.8 fixes from the Mac quality bench v4 (2026-12-22, reports BENCH_V4_MAC_ANALYSIS):

  1. work done in a folder added with `turtle folders add` counts as progress (it was invisible, so correct work was
     held as '8 turns in a row without changing any work'); bookkeeping there (.swarms/, HANDOFF.md) does not
  2. one open continuation per member: a context-budget continuation replaces the previous one instead of being
     pasted next to it into every later task (task 895 -> 7,623 bytes over 9 sessions at 8K)
  3. (llama-server -np 1 / --cache-ram: tests/runtime/test_small_mac.py)
  4. continuation, wrap-up and turn-ending notes name the member's HANDOFF with its absolute path and the folders
     the person gave (handoffs and work ended up in the wrong folder after overflow chains), in both run modes

Hermetic: a temp organism, no AI session, no engine. Process-ending calls are replaced by no-ops (this box runs other
organisms' turns).  python3 tests/runtime/test_bench_v4_fixes.py
"""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
W = Path(tempfile.mkdtemp(prefix="test-bench-v4-fixes-")).resolve()
FAILS: list[str] = []
N = 0


def check(name: str, cond: bool, detail="") -> None:
    global N
    N += 1
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f"\n       {str(detail)[:900]}"))
    if not cond:
        FAILS.append(name)


def main() -> int:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ORGANISM_", "WATERING_", "TURTLE_"))}
    env.update({"HOME": str(W / "home"), "SEEDLING_DATA_HOME": str(W / "data"), "XDG_STATE_HOME": str(W / "state"),
                "ORGANISM_MACHINE_DIR": str(W / "state" / "m")})
    (W / "home").mkdir()
    root = W / "org"
    assert subprocess.run([*organism_cmd.organism(KIT), "init", str(root)], env=env,
                          capture_output=True).returncode == 0
    os.environ.update({k: env[k] for k in ("HOME", "SEEDLING_DATA_HOME", "XDG_STATE_HOME", "ORGANISM_MACHINE_DIR")})
    for k in [k for k in os.environ if k.startswith(("ORGANISM_", "WATERING_", "TURTLE_"))]:
        os.environ.pop(k, None)
    sys.path[:0] = [str(KIT / "core" / "turtle"), str(KIT / "core" / "water")]
    import turtle as T
    import sense
    import progress
    import access
    import turtle_files
    import run_session as RS
    # nothing in this test may end a process (box scope: other organisms' turns and the bench engines run here)
    T.slotmod.sweep = lambda *a, **k: []
    T.stop_scope = lambda *a, **k: None
    T.watch.end = lambda *a, **k: None

    work = W / "home" / "work"
    work.mkdir()
    access.add_folder(T.sdir(root), str(work), T.oc.utc_now())

    # ---- 1. progress in added folders
    roots = access.allowed_roots(T.sdir(root), root)[:1 + len(access.folders(T.sdir(root)))]
    check("setup: the added folder is among the folders the turtle snapshots", Path(work) in roots, roots)
    before = progress.snap(root, "root")
    fb = turtle_files.snapshot(roots)
    time.sleep(0.02)
    (work / "parse.py").write_text("print('x')\n")
    (work / ".swarms").mkdir()
    (work / ".swarms" / "HANDOFF.md").write_text("misplaced handoff\n")
    (work / "HANDOFF.md").write_text("bookkeeping\n")
    chg = turtle_files.changed_since(fb, roots)
    old = progress.diff(root, "root", before)
    new = progress.diff(root, "root", before, folder_changes=chg, folders=[str(work)])
    check("old sensor: a file written in the added folder was not work (the false 'held' guard)",
          old["work_files_changed"] == 0 and not old["progress"], old)
    check("0.1.8: a file written in the added folder is work, and progress",
          new["work_files_changed"] == 1 and new["progress"] and str(work / "parse.py") in new["sample"], new)
    check("... a HANDOFF/.swarms written there is bookkeeping, not work", not any("HANDOFF" in s for s in new["sample"]),
          new["sample"])
    before = progress.snap(root, "root")
    fb = turtle_files.snapshot(roots)
    time.sleep(0.02)
    (work / ".DS_Store").write_text("finder\n")
    (work / "notes.md~").write_text("editor backup\n")
    d = progress.diff(root, "root", before, folder_changes=turtle_files.changed_since(fb, roots),
                      folders=[str(work)])
    check("... hidden files and editor backups there are not work (checker 2026-12-22 #3)",
          d["work_files_changed"] == 0 and not d["progress"], d)
    hid = W / "hid" / ".dot" / "site"          # a given folder that itself sits under a dot-folder (re-check #1)
    hid.mkdir(parents=True)
    (hid / "index.html").write_text("<p>x</p>\n")
    d = progress.outside_changes(root, [(str(hid / "index.html"), "created"), (str(hid / ".DS_Store"), "created"),
                                        (str(hid / "state.json"), "edited")], folders=[str(hid)])
    check("... a folder given under a dot-folder still counts its work (hidden is judged below the folder)",
          d == sorted([str(hid / "index.html"), str(hid / "state.json")]), d)
    before = progress.snap(root, "root")
    fb = turtle_files.snapshot(roots)
    time.sleep(0.02)
    (root / "notes.md").write_text("in the organism folder\n")
    chg = turtle_files.changed_since(fb, roots)
    d = progress.diff(root, "root", before, folder_changes=chg)
    check("... a file in the organism folder is counted once (not again as a folder change)",
          d["work_files_changed"] == 1, d)

    # the turn's end (Loop.finish) passes the folders' changes to the sensor: one turn whose session only wrote into
    # the added folder is recorded with progress
    logs = root / "logs"
    logs.mkdir(exist_ok=True)
    lp = T.Loop(root)
    tid = "t-folder"
    t0 = time.time() - 30
    (logs / f"root-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(t0 + 1))}.jsonl").write_text(
        json.dumps({"type": "step_finish", "part": {"type": "step-finish", "reason": "stop"}}) + "\n")
    before = progress.snap(root, "root")
    lp.files_before = turtle_files.snapshot(roots)
    time.sleep(0.02)
    (work / "report.md").write_text("# report\n")
    cur = {"turn_id": tid, "member": "root", "pipe": "open:engine", "kinds": ["owner"], "refs": [],
           "why": "root - work", "started_at": T.oc.utc_now(), "status": "RUNNING", "water_pid": 1}
    T.save_cur(root, cur)
    lp.finish(cur, 0, False, before=before, t_start=t0)
    rec = next((r for r in reversed(T.turns(root)) if r.get("turn_id") == tid), {})
    prog = rec.get("progress") or {}
    check("turn end: a session that wrote only into the added folder is recorded with work and progress",
          prog.get("work_files_changed", 0) >= 1 and prog.get("progress") is True, rec)
    check("turn end: the Files list still has the file from the added folder (one folder scan, shared)",
          str(work / "report.md") in (rec.get("files") or []), {k: rec.get(k) for k in ("files", "changed_sample")})

    # ---- 2 + 4. continuations: one open per member; absolute paths
    cred = T.member_facts(root, "root").get("credential")
    p = T.enqueue(root, "root", "owner_input", why="write the CSV tool in ~/work", by="owner")
    ref = sense.OWNER_REF + p.name

    def conts():
        return [(f, q) for f, q in sense.open_requests(root)
                if q.get("kind") == "again" and q.get("member") == "root" and q.get("continuation")]

    def ctx_turn(i: int, refs: list[str]):
        cur = {"turn_id": f"c{i}", "member": "root", "pipe": "open:engine", "credential": cred, "kinds": ["owner"],
               "refs": refs, "why": "root - csv tool", "started_at": T.oc.utc_now()}
        rec = {"turn_id": cur["turn_id"], "member": "root", "outcome": "context_budget", "seconds": 60.0, "rc": 0,
               "pipe": cur["pipe"], "credential": cred, "kinds": cur["kinds"], "why": cur["why"],
               "started_at": cur["started_at"], "ended_at": T.oc.utc_now(), "progress": {"progress": True},
               "cut_off": True, "context_full": True, "context": {"peak": 6100 + i, "budget": 7400},
               "reason": "the session used its context budget"}
        T.add_turn(root, rec)
        T.Loop(root).account(rec, cur)

    ctx_turn(1, [ref])
    sizes = []
    for i in range(2, 6):
        refs = [ref] + [sense.ref(root, f) for f, _ in conts()]
        c = {"member": "root", "kinds": ["owner"], "refs": refs}
        task = T.build_task(root, c, T.cfg_of(root), {}, {"minutes": 10, "steps": 60})
        sizes.append(len(task))
        check(f"turn {i}: the task carries ONE continuation note", task.count("You asked for another turn") == 1,
              task[:1500])
        ctx_turn(i, refs)
        check(f"after turn {i}: one open continuation for the member", len(conts()) == 1, [f.name for f, _ in conts()])
    check("the task does not grow from continuation to continuation", max(sizes) - min(sizes) < 40, sizes)
    q = T.rj(p, {})
    check("the owner's request stays open, waiting, counted once per turn", p.is_file()
          and q.get("waiting_on") == "continue" and q.get("continuations") == 5, q)
    done = list((sense.requests_dir(root) / "done").glob("*_again_root_*.json"))
    check("replaced continuations are closed as 'superseded' (kept in done/, not deleted)",
          len(done) >= 4 and all(T.rj(f, {}).get("outcome") == "superseded" for f in done), [f.name for f in done])
    why = conts()[0][1].get("why", "")
    ho = str(root / ".swarms" / "HANDOFF.md")
    check("4: the continuation names the HANDOFF by its absolute path", ho in why and str(root / ".swarms/state.json")
          in why, why)
    check("4: ... and the folder the person gave, where the work goes", str(work) in why, why)
    check("4: the split-into-parts instruction names the absolute HANDOFF too (no relative .swarms/ left)",
          f"## Plan with parts in {ho}" in why and " .swarms/" not in why and "in HANDOFF.md" not in why, why)
    task = T.build_task(root, {"member": "root", "kinds": [], "refs": []}, T.cfg_of(root), {},
                        {"minutes": 10, "steps": 60})
    check("4: 'continue your work' names the absolute HANDOFF", ho in task, task)

    # continuation-only chains (no request of the owner's) still continue, and stop at CUT_MAX
    p2 = T.rj(p, {})
    p.unlink()
    for f, _ in conts():
        f.unlink()
    st = T.rj(T.sdir(root) / "stats.json", {})
    st.setdefault("members", {}).setdefault("root", {})["cut_streak"] = 0
    T.wj(T.sdir(root) / "stats.json", st)
    ctx_turn(20, [])
    n = 0
    while conts() and n < 20:
        f, _ = conts()[0]
        ctx_turn(21 + n, [sense.ref(root, f)])
        n += 1
        if len(conts()) > 1:
            break
    check("a member's own chain continues with one open continuation and ends at CUT_MAX",
          not conts() and n == T.CUT_MAX - 1, (n, [f.name for f, _ in conts()]))
    del p2

    check("a chain that reached CUT_MAX ends with a plain reason on its last note",
          any(T.rj(f, {}).get("outcome") == "cut_off" and "continuations in a row" in T.rj(f, {}).get("reason", "")
              for f in (sense.requests_dir(root) / "done").glob("*_again_root_*.json")))

    # a held plan-join continuation is not replaced by an ordinary one (checker #5)
    pj = T.enqueue(root, "root", "again", by="turtle", why="join the parts",
                   extra={"turn": "x", "continuation": True, "plan_join": True})
    st = T.rj(T.sdir(root) / "stats.json", {})
    st["members"]["root"]["cut_streak"] = 0
    T.wj(T.sdir(root) / "stats.json", st)
    ctx_turn(40, [])
    check("plan-join continuation kept open next to the new one", pj.is_file()
          and any(q.get("plan_join") for _f, q in conts()), [q.get("why", "")[:40] for _f, q in conts()])

    # water mode (no turtle): the same absolute paths
    b = {"budget": 7400}
    sw = RS.swarms_dir(root, "root")
    check("water mode: the member's .swarms is absolute", sw == str(root / ".swarms"), sw)
    wm, ct = RS._wrap_message(b, 4500, 6000, sw), RS._continue_task(b, 6100, False, 2, "root", sw)
    check("water mode: wrap-up and continuation name the absolute HANDOFF", ho in wm and ho in ct
          and " .swarms/" not in ct, (wm, ct))
    check("water mode without the turtle: no folder sentence", "folders you were given" not in wm + ct, wm)
    os.environ["ORGANISM_GIVEN_FOLDERS"] = json.dumps([str(work)])
    wm, ct = RS._wrap_message(b, 4500, 6000, sw), RS._continue_task(b, 6100, False, 2, "root", sw)
    os.environ.pop("ORGANISM_GIVEN_FOLDERS")
    check("with the turtle (ORGANISM_GIVEN_FOLDERS): the 70% wrap-up and the continuation list the given folders",
          str(work) in wm and str(work) in ct, (wm, ct))
    src = (KIT / "core" / "turtle" / "turtle.py").read_text()
    check("the turtle passes the given folders to every session", 'env["ORGANISM_GIVEN_FOLDERS"]' in src)
    print(f"{N - len(FAILS)}/{N} passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
