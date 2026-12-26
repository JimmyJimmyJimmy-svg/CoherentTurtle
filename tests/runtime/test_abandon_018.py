#!/usr/bin/env python3
# test-timeout: 900
"""Abandon Task (owner 2026-12-23, 0.1.8-test.7): "turtle is trying to go back and finish old tasks even when I asked it
not to ... I should have an abandon task feature that ensures turtle doesn't try to resume it".

A real turtle loop with stub agent CLIs: a task with an open plan (planner's queued next step), a continuation, a step
queued for another member, a member wall, a handoff and an open loop is abandoned; the loop is restarted twice and runs
other sessions: nothing of the abandoned task runs again (no turn is given any of it; no prompt names it). resume-task
brings it back. Also: a task abandoned while it runs stops and leaves nothing behind; a turn you Stop is not resumed by
a recovery turn; "stop working on X" in plain words finds X. Hermetic: temp organism + state; KEEP_TMP=1 keeps it."""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "core" / "turtle"), str(KIT / "lib"), str(KIT / "core" / "registry"),
                str(KIT / "core" / "pillars"), str(KIT / "core" / "model")]
ORG = organism_cmd.organism(KIT)
STUBS = KIT / "tests" / "runtime" / "stub_bin"
TMP = Path(tempfile.mkdtemp(prefix="seedling-abandon-test."))
os.environ["XDG_STATE_HOME"] = str(TMP / "state")
os.environ["ORGANISM_MACHINE_DIR"] = str(TMP / "machine")
PASS = FAIL = 0
BASE_ENV = {k: v for k, v in os.environ.items() if not k.startswith(("ORGANISM_", "STUB_", "TURTLE_"))
            and k not in ("WATERING_DOMAIN", "ANTHROPIC_API_KEY", "CLAUDE_BIN", "CODEX_BIN", "GEMINI_API_KEY",
                          "NOTIFY_SOCKET")}
BASE_ENV["PATH"] = f"{STUBS}:{KIT / 'bin'}:{os.environ['PATH']}"
BASE_ENV.update(ORGANISM_MIN_FREE_MB="1", ORGANISM_TURTLE_SCOPE="0", ORGANISM_PULSE_SEC="1",
                ORGANISM_STOP_GRACE_SEC="2", XDG_STATE_HOME=str(TMP / "state"),
                ORGANISM_TURTLE_HARNESS_NAMES="=stub_agent", ORGANISM_TURTLE_TEST="1",
                ORGANISM_MACHINE_DIR=str(TMP / "machine"))
os.environ["ORGANISM_TURTLE_HARNESS_NAMES"] = "=stub_agent"
os.environ["ORGANISM_TURTLE_TEST"] = "1"
# one session per organism here, never per machine: another organism's turn on this machine (a benchmark, the owner's
# own turtle) must neither block this test nor be touched by it
(TMP / "machine").mkdir(parents=True, exist_ok=True)
(TMP / "machine" / "machine.json").write_text('{"slot_scope": "organism"}\n')

import abandon  # noqa: E402


