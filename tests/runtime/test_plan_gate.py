#!/usr/bin/env python3
# test-timeout: 400
"""0.1.7 A2: the harness holds the plan (lib/plan_gate.py; canon SW-11 gate, SA-2 marginal split, SA-4 shared core).

  - parse: `## Plan` in HANDOFF.md, one-session and parts forms, lenient list styles;
  - validate: overlapping owns, shared core owned by a part, missing check/task, more than 5 parts, one part, taken
    names, paths outside the organism; MEASURED fit: a part too big for one session of this model goes back to be split;
    SA-2 negative control: a multi-part job that fits one session at 64K is NOT split; the same job at 8K is;
  - at the end of a session: an invalid plan gets one retry with the validator's words, then the work goes on as one
    session (fallback); a valid plan makes one member per part; the planner may not write the parts' files (OpenCode
    edit rules from open_config, and writes by other means are recorded); a part's check is run by the harness
    (failed -> retried with the output, at most 2 more times -> failed); when all parts ended the planner gets the join
    (prompt lines) and the plan is joined;
  - Turtle: the planner's request stays open (waiting on parts) and its join is held until every part ended;
  - parity: the plan lines are the same in both run modes;
  - e2e (organism mode, stub agent): water root at 8K -> plan -> parts run in their own sessions -> checks -> join;
  - optional: the pinned OpenCode refuses the planner's write into a part's file (OPENCODE_BIN or the toolkit pin).

Hermetic (temp organism, stub agents, a stand-in model server on 127.0.0.1 for the optional part; no AI session).
python3 tests/runtime/test_plan_gate.py
"""
from __future__ import annotations

import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
STUBS = KIT / "tests" / "runtime" / "stub_bin"
W = Path(tempfile.mkdtemp(prefix="test-plan-gate-")).resolve()
FAILS: list[str] = []
N = 0


def check(name: str, cond: bool, detail="") -> None:
    global N
    N += 1
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f"\n       {str(detail)[:900]}"))
    if not cond:
        FAILS.append(name)


SNAKE8 = """# Handoff
## Plan
Shared core: snake/API.md (function names and the state shape)
- logic: owns snake/logic.js; check test -s snake/logic.js; the rules (newGame, turn, step, placeFood)
- page: owns snake/index.html; check grep -q canvas snake/index.html; the page with the canvas and #score
- game: owns snake/game.js; check test -s snake/game.js; drawing, the loop and the keys
- tests: owns snake/tests/**; check test -s snake/tests/logic.test.js; node tests for logic.js
## Done
nothing yet
"""


def org(env: dict, name: str, ctx: int) -> Path:
    root = W / name
    assert subprocess.run([str(KIT / "bin" / "organism"), "init", str(root)], env=env, capture_output=True).returncode == 0
    (root / ".organism" / "open_endpoints.json").write_text(json.dumps({"default": "engine", "endpoints": {
        "engine": {"base_url": "http://127.0.0.1:9/v1", "model": "m", "context": ctx}}}))
    rp = root / ".organism" / "registry.json"
    r = json.loads(rp.read_text())
    r["default_pipe"] = "open:engine"
    rp.write_text(json.dumps(r, indent=2))
    (root / "snake").mkdir()
    (root / "snake" / "API.md").write_text("state = {width, height, snake, dir, food, score, over}\n" * 4)
    return root


def set_mode(root: Path, turtle: bool) -> None:
    p = root / ".organism" / "organism.json"
    m = json.loads(p.read_text())
    m.pop("run_mode", None)
    if turtle:
        m["run_mode"] = "turtle"
    p.write_text(json.dumps(m))


