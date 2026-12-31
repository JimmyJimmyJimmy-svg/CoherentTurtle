#!/usr/bin/env python3
# test-timeout: 1500
"""0.2.5-test.1 bug 1 (owner 2026-12-30): "If a research task or a bulk task fails, turtle runs around for 20m
confused, checking folders that were cleared out, grepping, etc. and basically fails to finish the task anyways."

The owner's 0.2.4 run (logs ~/turtle-logs5, read in /tmp only; replayed here with stub sessions, no model): Research all
of 3 records. Record 1's session was stopped (0.2.4: the Mac ran short of memory) -> its job failed AND a generic
"Picking up where the last session stopped" session ran 23 min (context full, 50 steps) with no job in hand, then a
"continue" session 6 min: 30 min, nothing handed back.

Now:
  - a session stopped for a reason that is not the job's: NO recovery/continue session; the job is tried once more,
    and that try gets everything handed in (earlier-tries.json: why the last try ended, its draft answer, the pages it
    opened; the prompt says try 2 and forbids searching the disk) -> it finishes;
  - a session that looks through the disk instead of doing the job is stopped within seconds of the flail limit; the
    record fails with why in plain words; the bulk goes on with the next record;
  - the whole replay ends (finished or failed cleanly) in a few minutes; Turtle's main worker is never held.
Plus units: retry_ok on the owner's exact end, flail() on the steps of a wandering session, step_kind, job_prompt.
Hermetic: temp organism + state; KEEP_TMP=1 keeps it."""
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
TMP = Path(tempfile.mkdtemp(prefix="seedling-recovery025-test.")).resolve()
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
                ORGANISM_MACHINE_DIR=str(TMP / "machine"), SEEDLING_DATA_HOME=str(TMP / "data"),
                ORGANISM_RESEARCH="0",
                RESEARCH_REPLAY=str(TMP / "pages.json"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_person_research_025 as TP     # noqa: E402  (its invented business site, replayed)
(TMP / "pages.json").write_text(json.dumps(TP.biz_pages()))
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
          "required": ["fields"]}
RECORDS = (("Arun Mehta", "Bytecraft Software Solutions"), ("Olga P.", "Right Away Development"),
           ("Lena Ortiz", "Northwind Signs", TP.B))


def bg_body(run: str, rec: str, name: str, company: str, website: str = "") -> dict:
    return {"kind": "task", "feature": "crm.research", "title": "Research", "priority": "background",
            "instruction": "Find public facts about the person in contact-details.json.",
            "needs": {"web": True, "one": {"read": False}},
            "context": [{"name": "contact-details.json", "text": json.dumps({"name": name, "company": company,
                                                                        **({"website": website} if website else {})})}],
            "output": {"format": "json", "schema": SCHEMA, "max_chars": 6000},
            "idempotency_key": f"one:core.enrichment:r:bulk:{run}:{rec}:0", "deadline_s": 10800}