def ok(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {str(extra)[:700]}")


class Org:
    def __init__(self, name):
        self.root = TMP / name
        self.ctl = TMP / f"{name}-ctl"
        self.ctl.mkdir()
        self.argv = TMP / f"{name}-argv"
        self.argv.mkdir()
        self.env = dict(BASE_ENV, STUB_CTL_DIR=str(self.ctl))
        self.run("init", str(self.root), "--name", name, "--binder", "Test organism.", cwd=TMP)
        self.env["ORGANISM_ROOT"] = str(self.root)
        for kind, n, parent in (("steward", "ops", None), ("subroot", "sub-billing", "steward-ops")):
            self.run("speciate", kind, n, "--binder", f"{n} works.", *(["--parent", parent] if parent else []))
        self.run("turtle", "on")
        for k, v in dict(idle_max_sec=1, watch_sec=0.5, stall_minutes=5, orphan_grace_sec=20,
                         max_turns_per_hour=10000, root_cadence="needed").items():
            self.run("turtle", "set", k, str(v))
        self.loop = None

    def run(self, *a, env=None, cwd=None, check=True):
        r = subprocess.run([*ORG, *a], capture_output=True, text=True, env=env or self.env,
                           cwd=str(cwd or self.root), timeout=180, stdin=subprocess.DEVNULL)
        if check and r.returncode != 0:
            raise RuntimeError(f"organism {' '.join(a)} -> {r.returncode}: {r.stdout}{r.stderr}")
        return r

    def stub(self, member, **kv):
        kv.setdefault("STUB_ARGV_LOG", str(self.argv / f"{member}.log"))
        (self.ctl / member).write_text("".join(f"{k}={json.dumps(str(v))}\n" for k, v in kv.items()))

    def start_loop(self):
        self.loop = subprocess.Popen([*ORG, "turtle", "run"], env=self.env, cwd=str(self.root),
                                     stdout=open(TMP / f"{self.root.name}-loop.log", "a"), stderr=subprocess.STDOUT,
                                     start_new_session=True)

    def stop_loop(self):
        if self.loop and self.loop.poll() is None:
            self.loop.send_signal(signal.SIGTERM)
            try:
                self.loop.wait(60)
            except subprocess.TimeoutExpired:
                os.killpg(self.loop.pid, signal.SIGKILL)

    def turns(self):
        p = self.root / "logs" / "turns.jsonl"
        out = {}
        for line in (p.read_text().splitlines() if p.exists() else []):
            t = json.loads(line)
            out[t["turn_id"]] = t
        return list(out.values())

    def wait(self, cond, secs=60):
        end = time.time() + secs
        while time.time() < end:
            try:
                if cond():
                    return True
            except (ValueError, KeyError, IndexError, OSError):
                pass
            time.sleep(0.3)
        return False

    def loop_state(self):
        try:
            return json.loads((self.root / ".organism/turtle/status.json").read_text())
        except (OSError, ValueError):
            return {}

    def resting(self):
        s = self.loop_state()
        return s.get("status") in ("resting", "idle", "waiting") and not s.get("member")

    def app(self):
        return json.loads(self.run("turtle", "app-state").stdout)

    def row(self, rid):
        return next((r for r in self.app().get("requests") or [] if r.get("id") == rid), {})

    def ask(self, text):
        self.run("turtle", "urgent", text)
        d = Path(os.environ["XDG_STATE_HOME"]) / "organism"
        fs = sorted(d.glob("*/turtle/requests/*.json"), key=lambda f: f.stat().st_mtime)
        return next(f.stem for f in reversed(fs) if text in f.read_text())

    def argv_text(self, member):
        p = self.argv / f"{member}.log"
        return p.read_text() if p.exists() else ""

    def sdir(self):
        return next((Path(os.environ["XDG_STATE_HOME"]) / "organism").glob("*/turtle"))


def main() -> int:
    o = Org("ab")
    import plan_gate
    import reg
    root_dir = reg.member_dir(o.root, reg.must_get(reg.load(o.root), "root"))
    ho_text = TMP / "snake_handoff.md"
    ho_text.write_text("## Next\n- finish the SNAKEGAME levels 2 and 3\n")

    print("abandon: a task with a continuation, a queued step, a plan, a handoff and an open loop")
    o.stub("root", STUB_AGAIN="continue the SNAKEGAME", STUB_WATER="sub-billing", STUB_HANDOFF=str(ho_text))
    o.stub("sub-billing", STUB_ACK="1")
    rid = o.ask("Build the SNAKEGAME with levels")
    ok("match: 'stop working on the snake game' finds it before it ran",
       (json.loads(o.run("turtle", "match-abandon", "stop working on the snakegame").stdout).get("match") or {})
       .get("id") == rid)
    o.start_loop()
    ok("its first turn ran", o.wait(lambda: any(rid in json.dumps(t.get("refs")) for t in o.turns()), 60),
       o.turns())
    o.stop_loop()
    t1 = next(t for t in o.turns() if rid in json.dumps(t.get("refs")))
    rq = o.root / ".organism/turtle/requests"
    opened = [json.loads(f.read_text()) for f in rq.glob("*.json")]
    ok("the turn queued a continuation and a step for sub-billing (both carry its turn)",
       any(q.get("kind") == "again" for q in opened) and any(q.get("member") == "sub-billing" for q in opened)
       and all(t1["turn_id"] in (q.get("turn"), q.get("from_turn")) for q in opened), opened)
    # what a later session would read and resume from (written by that turn): an open loop, a plan with a queued step
    sj = root_dir / ".swarms" / "state.json"
    s = json.loads(sj.read_text()) if sj.exists() else {}
    s["active_loops"] = [{"id": "snakegame-levels", "deadline": "2026-01-01T00:00:00Z"}]
    sj.write_text(json.dumps(s))
    plan_text = ("## Plan\nShared core: snake/API.md\n- lv: owns snake/levels.js; the SNAKEGAME levels; check true\n"
                 "- ui: owns snake/ui.js; the SNAKEGAME page; check true\n")
    pl = plan_gate.parse(plan_text)
    plan_gate.save(o.root, "root", {"status": "parts", "applied_at": t1["ended_at"], "hash": pl["hash"],
                                    "pending": "continue the SNAKEGAME plan",
                                    "parts": [{"name": "lv", "member": "lv", "status": "open"},
                                              {"name": "ui", "member": "ui", "status": "open"}]})
    # a step the plan queues from the planner's session (plan_gate runs `organism` without ORGANISM_TURN): it still
    # carries that turn
    o.run("turtle", "enqueue", "sub-billing", "--task-file", str(ho_text),
          env=dict(o.env, ORGANISM_FROM_TURN=f"x/{t1['turn_id']}"))
    import image as imagemod
    imagemod.jobs_dir(o.root).mkdir(parents=True, exist_ok=True)
    pic = imagemod.jobs_dir(o.root) / "2026-12-23T00-00-00Z_abc123.json"
    imagemod.save_job(pic, {"id": pic.stem, "status": "PENDING", "member": "root", "model": "m", "prompt": "SNAKEGAME",
                            "for_requests": [], "turn": t1["turn_id"], "created_at": t1["ended_at"], "attempts": 0})
    st = json.loads((o.sdir() / "stats.json").read_text())
    st["members"]["root"]["needs_recovery"] = True          # as after a crash in the middle of it
    (o.sdir() / "stats.json").write_text(json.dumps(st))
    o.run("wall", "write", "--from", "root", "--to", "sub-billing", "--type", "DIRECTIVE", "--message",
          "SNAKEGAME levels", "--cite", "F-CT-7: t", "--anti-binder", "a", "--why-rejected", "b", "--resurrection", "c",
          env=dict(o.env, ORGANISM_TURN=f"x/{t1['turn_id']}", ORGANISM_MEMBER="root"))
    w = [json.loads(f.read_text()) for f in (o.root / "walls" / "root-to-sub-billing").glob("*.json")]
    ok("a wall written inside a turn records that turn", any((x.get("history") or [{}])[0].get("turn") == t1["turn_id"]
                                                             for x in w), w)

    r = o.run("turtle", "abandon", rid, "--reason", "not needed any more", "--json")
    out = json.loads(r.stdout)
    ok("abandon closed the continuation and the queued step", len(out["closed"]) >= 2 and not list(rq.glob("*.json")),
       out)
    ok("the picture its turn asked for is cancelled", json.loads(pic.read_text())["status"] == "FAILED", out)
    ok("the step its plan queued is closed too", not any("sub-billing" in f.name for f in rq.glob("*.json")))
    ok("the same plan left in HANDOFF.md is never applied again", plan_gate._own_plan(
        o.root, "root", plan_text, "ok", {}, os.getpid()).get("action") == "none"
       and (plan_gate.load(o.root, "root") or {}).get("status") == "abandoned")
    ok("abandon dropped the plan and its queued next step", out["plans"] == ["root"]
       and (plan_gate.load(o.root, "root") or {}).get("status") == "abandoned"
       and "pending" not in (plan_gate.load(o.root, "root") or {}), plan_gate.load(o.root, "root"))
    ok("abandon set aside the handoff and the open loop", not (root_dir / ".swarms/HANDOFF.md").exists()
       and json.loads(sj.read_text()).get("active_loops") == [], out)
    ok("no recovery turn is owed for it",
       not json.loads((o.sdir() / "stats.json").read_text())["members"]["root"].get("needs_recovery"))
    ok("the feed shows it abandoned, with the reason", o.row(rid).get("state") == "abandoned"
       and "not needed" in (o.row(rid).get("reason") or ""), o.row(rid))
    r2 = o.run("turtle", "urgent", "x", env=dict(o.env, ORGANISM_TURN="x/t"), check=False)
    r3 = subprocess.run([*ORG, "turtle", "resume-task", rid], capture_output=True, text=True, timeout=60,
                        env=dict(o.env, ORGANISM_TURN="x/t", ORGANISM_MEMBER="root"), cwd=str(o.root))
    ok("only the owner can resume it (refused inside a task)", r3.returncode != 0 and r2.returncode != 0, r3.stdout + r3.stderr)

    print("abandon: restart the app twice, run other sessions: nothing of it resumes")
    for f in o.argv.glob("*.log"):
        f.unlink()
    o.stub("root", STUB_ACK="1")
    n0 = len(o.turns())
    for i in range(2):                 # two app restarts, other work each time
        o.start_loop()
        other = o.ask(f"Write a haiku about tea number {i}")
        ok(f"run {i + 1}: the other task ran", o.wait(lambda: o.row(other).get("state") == "done", 90), o.row(other))
        o.wait(o.resting, 30)
        time.sleep(4)                  # a few idle ticks: anything owed would start now
        o.stop_loop()
    later = o.turns()[n0:]
    ok("no turn after the abandon was given any of it",
       not any(set(t.get("refs") or []) & set(abandon.load(o.root)["tasks"][rid]["refs"]) for t in later), later)
    t1_walls = {str(f.relative_to(o.root)) for f in (o.root / "walls").glob("*/*.json")
                if ((json.loads(f.read_text()).get("history") or [{}])[0]).get("turn") == t1["turn_id"]}
    ok("its queued step and its wall were never given to sub-billing (the seed walls still run)",
       t1_walls and not any(set(t.get("refs") or []) & t1_walls for t in later)
       and not any("SNAKEGAME" in json.dumps(t.get("refs")) for t in later), (t1_walls, later))
    ok("no recovery or loop-due turn for its member (root)", not any(
        {"recover", "loop_due"} & set(t.get("kinds") or []) for t in later if t.get("member") == "root"),
       [(t["member"], t.get("kinds")) for t in later])
    ok("no later prompt names it", "SNAKEGAME" not in o.argv_text("root") + o.argv_text("sub-billing"))
    ok("the plan's queued step was never taken", (plan_gate.load(o.root, "root") or {}).get("status") == "abandoned")

    print("resume-task: brings it back")
    out = json.loads(o.run("turtle", "resume-task", rid, "--json").stdout)
    ok("resume reopened its steps and restored the handoff and loop", len(out["reopened"]) >= 2
       and (root_dir / ".swarms/HANDOFF.md").exists()
       and json.loads(sj.read_text()).get("active_loops"), out)
    ok("the feed no longer shows it abandoned", o.row(rid).get("state") != "abandoned", o.row(rid))
    o.start_loop()
    ok("it runs again", o.wait(lambda: "SNAKEGAME" in o.argv_text("root") + o.argv_text("sub-billing"), 90))
    o.wait(o.resting, 60)
    o.stop_loop()

    print("abandon while it runs: it stops, nothing of it continues")
    o.stub("root", STUB_SLEEP="90", STUB_AGAIN="continue the KITEPLAN")
    rid2 = o.ask("Draw the KITEPLAN")
    o.start_loop()
    ok("it is running", o.wait(lambda: o.row(rid2).get("state") == "working" and "KITEPLAN" in o.argv_text("root"),
                               60), o.row(rid2))
    t0 = time.time()
    out = json.loads(o.run("turtle", "abandon", rid2, "--json").stdout)
    o.stub("root", STUB_ACK="1")
    ok("abandon stopped the running turn", bool(out["stopped"]), out)
    ok("the turn ended soon", o.wait(lambda: any(t.get("outcome") == "stopped" and rid2 in json.dumps(t.get("refs"))
                                                 for t in o.turns()), 30), o.loop_state())
    ok("well before the session's own end", time.time() - t0 < 40, round(time.time() - t0))
    time.sleep(5)
    rq_open = [json.loads(f.read_text()) for f in rq.glob("*.json")]
    ok("no continuation of it is open", not any("KITEPLAN" in json.dumps(q) for q in rq_open), rq_open)
    st = json.loads((o.sdir() / "stats.json").read_text())
    ok("no recovery owed", not st["members"]["root"].get("needs_recovery"), st["members"]["root"])
    ok("no later turn of it", not any(set(t.get("refs") or []) & {f"owner-requests/{rid2}.json"}
                                      for t in o.turns() if (abandon._ts(t.get("started_at")) or 0) > t0))
    ok("feed: abandoned", o.row(rid2).get("state") == "abandoned", o.row(rid2))
    o.stop_loop()

    print("a turn you Stop is not resumed by a recovery turn")
    o.stub("root", STUB_SLEEP="30")
    rid3 = o.ask("Count the MOONROCKS")
    o.start_loop()
    ok("running", o.wait(lambda: o.row(rid3).get("state") == "working" and "MOONROCKS" in o.argv_text("root"), 60))
    o.run("turtle", "stop-turn")
    o.stub("root", STUB_ACK="1")
    ok("stopped", o.wait(lambda: o.row(rid3).get("state") == "stopped", 60), o.row(rid3))
    n1 = len(o.turns())
    time.sleep(6)
    ok("no recovery turn after your Stop", len(o.turns()) == n1 and not json.loads(
        (o.sdir() / "stats.json").read_text())["members"]["root"].get("needs_recovery"),
       [(t["member"], t.get("kinds")) for t in o.turns()[n1:]])
    o.stop_loop()

    print("plain words: 'stop working on X' finds X only when it is clear")
    rows = [{"id": "a", "asked": "Build the snake game with levels", "state": "working"},
            {"id": "b", "asked": "Write a haiku about tea", "state": "waiting"},
            {"id": "c", "asked": "Plan the garden beds", "state": "done"}]
    ok("'stop working on the snake game' -> a", (abandon.match(rows, "stop working on the snake game")["match"] or {})
       .get("id") == "a")
    ok("'don't finish the haiku' -> b", (abandon.match(rows, "Don't finish the haiku.")["match"] or {}).get("id") == "b")
    ok("'never mind that' -> the task working now", (abandon.match(rows, "never mind that")["match"] or {}).get("id") == "a")
    ok("a finished task is never matched", abandon.match(rows, "stop the garden beds")["match"] is None)
    ok("a normal task is not a stop", abandon.match(rows, "build a snake game for kids")["phrase"] is False)
    ok("an unclear stop matches nothing", abandon.match(rows, "stop working on the report")["match"] is None)

    print(f"test_abandon_018: {PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        if not os.environ.get("KEEP_TMP"):
            shutil.rmtree(TMP, ignore_errors=True)
        else:
            print(f"kept {TMP}")
    sys.exit(rc)
