#!/usr/bin/env python3
# test-timeout: 1500
"""0.2.4-test.6 (owner bug 2026-12-29 on test.5): "Turtle made no progress on research and gave me a notification to see
wall handoff... no where in the UX can I see the handoff it has for me / why it failed".

Owner logs: the Research job DID finish and hand its answer to One, but Turtle's progress meter did not count a
handed-back One answer, so it was the 6th 'no progress' turn: Turtle's main worker was held and the notice "Look at its
HANDOFF.md and walls" became the notification. A real turtle loop with stub agent CLIs:
  - One jobs whose sessions hand back a result count as progress (one_results), never hold, never a 'held' notice;
  - the person's own requests that change nothing never hold Turtle's background work either;
  - a 'held' notice reaches the app in plain words (no wall, handoff, HANDOFF.md, root, turns): the person field;
  - `turtle story <id>`: asked, steps, how it ended, why, the One result, next actions, a Copy text; no inside words;
  - results' titles/reasons in app-state have no inside words;
  - `turtle support-bundle`: a zip with the records and session logs, no key file, no key value anywhere in it.
Hermetic: temp organism + state; KEEP_TMP=1 keeps it."""
from __future__ import annotations

import http.server
import json
import os
import re
import zipfile
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
os.environ["TZ"] = os.environ.get("ONE_JOBS_TZ", "Australia/Sydney")     # summer time now: times must stay UTC (check B1)
time.tzset()
sys.path[:0] = [str(KIT / "core" / "runtime"), str(KIT / "core" / "turtle"), str(KIT / "lib"),
                str(KIT / "core" / "registry"), str(KIT / "core" / "pillars"), str(KIT / "core" / "model"),
                str(KIT / "core" / "browser_own"), str(KIT / "core" / "one")]
ORG = KIT / "bin" / "organism"
STUBS = KIT / "tests" / "runtime" / "stub_bin"
TMP = Path(tempfile.mkdtemp(prefix="seedling-whathappened-test.")).resolve()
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
SEEN: list[dict] = []
CTX = 16384


def ok(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name}", flush=True)
    else:
        FAIL += 1
        print(f"  FAIL {name} {str(extra)[:900]}", flush=True)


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
        self.argv = TMP / f"{name}-argv"
        self.argv.mkdir()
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
        kv.setdefault("STUB_ARGV_LOG", str(self.argv / f"{member}.log"))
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
        return list(out.values())

    def argv_text(self, member="root"):
        p = self.argv / f"{member}.log"
        return p.read_text() if p.exists() else ""

    def app(self):
        return json.loads(self.run("turtle", "app-state").stdout)



import plain  # noqa: E402

RESULT_PY = TMP / "hand_back.py"
RESULT_PY.write_text(f"""
import json, os, subprocess, sys
from pathlib import Path
root = Path(os.environ["ORGANISM_ROOT"])
d = sorted((root / ".swarms" / "one_jobs").glob("*/job.json"), key=lambda p: p.stat().st_mtime)[-1].parent
for i, (tool, inp) in enumerate([("WebSearch", {{"query": "Ann Lee Acme Ltd"}}), ("WebFetch", {{"url": "https://acme.example/team"}}),
                                 ("Bash", {{"command": "curl -H 'X-Auth: Zq9ENVONLYsecret777' https://acme.example/api"}}),
                                 ("Write", {{"file_path": str(d / "answer.json"), "content": "..."}}),
                                 ("Bash", {{"command": "organism job result " + d.name.split(".")[0] + " --json " + str(d / "answer.json")}})]):
    print(json.dumps({{"type": "assistant", "message": {{"content": [{{"type": "tool_use", "name": tool, "input": inp}}]}}}}))
(d / "answer.json").write_text(json.dumps({{"fields": {{"title": "Head of Sales", "timezone": "Europe/London"}},
                                           "sources": ["https://acme.example/team"]}}))
r = subprocess.run(["organism", "job", "result", d.name.split(".")[0], "--json", str(d / "answer.json")], capture_output=True,
                   text=True)
(Path({str(TMP)!r}) / "result_cli.txt").write_text(r.stdout + r.stderr)
""")
SCHEMA = {"type": "object", "properties": {"fields": {"type": "object", "additionalProperties": {"type": "string"}},
                                           "sources": {"type": "array", "items": {"type": "string"}}},
          "required": ["fields"]}