class Stand(http.server.BaseHTTPRequestHandler):
    """Stand-in model: the first answer calls `write` on TARGET, the second answer ends."""
    target = ""

    def log_message(self, *a):
        pass

    def do_GET(self):
        b = json.dumps({"data": [{"id": "m", "object": "model"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        msgs = body.get("messages", [])
        done = any(m.get("role") == "tool" for m in msgs)
        if body.get("tools") and not done:
            delta = {"role": "assistant", "tool_calls": [{"index": 0, "id": "c1", "type": "function", "function": {
                "name": "write", "arguments": json.dumps({"filePath": Stand.target, "content": "x\n"})}}]}
            fin = "tool_calls"
        else:
            delta = {"role": "assistant", "content": "done " + json.dumps([m.get("content") for m in msgs
                                                                            if m.get("role") == "tool"])[:300]}
            fin = "stop"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for d, f in ((delta, None), ({}, fin)):
            ch = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": "m",
                  "choices": [{"index": 0, "delta": d, "finish_reason": f}],
                  **({"usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}} if f else {})}
            self.wfile.write(b"data: " + json.dumps(ch).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n")


def main() -> int:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ORGANISM_", "WATERING_", "TURTLE_", "STUB_"))}
    env.update({"HOME": str(W / "home"), "SEEDLING_DATA_HOME": str(W / "data"), "XDG_STATE_HOME": str(W / "state"),
                "ORGANISM_MACHINE_DIR": str(W / "state" / "m")})
    (W / "home").mkdir()
    os.environ.update({k: env[k] for k in ("HOME", "SEEDLING_DATA_HOME", "XDG_STATE_HOME", "ORGANISM_MACHINE_DIR")})
    for k in [k for k in os.environ if k.startswith(("ORGANISM_", "WATERING_", "TURTLE_", "STUB_"))]:
        os.environ.pop(k, None)
    sys.path[:0] = [str(KIT / "lib"), str(KIT / "core" / "registry"), str(KIT / "core" / "turtle")]
    import plan_gate as pg

    print("parse")
    p = pg.parse(SNAKE8)
    check("parts plan: 4 parts, shared core, owns/check/task split",
          p and p["kind"] == "parts" and [x["name"] for x in p["parts"]] == ["logic", "page", "game", "tests"]
          and p["core"] == ["snake/API.md"] and p["parts"][0]["owns"] == ["snake/logic.js"]
          and p["parts"][0]["check"] == "test -s snake/logic.js" and "rules" in p["parts"][0]["task"], p)
    one = pg.parse("## Plan\nOne session: small enough\n\n## Next\nx")
    check("one-session plan", one and one["kind"] == "one" and one["why"] == "small enough", one)
    check("'Plan: one session - why' form", (pg.parse("## Plan\nPlan: one session - fits") or {}).get("kind") == "one")
    num = pg.parse("## Plan\n1. `ui`: owns a/ui.js | check node --check a/ui.js | task: the page\n"
                   "2) core: owns a/core.js; check true; logic")
    check("numbered parts, backticks, '|' fields, 'task:' prefix",
          num and [x["name"] for x in num["parts"]] == ["ui", "core"] and num["parts"][0]["check"] == "node --check a/ui.js"
          and num["parts"][0]["task"] == "the page", num)
    check("no ## Plan -> None", pg.parse("# Handoff\nDone: x\n") is None)
    check("a ## Plan with neither form -> unknown", (pg.parse("## Plan\nI will think about it") or {}).get("kind") == "unknown")

    print("validate (measured, both directions of SA-2)")
    r8 = org(env, "o8", 8192)
    r64 = org(env, "o64", 65536)
    rm8 = pg.room(r8, "open:engine", env)
    rm64 = pg.room(r64, "open:engine", env)
    check("room at 8K: budget minus the lean start, part max about half", rm8["budget"] == int(8192 * 0.9)
          and rm8["part_max"] == (rm8["budget"] - 2700) // 2, rm8)
    e8 = pg.validate(r8, "root", pg.parse(SNAKE8), rm8)
    check("8K: Snake in 4 one-file parts is accepted (each part fits, the whole job does not)", e8 == [], e8)
    e64 = pg.validate(r64, "root", pg.parse(SNAKE8), rm64)
    check("64K: the same plan is refused: the whole job fits one session (SA-2 negative control)",
          len(e64) == 1 and "fits one session" in e64[0], e64)
    two = SNAKE8.replace("- logic: owns snake/logic.js;", "- logic: owns snake/logic.js, snake/extra.js;")
    e = pg.validate(r8, "root", pg.parse(two), rm8)
    check("8K: a two-file part is measured too big and sent back to be split", any("logic" in x and "split it" in x
                                                                                   for x in e), e)
    (r8 / "snake" / "big.js").write_text("x" * 40000)
    e = pg.validate(r8, "root", pg.parse(SNAKE8.replace("owns snake/game.js;", "owns snake/big.js;")), rm8)
    check("an existing 40 KB file is read too: its part does not fit", any("'game'" in x and "reading" in x for x in e), e)
    bad = """## Plan
Shared core: snake/logic.js
- aa: owns snake/**; check true; x
- bb: owns snake/logic.js; check ; y
- root: owns /etc/passwd; check true; z
- dd: owns ../up/x.js; check true; w
- ee: owns q/e.js; check true; v
- ff: owns q/f.js; check true; u
"""
    e = " | ".join(pg.validate(r8, "root", pg.parse(bad), rm8))
    for frag, what in (("at most 5", "more than 5 parts"), ("both own", "overlapping owns"),
                       ("no check", "missing check"), ("not usable as a member id", "a reserved name"),
                       ("outside the organism", "a path outside the organism"),
                       ("shared core 'snake/logic.js' is also owned", "shared core owned by a part")):
        check(f"refused: {what}", frag in e, e)
    e = pg.validate(r8, "root", pg.parse("## Plan\n- solo: owns a.js; check true; all"), rm8)
    check("refused: a single part (that is 'One session')", any("2 to 5 parts" in x for x in e), e)

    print("end of a session: retry, fallback, apply (organism mode)")
    queued: list[tuple[str, str]] = []
    real_queue = pg.queue_turn
    pg.queue_turn = lambda root, member, task, wait_pid=None: queued.append((member, task))
    rt = org(env, "ot", 8192)
    os.environ["ORGANISM_ROOT"] = str(rt)
    badplan = "## Plan\n- aa: owns x/a.js; check true; one\n- bb: owns x/a.js; check true; two\n"
    res = pg.at_session_end(rt, "root", badplan, "ok", rm8, 0)
    check("invalid plan: one retry, the session is told the validator's exact words",
          res["action"] == "retry" and queued and queued[-1][0] == "root" and "both own" in queued[-1][1], (res, queued))
    res = pg.at_session_end(rt, "root", badplan, "ok", rm8, 0)
    check("invalid again: fallback (the work goes on as one session), no second retry",
          res["action"] == "fallback" and len(queued) == 1 and (pg.load(rt, "root") or {}).get("status") == "fallback",
          (res, queued))
    queued.clear()
    res = pg.at_session_end(rt, "root", SNAKE8, "context_budget", rm8, 0)
    import reg
    rr = reg.load(rt)
    mem = {m["id"]: m for m in rr["members"]}
    check("valid plan: applied; the parts take over (no context continuation of the planner)",
          res["action"] == "applied" and res["takes_over"] is True, res)
    check("one member per part, child of the planner, owning exactly its files (+ its own folder)",
          all(x in mem and mem[x]["parent"] == "root" for x in ("logic", "page", "game", "tests"))
          and "snake/logic.js" in mem["logic"]["owns"] and "snake/game.js" not in mem["logic"]["owns"],
          {k: v.get("owns") for k, v in mem.items()})
    seed = list((rt / "walls" / "root-to-logic").glob("*SEED*.json"))
    st = json.loads(seed[0].read_text()) if seed else {}
    check("each part's seed task names its files, the shared core and the check the harness runs",
          "snake/logic.js" in json.dumps(st) and "API.md" in json.dumps(st) and "test -s snake/logic.js" in json.dumps(st),
          json.dumps(st)[:600])
    check("organism mode: every part is started (in parallel)", sorted(m for m, _ in queued) ==
          ["game", "logic", "page", "tests"], queued)
    res2 = pg.at_session_end(rt, "root", SNAKE8 + "\nmore notes\n", "ok", rm8, 0)
    check("the same plan again (HANDOFF edited elsewhere): nothing re-applied", res2["action"] == "none"
          and len([m for m in reg.load(rt)["members"] if m["parent"] == "root"]) == 4, res2)

    e = pg.validate(rt, "game", pg.parse("## Plan\n- logic: owns snake/game.js; check true; x\n- gg: owns snake/g2.js; check true; y"), rm8)
    check("refused: a part name another member already has", any("already exists" in x for x in e), e)
    print("the planner may not write open parts' files")
    rules = pg.opencode_deny(rt, "root")
    check("OpenCode rules deny each part's files (relative, any depth, absolute-as-relative)",
          rules.get("snake/logic.js") == "deny" and rules.get("*/snake/logic.js") == "deny"
          and rules.get("*/snake/tests/*") == "deny", rules)
    check("no rules for another member", pg.opencode_deny(rt, "logic") == {})
    oc_env = dict(env, ORGANISM_ROOT=str(rt), ORGANISM_PLAN_MEMBER="root")
    cp = subprocess.run([sys.executable, "-B", str(KIT / "lib" / "pipes" / "open_config.py"), "engine", "", str(rt)],
                        capture_output=True, text=True, env=oc_env)
    cfg = json.loads(cp.stdout.splitlines()[1]) if cp.returncode == 0 else {}
    ed = (cfg.get("permission") or {}).get("edit") or {}
    check("open_config: the planner's session gets edit rules ('*' allow first, part files deny)",
          list(ed)[:1] == ["*"] and ed.get("*") == "allow" and ed.get("*/snake/game.js") == "deny", cp.stdout[-400:] + cp.stderr[-400:])
    cp2 = subprocess.run([sys.executable, "-B", str(KIT / "lib" / "pipes" / "open_config.py"), "engine", "", str(rt)],
                         capture_output=True, text=True, env=dict(oc_env, ORGANISM_PLAN_MEMBER="logic"))
    c2 = json.loads(cp2.stdout.splitlines()[1]) if cp2.returncode == 0 else {}
    check("open_config: a part's own session has no such rules", "edit" not in (c2.get("permission") or {}), c2.get("permission"))
    before = pg.snapshot(rt, pg.denied_globs(rt, "root"))
    (rt / "snake" / "game.js").write_text("planner wrote this through bash\n")
    res = pg.at_session_end(rt, "root", SNAKE8, "ok", rm8, 0, before)
    check("a write by another route is found at the end of the session and recorded",
          res.get("violations") == ["snake/game.js"] and "snake/game.js" in (pg.load(rt, "root") or {}).get("violations", []),
          res)
    check("…and the planner's next prompt says so", any("belong to parts" in x for x in pg.plan_lines(rt, "root")))
    (rt / "snake" / "game.js").unlink()

    print("parts: the harness runs each check")
    queued.clear()
    res = pg.at_session_end(rt, "logic", None, "ok", None, 0)
    check("a part that ended without its file: check failed, run again with the output",
          res["action"] == "check_failed" and queued and queued[-1][0] == "logic" and "failed" in queued[-1][1], (res, queued))
    (rt / "snake" / "logic.js").write_text("function newGame(){}\n")
    res = pg.at_session_end(rt, "logic", None, "ok", None, 0)
    check("after the fix: check passed -> done", res["action"] == "check_passed"
          and next(p for p in pg.load(rt, "root")["parts"] if p["member"] == "logic")["status"] == "done", res)
    res = pg.at_session_end(rt, "page", None, "context_budget", None, 0)
    check("a part that used its context budget is continued, not checked yet", res["action"] == "none", res)
    for _ in range(3):
        res = pg.at_session_end(rt, "page", None, "ok", None, 0)
    check("a check that keeps failing: 2 retries, then failed", res["action"] == "part_failed", res)
    check("the planner still waits (parts open)", pg.waiting(rt, "root"))
    (rt / "snake" / "game.js").write_text("draw()\n")
    (rt / "snake" / "tests").mkdir()
    (rt / "snake" / "tests" / "logic.test.js").write_text("assert\n")
    queued.clear()
    pg.at_session_end(rt, "game", None, "ok", None, 0)
    pg.at_session_end(rt, "tests", None, "ok", None, 0)
    rec = pg.load(rt, "root")
    check("all parts ended: the plan goes to the join, the planner is started (organism mode)",
          rec["status"] == "join" and not pg.waiting(rt, "root") and queued and queued[-1][0] == "root", (rec["status"], queued))
    check("no edit rules once the parts have ended", pg.opencode_deny(rt, "root") == {})

    print("the join, in the prompt of both run modes (parity)")
    task = W / "t.md"
    task.write_text("Continue.\n")
    outs = {}
    for mode in (False, True):
        set_mode(rt, mode)
        outs[mode] = subprocess.run([sys.executable, "-B", str(KIT / "core" / "water" / "prompt.py"), "root", str(task),
                                     "--pipe", "open:engine"], env=dict(env, ORGANISM_ROOT=str(rt)), capture_output=True,
                                    text=True, cwd=str(rt)).stdout
    j = outs[False]
    check("the planner's prompt lists each part's result and asks for the join",
          "YOUR PLAN'S PARTS HAVE ENDED" in j and "logic (logic): check passed" in j and "page (page): FAILED" in j, j[-1500:])
    check("the plan lines are the same in both run modes",
          outs[True].split("\n\nYou are the only session running")[0].strip() == outs[False].strip(),
          (outs[True][-500:], outs[False][-500:]))
    check("the prompt teaches the ## Plan format (both forms)", "`## Plan`" in j and "One session: <why>" in j
          and "owns <files" in j, j[-1500:])
    set_mode(rt, False)
    res = pg.at_session_end(rt, "root", SNAKE8 + "\nPlan: done\n", "ok", rm8, 0)
    check("the join session ends: the plan is joined", res["action"] == "joined" and pg.load(rt, "root")["status"] == "joined", res)
    pg.queue_turn = real_queue

    print("Turtle: the request stays open, the join is held until the parts end")
    ru = org(env, "ou", 8192)
    set_mode(ru, True)
    os.environ["ORGANISM_ROOT"] = str(ru)
    import turtle as T
    import sense
    pg.queue_turn = lambda root, member, task, wait_pid=None: None
    pg.at_session_end(ru, "root", SNAKE8, "ok", rm8, 0)
    pg.queue_turn = real_queue
    check("turtle: plan applied, parts open", pg.waiting(ru, "root"))
    cred = T.member_facts(ru, "root").get("credential")
    q = T.enqueue(ru, "root", "owner_input", why="build me a Snake web game", by="owner")
    ref = sense.OWNER_REF + q.name
    cur = {"turn_id": "t1", "member": "root", "pipe": "open:engine", "credential": cred, "kinds": ["owner"],
           "refs": [ref], "why": "root", "started_at": T.oc.utc_now()}
    why = T.ended_why(ru, cur, "ok", 0, None, time.time() - 5)
    check("turtle: the turn reads 'split into parts' (not done)", why.get("plan_wait") and why.get("waiting_on") == "parts"
          and "parts" in (why.get("reason") or ""), why)
    rec = {"turn_id": "t1", "member": "root", "outcome": "ok", "seconds": 60.0, "rc": 0, "pipe": cur["pipe"],
           "credential": cred, "kinds": cur["kinds"], "why": cur["why"], "started_at": cur["started_at"],
           "ended_at": T.oc.utc_now(), "progress": {"progress": True}, **why}
    T.add_turn(ru, rec)
    T.Loop(ru).account(rec, cur)
    qq = T.rj(q, {})
    check("turtle: your request stays open, waiting on the parts", q.is_file() and qq.get("waiting_on") == "continue"
          and qq.get("continue_kind") == "parts", qq)
    again = [(f, x) for f, x in sense.open_requests(ru) if x.get("kind") == "again" and x.get("member") == "root"]
    check("turtle: one join request for the planner, marked plan_join", len(again) == 1 and again[0][1].get("plan_join"),
          again)
    cands, _ = sense.candidates(ru, T.cfg_of(ru), {})
    rows = {c["member"]: c for c in cands}
    check("turtle: the parts are candidates (their seed walls), the planner's join is held",
          {"logic", "page", "game", "tests"} <= set(rows) and not any(again[0][0].name in str(r) for r in
                                                                      rows.get("root", {}).get("refs", [])), list(rows))
    rec_p = pg.load(ru, "root")
    for x in rec_p["parts"]:
        x["status"] = "done"
    rec_p["status"] = "join"
    pg.save(ru, "root", rec_p)
    cands, _ = sense.candidates(ru, T.cfg_of(ru), {})
    rows = {c["member"]: c for c in cands}
    check("turtle: once every part ended the join is released", "root" in rows
          and any(again[0][0].name in str(r) for r in rows["root"].get("refs", [])), rows.get("root"))

    print("e2e (organism mode, stub agent, 8K)")
    re_ = org(env, "oe", 8192)
    ctl = W / "ctl"
    ctl.mkdir()
    (W / "plan.md").write_text(SNAKE8)
    (W / "core.tsv").write_text("snake/API.md\tstate shape v2\n")
    (ctl / "root").write_text(f"STUB_HANDOFF={W / 'plan.md'}\nSTUB_WRITES={W / 'core.tsv'}\n")
    files = {"logic": "snake/logic.js\tfunction step(){}", "page": "snake/index.html\t<canvas></canvas>",
             "game": "snake/game.js\tdraw()", "tests": "snake/tests/logic.test.js\tassert"}
    for k, v in files.items():
        (W / f"{k}.tsv").write_text(v + "\n")
        (ctl / k).write_text(f"STUB_WRITES={W / (k + '.tsv')}\n")
    e2 = dict(env, ORGANISM_ROOT=str(re_), PATH=f"{STUBS}:{KIT / 'bin'}:{env.get('PATH', '')}", STUB_CTL_DIR=str(ctl),
              ORGANISM_PULSE_SEC="1")
    cp = subprocess.run([str(KIT / "bin" / "organism"), "water", "root", "--task", "Build the Snake game in snake/."],
                        env=e2, capture_output=True, text=True, cwd=str(re_), timeout=60)
    t_end = time.time() + 90
    while time.time() < t_end and (pg.load(re_, "root") or {}).get("status") != "joined":
        time.sleep(0.5)
    rec = pg.load(re_, "root") or {}
    usage = [json.loads(x) for x in (re_ / "logs" / "usage.jsonl").read_text().splitlines()] \
        if (re_ / "logs" / "usage.jsonl").is_file() else []
    who = [u["member"] for u in usage]
    check("e2e: root's session wrote the plan; the harness applied it", any(u.get("plan", {}).get("action") == "applied"
                                                                            for u in usage), (cp.stdout[-300:], usage[:2]))
    check("e2e: each part ran in its own session and its check passed",
          all(p.get("status") == "done" for p in rec.get("parts", [])) and {"logic", "page", "game", "tests"} <= set(who),
          (rec.get("parts"), who))
    check("e2e: root ran again for the join and the plan is joined", who.count("root") == 2 and rec.get("status") == "joined",
          (who, rec.get("status")))
    check("e2e: the deliverable exists", all((re_ / f.split("\t")[0]).is_file() for f in files.values()))

    print("real OpenCode refuses the planner's write into a part's file (optional)")
    oc_bin = os.environ.get("OPENCODE_BIN") or next((str(p) for p in Path.home().glob(
        ".local/opt/open-pipe/opencode/node_modules/opencode-linux-x64/bin/opencode") if p.is_file()), None) \
        or shutil.which("opencode")
    real_home = Path(os.path.expanduser("~" + os.environ.get("USER", "")))
    if not oc_bin:
        cand = real_home / ".local/opt/open-pipe/opencode/node_modules/opencode-linux-x64/bin/opencode"
        oc_bin = str(cand) if cand.is_file() else None
    if not oc_bin or "stub_bin" in oc_bin:
        print("  (no OpenCode found: set OPENCODE_BIN to the pinned 1.19.6 binary to run this part)")
    else:
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Stand)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        port = srv.server_address[1]
        ru2 = org(env, "or", 8192)
        pg.queue_turn = lambda root, member, task, wait_pid=None: None
        pg.at_session_end(ru2, "root", SNAKE8, "ok", rm8, 0)
        pg.queue_turn = real_queue
        for target, deny in ((ru2 / "snake" / "game.js", True), (ru2 / "notes.txt", False)):
            Stand.target = str(target)
            base = {"autoupdate": False, "share": "disabled", "provider": {"p": {
                "npm": "@ai-sdk/openai-compatible", "name": "p", "options": {"baseURL": f"http://127.0.0.1:{port}/v1",
                                                                            "apiKey": "none"},
                "models": {"m": {"name": "m", "limit": {"context": 8000, "output": 1000}}}}},
                "model": "p/m", "small_model": "p/m", "permission": {"edit": {"*": "allow", **pg.opencode_deny(ru2, "root")}}}
            oe = dict(env, OPENCODE_CONFIG_CONTENT=json.dumps(base), OPENCODE_DISABLE_AUTOUPDATE="1",
                      OPENCODE_DISABLE_MODELS_FETCH="1", OPENCODE_DISABLE_LSP_DOWNLOAD="1",
                      XDG_DATA_HOME=str(W / "ocd"), XDG_CONFIG_HOME=str(W / "occ"))
            try:
                subprocess.run([oc_bin, "run", "--format", "json", "-m", "p/m", "go"], env=oe, cwd=str(ru2),
                               capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
            except subprocess.TimeoutExpired:
                pass
            check(f"real OpenCode: write to {target.name} {'refused' if deny else 'allowed'}",
                  target.exists() != deny, target)
        srv.shutdown()
    print(f"{N - len(FAILS)}/{N} passed")
    if not FAILS:
        shutil.rmtree(W, ignore_errors=True)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
