#!/usr/bin/env python3
# test-timeout: 1500
"""0.2.4-test.7 (owner 2026-12-29: One for Mac "Research all" keeps Turtle working through every record, in the
background, below the person's own requests). Turtle's side of ONE_JOBS v0.4 (agreed with one-core 2026-12-29):
  B3 a background One job runs in a session of its own (never with the person's requests or another job), one at a
     time, and only while none of the person's own requests is open; a job that already had a session goes on first;
  B4 a background job's deadline counts from its first session's start, not the queue, and not the time it waits
     between sessions behind the person's work; a never-started one may wait up to 24 h;
  B5 no notification per background job: Results show only the latest one, marked quiet;
  cancel (One's Pause/Stop, contract 1.3.14) ends a running background job's session, never the person's work.
Units on the scheduler + a real turtle loop with stub agent sessions. Hermetic: temp organism + state; KEEP_TMP=1."""
from __future__ import annotations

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
os.environ["TZ"] = os.environ.get("ONE_JOBS_TZ", "Australia/Sydney")
time.tzset()
sys.path[:0] = [str(KIT / "core" / "runtime"), str(KIT / "core" / "turtle"), str(KIT / "lib"),
                str(KIT / "core" / "registry"), str(KIT / "core" / "pillars"), str(KIT / "core" / "model"),
                str(KIT / "core" / "browser_own"), str(KIT / "core" / "one")]
ORG = KIT / "bin" / "organism"
STUBS = KIT / "tests" / "runtime" / "stub_bin"
TMP = Path(tempfile.mkdtemp(prefix="seedling-researchall-test.")).resolve()
os.environ["XDG_STATE_HOME"] = str(TMP / "state")
os.environ["ORGANISM_MACHINE_DIR"] = str(TMP / "machine")
os.environ["SEEDLING_DATA_HOME"] = str(TMP / "data")
BASE_ENV = {k: v for k, v in os.environ.items() if not k.startswith(("ORGANISM_", "STUB_", "TURTLE_"))
            and k not in ("WATERING_DOMAIN", "ANTHROPIC_API_KEY", "CLAUDE_BIN", "CODEX_BIN", "GEMINI_API_KEY",
                          "NOTIFY_SOCKET")}
BASE_ENV["PATH"] = f"{STUBS}:{KIT / 'bin'}:{os.environ['PATH']}"
BASE_ENV.update(ORGANISM_MIN_FREE_MB="1", ORGANISM_TURTLE_SCOPE="0", ORGANISM_PULSE_SEC="1",
                ORGANISM_STOP_GRACE_SEC="2", XDG_STATE_HOME=str(TMP / "state"),
                ORGANISM_TURTLE_HARNESS_NAMES="=stub_agent", ORGANISM_TURTLE_TEST="1",
                ORGANISM_MACHINE_DIR=str(TMP / "machine"), SEEDLING_DATA_HOME=str(TMP / "data"))
os.environ["ORGANISM_TURTLE_HARNESS_NAMES"] = "=stub_agent"
os.environ["ORGANISM_TURTLE_TEST"] = "1"
import organism_common as _oc  # noqa: E402
for _k in ("ORGANISM_TURN", *getattr(_oc, "SESSION_MARKERS", ())):
    os.environ.pop(_k, None)
(TMP / "machine").mkdir(parents=True, exist_ok=True)
(TMP / "machine" / "machine.json").write_text('{"slot_scope": "organism"}\n')
PASS = FAIL = 0


def ok(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name}", flush=True)
    else:
        FAIL += 1
        print(f"  FAIL {name} {str(extra)[:900]}", flush=True)


def wait(cond, secs=60):
    end = time.time() + secs
    while time.time() < end:
        try:
            if cond():
                return True
        except (ValueError, KeyError, IndexError, OSError, TypeError):
            pass
        time.sleep(0.3)
    return False


