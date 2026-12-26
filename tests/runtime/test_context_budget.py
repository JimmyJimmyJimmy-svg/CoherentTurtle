#!/usr/bin/env python3
"""A session's context budget (owner 2026-12-14: "If my Mac can only hold 128K context, then that is the absolute upper
limit (with a ~10% buffer) for a single session -- so the sessions need to be coherently split").

  - the window is read from the engine (llama.cpp /props n_ctx), else the launch setting, else the endpoint setting /
    the harness's window; ORGANISM_CONTEXT_WINDOW overrides; ORGANISM_CONTEXT_BUFFER (default 10%) is taken off
  - OpenCode is told the budget as the model's context; its own compaction sits past the runner's end point; the
    urgent plugin is loaded
  - every prompt (full and lean) states the budget and how to split work by canon, the same in both run modes
  - the session runner warns at wrap_at (URGENT signal), ends the session between two steps at end_at, records
    outcome context_budget, and (without the turtle) starts the next session of the member from its handoff;
    with the turtle it leaves the continuation to the turtle
Hermetic: a fake engine and a fake agent; no AI session.  python3 tests/runtime/test_context_budget.py
"""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
W = Path(tempfile.mkdtemp(prefix="test-context-budget-")).resolve()
FAILS: list[str] = []
N = 0


def check(name: str, cond: bool, detail="") -> None:
    global N
    N += 1
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f"\n       {str(detail)[:800]}"))
    if not cond:
        FAILS.append(name)