SESSION_PY = TMP / "session.py"
SESSION_PY.write_text(f"""
import json, os, signal, subprocess, sys, time
from pathlib import Path
root = Path(os.environ["ORGANISM_ROOT"])
trace = Path({str(TMP)!r}) / "sessions.jsonl"
d = [p.parent for p in (root / ".swarms" / "one_jobs").glob("*/job.json")][-1]
rec = json.loads((d / "context" / "contact-details.json").read_text())
et = d / "context" / "earlier-tries.json"
earlier = json.loads(et.read_text()) if et.exists() else None
argv = open(os.environ["STUB_ARGV_LOG"]).read() if os.environ.get("STUB_ARGV_LOG") else ""
def step(tool, inp):
    print(json.dumps({{"type": "tool_use", "timestamp": int(time.time() * 1000),
                      "part": {{"type": "tool", "tool": tool, "state": {{"status": "completed", "input": inp}}}}}}),
          flush=True)
with trace.open("a") as f:
    f.write(json.dumps({{"t": time.time(), "name": rec["name"], "earlier": earlier}}) + "\\n")
jid = d.name.split(".")[0]
if rec["name"] == "Arun Mehta" and not earlier:
    # try 1: reads two pages, writes a draft, then the session is killed (the owner's memory stop)
    step("webfetch", {{"url": "https://bytecraftsoftwaresolutions.example/about"}})
    step("bash", {{"command": "python3 own.py read https://bytecraft.example/team"}})
    (d / "answer.json").write_text(json.dumps({{"fields": {{"title": "Owner"}},
                                               "sources": ["https://bytecraft.example/team"]}}))
    time.sleep(1)
    os.kill(os.getppid(), signal.SIGKILL)
    time.sleep(30)
    sys.exit(1)
if rec["name"] == "Olga P.":
    # wanders: looks through the disk for its work, never the web (the 0.2.4 recovery session's 23 minutes)
    cmds = ["ls -la ~/Turtle", "grep -r Olga ~/Turtle/.swarms", "cat ~/Turtle/.swarms/HANDOFF.md",
            "find ~/Turtle -name 'research*.json'", "ls ~/Turtle/.swarms/one_jobs", "cat ~/Turtle/.swarms/state.json",
            "grep -rl contact-details ~/Turtle", "ls -R ~/Turtle/walls", "head ~/Turtle/walls/state.json",
            "find / -name job.json", "ls ~/Turtle/.organism", "cat ~/Turtle/CANON.md"]
    for i in range(200):
        step("bash", {{"command": cmds[i % len(cmds)]}})
        time.sleep(2)
    sys.exit(0)
fields = {{"title": "Creative Director" if rec["name"].startswith("Kevin") else "Owner",
           "linkedin": "https://www.linkedin.com/in/" + rec["name"].split()[0].lower() + "-example"}}
if earlier:
    fields.update((earlier["tries"][-1].get("draft_answer") or {{}}).get("fields") or {{}})
    fields["location"] = "Ahmedabad, Gujarat, India"
step("webfetch", {{"url": "https://example.org/" + rec["name"].split()[0].lower()}})
if rec.get("website"):
    # 0.2.5: the job prompt's FIRST step for a person (the product command, replayed pages)
    step("bash", {{"command": "organism research person --job " + jid}})
    # replayed pages only: a session's environment does not carry the test's ORGANISM_TURTLE_TEST, so it is set here
    # (never the real web from a test)
    pr = subprocess.run(["organism", "research", "person", "--job", jid], capture_output=True, text=True,
                        env=dict(os.environ, ORGANISM_TURTLE_TEST="1", RESEARCH_REPLAY={str(TMP / "pages.json")!r}))
    with trace.open("a") as f:
        f.write(json.dumps({{"t": time.time(), "name": rec["name"], "person_cli": pr.stdout[-2000:],
                            "rc": pr.returncode, "err": pr.stderr[-800:]}}) + "\\n")
    fields = {{"title": "Founder"}}
(d / "answer.json").write_text(json.dumps({{"fields": fields, "sources": ["https://example.org/x"]}}))
subprocess.run(["organism", "job", "result", jid, "--json", str(d / "answer.json")], capture_output=True, text=True)
""")