class Org:
    def __init__(self, name):
        self.root = TMP / name
        self.ctl = TMP / f"{name}-ctl"
        self.ctl.mkdir()
        self.env = dict(BASE_ENV, STUB_CTL_DIR=str(self.ctl))
        self.run("init", str(self.root), "--name", name, "--binder", "Test organism.")
        self.env["ORGANISM_ROOT"] = str(self.root)
        self.run("turtle", "on")
        for k, v in dict(idle_max_sec=1, watch_sec=0.5, stall_minutes=5, orphan_grace_sec=20,
                         max_turns_per_hour=10000, root_cadence="needed").items():
            self.run("turtle", "set", k, str(v))
        self.loop = None

    def run(self, *a, check=True):
        r = subprocess.run([str(ORG), *a], capture_output=True, text=True, env=self.env, cwd=str(self.root)
                           if self.root.exists() else str(TMP), timeout=180, stdin=subprocess.DEVNULL)
        if check and r.returncode != 0:
            raise RuntimeError(f"organism {' '.join(a)} -> {r.returncode}: {r.stdout}{r.stderr}")
        return r

    def stub(self, member, **kv):
        (self.ctl / member).write_text("".join(f"{k}={json.dumps(str(v))}\n" for k, v in kv.items()))

    def start_loop(self):
        self.loop = subprocess.Popen([str(ORG), "turtle", "run"], env=self.env, cwd=str(self.root),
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
        return sorted(out.values(), key=lambda t: t.get("started_at") or "")

    def app(self):
        return json.loads(self.run("turtle", "app-state").stdout)


SCHEMA = {"type": "object", "properties": {"fields": {"type": "object", "additionalProperties": {"type": "string"}},
                                           "sources": {"type": "array", "items": {"type": "string"}}},
          "required": ["fields", "sources"]}


def bg_body(run: str, rec: str, name: str) -> dict:
    """What One sends for one record of a Research all run (one-core 21:45Z / ONE_JOBS v0.4 B2)."""
    return {"kind": "task", "feature": "crm.research", "title": f"Research {name}", "priority": "background",
            "instruction": "Find this contact's title, phone and timezone.", "needs": {"web": True, "one": {"read": False}},
            "context": [{"name": "record.json", "text": json.dumps({"name": name, "company": "Acme Ltd"})}],
            "output": {"format": "json", "schema": SCHEMA, "max_chars": 2400},
            "idempotency_key": f"one:core.enrichment:r:bulk:{run}:{rec}:1", "deadline_s": 10800}


# ------------------------------------------------------------------ 1: the scheduler (no sessions)
def scheduler_units(o: Org) -> None:
    import one_jobs as J
    import sense
    import turtle as T
    print("1. scheduler: background jobs alone, after the person's own requests")
    cfg, stats = T.cfg_of(o.root), {}
    a, _ = J.submit(o.root, "one-outside", bg_body("run1", "r1", "Ann Lee"))
    time.sleep(1.1)
    b, _ = J.submit(o.root, "one-outside", bg_body("run2", "r9", "Bob Roe"))
    J.tick(o.root, T.enqueue, None)
    a, b = J.load(o.root, a["id"]), J.load(o.root, b["id"])
    qa = T.rj(sense.owner_requests_dir(o.root) / a["req"], {})
    ok("a background job's request: private queue, marked background, not urgent",
       qa.get("one_priority") == "background" and qa.get("urgency") is None and qa.get("by") == "owner", qa)
    own = T.enqueue(o.root, "root", "owner_input", task="write a note", why="write a note", by="owner",
                    urgency="critical")
    q = T.queue(o.root, cfg, stats)
    refs = [r for c in q["ready"] for r in c["refs"]]
    ok("while the person's request is open: no background job is offered",
       refs == ["owner-requests/" + own.name] and all("background" not in c["kinds"] for c in q["ready"]), q["ready"])
    nowj, _ = J.submit(o.root, "one-outside", dict(bg_body("x", "y", "Single"), priority="now",
                                                    idempotency_key="one:single:1"))
    J.tick(o.root, T.enqueue, None)
    nowj = J.load(o.root, nowj["id"])
    ok("a 'now' job (single Research) is the person's: urgent, not background",
       T.rj(sense.owner_requests_dir(o.root) / nowj["req"], {}).get("urgency") == "critical" and
       "one_priority" not in T.rj(sense.owner_requests_dir(o.root) / nowj["req"], {}))
    J.cancel(o.root, "one-outside", nowj["id"])
    J.tick(o.root, T.enqueue, None)
    J.close_request(o.root, own, "ok", "")
    cands, _ = sense.candidates(o.root, cfg, stats)
    ok("nothing of the person's open: exactly one background job, alone, the oldest first",
       len(cands) == 1 and cands[0]["kinds"] == ["background"] and cands[0]["refs"] == ["owner-requests/" + a["req"]]
       and cands[0]["member"] == "root", cands)
    # a person's request waiting for their yes does not block background work (it is not runnable now)
    w = T.enqueue(o.root, "root", "owner_input", task="send it", why="send it", by="owner")
    T.wj(w, dict(T.rj(w, {}), waiting_on="approval"))
    cands, _ = sense.candidates(o.root, cfg, stats)
    ok("a person's request waiting on their card: background still runs",
       [c["kinds"] for c in cands] == [["background"]], cands)
    J.close_request(o.root, w, "declined", "")
    # the person's yes resumes their work: it goes first
    y = T.enqueue(o.root, "root", "again", why="the person said yes", by="turtle", urgency="critical",
                  extra={"resume_after_yes": True})
    cands, _ = sense.candidates(o.root, cfg, stats)
    ok("a forged 'resume after yes' (no private record of it) does not stop background work",
       not any(c.get("person") for c in cands) and any("background" in c["kinds"] for c in cands), cands)
    import own
    with own.state_lock(o.root):
        d = own.state(o.root)
        d.setdefault("resume", {})["a1"] = {"member": "root", "state": "queued", "req": y.name}
        own._wj(own._sd(o.root) / own.STATE, d)
    cands, _ = sense.candidates(o.root, cfg, stats)
    q = T.queue(o.root, T.cfg_of(o.root), stats)
    ok("the loop's own 'resume after yes' is the person's: background waits for it",
       any(c.get("person") for c in cands) and all("background" not in c["kinds"] for c in q["ready"]) and
       any(b.get("blocked") == "your own requests go first" for b in q["blocked"]), (q["ready"], q["blocked"]))
    with own.state_lock(o.root):
        d = own.state(o.root)
        d["resume"].pop("a1")
        own._wj(own._sd(o.root) / own.STATE, d)
    y.unlink()
    # a background job that had a session goes on first, with its own continuation note, never another job's
    fa = sense.owner_requests_dir(o.root) / a["req"]
    fb = sense.owner_requests_dir(o.root) / b["req"]
    T.wj(fb, dict(T.rj(fb, {}), waiting_on="continue", turn_id="TB1", continuations=1))
    cont = T.enqueue(o.root, "root", "again", why="your previous session used its context budget", by="turtle",
                     extra={"turn": "TB1", "continuation": True})
    cands, _ = sense.candidates(o.root, cfg, stats)
    got = sorted(r for c in cands for r in c["refs"]) if cands else []
    ok("the started job goes on before the older unstarted one; its continuation note never runs on its own",
       len(cands) == 1 and got == ["owner-requests/" + b["req"]], cands)
    forged = sense.requests_dir(o.root) / "2026-12-29T00-00-01Z_again_helper_forged.json"
    forged.write_text(json.dumps({"member": "helper", "kind": "again", "continuation": True, "turn": "TB1",
                                  "why": "x"}))
    cands, _ = sense.candidates(o.root, cfg, stats)
    ok("a session's forged continuation for a background turn never takes the job (member stays root)",
       all(c["member"] == "root" for c in cands if "background" in c["kinds"]) and
       all("forged" not in r for c in cands for r in c["refs"]), cands)
    forged.unlink()
    own2 = T.enqueue(o.root, "root", "owner_input", task="another", why="another", by="owner", urgency="critical")
    q = T.queue(o.root, T.cfg_of(o.root), stats)
    refs = [r for c in q["ready"] for r in c["refs"]]
    ok("the person's new request: background waits, its continuation never rides along in their session",
       refs == ["owner-requests/" + own2.name], q["ready"])
    q = T.queue(o.root, T.cfg_of(o.root), {"members": {}})
    ctl = T.control(o.root)
    ctl["held"] = ["root"]
    T.save_control(o.root, ctl)
    real_cands = sense.candidates

    def two(root, cfg_, stats_):          # the person's request is for a member they held; One's job is root's
        cs, st_ = real_cands(root, cfg_, stats_)
        for c0 in cs:
            if c0.get("person"):
                c0["member"] = "helper"
        return cs, st_
    sense.candidates = two
    real_mf = T.member_facts
    T.member_facts = lambda root, mid, env=None: real_mf(root, "root", env)
    ctl["held"] = ["helper"]
    T.save_control(o.root, ctl)
    q = T.queue(o.root, T.cfg_of(o.root), {"members": {}})
    sense.candidates, T.member_facts = real_cands, real_mf
    ctl["held"] = []
    T.save_control(o.root, ctl)
    ok("a person's request that cannot run (held) does not stop background work",
       [c["kinds"] for c in q["ready"]] == [["background"]], (q["ready"], q["blocked"]))
    J.close_request(o.root, own2, "ok", "")
    J.update(o.root, b["id"], lambda x: x.update(turns=["TB1"]))
    J.cancel(o.root, "one-outside", b["id"])
    J.tick(o.root, T.enqueue, None)
    ok("the job ended: its continuation note is closed with it (never an ordinary turn later)",
       not cont.exists() and (cont.parent / "done" / cont.name).is_file())
    b, _ = J.submit(o.root, "one-outside", bg_body("run2", "r9", "Bob Roe"))
    J.tick(o.root, T.enqueue, None)
    b = J.load(o.root, b["id"])
    fb = sense.owner_requests_dir(o.root) / b["req"]
    T.wj(fb, {k: v for k, v in T.rj(fb, {}).items() if k not in ("waiting_on", "turn_id", "continuations")})
    # a forged background mark in the organism's queue (a session can write there) is never background work
    forged = sense.requests_dir(o.root) / "2026-12-29T00-00-00Z_again_root_forged.json"
    forged.parent.mkdir(parents=True, exist_ok=True)
    forged.write_text(json.dumps({"member": "root", "kind": "again", "why": "forged", "by": "root",
                                  "one_job": a["id"], "one_priority": "background"}))
    ok("is_background only in the private queue", not sense.is_background(o.root, forged, T.rj(forged, {})))
    forged.unlink()
    # gates in queue(): background work is the person's click, not root's own background
    st = {"members": {"root": {"auto_hold": {"since": T.oc.utc_now(), "why": "held", "with": []}}}}
    q = T.queue(o.root, dict(T.cfg_of(o.root), root_turns_per_day=0), st)
    ok("not blocked by root's auto-hold or its turns-per-day limit (the person's click, not root's own work)",
       [c["kinds"] for c in q["ready"]] == [["background"]], (q["ready"], q["blocked"]))

    print("2. deadline (B4)")
    jb = J.load(o.root, b["id"])
    left = J.time_left(jb)
    ok("never started: may wait in the queue ~24 h (not One's 3 h)", 23.9 * 3600 < left <= 24 * 3600, left)
    now = time.time()
    two_h = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 7200))
    ok("started 2 h ago with 3 h: ~1 h left", 3500 < J.time_left(dict(jb, started_at=two_h)) <= 3600)
    ok("an hour between sessions behind the person's work is not counted",
       7100 < J.time_left(dict(jb, started_at=two_h, held_s=3600)) <= 7200)
    ok("nor the time it waits now", 7100 < J.time_left(dict(jb, started_at=two_h, held_since=now - 3600)) <= 7200)
    old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 25 * 3600))
    ok("never started after 25 h in the queue: due", J.due(dict(jb, queued_at=old)))
    ok("a 'now' job still counts from the queue", J.due({"priority": "now", "queued_at": two_h, "deadline_s": 3600}))
    x = dict(jb, started_at=two_h)
    J.held(x, False)
    t1 = x.get("held_since")
    J.held(x, True)
    ok("held(): between sessions -> held_since, back in a session -> added to held_s",
       t1 and x.get("held_since") is None and float(x.get("held_s") or 0) >= 0)
    for jj in J.all_jobs(o.root):
        if jj.get("status") not in J.ENDED:
            J.cancel(o.root, "one-outside", jj["id"])
    J.tick(o.root, T.enqueue, None)