BODY = {"kind": "task", "feature": "crm.research", "title": "Research", "priority": "now",
        "instruction": "Find this contact's title, phone and timezone.", "needs": {"web": True, "one": {"read": False}},
        "context": [{"name": "record.json", "text": json.dumps({"name": "Ann Lee", "company": "Acme Ltd"})}],
        "output": {"format": "json", "schema": SCHEMA, "max_chars": 2400}, "deadline_s": 1800}


def inside(s) -> list[str]:
    return plain.INSIDE.findall(json.dumps(s) if not isinstance(s, str) else s)


def own_inside(s: str) -> list[str]:
    """Turtle's own lines: no inside word outside paths/addresses (root, turns, walls, handoff, organism)."""
    return plain.OWN_INSIDE.findall(plain.PATHS.sub(" ", s or ""))


def stats(o):
    import slot
    return json.loads((slot.state_dir(o.root) / "stats.json").read_text())


def notices(o):
    import slot
    p = slot.state_dir(o.root) / "notices.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def main() -> int:
    import one_jobs as J
    import turtle as T
    o = Org("whathappened")
    try:
        o.run("turtle", "set", "no_progress_hold", "2")
        with open(o.root / ".env", "a") as f:      # a secret that exists only in .env, plain-word shaped too
            f.write("SOME_API=Zq9ENVONLYsecret777\nPW=correcthorsebatterystaple\n")
        print("1. One research jobs that hand back answers: progress, no hold (owner logs: 6th turn held root)")
        o.stub("root", STUB_PY=str(RESULT_PY), STUB_NOOP="1", STUB_RESULT_TEXT="Handed back. See wall handoff.")
        o.start_loop()
        ids = []
        for i in range(3):
            j, _ = J.submit(o.root, "one-outside", dict(BODY, idempotency_key=f"one:crm.research:{i}"))
            ids.append(j["id"])
            J.kick_loop(o.root)
            ok(f"job {i + 1} done", wait(lambda: J.load(o.root, j["id"])["status"] == "done", 120),
               J.load(o.root, j["id"]))
        ts = [t for t in o.turns() if "owner" in (t.get("kinds") or [])]
        ok("each job turn counts its handed-back answer", len(ts) >= 3 and all(
            (t.get("progress") or {}).get("one_results") == 1 and (t.get("progress") or {}).get("progress") for t in ts),
           [t.get("progress") for t in ts])
        ms = stats(o)["members"]["root"]
        ok("root is not held", not ms.get("auto_hold") and not ms.get("no_progress_streak"), ms)
        ok("no 'held' notice", not [n for n in notices(o) if n.get("kind") == "held"], notices(o)[-3:])
        tid = ts[-1]["turn_id"]

        print("2. the person's own requests that change nothing never hold Turtle's background work")
        o.stub("root", STUB_NOOP="1", STUB_RESULT_TEXT="I looked; nothing to change.")
        for i in range(3):
            n0 = len(o.turns())
            o.run("turtle", "urgent", f"is the weather nice {i}? no changes needed")
            ok(f"request {i + 1} ran", wait(lambda: len(o.turns()) > n0, 120))
        ms = stats(o)["members"]["root"]
        ok("still not held after 3 requests that changed nothing", not ms.get("auto_hold"), ms)
        o.stop_loop()

        print("3. background work that changes nothing is still held (positive control); its notice: plain + its task")
        o.stub("root", STUB_NOOP="1", STUB_RESULT_TEXT="nothing")
        o.start_loop()
        for i in range(4):          # one at a time: queued together they run as one turn
            if stats(o)["members"]["root"].get("auto_hold"):
                break
            n0 = len(o.turns())
            T.enqueue(o.root, "root", "notice", by="turtle", why=f"a note to read {i}")
            wait(lambda: len(o.turns()) > n0, 90)
        ok("held after background turns that changed nothing", bool(stats(o)["members"]["root"].get("auto_hold")),
           stats(o)["members"]["root"])
        o.stop_loop()
        app = o.app()
        held = [n for n in app.get("notices") or [] if n.get("kind") == "held"]
        ok("the held notice is there with a person line", held and held[-1].get("person"), held)
        if held:
            ok("its organism words stay in text", "HANDOFF" in held[-1]["text"], held[-1])
            ok("it names its task (the notification opens What happened)",
               held[-1].get("turn") == stats(o)["members"]["root"].get("last_turn_id"), held[-1])
            ok("person line: no root/turns/walls/organism", not own_inside(held[-1]["person"]), held[-1]["person"])
            ok("person line: plain, no inside words", not inside(held[-1]["person"]) and
               "paused its own background work" in held[-1]["person"] and "requests still run" in held[-1]["person"],
               held[-1]["person"])
        bad = [(n.get("person")) for n in app.get("notices") or [] if inside(n.get("person") or "")]
        ok("no notice's person line has inside words", not bad, bad)
        rbad = [(r.get("title"), r.get("reason"), r.get("summary")) for r in app.get("results") or []
                if inside([r.get("title"), r.get("reason"), r.get("summary")])]
        ok("results: no inside words in title / reason / last words", not rbad, rbad)

        print("4. turtle story: what happened in a task")
        s = json.loads(o.run("turtle", "story", tid, "--json").stdout)
        ok("story ok", s.get("ok"), s)
        ok("asked names the One job", s.get("asked") == "From One: Research", s.get("asked"))
        ok("finished, handed back to One", s.get("good") and s.get("ended") == "Finished" and
           "handed back to One" in (s.get("why") or ""), (s.get("ended"), s.get("why")))
        ok("result line names the fields and the source", "title: Head of Sales" in (s.get("result") or "") and
           "1 source" in (s.get("result") or ""), s.get("result"))
        ok("steps: the session's actions in order", len(s.get("steps") or []) >= 3 and
           "acme.example" in " ".join(s["steps"]), s.get("steps"))
        ok("the job-result command reads as handing the answer to One", "Handed the answer back to One" in s["steps"],
           s["steps"])
        ok("a .env secret in a step is redacted", "Zq9ENVONLY" not in json.dumps(s), [x for x in s["steps"] if "curl" in x])
        ok("no organism command / root / turn in the steps", not [x for x in s["steps"] if own_inside(x)], s["steps"])
        ok("next: copy + save logs", [x["id"] for x in s.get("next") or []][-2:] == ["copy", "save_logs"], s.get("next"))
        ok("no inside words anywhere in the story", not inside({k: v for k, v in s.items() if k != "turn_id"}),
           inside({k: v for k, v in s.items() if k != "turn_id"}))
        ok("Copy text has task, ending, steps", all(w in s.get("text", "") for w in ("Task: From One: Research",
                                                                                    "How it ended: Finished", "Steps:")),
           s.get("text"))
        r = o.run("turtle", "story", "2000-01-01T00-00-00Z_root_000000", "--json", check=False)
        ok("an unknown task: a plain error", r.returncode == 1 and "no longer" in r.stdout, r.stdout)

        print("5. support bundle: records + logs, no keys")
        import slot
        sd = slot.state_dir(o.root)
        (sd / "engine.key").write_text("ENGINEKEY-0123456789abcdef-SECRET\n")
        (sd / "one_tokens.json").write_text(json.dumps({"t": "ONETOKEN-abcdefghijklmnop-SECRET"}))
        with open(sd / "notices.jsonl", "a") as f:       # a key that leaked into a record is redacted, too
            f.write(json.dumps({"ts": "x", "kind": "info", "text": "saw ONETOKEN-abcdefghijklmnop-SECRET"}) + "\n")
        out = TMP / "dl"
        rb = subprocess.run([str(ORG), "turtle", "support-bundle", "--out", str(out), "--app-version", "0.2.4-test.6",
                             "--keys-stdin", "--json"], capture_output=True, text=True, env=o.env, cwd=str(o.root),
                            input=json.dumps({"keys": {"openai": "KEYCHAINkey-998877665544"}}) + "\n", timeout=180)
        with open(sd / "notices.jsonl", "a") as f:
            f.write(json.dumps({"ts": "y", "kind": "info", "text": "pw correcthorsebatterystaple key "
                                "KEYCHAINkey-998877665544 auth: Bearer abcdefghijklmnopqrstuvwxyz password: hunter2hunter2"}) + "\n")
        rb = subprocess.run([str(ORG), "turtle", "support-bundle", "--out", str(out), "--app-version", "0.2.4-test.6",
                             "--keys-stdin", "--json"], capture_output=True, text=True, env=o.env, cwd=str(o.root),
                            input=json.dumps({"keys": {"openai": "KEYCHAINkey-998877665544"}}) + "\n", timeout=180)
        r = json.loads(rb.stdout or "{}")
        ok("bundle saved", r.get("ok") and Path(r.get("path", "")).is_file(), r)
        if r.get("ok"):
            z = zipfile.ZipFile(r["path"])
            names = z.namelist()
            ok("has README, what happened, turns, notices, a session log", all(any(n.endswith(x) for n in names) for x in (
                "README.txt", "what_happened.txt", "turtle/turns.jsonl", "turtle/notices.jsonl")) and
               any(n.startswith("sessions/") for n in names), names)
            ok("has the One job record", any("one_jobs/" in n and n.endswith("job.json") for n in names), names)
            ok("no key file", not [n for n in names if any(k in n for k in ("engine.key", "tokens", "owner_private",
                                                                             "runtime/keys"))], names)
            blob = b"".join(z.read(n) for n in names)
            ok("no key value anywhere", b"ENGINEKEY-0123" not in blob and b"ONETOKEN-abc" not in blob)
            ok("no .env value anywhere (also plain-word shaped, also in session logs and what happened)",
               b"Zq9ENVONLY" not in blob and b"correcthorsebatterystaple" not in blob and
               any(b"[redacted]" in z.read(n) for n in names if n.startswith("sessions/")))
            ok("the app's Keychain key (stdin) is redacted", b"KEYCHAINkey-9988" not in blob)
            ok("bearer / password shapes are redacted", b"abcdefghijklmnopqrstuvwxyz" not in blob and
               b"hunter2hunter2" not in blob, [ln for ln in z.read("turtle/notices.jsonl").splitlines() if b"pw " in ln])
            ok("leaked key shown as [redacted]", b"saw [redacted]" in z.read("turtle/notices.jsonl"))
            ok("what happened text in it", b"From One: Research" in z.read("what_happened.txt"))
            ok("private file mode", (os.stat(r["path"]).st_mode & 0o077) == 0, oct(os.stat(r["path"]).st_mode))
        print("5b. bundle unit: size cap, .env comment / encoded forms, no part file left")
        import support
        fx = TMP / "fx"
        (fx / "logs").mkdir(parents=True)
        (fx / "st").mkdir()
        (fx / ".env").write_text("A=hunter2secretvalue # my comment\nB='quoted secret value'\n")
        sec = "hunter2secretvalue"
        (fx / "logs" / "root-2026-12-29T20-02-12Z.jsonl").write_text(
            "plain " + sec + "\njson " + json.dumps("x\u00e9" + sec)[1:-1] + "\nurl q=" +
            __import__("urllib.parse").parse.quote("a b" + sec) + " and " + __import__("urllib.parse").parse.quote(sec)
            + "\nquoted secret value\n")
        for i in range(4):
            (fx / "st" / ("turns.jsonl" if i == 0 else "notices.jsonl" if i == 1 else "stats.json" if i == 2
                          else "heartbeat.json")).write_text("x" * 5000)
        old_max = support.ZIP_MAX
        support.ZIP_MAX = 9000
        try:
            rr2 = support.bundle(fx, fx / "st", fx / "out")
        finally:
            support.ZIP_MAX = old_max
        z2 = zipfile.ZipFile(rr2["path"])
        size = sum(z2.getinfo(n).file_size for n in z2.namelist() if n != "README.txt")
        ok("the size cap holds", size <= 9000, size)
        blob2 = b"".join(z2.read(n) for n in z2.namelist())
        ok(".env value with an inline comment, quoted, JSON- and URL-encoded: all redacted",
           b"hunter2secretvalue" not in blob2 and b"quoted secret value" not in blob2 and
           __import__("urllib.parse").parse.quote(sec).encode() not in blob2, blob2[-400:])
        ok("no part file left", not [x for x in (fx / "out").iterdir() if x.name.endswith(".part")])
        env = dict(o.env, ORGANISM_MEMBER="root", WATERING_DOMAIN="root")
        rr = subprocess.run([str(ORG), "turtle", "support-bundle", "--out", str(out), "--json"], capture_output=True,
                            text=True, env=env, cwd=str(o.root), stdin=subprocess.DEVNULL)
        ok("a session cannot make a bundle", rr.returncode != 0 and "owner" in (rr.stdout + rr.stderr),
           rr.stdout + rr.stderr)

        print("6. plain words: the owner's real lines")
        for line in ("root made no progress in 6 turns and is held. Look at its HANDOFF.md and walls; give it a "
                     "clearer task or close the work.",
                     "A browser_risky was attempted without your yes and was refused (no matching yes from you).",
                     "Research blocked. See wall handoff for details.", "Blocked: see walls/root-to-owner/x.json",
                     "port 8481 of this organism's model engine is held by another program; it is not used and no key "
                     "is sent to it. Stop that program, or pick another port",
                     "The local model server for 'engine' is not answering at http://127.0.0.1:8481/v1 (start it, or "
                     "let the turtle start it: organism turtle set model_start ...)",
                     "stopped 1 extra AI session(s) during root's turn: an AI session started from inside the turn's "
                     "shell"):
            p = plain.notice(line, "held", "Jimmy")
            ok(f"plain: {line[:40]}...", not inside(p) and p and "organism" not in p.lower() and
               not re.search(r"\broot\b|\bturns?\b", p), p)
        for line in ("Paint the kitchen wall", "London-to-Paris trip, up-to-date", "see https://ex.com/wall-street-to-main",
                     "Look at the walls of the castle", "the handoff to sales went well"):
            ok(f"the person's words stay: {line}", plain.scrub(line, "Jimmy") == line, plain.scrub(line, "Jimmy"))
        for line in ("https://example.com/walls/a.png", "/Users/me/back-to-school/notes.md", "peer-to-peer/ x",
                     "check the handoff file from my lawyer", "see handover from Bob", "Great Wall handoff notes",
                     "core/browser_own/own.py"):
            ok(f"the person's path/words stay: {line}", plain.scrub(line, "Jimmy") == line, plain.scrub(line, "Jimmy"))
        for line, want in (("Ran: cd ~/x && organism wall send root-to-owner hi", "Kept its own notes"),
                           ("Ran: bash -c 'organism handoff write'", "Kept its own notes"),
                           ("Ran: /Applications/T.app/Contents/Resources/toolkit/bin/organism job result x --file y",
                            "Handed the answer back to One"),
                           ("Ran: python3 core/browser_own/own.py open x", "Used your browser")):
            ok(f"a command of Turtle's own anywhere in a step: {line[:40]}", plain.step(line, "Jimmy") == want,
               plain.step(line, "Jimmy"))
        ok("a path in Turtle's own line stays", plain.notice("picture made for root: /Users/me/wall-art.png", "result",
                                                            "Jimmy").endswith("/Users/me/wall-art.png"))
        ok("a model's pointer at its inside is rewritten", "its notes" in plain.scrub(
            "Research blocked. See wall handoff for details.", "Jimmy"))
        ok("a person's/model's 'root cause' stays", plain.scrub("The root cause was DNS", "Jimmy") ==
           "The root cause was DNS", plain.scrub("The root cause was DNS", "Jimmy"))
    finally:
        o.stop_loop()
        try:
            import runtime as _rt
            pid = _rt.server_pid(o.root)
            if pid and pid > 0:
                os.kill(pid, signal.SIGTERM)
        except Exception:      # noqa: BLE001
            pass
        if not os.environ.get("KEEP_TMP"):
            shutil.rmtree(TMP, ignore_errors=True)
        else:
            print("kept", TMP)
    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