def sessions() -> list[dict]:
    p = TMP / "sessions.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def units() -> None:
    import one_jobs as J
    print("1. units")
    j = {"id": "a" * 16, "sessions": 1, "queued_at": J.now_iso(), "started_at": J.now_iso(), "deadline_s": 10800,
         "output": {"format": "json", "schema": SCHEMA}}
    owner_lw = {"reason": "This Mac ran short of memory (the Mac swapped 1680 MB to disk under memory pressure)",
                "stop": "this Mac ran short of memory (the Mac swapped 1680 MB to disk under memory pressure)"}
    ok("the owner's end (memory stop) is retried", J.retry_ok(j, owner_lw, {"outcome": "stopped"}, None))
    ok("not after the one retry", not J.retry_ok(dict(j, retries=1, sessions=2), owner_lw, {"outcome": "stopped"}, None))
    ok("not when stopped by the person", not J.retry_ok(j, {"stop": "stopped by you"}, {"outcome": "stopped"}, None))
    ok("not for wandering", not J.retry_ok(dict(j, flail=True), owner_lw, {"outcome": "stopped"}, None))
    ok("not when it changed something in One", not J.retry_ok(j, owner_lw, {"outcome": "stopped", "changed": 1}, None))
    ok("not a session that ended by itself without a result", not J.retry_ok(j, {}, {"outcome": "ok"}, None))
    t0 = time.time() - 400
    wander = [{"tool": "bash", "input": {"command": c}, "at": t0 + i} for i, c in enumerate(
        ["ls -la ~/Turtle", "grep -r Arun ~/Turtle", "cat ~/Turtle/.swarms/HANDOFF.md", "find ~ -name job.json",
         "ls ~/Turtle/.swarms/one_jobs", "cat ~/Turtle/.swarms/state.json", "ls ~/Turtle/walls",
         "head -50 ~/Turtle/walls/state.json"])]
    why = J.flail(wander, "abcabcabcabcabca.0123456789ab", t0)
    ok("8 disk-looking steps in a row: stopped, why in plain words", why and "looking through files" in why, why)
    ok("3 of them and 5 min without a job step: stopped", J.flail(wander[:3], "f", t0 - 400, now=time.time()))
    work = [{"tool": "read", "input": {"filePath": "/Users/x/Turtle/.swarms/one_jobs/F.0123/context/research.json"}},
            {"tool": "webfetch", "input": {"url": "https://acme.example/about"}},
            {"tool": "bash", "input": {"command": "organism research person --job " + "a" * 16}},
            {"tool": "bash", "input": {"command": "python3 own.py read https://www.bing.com/search?q=x"}},
            {"tool": "write", "input": {"filePath": "/Users/x/Turtle/.swarms/one_jobs/F.0123/answer.json"}}] * 4
    ok("a working session is never stopped", J.flail(work, "F.0123", time.time() - 60) is None)
    ok("step kinds", [J.step_kind(s, "F.0123") for s in work[:5]] == ["job"] * 5 and
       J.step_kind({"tool": "read", "input": {"filePath": "/Users/x/Turtle/.swarms/HANDOFF.md"}}, "F.0123") == "look" and
       J.step_kind({"tool": "bash", "input": {"command": "ls -la ~ && grep -r x ."}}, "F") == "look" and
       J.step_kind({"tool": "todowrite", "input": {}}, "F") == "")
    import support
    ro = TMP / "ro-home"
    (ro / "Downloads").mkdir(parents=True)
    (ro / "state").mkdir()
    os.chmod(ro / "Downloads", 0o500)       # macOS said no to the app's helper writing in Downloads (EPERM)
    try:
        r = support.bundle(ro, ro / "state", ro / "Downloads", fallback_dir=ro / "Support logs")
    finally:
        os.chmod(ro / "Downloads", 0o700)
    ok("Save logs for support: Downloads refused -> saved in Turtle's folder, the answer says where and why",
       r.get("ok") and Path(r["path"]).parent == ro / "Support logs" and Path(r["path"]).is_file() and
       "could not be written" in r.get("note", "") and not list((ro / "Downloads").iterdir()), r)
    ok("pages opened, from steps", J.opened_pages(work[:5]) == ["https://acme.example/about",
                                                              "https://www.bing.com/search?q=x"], J.opened_pages(work))
    ok("never an API call or an address with a key", J.opened_pages([
        {"tool": "bash", "input": {"command": "curl https://api.example/v1/x"}},
        {"tool": "webfetch", "input": {"url": "https://a.example/p?api_key=s3cret"}},
        {"tool": "bash", "input": {"command": "python3 own.py read 'https://a.example/x?token=abc'"}}]) == [])