# ------------------------------------------------------------------ 3: a real loop
SESSION_PY = TMP / "session.py"
SESSION_PY.write_text(f"""
import json, os, subprocess, time
from pathlib import Path
root = Path(os.environ["ORGANISM_ROOT"])
trace = Path({str(TMP)!r}) / "sessions.jsonl"
jobs = [p.parent for p in (root / ".swarms" / "one_jobs").glob("*/job.json")] if (root / ".swarms" / "one_jobs").is_dir() else []
names = []
for d in jobs:
    if (d / "answer.json").exists():
        continue
    rec = json.loads((d / "context" / "record.json").read_text())
    names.append(rec["name"])
    (d / "answer.json").write_text(json.dumps({{"title": "Owner", "timezone": "Europe/London",
                                               "sources": ["https://acme.example/" + rec["name"].split()[0].lower()]}}))
    subprocess.run(["organism", "job", "result", d.name.split(".")[0], "--json", str(d / "answer.json")],
                   capture_output=True, text=True)
if not names:
    (root / "notes.txt").open("a").write("a note\\n")
with trace.open("a") as f:
    f.write(json.dumps({{"t": time.time(), "jobs": names}}) + "\\n")
""")


def sessions() -> list[dict]:
    p = TMP / "sessions.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def real_loop(o: Org) -> None:
    import one_jobs as J
    import turtle as T
    print("3. a real loop: Research all of 3 records, the person's task in between, Stop")
    o.stub("root", STUB_PY=str(SESSION_PY), STUB_NOOP="1", STUB_SLEEP="4", STUB_RESULT_TEXT="Handed back.")
    ids = []
    for i, n in enumerate(("Ann Lee", "Bob Roe", "Cy Poe")):
        j, _ = J.submit(o.root, "one-outside", bg_body("runA", f"r{i}", n))
        ids.append(j["id"])
        time.sleep(1.1)
    o.start_loop()
    ok("the first background session started", wait(lambda: any(J.load(o.root, i).get("started_at") for i in ids), 90))
    own = T.enqueue(o.root, "root", "owner_input", task="write a note", why="write a note", by="owner",
                    urgency="critical")
    T.wj(own, dict(T.rj(own, {})))
    ok("the person's task finished", wait(lambda: (own.parent / "done" / own.name).is_file(), 120))
    ok("all three records done", wait(lambda: all(J.load(o.root, i)["status"] == "done" for i in ids), 240),
       [J.load(o.root, i)["status"] for i in ids])
    ss = sessions()
    ok("every session served one record or the person's task, never both or two records",
       all(len(s["jobs"]) <= 1 for s in ss) and sorted(n for s in ss for n in s["jobs"]) ==
       ["Ann Lee", "Bob Roe", "Cy Poe"], ss)
    first_bg = next((k for k, s in enumerate(ss) if s["jobs"]), None)
    person = next((k for k, s in enumerate(ss) if not s["jobs"]), None)
    ok("the person's task ran right after the background session running when they asked (not after all three)",
       first_bg is not None and person is not None and person == first_bg + 1, ss)
    again, created = J.submit(o.root, "one-outside", bg_body("runA", "r0", "Ann Lee"))
    ok("One restarted: the same key re-attaches to the finished job (B6)", not created and again["id"] == ids[0]
       and again["status"] == "done")
    res = [J.public(J.load(o.root, i))["result"]["json"]["fields"]["title"] for i in ids]
    ok("each record's result is its own", res == ["Owner"] * 3 and
       J.public(J.load(o.root, ids[1]))["result"]["json"]["sources"] == ["https://acme.example/bob"])
    tt = [t for t in o.turns() if "background" in (t.get("kinds") or [])]
    ok("three background turns, each with exactly one request", len(tt) == 3 and all(len(t.get("refs") or []) == 1
                                                                                      for t in tt), tt)
    app = o.app()
    rs = app.get("results") or []
    quiet = [r for r in rs if r.get("quiet")]
    ok("Results: only the latest background job, marked quiet (no notification each)", len(quiet) == 1 and
       quiet[0]["turn_id"] == tt[-1]["turn_id"], [(r.get("title"), r.get("quiet")) for r in rs])
    ok("the person's own task is in Results, not quiet", any(not r.get("quiet") and "note" in str(r.get("asked") or
                                                                                                   r.get("title"))
                                                             for r in rs), [(r.get("title"), r.get("asked")) for r in rs])
    st = json.loads((T.sdir(o.root) / "stats.json").read_text())
    ok("background sessions never hold Turtle (no-progress streak 0)",
       not (st.get("members", {}).get("root") or {}).get("auto_hold"), st.get("members", {}).get("root"))

    print("3b. Stop in One while a background session runs: that session ends, the job is cancelled")
    o.stub("root", STUB_PY=str(SESSION_PY), STUB_NOOP="1", STUB_SLEEP="60", STUB_RESULT_TEXT="Handed back.")
    j, _ = J.submit(o.root, "one-outside", bg_body("runB", "r1", "Di Moe"))
    ok("its session started", wait(lambda: J.load(o.root, j["id"]).get("started_at"), 90))
    nbg = lambda: [t for t in o.turns() if "background" in (t.get("kinds") or [])]      # noqa: E731
    n0 = len(nbg())
    t0 = time.time()
    J.cancel(o.root, "one-outside", j["id"])
    J.kick_loop(o.root)
    ok("Turtle tells that session to stop within seconds (its 60 s stub ends when signalled)",
       wait(lambda: (T.cur_of(o.root) or {}).get("stop_reason") == "stopped by you", 25) and time.time() - t0 < 25,
       (time.time() - t0, T.cur_of(o.root)))
    ok("the session ended, as stopped", wait(lambda: len(nbg()) == n0 + 1, 90) and
       nbg()[-1].get("stop_reason") == "stopped by you", nbg()[-1:])
    ok("the job stays cancelled", J.load(o.root, j["id"])["status"] == "cancelled")
    o.stop_loop()