class Eng(http.server.BaseHTTPRequestHandler):
    n_ctx = 16384

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/props":
            body = json.dumps({"default_generation_settings": {"n_ctx": Eng.n_ctx}, "total_slots": 4}).encode()
        elif self.path == "/v1/models":
            body = json.dumps({"object": "list", "data": [{"id": "m"}]}).encode()
        else:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> int:
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Eng)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ORGANISM_", "WATERING_", "TURTLE_"))}
    env.update({"HOME": str(W / "home"), "SEEDLING_DATA_HOME": str(W / "data"), "XDG_STATE_HOME": str(W / "state"),
                "ORGANISM_MACHINE_DIR": str(W / "state" / "m")})
    (W / "home").mkdir()
    root = W / "org"
    assert subprocess.run([*organism_cmd.organism(KIT), "init", str(root)], env=env,
                          capture_output=True).returncode == 0
    os.environ.clear()
    os.environ.update(env)
    (root / ".organism" / "open_endpoints.json").write_text(json.dumps({"default": "engine", "endpoints": {
        "engine": {"base_url": f"http://127.0.0.1:{port}/v1", "model": "m", "context": 32768, "output": 8192},
        "down": {"base_url": "http://127.0.0.1:1/v1", "model": "m", "context": 24576, "output": 8192},
        "hosted": {"base_url": "https://api.example.com/v1", "model": "m", "context": 131072, "output": 8192}}}))
    sys.path.insert(0, str(KIT / "lib"))
    import context_budget as cb

    print("window and budget")
    b = cb.budget(root, "open")
    check("engine's loaded context, not the launch setting", b["window"] == 16384 and b["source"] == "engine", b)
    check("10% buffer by default", b["budget"] == int(16384 * 0.9) and b["wrap_at"] < b["end_at"] < b["compact_at"]
          < b["budget"], b)
    b = cb.budget(root, "open:down")
    check("engine silent -> the context it is started with", b["window"] == 24576 and b["source"] == "launch settings", b)
    b = cb.budget(root, "open:hosted")
    check("hosted endpoint -> its setting", b["window"] == 131072 and b["source"] == "endpoint setting", b)
    b = cb.budget(root, "claude")
    check("claude pipe -> the harness window", b["window"] == 200000 and b["source"] == "pipe default", b)
    b = cb.budget(root, "open", {"ORGANISM_CONTEXT_BUFFER": "20%"})
    check("buffer is configurable (20%)", b["budget"] == int(16384 * 0.8), b)
    (root / ".env").write_text("ORGANISM_CONTEXT_BUFFER=0.15\n")
    check("buffer from .env", cb.budget(root, "open", {})["buffer"] == 0.15)
    (root / ".env").write_text("")
    b = cb.budget(root, "open", {"ORGANISM_CONTEXT_WINDOW": "8192"})
    check("set by hand (smaller than the engine holds) overrides", b["window"] == 8192 and b["source"] == "set by hand", b)
    b = cb.budget(root, "claude", {"ORGANISM_CONTEXT_WINDOW": "131072"})
    check("set by hand on a hosted pipe", b["window"] == 131072 and b["source"] == "set by hand", b)
    Eng.n_ctx = 8192
    check("re-read every time (a refit engine changes the budget)", cb.budget(root, "open")["window"] == 8192)
    Eng.n_ctx = 16384
    check("step_context: OpenCode step_finish = input + cache + output",
          cb.step_context({"type": "step_finish", "part": {"type": "step-finish", "tokens": {
              "input": 300, "output": 200, "reasoning": 50, "cache": {"read": 9000, "write": 10}}}}) == 9560)
    check("step_context: Claude assistant usage", cb.step_context({"type": "assistant", "message": {"id": "a", "usage": {
        "input_tokens": 5, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 100,
        "output_tokens": 50}}}) == 1155)
    r = subprocess.run([*organism_cmd.organism(KIT), "context", "--pipe", "open", "--json"], capture_output=True,
                       text=True, env={**env, "ORGANISM_ROOT": str(root)}, cwd=root)
    check("organism context --json", r.returncode == 0 and json.loads(r.stdout)["window"] == 16384, r.stdout + r.stderr)

    print("OpenCode config")
    r = subprocess.run([sys.executable, "-B", str(KIT / "lib" / "pipes" / "open_config.py"), "", "", str(root)],
                       capture_output=True, text=True)
    cfg = json.loads(r.stdout.splitlines()[1])
    lim = cfg["provider"]["organism-engine"]["models"]["m"]["limit"]
    bud = cb.budget(root, "open")
    check("model context = budget", lim["context"] == bud["budget"] and lim["input"] == bud["budget"], lim)
    check("answer at most half the budget", lim["output"] == bud["budget"] // 2, lim)
    check("OpenCode compaction only past the runner's end", lim["input"] - cfg["compaction"]["reserved"]
          == bud["compact_at"] > bud["end_at"], cfg.get("compaction"))
    plug = cfg.get("plugin") or [""]
    from urllib.parse import unquote, urlparse
    check("urgent plugin loaded and present (file URL, spaces percent-encoded)", plug[0].startswith("file://")
          and " " not in plug[0] and Path(unquote(urlparse(plug[0]).path)).is_file(), plug)

    print("prompt (both run modes)")
    task = root / "task.txt"
    task.write_text("Build a thing.")

    def prompt(full: bool) -> str:
        a = [sys.executable, "-B", str(KIT / "core" / "water" / "prompt.py"), "root", str(task), "--pipe", "open"]
        return subprocess.run(a + (["--full"] if full else []), capture_output=True, text=True,
                              env={**env, "ORGANISM_ROOT": str(root)}).stdout
    lean, full = prompt(False), prompt(True)
    for nm, p in (("lean", lean), ("full", full)):
        check(f"{nm}: states the budget from the engine", "CONTEXT BUDGET" in p and f"{bud['budget']:,} tokens" in p, p[-1500:])
        check(f"{nm}: asks for a ## Plan in HANDOFF.md (one session, or parts; 0.1.7 A2 harness-held plan)",
              "`## Plan`" in p and "One session: <why>" in p and "HANDOFF.md" in p, p[-1200:])
        check(f"{nm}: says how to split (parts with owns and a check, shared core first; the harness makes members)",
              "owns <files" in p and "check <command" in p and "Shared core" in p and "one member per part" in p,
              p[-1500:])
    oj = root / ".organism" / "organism.json"
    o = json.loads(oj.read_text())
    oj.write_text(json.dumps(dict(o, run_mode="turtle")))
    lean_t, full_t = prompt(False), prompt(True)
    cut = lambda p: [x for x in p.splitlines() if "CONTEXT BUDGET" in x or "SIZE THE WORK" in x or "Read files in parts" in x
                     or "PLAN LINE" in x]
    check("same budget lines with the turtle (lean)", cut(lean) == cut(lean_t) and cut(lean), (cut(lean), cut(lean_t)))
    check("same budget lines with the turtle (full)", cut(full) == cut(full_t) and cut(full), (cut(full), cut(full_t)))
    oj.write_text(json.dumps(o))

    print("session runner: warn, end between steps, continue")
    hb = root / "walls"
    mk = cb.session_marks(bud, 4000)       # the fake agent's first request: 4000 in (its 10 out do not count)
    check("marks count from the session's own start (60% / 80% of the room left)",
          mk["wrap_at"] == int(4000 + (bud["budget"] - 4000) * 0.6) and mk["end_at"] < bud["compact_at"], mk)
    big = cb.session_marks(bud, int(bud["budget"] * 0.75))
    check("a start that takes 70% of the budget or more: too small, not split", big["too_small"], big)
    agent = W / "agent.py"
    agent.write_text(
        "import json,sys,time\nlog=sys.argv[1]\n"
        "def st(n):\n  open(log,'a').write(json.dumps({'type':'step_finish','part':{'type':'step-finish',"
        "'tokens':{'input':n,'output':10}}})+'\\n')\n"
        f"st(4000); time.sleep(1.5); st({mk['wrap_at'] + 5}); time.sleep(3); st({mk['end_at'] + 5})\n"
        "time.sleep(60)\n")
    stub = W / "bin"
    stub.mkdir()
    (stub / "opencode").write_text(f"#!/bin/sh\necho started >> {W}/continued.txt\n")
    (stub / "opencode").chmod(0o755)

    def run(mode: str | None, chain: str = "") -> tuple[int, float, dict]:
        oj.write_text(json.dumps(dict(o, run_mode=mode) if mode else o))
        log = root / "logs" / f"root-test-{mode}.jsonl"
        log.parent.mkdir(exist_ok=True)
        log.write_text("")
        e = {**env, "ORGANISM_ROOT": str(root), "ORGANISM_MEMBER": "root", "ORGANISM_PULSE_SEC": "1",
             "OPENCODE_BIN": str(stub / "opencode"), "PATH": f"{stub}:{env['PATH']}"}
        if chain:
            e["ORGANISM_CONTEXT_CHAIN"] = chain
        t0 = time.time()
        rc = subprocess.run([sys.executable, "-B", str(KIT / "core" / "water" / "run_session.py"), "root", "open", "-",
                             str(log), "--", sys.executable, str(agent), str(log)], env=e, timeout=90).returncode
        u = [json.loads(x) for x in (root / "logs" / "usage.jsonl").read_text().splitlines()][-1]
        return rc, time.time() - t0, u

    rc, secs, u = run(None)
    urg = list((hb / "consumed").glob("*withdrawn_URGENT_root.json"))
    # the HANDOFF path is absolute (0.1.8, bench v4)
    check("URGENT wrap-up signal sent at wrap_at (withdrawn unread at exit)",
          bool(urg) and f"Write {root / '.swarms'}/HANDOFF.md" in urg[-1].read_text(), [p.name for p in hb.rglob("*URGENT*")])
    check("ended between steps at end_at (not after the agent's 60 s)", secs < 30, secs)
    check("exit record: outcome context_budget + peak/budget", u["outcome"]["kind"] == "context_budget"
          and u["context"]["ended"] and u["context"]["peak"] >= mk["end_at"] and u["context"]["first"] == 4000, u)
    for _ in range(60):
        if (W / "continued.txt").exists():
            break
        time.sleep(0.5)
    check("without the turtle: the next session of the member starts from its handoff",
          (W / "continued.txt").exists(), (root / "logs" / "context_continue.log").read_text()
          if (root / "logs" / "context_continue.log").exists() else "no log")
    last = [json.loads(x) for x in (root / "logs" / "water_audit.jsonl").read_text().splitlines()]
    check("continuation runs through organism water (same path as wake)", any(x.get("event") in ("started", "launched")
          or "pid" in x for x in last[-3:]), last[-3:])
    check("the runner's unread wrap-up signal is withdrawn at exit (the next session does not start by winding down)",
          not (hb / "URGENT_root.json").exists(), [x.name for x in hb.iterdir()])
    (W / "continued.txt").unlink(missing_ok=True)
    time.sleep(2)

    rc, secs, u = run("turtle")
    time.sleep(3)
    check("with the turtle: same end and outcome", u["outcome"]["kind"] == "context_budget" and secs < 30, u)
    check("with the turtle: the runner leaves the next session to the turtle", not (W / "continued.txt").exists())

    rc, secs, u = run(None, chain="8")
    time.sleep(3)
    check("after 8 continuations: not continued, plain next step", not (W / "continued.txt").exists()
          and "8 continuations" in u["outcome"]["next"], u["outcome"])
    oj.write_text(json.dumps(o))


    print("review fixes")
    # B1: a member the owner stopped is not continued
    agent2 = W / "agent2.py"
    agent2.write_text(
        "import json,sys,time\nlog=sys.argv[1]\n"
        "def st(n):\n  open(log,'a').write(json.dumps({'type':'step_finish','part':{'type':'step-finish',"
        "'tokens':{'input':n,'output':10}}})+'\\n')\n"
        f"st(4000); time.sleep(1.5); st({mk['wrap_at'] + 5}); time.sleep(6)\n")     # obeys the wind-down: exit 0
    oj.write_text(json.dumps(o))
    log = root / "logs" / "root-test-stop.jsonl"
    log.write_text("")
    e = {**env, "ORGANISM_ROOT": str(root), "ORGANISM_MEMBER": "root", "ORGANISM_PULSE_SEC": "1",
         "OPENCODE_BIN": str(stub / "opencode"), "PATH": f"{stub}:{env['PATH']}"}
    (W / "continued.txt").unlink(missing_ok=True)
    pr = subprocess.Popen([sys.executable, "-B", str(KIT / "core" / "water" / "run_session.py"), "root", "open", "-",
                           str(log), "--", sys.executable, str(agent2), str(log)], env=e)
    time.sleep(4)
    # what core/registry/stop.py writes before its wind-down (a runner started by hand is not registered for stop)
    sm = root / ".organism" / "run" / "stopped" / "root"
    sm.parent.mkdir(parents=True, exist_ok=True)
    sm.write_text(json.dumps({"t": time.time(), "by": "owner", "pids": [pr.pid]}) + "\n")
    pr.wait(timeout=60)
    time.sleep(3)
    u = [json.loads(x) for x in (root / "logs" / "usage.jsonl").read_text().splitlines()][-1]
    check("stop.py writes the stop marker before its wind-down", '"stopped" / member' in
          (KIT / "core" / "registry" / "stop.py").read_text())
    check("B1: a stopped member is not reclassified or continued", u["outcome"]["kind"] != "context_budget"
          and not (W / "continued.txt").exists(), (u["outcome"], (W / "continued.txt").exists(),
          (root / "logs" / "context_continue.log").read_text()[-600:]
          if (root / "logs" / "context_continue.log").exists() else ""))

    # M1/M2: Claude stream-json - one message on several lines, subagent lines, end only after the tool result
    agent3 = W / "agent3.py"
    big = mk["end_at"] + 50
    agent3.write_text(
        "import json,sys,time\nlog=sys.argv[1]\n"
        "def w(o):\n  open(log,'a').write(json.dumps(o)+'\\n')\n"
        "def a(i,n,kind):\n  w({'type':'assistant','message':{'id':i,'content':[{'type':kind}],"
        "'usage':{'input_tokens':5,'cache_read_input_tokens':n,'output_tokens':10}}})\n"
        "a('m1',4000,'text'); time.sleep(1.2)\n"
        f"w({{'type':'assistant','parent_tool_use_id':'x','message':{{'id':'s1','usage':{{'input_tokens':{big * 3}}}}}}}); time.sleep(1.5)\n"
        "open(sys.argv[2],'w').write('sub-ok')\n"
        f"a('m2',{big},'thinking'); time.sleep(1.2); a('m2',{big},'tool_use'); time.sleep(3)\n"
        "open(sys.argv[2],'w').write('tool-ran')\n"
        "w({'type':'user','message':{'content':[{'type':'tool_result'}]}}); time.sleep(30)\n")
    flag = W / "flag.txt"
    log = root / "logs" / "root-test-claude.jsonl"
    log.write_text("")
    t0 = time.time()
    subprocess.run([sys.executable, "-B", str(KIT / "core" / "water" / "run_session.py"), "root", "claude", "-",
                    str(log), "--", sys.executable, str(agent3), str(log), str(flag)], env={**e,
                    "ORGANISM_CONTEXT_WINDOW": str(16384)}, timeout=90)
    u = [json.loads(x) for x in (root / "logs" / "usage.jsonl").read_text().splitlines()][-1]
    check("M1: Claude: ended only after the tool result, not in the middle of the message",
          flag.read_text() == "tool-ran" and u["context"]["ended"] and time.time() - t0 < 40, (flag.read_text(), u))
    check("M2: a subagent's context is not the session's", u["context"]["peak"] < big * 2, u["context"])
    check("M6: the session's start is its first request (input side only)", u["context"]["first"] == 4005,
          u["context"])
    time.sleep(3)
    (W / "continued.txt").unlink(missing_ok=True)

    # minor 3: a signal waiting for the member is never overwritten
    pend = {"type": "URGENT", "target": "root", "message": "owner's own signal", "_hmac": "x"}
    (hb / "URGENT_root.json").write_text(json.dumps(pend))
    rc, secs, u = run(None)
    check("a pending URGENT is not overwritten by the wrap-up signal",
          json.loads((hb / "URGENT_root.json").read_text()).get("message") == "owner's own signal")
    (hb / "URGENT_root.json").unlink()
    time.sleep(3)
    (W / "continued.txt").unlink(missing_ok=True)

    # minor 4: hand values
    check("128K / 131,072 read as tokens", cb.tokens_value("128K") == 131072 and cb.tokens_value("131,072") == 131072
          and cb.tokens_value("1000") is None)
    check("buffer 10 read as 10%", cb.buffer(root, {"ORGANISM_CONTEXT_BUFFER": "10"}) == 0.10)
    b = cb.budget(root, "open", {"ORGANISM_CONTEXT_WINDOW": "1M"})
    check("a hand window above what the engine holds is not used", b["window"] == 16384 and b["source"] == "engine", b)
    check("codex is told the budget but is not metered", not cb.budget(root, "codex")["metered"])
    check("a Claude [1m] model has a 1M window", cb.window(root, "claude", {}, "claude-opus-5-5[1m]")["tokens"]
          == 1_000_000)
    # re-check N1: a tool the agent started in its own session (as OpenCode and Claude Code do) is ended with it
    agent4 = W / "agent4.py"
    late = W / "late.txt"
    agent4.write_text(
        "import json,os,subprocess,sys,time\nlog=sys.argv[1]\n"
        "def st(n):\n  open(log,'a').write(json.dumps({'type':'step_finish','part':{'type':'step-finish',"
        "'tokens':{'input':n,'output':10}}})+'\\n')\n"
        f"subprocess.Popen([sys.executable,'-c','import time; time.sleep(8); open(\\'{late}\\',\\'w\\').write(\\'late\\')'],"
        "start_new_session=True)\n"
        f"st(4000); time.sleep(1.5); st({mk['end_at'] + 5}); time.sleep(30)\n")
    log = root / "logs" / "root-test-tool.jsonl"
    log.write_text("")
    subprocess.run([sys.executable, "-B", str(KIT / "core" / "water" / "run_session.py"), "root", "open", "-",
                    str(log), "--", sys.executable, str(agent4), str(log)], env=e, timeout=90)
    time.sleep(10)
    if sys.platform.startswith("linux"):
        check("N1: a tool in its own session is ended with the session (Linux subreaper)", not late.exists())
    time.sleep(3)
    (W / "continued.txt").unlink(missing_ok=True)

    # re-check N2: a Claude message with two tools ends only after both results
    agent5 = W / "agent5.py"
    flag5 = W / "flag5.txt"
    agent5.write_text(
        "import json,sys,time\nlog=sys.argv[1]\n"
        "def w(o):\n  open(log,'a').write(json.dumps(o)+'\\n')\n"
        "def a(i,n,c):\n  w({'type':'assistant','message':{'id':i,'content':[c],"
        "'usage':{'input_tokens':5,'cache_read_input_tokens':n,'output_tokens':10}}})\n"
        "def r(tid):\n  w({'type':'user','message':{'content':[{'type':'tool_result','tool_use_id':tid}]}})\n"
        "a('m1',4000,{'type':'text'}); time.sleep(1.2)\n"
        f"a('m2',{big},{{'type':'tool_use','id':'t1'}}); a('m2',{big},{{'type':'tool_use','id':'t2'}}); time.sleep(1.2)\n"
        "r('t1'); time.sleep(2.5); open(sys.argv[2],'w').write('second-ran'); r('t2'); time.sleep(30)\n")
    log = root / "logs" / "root-test-claude2.jsonl"
    log.write_text("")
    subprocess.run([sys.executable, "-B", str(KIT / "core" / "water" / "run_session.py"), "root", "claude", "-",
                    str(log), "--", sys.executable, str(agent5), str(log), str(flag5)],
                   env={**e, "ORGANISM_CONTEXT_WINDOW": "16384"}, timeout=90)
    u = [json.loads(x) for x in (root / "logs" / "usage.jsonl").read_text().splitlines()][-1]
    check("N2: two tools in one message: ended after both results", flag5.exists() and u["context"]["ended"],
          (flag5.exists(), u.get("context")))
    time.sleep(3)
    (W / "continued.txt").unlink(missing_ok=True)
    check("N3: a bad hand window is ignored, not a crash", cb.tokens_value(",") is None and cb.tokens_value("_") is None)
    check("N4: buffer 1 = 1%", cb.buffer(root, {"ORGANISM_CONTEXT_BUFFER": "1"}) == 0.01)

    # the split instruction's speciate line: several globs in one --owns are several globs
    r = subprocess.run([*organism_cmd.organism(KIT), "speciate", "subroot", "part-a", "--parent", "root", "--binder",
                        "Builds part A.", "--owns", "games/a/**,outputs/a-qa/**"], capture_output=True, text=True,
                       env={**env, "ORGANISM_ROOT": str(root)}, cwd=root)
    reg = json.loads((root / ".organism" / "registry.json").read_text())
    owns = next((m["owns"] for m in reg["members"] if m["id"] == "part-a"), None)
    check("speciate: --owns 'a/**,b/**' is two globs", owns == ["games/a/**", "outputs/a-qa/**"], (owns, r.stderr[-300:]))
    oj.write_text(json.dumps(o))
    srv.shutdown()
    print(f"\n{N - len(FAILS)}/{N} passed" + (f"; FAILED: {FAILS}" if FAILS else ""))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