def replay(o) -> None:
    import one_jobs as J
    import turtle as T
    print("2. the owner's run, replayed: Research all of 3 records")
    o.stub("root", STUB_PY=str(SESSION_PY), STUB_NOOP="1", STUB_RESULT_TEXT="Handed back.",
           STUB_ARGV_LOG=str(TMP / "argv.txt"))
    ids = []
    for i, (n, c, *w) in enumerate(RECORDS):
        j, _ = J.submit(o.root, "one-outside", bg_body("bulk1", f"r{i}", n, c, *w))
        ids.append(j["id"])
        time.sleep(1.1)
    t0 = time.time()
    o.start_loop()
    ended = wait(lambda: all(J.load(o.root, i)["status"] in J.ENDED for i in ids), 420)
    took = time.time() - t0
    st = [J.load(o.root, i) for i in ids]
    ok("every record finished or failed cleanly", ended, [(x["status"], x.get("progress")) for x in st])
    ok(f"in a few minutes (took {took:.0f} s)", took < 300, took)
    ok("record 1 (stopped mid-job): done on its second try", st[0]["status"] == "done" and int(st[0].get("sessions") or 0)
       == 2 and int(st[0].get("retries") or 0) == 1, {k: st[0].get(k) for k in ("status", "sessions", "retries", "error")})
    ss = sessions()
    r1 = [s for s in ss if s["name"] == "Arun Mehta"]
    e = (r1[-1].get("earlier") or {}).get("tries") if len(r1) == 2 else None
    ok("its second try got the earlier try handed in: why it ended, its draft, the pages it opened",
       e and e[-1].get("draft_answer", {}).get("fields", {}).get("title") == "Owner" and e[-1].get("ended") and
       "https://bytecraftsoftwaresolutions.example/about" in e[-1].get("pages_opened", []) and
       "https://bytecraft.example/team" in e[-1].get("pages_opened", []), e)
    res = J.public(J.load(o.root, ids[0]))
    f = ((res.get("result") or {}).get("json") or {}).get("fields") or {}
    ok("the result keeps the first try's finding and adds the second's", f.get("title") == "Owner" and
       f.get("location") == "Ahmedabad, Gujarat, India", f)
    srcs = [s.get("url") for s in (res.get("result") or {}).get("sources") or []]
    ok("job-level sources = the pages the sessions opened (written by Turtle, not the model)",
       "https://bytecraft.example/team" in srcs and "https://example.org/arun" in srcs and
       "https://example.org/x" not in srcs, srcs)
    argv = (TMP / "argv.txt").read_text() if (TMP / "argv.txt").exists() else ""
    ok("record 2 (wandering): failed with why in plain words", st[1]["status"] == "failed" and
       "looking through files" in str((st[1].get("error") or {}).get("message")), st[1].get("error"))
    ok("and it was not retried", int(st[1].get("sessions") or 0) == 1, st[1].get("sessions"))
    ok("record 3 went on and finished", st[2]["status"] == "done")
    pc = [s for s in ss if s.get("person_cli") is not None]
    ok("record 3's session ran `organism research person --job` (the prompt's first step): found the title, a persona",
       pc and pc[-1]["rc"] == 0 and '"title"' in pc[-1]["person_cli"] and "founder_operator" in pc[-1]["person_cli"],
       pc)
    r3 = (J.public(J.load(o.root, ids[2])).get("result") or {})
    pj = (r3.get("json") or {}).get("persona") or {}
    s3 = [x.get("url") for x in r3.get("sources") or []]
    ok("its result carries One's persona (1.3.16): archetype, sourced lines on pages Turtle opened",
       pj.get("archetype") == "founder_operator" and any(ln.get("source") == TP.B + "/team" and
                                                         not ln.get("inferred") for ln in pj.get("lines") or []), pj)
    ok("job-level sources list the person step's pages; the trail names them whole",
       TP.B + "/team" in s3 and TP.B + "/team" in str(r3.get("text") or ""),
       (s3, str(r3.get("text"))[:600]))
    ok("Turtle's facts filled in (linkedin, location, phone; the session left them out); the session's title kept",
       ((r3.get("json") or {}).get("fields") or {}).get("location", "").startswith("Halifax") and
       ((r3.get("json") or {}).get("fields") or {}).get("linkedin", "").endswith("/in/lenaortiz") and
       ((r3.get("json") or {}).get("fields") or {}).get("title") == "Founder", (r3.get("json") or {}).get("fields"))
    tt = o.turns()
    kinds = [k for t in tt for k in (t.get("kinds") or [])]
    ok("no generic recovery or continue session at all", not ({"recover", "continue"} & set(kinds)) and
       not any(str(t.get("why") or "").find("previous session") >= 0 for t in tt), [(t.get("kinds"), t.get("why"))
                                                                                    for t in tt])
    ok("one session per record, plus the one retry", len([t for t in tt if "background" in (t.get("kinds") or [])])
       == 4, [(t.get("kinds"), t.get("outcome")) for t in tt])
    stats = json.loads((T.sdir(o.root) / "stats.json").read_text())
    m = (stats.get("members") or {}).get("root") or {}
    ok("Turtle's main worker is not held and needs no recovery", not m.get("auto_hold") and not m.get("needs_recovery"),
       {k: m.get(k) for k in ("auto_hold", "needs_recovery", "no_progress_streak", "last_outcome")})
    o.stop_loop()


def main() -> int:
    try:
        units()
        o = Org("rec025")
        try:
            replay(o)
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