RSESSION_PY = TMP / "rsession.py"
RSESSION_PY.write_text(f"""
import json, os, subprocess, time
from pathlib import Path
root = Path(os.environ["ORGANISM_ROOT"])
mode = (Path({str(TMP)!r}) / "rmode.txt").read_text().strip()
d = [p.parent for p in (root / ".swarms" / "one_jobs").glob("*/job.json")][-1]
rj = d / "context" / "research.json"
r = json.loads(rj.read_text()) if rj.exists() else None
(Path({str(TMP)!r}) / "rsession.json").write_text(json.dumps({{"had_research": bool(r), "site": (r or {{}}).get("site")}}))
if mode == "title":
    (d / "answer.json").write_text(json.dumps({{"fields": {{"title": "Owner"}}, "sources": ["https://x.example/p"]}}))
    subprocess.run(["organism", "job", "result", d.name.split(".")[0], "--json", str(d / "answer.json")],
                   capture_output=True, text=True)
""")


def research_e2e(o: Org) -> None:
    import one_jobs as J
    sys.path.insert(0, str(KIT / "tests" / "runtime"))
    import test_research_playbook_024 as P
    print("4. Research through the loop: Turtle reads the company's site first, the session builds on it")
    rp = TMP / "replay.json"
    rp.write_text(json.dumps(P.replay()))
    o.env.update(RESEARCH_REPLAY=str(rp), RESEARCH_NO_DNS="1", RESEARCH_NO_SEARCH="1")
    o.stub("root", STUB_PY=str(RSESSION_PY), STUB_NOOP="1", STUB_RESULT_TEXT="Handed back.")
    (TMP / "rmode.txt").write_text("title")
    body = {"kind": "task", "feature": "crm.research", "title": "Research Tomas Reyne", "priority": "now",
            "instruction": "Find public facts about the person in contact-details.json.",
            "needs": {"web": True, "one": {"read": False}},
            "context": [{"name": "contact-details.json", "text": json.dumps({"name": "Tomas Reyne",
                                                                            "company": "Bluefinch Roofing",
                                                                            "website": P.B})}],
            "output": {"format": "json", "schema": SCHEMA, "max_chars": 4000}, "idempotency_key": "one:r:1"}
    j, _ = J.submit(o.root, "one-outside", body)
    o.start_loop()
    ok("the Research job is done", wait(lambda: J.load(o.root, j["id"])["status"] == "done", 150),
       J.load(o.root, j["id"]))
    ss = json.loads((TMP / "rsession.json").read_text())
    ok("the session started with research.json (the site already read)", ss["had_research"] and ss["site"] == P.B, ss)
    g = J.public(J.load(o.root, j["id"]))
    fl = g["result"]["json"]["fields"]
    ok("its own title stays; the facts it left out are added from the site",
       fl.get("title") == "Owner" and fl.get("company_website") == P.B and fl.get("linkedin", "").endswith(
           "tomas-reyne-4410a") and fl.get("email_likely") == "tomas.reyne@bluefinch-roofing.example"
       and "email" not in fl, fl)
    ok("sources: its own first, then the site's pages", g["result"]["json"]["sources"][0] == "https://x.example/p" and
       any(P.B in x for x in g["result"]["json"]["sources"]), g["result"]["json"]["sources"])
    ok("the result's text is the trail (what each page gave)", "What Turtle read" in (g["result"].get("text") or "")
       and "our-team" in g["result"]["text"], g["result"].get("text"))
    st = json.loads(o.run("turtle", "story", J.load(o.root, j["id"])["turns"][-1], "--json", check=False).stdout
                    or "{}")
    ok("What happened says facts were added from the company's pages", "from the company's own pages" in
       json.dumps(st), st.get("why"))
    print("4b. the session hands back nothing: the site's facts alone, said plainly")
    (TMP / "rmode.txt").write_text("nothing")
    j2, _ = J.submit(o.root, "one-outside", dict(body, idempotency_key="one:r:2"))
    J.kick_loop(o.root)
    ok("done with what Turtle read", wait(lambda: J.load(o.root, j2["id"])["status"] in ("done", "failed"), 150) and
       J.load(o.root, j2["id"])["status"] == "done", J.load(o.root, j2["id"]))
    g2 = J.public(J.load(o.root, j2["id"]))
    ok("company site + LinkedIn + likely email, no title invented", (g2.get("result") or {}).get("json", {}).get(
        "fields", {}).get("company_website") == P.B and "title" in g2["result"]["json"]["fields"]
       and g2["result"]["json"]["fields"]["title"].startswith("Founder"), g2)
    ok("the job notes it was only Turtle's reading", "handed back nothing usable" in
       str(J.load(o.root, j2["id"]).get("research_added")))
    print("4c. web pages switched off in Settings: Turtle reads nothing itself")
    o.stop_loop()
    o.run("turtle", "allow", "web_fetch", "off", check=False)
    import access
    import slot as slotmod
    if access.caps_on(slotmod.state_dir(o.root)).get("web_fetch"):
        access.set_cap(slotmod.state_dir(o.root), "web_fetch", False)
    j3, _ = J.submit(o.root, "one-outside", dict(body, idempotency_key="one:r:3"))
    import turtle as T
    J.tick(o.root, T.enqueue, None)
    time.sleep(1)
    ok("no research.json for it", not (J.jdir(o.root, j3["id"]) / "research.json").exists())
    J.cancel(o.root, "one-outside", j3["id"])
    J.tick(o.root, T.enqueue, None)


PSESSION_PY = TMP / "psession.py"
PSESSION_PY.write_text(f"""
import json, os, subprocess
from pathlib import Path
root = Path(os.environ["ORGANISM_ROOT"])
d = [p.parent for p in (root / ".swarms" / "one_jobs").glob("*/job.json")
     if json.loads(p.read_text()).get("feature") == "crm.find_prospects"][-1]
req = json.loads((d / "context" / "prospect-request.json").read_text())
B = B_SITE_VALUE
page = {{"prospects": [
  {{"name": "Mara Quill", "title": "Operations Director", "company": "Bluefinch Roofing", "company_website": B,
    "email": "mara.quill@bluefinch-roofing.example", "sources": [B + "/our-team"]}},
  {{"name": "Dee Park", "company_website": "https://quietharbor-dental.example", "sources": ["https://x.example/l"]}},
  {{"name": "Lu Fen", "company_website": "https://" + req["skip_websites"][0], "sources": ["https://x.example/l"]}}],
  "dropped": [], "cursor": "next"}}
(d / "answer.json").write_text(json.dumps(page))
subprocess.run(["organism", "job", "result", d.name.split(".")[0], "--json", str(d / "answer.json")],
               capture_output=True, text=True)
""")


def prospects_e2e(o: Org) -> None:
    import one_jobs as J
    sys.path.insert(0, str(KIT / "tests" / "runtime"))
    import test_prospects_024 as PT
    print("5. Find prospects through the loop: Turtle checks every prospect before One sees it")
    import access
    import slot as slotmod
    access.set_cap(slotmod.state_dir(o.root), "web_fetch", True)      # (4c switched it off)
    rp = TMP / "replay_p.json"
    rp.write_text(json.dumps(PT.replay()))
    o.env.update(RESEARCH_REPLAY=str(rp), RESEARCH_NO_DNS="1", RESEARCH_NO_SEARCH="1")
    PSESSION_PY.write_text(PSESSION_PY.read_text().replace("B_SITE_VALUE", repr(PT.B)))
    o.stub("root", STUB_PY=str(PSESSION_PY), STUB_NOOP="1", STUB_RESULT_TEXT="Handed back.")
    req = {"looking_for": {"who": "roofing companies", "role": "director"}, "how_many_more": 10, "cursor": None,
           "skip_websites": ["known.example"]}
    schema = {"type": "object", "properties": {"prospects": {"type": "array"}, "dropped": {"type": "array"},
                                               "cursor": {"type": ["string", "null"]}}, "required": ["prospects"]}
    body = {"kind": "task", "feature": "crm.find_prospects", "title": "Find prospects", "priority": "background",
            "instruction": "Find public business contacts that match prospect-request.json.",
            "needs": {"web": True, "one": {"read": False}},
            "context": [{"name": "prospect-request.json", "text": json.dumps(req)}],
            "output": {"format": "json", "schema": schema, "max_chars": 16000}, "idempotency_key": "one:p:1"}
    j, _ = J.submit(o.root, "one-outside", body)
    o.start_loop()
    ok("the page is done after Turtle's check", wait(lambda: J.load(o.root, j["id"])["status"] in ("done", "failed"),
                                                     150) and J.load(o.root, j["id"])["status"] == "done",
       J.load(o.root, j["id"]))
    g = J.public(J.load(o.root, j["id"]))
    js = g["result"]["json"]
    ok("only the real, new business is kept", [p["name"] for p in js["prospects"]] == ["Mara Quill"], js)
    why = {d["name"]: d["reason"] for d in js["dropped"]}
    ok("the others dropped with why", "parked" in why.get("Dee Park", "") and "already in your CRM" in why.get("Lu Fen",
                                                                                                          ""), why)
    ok("cursor passed on; the summary is the result's text", js["cursor"] == "next" and "kept" in (g["result"]["text"]
                                                                                                  or ""), g["result"])
    o.stop_loop()


def main() -> int:
    try:
        scheduler_units(Org("bgunits"))
        o = Org("bgloop")
        try:
            real_loop(o)
            o.stop_loop()
            research_e2e(o)
            o.stop_loop()
            prospects_e2e(o)
        finally:
            o.stop_loop()
            try:
                import runtime as _rt
                pid = _rt.server_pid(o.root)
                if pid and pid > 0:
                    os.kill(pid, signal.SIGTERM)
            except Exception:      # noqa: BLE001
                pass
    finally:
        if not os.environ.get("KEEP_TMP"):
            shutil.rmtree(TMP, ignore_errors=True)
        else:
            print("kept", TMP)
    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
