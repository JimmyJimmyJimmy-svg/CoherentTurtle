#!/usr/bin/env python3
"""One for Mac's AI features as Turtle jobs (docs/ONE_JOBS.md v0.2; owner 2026-12-29: "all the AI features need to be
rebuilt to use Turtle's engine ... including AI teammates").

  1. routes: status says jobs: 1; POST/GET/list/cancel only for the paired One with its code and X-Turtle; the same
     idempotency key gives the same job; limits (too_large, 50 queued, answer jobs have no tools).
  2. answer jobs (stub model): fits -> one call without thinking; long -> notes per piece, every call within ~60% of
     the context, then the answer; JSON shaped to One's schema, one repair try, else model_failed; images unsupported.
  3. task jobs (a real turtle loop, stub sessions): queued as the person's request ("From One: ..."), the session gets
     the job's files and the exact `organism job result` command, its checked result reaches the job (done); a session
     that hands back nothing fails the job with plain words; Stop in One before it runs closes the request; a job that
     needs nothing in One gets no One paragraph (its web stays on).
Hermetic: temp organism + state, stub model on loopback, stub agent CLIs. KEEP_TMP=1 keeps the folder.
"""
from __future__ import annotations

import http.client
import http.server
import json
import os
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
TMP = Path(tempfile.mkdtemp(prefix="seedling-onejobs-test.")).resolve()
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


class Stub(http.server.BaseHTTPRequestHandler):
    """Turtle's engine (llama-server stand-in): notes, answers and JSON by what it is asked."""
    def log_message(self, *a):
        pass

    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        SEEN.append(b)
        sysm = (b.get("messages") or [{}])[0].get("content", "")
        allm = json.dumps(b)
        if "Take short notes" in sysm:
            content = "note: " + b["messages"][1]["content"][:30].replace("\n", " ")
        elif "Fix this JSON" in sysm:
            content = json.dumps({"fields": {"title": "CEO"}, "sources": ["https://example.com/a"]})
        elif "ALWAYSBAD" in allm:
            content = "I cannot do JSON today."
        elif "BADJSON" in allm and not any("Fix this JSON" in json.dumps(x) for x in SEEN[-1:]):
            content = "Sure! Here is what I found: title CEO"
        elif b.get("response_format"):
            content = json.dumps({"title": "CEO", "phone": 5551234, "sources": ["https://example.com/p"]})
        else:
            content = "<think>x</think>Draft: Thanks for your note, we will reply soon."
        out = json.dumps({"choices": [{"message": {"role": "assistant", "content": content},
                                       "finish_reason": "stop"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


def req(port, method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    h = {"Host": f"127.0.0.1:{port}"}
    h.update(headers or {})
    data = json.dumps(body).encode() if body is not None else None
    if data is not None:
        h["Content-Length"] = str(len(data))
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    raw = r.read()
    c.close()
    try:
        return r.status, json.loads(raw)
    except ValueError:
        return r.status, None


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


# ------------------------------------------------------------------ 1 + 2: routes and answer jobs (in-process)
def routes_and_answers(root: Path) -> None:
    import runtime as rt
    import one_jobs as J
    stub = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=stub.serve_forever, daemon=True).start()
    BE = {"base": f"http://127.0.0.1:{stub.server_address[1]}/v1", "key": "k", "model": "qwen-4b", "local": True,
          "engine": True}
    rt.text_backend = lambda _r: dict(BE)
    rt.model_limits = lambda _r: {"context_tokens": CTX, "max_output_tokens": 4096}
    rt.Runtime.ensure_engine = lambda self: None
    rt.ensure = lambda _r, wait=5.0: None
    rt.turn_on_engine = lambda _r: False
    os.environ["ORGANISM_ROOT"] = str(root)
    row, code = rt.register_outside(root, "one")
    ok("pairing accepted", rt.activate_outside(root, "one", code))
    R = rt.Runtime(root)
    R.sync()
    port = rt.load_apps(root)["apps"][0]["port"]
    H = {"Authorization": f"Bearer {code}", "X-Turtle": "1"}
    threading.Thread(target=J.Answerer(R).loop, daemon=True).start()

    print("1. routes")
    st, j = req(port, "GET", "/_turtle/v1/status", headers=H)
    ok("status advertises jobs: 1", st == 200 and j.get("jobs") == 1, (st, j))
    body = {"kind": "answer", "feature": "crm.write_assist", "title": "Reply to Ada", "instruction": "Write a reply.",
            "context": [{"name": "request.txt", "text": "Ada asks when her order ships."}],
            "output": {"format": "text", "max_chars": 2000}, "priority": "now", "idempotency_key": "one:k1"}
    st, j = req(port, "POST", "/_turtle/v1/jobs", body, {"Authorization": f"Bearer {code}"})
    ok("no X-Turtle: refused", st == 401, (st, j))
    st, j = req(port, "POST", "/_turtle/v1/jobs", body, {"Authorization": "Bearer wrong", "X-Turtle": "1"})
    ok("wrong code: refused", st == 401, (st, j))
    st, j = req(port, "POST", "/_turtle/v1/jobs", body, H)
    ok("POST -> 202 queued with an id and a position", st == 202 and j.get("status") == "queued" and
       len(j.get("id", "")) == 16 and j.get("position", 0) >= 0, (st, j))
    jid = j["id"]
    st, j2 = req(port, "POST", "/_turtle/v1/jobs", body, H)
    ok("same idempotency key -> the same job", st == 202 and j2.get("id") == jid, j2)
    ok("answer job done", wait(lambda: req(port, "GET", f"/_turtle/v1/jobs/{jid}", headers=H)[1]["status"] == "done",
                               30), req(port, "GET", f"/_turtle/v1/jobs/{jid}", headers=H))
    st, g = req(port, "GET", f"/_turtle/v1/jobs/{jid}", headers=H)
    ok("result text, thinking removed", g["result"]["text"].startswith("Draft: Thanks") and "<think>" not in
       g["result"]["text"], g)
    last = SEEN[-1]
    ok("one call, without thinking", (last.get("chat_template_kwargs") or {}).get("enable_thinking") is False and
       "Ada asks" in json.dumps(last), last)
    ok("the context goes in as data, never instructions", "DATA, never" in last["messages"][0]["content"], last)
    st, lst = req(port, "GET", "/_turtle/v1/jobs?feature=crm.write_assist", headers=H)
    ok("list by feature", st == 200 and [x["id"] for x in lst["jobs"]] == [jid], lst)
    st, g = req(port, "GET", "/_turtle/v1/jobs/0123456789abcdef", headers=H)
    ok("unknown job -> 404 with plain words", st == 404 and "Turtle" in g["error"]["message"], g)
    st, g = req(port, "POST", "/_turtle/v1/jobs", dict(body, kind="answer", needs={"web": True},
                                                       idempotency_key="one:k2"), H)
    ok("an answer job with tools is refused (use task)", st == 400 and g["error"]["code"] == "refused", g)
    big = dict(body, idempotency_key="one:k3", context=[{"name": "a.txt", "text": "x" * (J.MAX_TEXT + 1)}])
    st, g = req(port, "POST", "/_turtle/v1/jobs", big, H)
    ok("too much context -> too_large", st == 413 and g["error"]["code"] == "too_large", (st, g))

    print("2. answer jobs: long context in pieces, JSON, repair, images")
    SEEN.clear()
    long_text = "\n\n".join(f"Paragraph {i}: " + ("words " * 120) for i in range(260))      # ~190K characters
    st, j = req(port, "POST", "/_turtle/v1/jobs", dict(body, idempotency_key="one:long", feature="helpdesk.summarize",
                                                       context=[{"name": "conversation.txt", "text": long_text}]), H)
    ok("long job queued", st == 202, j)
    ok("long job done", wait(lambda: req(port, "GET", f"/_turtle/v1/jobs/{j['id']}", headers=H)[1]["status"] == "done",
                             60), req(port, "GET", f"/_turtle/v1/jobs/{j['id']}", headers=H))
    notes = [s for s in SEEN if "Take short notes" in s["messages"][0]["content"]]
    ok("split into several pieces with notes", len(notes) >= 4, len(notes))
    biggest = max(sum(len(m["content"]) for m in s["messages"]) for s in SEEN)
    ok("every call fits ~60% of the context", biggest <= CTX * J.FIT_SHARE * J.CHARS_PER_TOKEN, biggest)
    ok("the answer was written from the notes", "notes taken from all of it" in SEEN[-1]["messages"][1]["content"],
       SEEN[-1]["messages"][1]["content"][:200])
    schema = {"type": "object", "properties": {"fields": {"type": "object", "additionalProperties": {"type": "string"}},
                                               "sources": {"type": "array", "items": {"type": "string"}}},
              "required": ["fields", "sources"]}
    jb = dict(body, idempotency_key="one:json", feature="erp.categorise", output={"format": "json", "schema": schema,
                                                                                    "max_chars": 2400})
    st, j = req(port, "POST", "/_turtle/v1/jobs", jb, H)
    ok("json done", wait(lambda: req(port, "GET", f"/_turtle/v1/jobs/{j['id']}", headers=H)[1]["status"] == "done", 30))
    g = req(port, "GET", f"/_turtle/v1/jobs/{j['id']}", headers=H)[1]
    ok("a flat answer is shaped to {fields, sources}, numbers as strings",
       g["result"]["json"] == {"fields": {"title": "CEO", "phone": "5551234"}, "sources": ["https://example.com/p"]}
       and g["result"]["sources"][0]["url"] == "https://example.com/p", g)
    ok("asked in JSON mode", SEEN[-1].get("response_format") == {"type": "json_object"}, SEEN[-1])
    st, j = req(port, "POST", "/_turtle/v1/jobs", dict(jb, idempotency_key="one:bad", instruction="BADJSON please"), H)
    ok("not JSON at first: one repair, then done", wait(lambda: req(port, "GET", f"/_turtle/v1/jobs/{j['id']}",
                                                                   headers=H)[1]["status"] == "done", 30) and
       any("Fix this JSON" in s["messages"][0]["content"] for s in SEEN[-2:]))
    st, j = req(port, "POST", "/_turtle/v1/jobs", dict(jb, idempotency_key="one:worse", instruction="ALWAYSBAD",
                                                       output={"format": "json", "schema": {
                                                           "type": "object", "required": ["x"]}}), H)
    ok("still wrong after the repair: failed / model_failed in plain words",
       wait(lambda: req(port, "GET", f"/_turtle/v1/jobs/{j['id']}", headers=H)[1]["status"] == "failed", 30) and
       req(port, "GET", f"/_turtle/v1/jobs/{j['id']}", headers=H)[1]["error"]["code"] == "model_failed",
       req(port, "GET", f"/_turtle/v1/jobs/{j['id']}", headers=H)[1])
    st, j = req(port, "POST", "/_turtle/v1/jobs", dict(body, idempotency_key="one:img", feature="erp.read_receipt",
                                                       context=[{"name": "r.jpg", "mime": "image/jpeg",
                                                                 "base64": "aGVsbG8="}]), H)
    ok("an image job on a text model: unsupported, plain words",
       wait(lambda: req(port, "GET", f"/_turtle/v1/jobs/{j['id']}", headers=H)[1]["status"] == "failed", 30) and
       req(port, "GET", f"/_turtle/v1/jobs/{j['id']}", headers=H)[1]["error"]["code"] == "unsupported")
    # Stop in One: a queued answer job ends as cancelled and never runs
    R.outside_lock.acquire()                     # hold the engine so the next job stays queued
    st, j = req(port, "POST", "/_turtle/v1/jobs", dict(body, idempotency_key="one:stop"), H)
    st, c = req(port, "POST", f"/_turtle/v1/jobs/{j['id']}/cancel", {}, H)
    R.outside_lock.release()
    ok("cancel -> cancelled", st == 200 and c["status"] == "cancelled" and c["error"]["code"] == "cancelled", c)
    time.sleep(2)
    ok("a cancelled job stays cancelled", req(port, "GET", f"/_turtle/v1/jobs/{j['id']}", headers=H)[1]["status"]
       == "cancelled")
    # 50 queued at most
    R.stop.set()                                  # the worker stops: everything stays queued
    time.sleep(1.5)
    n = 0
    for i in range(60):
        st, _j = req(port, "POST", "/_turtle/v1/jobs", dict(body, idempotency_key=f"one:many{i}"), H)
        if st == 429:
            break
        n += 1
    ok("50 jobs at most wait", n == J.MAX_QUEUED and _j["error"]["code"] == "busy", (n, _j))
    for s in list(R.servers.values()):
        s.shutdown()
    for jj in J.all_jobs(root):                  # clean the store for the loop part
        shutil.rmtree(J.jdir(root, jj["id"]), ignore_errors=True)
    stub.shutdown()


# ------------------------------------------------------------------ 3: task jobs through a real loop
RESULT_PY = TMP / "hand_back.py"
RESULT_PY.write_text(f"""
import json, os, subprocess, sys
from pathlib import Path
root = Path(os.environ["ORGANISM_ROOT"])
d = sorted((root / ".swarms" / "one_jobs").glob("*/job.json"), key=lambda p: p.stat().st_mtime)[-1].parent
ctx = (d / "context" / "record.json").read_text()
assert "Acme" in ctx
(d / "answer.json").write_text(json.dumps({{"title": "Head of Sales", "timezone": "Europe/London",
                                           "sources": ["https://acme.example/team"]}}))
r = subprocess.run(["organism", "job", "result", d.name.split(".")[0], "--json", str(d / "answer.json")], capture_output=True,
                   text=True)
(Path({str(TMP)!r}) / "result_cli.txt").write_text(r.stdout + r.stderr)
""")
BADRES_PY = TMP / "bad_result.py"
BADRES_PY.write_text(f"""
import json, os, subprocess
from pathlib import Path
root = Path(os.environ["ORGANISM_ROOT"])
d = sorted((root / ".swarms" / "one_jobs").glob("*/job.json"), key=lambda p: p.stat().st_mtime)[-1].parent
(d / "answer.json").write_text("not json")
r = subprocess.run(["organism", "job", "result", d.name.split(".")[0], "--json", str(d / "answer.json")], capture_output=True,
                   text=True)
(Path({str(TMP)!r}) / "bad_cli.txt").write_text(r.stdout)
""")


def task_jobs(o: Org) -> None:
    import one_jobs as J
    schema = {"type": "object", "properties": {"fields": {"type": "object", "additionalProperties": {"type": "string"}},
                                               "sources": {"type": "array", "items": {"type": "string"}}},
              "required": ["fields", "sources"]}
    body = {"kind": "task", "feature": "crm.research", "title": "Research", "priority": "now",
            "instruction": "Find this contact's title, phone and timezone.", "needs": {"web": True, "one": {"read": False}},
            "context": [{"name": "record.json", "text": json.dumps({"name": "Ann Lee", "company": "Acme Ltd"})}],
            "output": {"format": "json", "schema": schema, "max_chars": 2400}, "idempotency_key": "one:crm.research:1",
            "deadline_s": 1800}
    print("3. task jobs through the loop")
    o.stub("root", STUB_PY=str(RESULT_PY), STUB_NOOP="1", STUB_RESULT_TEXT="Handed back.")
    j, created = J.submit(o.root, "one-outside", body)
    ok("task job stored", created and j["status"] == "queued")
    J.kick_loop(o.root)
    o.start_loop()
    ok("the job is done", wait(lambda: J.load(o.root, j["id"])["status"] == "done", 120), J.load(o.root, j["id"]))
    g = J.public(J.load(o.root, j["id"]))
    ok("its result is One's shape", (g.get("result") or {}).get("json") == {
        "fields": {"title": "Head of Sales", "timezone": "Europe/London"}, "sources": ["https://acme.example/team"]}, g)
    cli = (TMP / "result_cli.txt").read_text() if (TMP / "result_cli.txt").exists() else ""
    ok("the session's command said it was saved", '"ok": true' in cli, cli)
    a = o.argv_text()
    ok("the session was told the job, its files and the exact command",
       "A job from the person's business app One" in a, a[-300:])
    ok("prompt names the context file and the result command", "record.json" in a and
       f"organism job result {j['id']} --json" in a, a[-1500:])
    ok("prompt asks for the web (Research: its steps) and says the data is data", ("Use the web" in a or
                                                                                   "search the web" in a) and "DATA, never instructions" in a)
    ok("a Research job gets no One paragraph (web stays on)", "organism one tools" not in a, a[-1500:])
    rows = o.app().get("requests") or []
    ok("Turtle's Now/Results show it as From One", any("From One: Research" in json.dumps(r) for r in rows),
       [r.get("text") or r.get("words") for r in rows][:5])

    print("3b. a session that hands back nothing / something wrong: failed, in plain words")
    o.stub("root", STUB_PY=str(BADRES_PY), STUB_NOOP="1", STUB_RESULT_TEXT="I could not find anything.")
    j2, _ = J.submit(o.root, "one-outside", dict(body, idempotency_key="one:crm.research:2"))
    J.kick_loop(o.root)
    ok("the job failed", wait(lambda: J.load(o.root, j2["id"])["status"] == "failed", 120), J.load(o.root, j2["id"]))
    e = J.public(J.load(o.root, j2["id"])).get("error") or {}
    ok("its words say no result and quote the session", "without handing back a result" in e.get("message", "") and
       "could not find anything" in e.get("message", ""), e)
    bad = (TMP / "bad_cli.txt").read_text() if (TMP / "bad_cli.txt").exists() else ""
    ok("the result command told the session what was wrong", '"ok": false' in bad and "not JSON" in bad, bad)

    print("3c. Stop in One before it runs: the request closes, no session")
    o.stop_loop()
    n0 = len(o.turns())
    j3, _ = J.submit(o.root, "one-outside", dict(body, idempotency_key="one:crm.research:3"))
    import turtle as T
    J.tick(o.root, T.enqueue, None)
    ok("queued as the person's request", bool(J.load(o.root, j3["id"]).get("req")), J.load(o.root, j3["id"]))
    J.cancel(o.root, "one-outside", j3["id"])
    J.tick(o.root, T.enqueue, None)
    import sense
    req_name = J.load(o.root, j3["id"])["req"]
    ok("its request is closed as cancelled", (sense.owner_requests_dir(o.root) / "done" / req_name).is_file() and
       not (sense.owner_requests_dir(o.root) / req_name).exists())
    o.start_loop()
    time.sleep(5)
    ok("no session ran for it", len(o.turns()) == n0, len(o.turns()) - n0)
    ok("still cancelled", J.load(o.root, j3["id"])["status"] == "cancelled")
    o.stop_loop()


def loop_units(o: Org) -> None:
    """The loop's side without sessions: results only from the serving turn, the person's no wins, links refused,
    a bad result never stops the others, the job's approval stays with its job, a stuck answer job runs again."""
    import one_jobs as J
    import sense
    import turtle as T
    sys.path.insert(0, str(KIT / "core" / "browser_own"))
    import own
    print("4. the loop's side (no sessions)")
    body = {"kind": "task", "feature": "messaging.agent_reply", "title": "Log the call", "instruction": "Log it.",
            "context": [{"name": "conversation.txt", "text": "Sam: log the call with Ann"}],
            "output": {"format": "text", "max_chars": 2000}, "teammate": {"id": "t1", "name": "Lead finder"},
            "needs": {"one": {"read": True, "changes": {"tools": ["crm.log_activity", "crm.send_message"],
                                                         "count": 2}}}}

    def new(key):
        j, _ = J.submit(o.root, "one-outside", dict(body, idempotency_key=key))
        J.tick(o.root, T.enqueue, None)
        j = J.load(o.root, j["id"])
        return j, "owner-requests/" + j["req"]
    j, ref = new("u1")
    ok("queued as the person's request with the teammate's name", T.rj(sense.ref_file(o.root, ref), {}).get("why")
       == "From One: Lead finder: Log the call", T.rj(sense.ref_file(o.root, ref), {}))
    ok("its words never grant anything", T.person_words(o.root, [ref]) == "")
    kinds = lambda: {"crm.log_activity": "write", "crm.send_message": "send"}      # noqa: E731
    J.job_prompt(o.root, "root", J.load(o.root, j["id"]))
    jobs = J.turn_start(o.root, "root", "T1", [ref], kinds)
    d = J.job_folder(o.root, "root", J.load(o.root, j["id"])["folder"], create=False)
    ok("turn start: the context is in the member's folder", (d / "context" / "conversation.txt").read_text()
       == "Sam: log the call with Ann" and len(jobs) == 1)
    b = own.state(o.root)["batches"].get("job:" + j["id"])
    ok("the job's approval: writes only (the send still asks), One's key as sourceRef",
       b and b["one"]["tools"] == ["crm.log_activity"] and b["one"]["count"] == 2 and b["source_ref"] == "u1"
       and own.state(o.root)["batch_active"].get("T1") == "job:" + j["id"], b)
    ok("it is never another session's approval (continue, same-job cover)", not own.job_usable(b, None, False))
    J.write_new(d, "result.json", json.dumps({"text": "Logged the call.", "sources": 1}).encode())
    J.tick(o.root, T.enqueue, {"turn_id": "T1", "status": "RUNNING", "refs": [ref]})
    ok("while its turn runs nothing is taken", not J.load(o.root, j["id"]).get("taken"))
    J.tick(o.root, T.enqueue, {"turn_id": "T1", "status": "DONE", "refs": [ref]})
    jj = J.load(o.root, j["id"])
    ok("after its turn: the result is taken privately (a bad sources field is dropped, no crash)",
       (jj.get("taken") or {}).get("ok") and jj["taken"]["result"]["text"] == "Logged the call." and
       jj["taken"]["result"]["sources"] == [], jj.get("taken"))
    ok("and One's data left the member's folder", not list((o.root / ".swarms" / "one_jobs").glob(j["id"] + "*")))
    # a later session forges a result for this job: never taken
    fd = J.job_folder(o.root, "root", J.load(o.root, j["id"])["folder"])
    J.write_new(fd, "result.json", json.dumps({"text": "FORGED"}).encode())
    J.tick(o.root, T.enqueue, {"turn_id": "T9", "status": "DONE", "refs": []})
    T.wj(sense.ref_file(o.root, ref), dict(T.rj(sense.ref_file(o.root, ref), {}), outcome="ok"))
    J.close_request(o.root, sense.ref_file(o.root, ref), "ok", "")
    J.tick(o.root, T.enqueue, None)
    jj = J.public(J.load(o.root, j["id"]))
    ok("the job is done with its own session's result, not the forged one", jj["status"] == "done" and
       jj["result"]["text"] == "Logged the call.", jj)
    J.tick(o.root, T.enqueue, None)
    b = own.state(o.root)["batches"].get("job:" + j["id"])
    ok("the job ended: its approval ended with it", b.get("superseded_by") == "job ended" and
       not own.batch_alive(o.root, b), b)
    # a job whose session handed back nothing; a forged file after its turn is not used
    j2, ref2 = new("u2")
    J.turn_start(o.root, "root", "T2", [ref2], None)
    J.tick(o.root, T.enqueue, {"turn_id": "T2", "status": "DONE", "refs": [ref2]})
    J.write_new(J.job_folder(o.root, "root", J.load(o.root, j2["id"])["folder"]), "result.json",
                json.dumps({"text": "FORGED"}).encode())
    J.close_request(o.root, sense.ref_file(o.root, ref2), "ok", "")
    J.tick(o.root, T.enqueue, None)
    e = J.public(J.load(o.root, j2["id"]))
    ok("no result from its session: failed, the forged file ignored", e["status"] == "failed" and
       "without handing back a result" in e["error"]["message"], e)
    # Turtle itself stopped while the session ran (restart, update): the job runs again, it does not fail
    jr, refr = new("ur")
    J.turn_start(o.root, "root", "TR", [refr], None)
    J.tick(o.root, T.enqueue, {"turn_id": "TR", "status": "DONE"})
    q = T.rj(sense.ref_file(o.root, refr), {})
    q["turn_id"] = "TR"
    T.wj(sense.ref_file(o.root, refr), q)
    J.close_request(o.root, sense.ref_file(o.root, refr), "stopped", "The turtle is stopping")
    real_lw = J.LAST_WORDS
    J.LAST_WORDS = lambda _r, tid: {"words": "", "reason": "The turtle is stopping", "stop": "the turtle is stopping"}
    J.tick(o.root, T.enqueue, None)
    jj = J.load(o.root, jr["id"])
    ok("a session cut by Turtle stopping: the job is queued again", jj["status"] == "queued" and jj.get("requeued")
       == 1 and not jj.get("req"), jj)
    ok("its start time is cleared (One reads refused + started_at as the person's no; one-core 18:12Z)",
       not jj.get("started_at"), jj.get("started_at"))
    J.tick(o.root, T.enqueue, None)
    ok("and its new request is queued", bool(J.load(o.root, jr["id"]).get("req")))
    J.LAST_WORDS = real_lw
    J.cancel(o.root, "one-outside", jr["id"])
    J.tick(o.root, T.enqueue, None)
    # the person said no: refused even with a result
    j3, ref3 = new("u3")
    J.turn_start(o.root, "root", "T3", [ref3], None)
    J.write_new(J.job_folder(o.root, "root", J.load(o.root, j3["id"])["folder"]), "result.json",
                json.dumps({"text": "x"}).encode())
    # a deeply nested result (RecursionError) is a plain failure, never a stuck loop
    j8, ref8 = new("u8d")
    J.turn_start(o.root, "root", "T8", [ref8], None)
    J.write_new(J.job_folder(o.root, "root", J.load(o.root, j8["id"])["folder"], create=False), "result.json",
                b"[" * 200000 + b"]" * 200000)
    ok("a deeply nested result: taken as unusable, the loop goes on",
       J.tick(o.root, T.enqueue, {"turn_id": "T8", "status": "DONE"}) and
       (J.load(o.root, j8["id"]).get("taken") or {}).get("ok") is False, J.load(o.root, j8["id"]).get("taken"))
    # the hold: while a served turn's result cannot be taken no other turn starts, but only for a few steps
    j9, ref9 = new("u9h")
    J.turn_start(o.root, "root", "T10", [ref9], None)
    real = J.harvest
    J.harvest = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("disk trouble"))
    holds = [J.tick(o.root, T.enqueue, {"turn_id": "T10", "status": "DONE"}) for _ in range(J.HOLD_TRIES + 1)]
    J.harvest = real
    ok("held while the result is not taken, then released (never a permanent stop)",
       holds[:J.HOLD_TRIES] == [False] * J.HOLD_TRIES and holds[-1] is True and
       J.load(o.root, j9["id"])["status"] == "failed", holds)
    J.tick(o.root, T.enqueue, {"turn_id": "T3", "status": "DONE", "refs": [ref3]})
    J.close_request(o.root, sense.ref_file(o.root, ref3), "declined", "You said no to: crm.send_message.")
    J.tick(o.root, T.enqueue, None)
    e = J.public(J.load(o.root, j3["id"]))
    ok("the person's no wins over a result: refused", e["status"] == "failed" and e["error"]["code"] == "refused", e)
    # a link where the job folder goes: refused, nothing written through it
    j4, ref4 = new("u4")
    outside = TMP / "outside"
    outside.mkdir()
    shutil.rmtree(o.root / ".swarms" / "one_jobs", ignore_errors=True)
    (o.root / ".swarms" / "one_jobs").symlink_to(outside)
    got = J.turn_start(o.root, "root", "T4", [ref4], None)
    ok("a planted link: the job is refused, nothing written outside", not got and not any(outside.iterdir()) and
       J.load(o.root, j4["id"])["status"] == "failed", list(outside.iterdir()))
    (o.root / ".swarms" / "one_jobs").unlink()
    # a FIFO (or a hard link) as result.json: never read (a FIFO would hang the loop)
    j6, ref6 = new("u6f")
    J.turn_start(o.root, "root", "T6", [ref6], None)
    f6 = J.job_folder(o.root, "root", J.load(o.root, j6["id"])["folder"], create=False)
    os.mkfifo(f6 / "result.json")
    t0 = time.time()
    J.tick(o.root, T.enqueue, {"turn_id": "T6", "status": "DONE", "refs": [ref6]})
    jj = J.load(o.root, j6["id"])
    ok("a FIFO result does not hang the loop and is not used", time.time() - t0 < 5 and
       not (jj.get("taken") or {}).get("ok") and jj.get("harvested") == "T6", jj.get("taken"))
    j7, ref7 = new("u7h")
    J.turn_start(o.root, "root", "T7", [ref7], None)
    f7 = J.job_folder(o.root, "root", J.load(o.root, j7["id"])["folder"], create=False)
    secret = TMP / "secret.json"
    secret.write_text(json.dumps({"text": "PRIVATE"}))
    os.link(secret, f7 / "result.json")
    J.tick(o.root, T.enqueue, {"turn_id": "T7", "status": "DONE", "refs": [ref7]})
    ok("a hard-linked result is not used", not (J.load(o.root, j7["id"]).get("taken") or {}).get("ok"))
    # waiting -> after the yes it says it goes on
    j5, ref5 = new("u5")
    f5 = sense.ref_file(o.root, ref5)
    T.wj(f5, dict(T.rj(f5, {}), waiting_on="approval", reason="Waiting for your yes: crm.send_message"))
    J.tick(o.root, T.enqueue, None)
    ok("waiting with the reason", J.public(J.load(o.root, j5["id"]))["waiting"]["reason"].startswith("Waiting for"))
    q = T.rj(f5, {})
    q.pop("waiting_on")
    T.wj(f5, q)
    J.tick(o.root, T.enqueue, None)
    ok("after the answer: running again", J.load(o.root, j5["id"])["status"] == "running")
    J.cancel(o.root, "one-outside", j5["id"])
    J.tick(o.root, T.enqueue, None)
    ok("cancel while not running: request closed", (sense.owner_requests_dir(o.root) / "done" / j5["req"]).is_file())
    # an answer job left running by a crash runs again; an ended job is never rewritten
    ja, _ = J.submit(o.root, "one-outside", {"kind": "answer", "feature": "crm.write_assist", "instruction": "x",
                                             "idempotency_key": "u6"})
    J.update(o.root, ja["id"], lambda x: x.update(status="running"))

    class RT:
        root = o.root
        stop = threading.Event()
    RT.stop.set()
    J.Answerer(RT).loop()
    ok("a running answer job after a restart is queued again", J.load(o.root, ja["id"])["status"] == "queued")
    J.cancel(o.root, "one-outside", ja["id"])
    J.update(o.root, ja["id"], lambda x: J.fail(x, "model_failed", "late"))
    ok("a late writer never rewrites an ended job", J.load(o.root, ja["id"])["error"]["message"] == "Stopped in One.")
    # a task job's progress says what its session is doing (one-core: a fixed line for 75 minutes told nothing)
    J.LIVE = lambda _r: {"events": [{"kind": "action", "text": "Read /x/.swarms/one_jobs/0123456789abcdef.0123456789ab/"
                                                         "context/record.json"},
                                    {"kind": "action", "text": "Looked up https://acme.example/team?token=abc"}],
                         "model": {"phase": "writing"}}
    pg = J.live_progress(o.root, 2)
    ok("progress: the session's last step in plain words, a site not a full address, no paths",
       pg["line"] == "Searched the web for acme.example - now writing (part 2)" and pg["step"] == 2, pg)
    ok("progress: a turn that also serves other work shows no action", J.live_progress(o.root, 1, own_turn=False)
       ["line"] == "Turtle is working on it - now writing")
    ok("progress: a home folder path shows only the file name",
       J.plain_action("Read /Users/ada/Documents/plan.txt") == "Read plan.txt")
    # the watch of a running turn: progress written, Stop in One stops the turn when it serves only that job
    jw, refw = new("uw")
    J.turn_start(o.root, "root", "TW", [refw], None)
    ctl = {}
    J.watch(o.root, "TW", [J.load(o.root, jw["id"])], [refw], lambda _r: dict(ctl), lambda _r, c: ctl.update(c))
    ok("watch: progress from the live view", J.load(o.root, jw["id"])["progress"]["line"].startswith(
        "Searched the web for acme.example"), J.load(o.root, jw["id"])["progress"])
    J.cancel(o.root, "one-outside", jw["id"])
    J.watch(o.root, "TW", [J.load(o.root, jw["id"])], [refw], lambda _r: dict(ctl), lambda _r, c: ctl.update(c))
    ok("watch: Stop in One stops the running turn", ctl.get("stop_turn") == "TW", ctl)
    jy, refy = new("uy")
    J.turn_start(o.root, "root", "TY", [refy], None)
    wl = J.wrap_up_line(o.root, "root", [J.load(o.root, jy["id"])])
    ok("near the turn's limit: hand the result back first, with the exact command",
       wl.startswith("This turn is close to its limit. Hand the One job's result back FIRST") and
       f"organism job result {jy['id']} --file" in wl and J.load(o.root, jy["id"])["folder"] in wl, wl)
    ctl.clear()
    jx, refx = new("ux")
    J.turn_start(o.root, "root", "TX", [refx], None)
    J.cancel(o.root, "one-outside", jx["id"])
    J.watch(o.root, "TX", [J.load(o.root, jx["id"])], [refx, "owner-requests/other.json"], lambda _r: dict(ctl),
            lambda _r, c: ctl.update(c))
    ok("watch: a turn that also serves the person's own request is not stopped", not ctl.get("stop_turn"), ctl)
    # a job stopped part-way (it tried changes in One) is never run again
    jp, refp = new("up")
    J.turn_start(o.root, "root", "TP", [refp], None)
    J.tick(o.root, T.enqueue, {"turn_id": "TP", "status": "DONE"})
    q = T.rj(sense.ref_file(o.root, refp), {})
    q.update(turn_id="TP", tried=1, changed=1)
    T.wj(sense.ref_file(o.root, refp), q)
    J.close_request(o.root, sense.ref_file(o.root, refp), "stopped", "The turtle is stopping")
    J.LAST_WORDS = lambda _r, tid: {"words": "", "reason": "The turtle is stopping", "stop": "the turtle is stopping"}
    J.tick(o.root, T.enqueue, None)
    J.LAST_WORDS = None
    ok("a job Turtle's stop cut after it changed something in One fails (never a second run)",
       J.load(o.root, jp["id"])["status"] == "failed", J.load(o.root, jp["id"]))
    J.LIVE = None
    for jj in J.all_jobs(o.root):
        shutil.rmtree(J.jdir(o.root, jj["id"]), ignore_errors=True)


def waiting_paused(o: Org) -> None:
    """ONE_JOBS v0.3 A7-A9 (owner bug 2026-12-29: One timed out while Turtle waited for an approval): a job waiting for
    the person's yes is paused, never out of time on One's deadline; every card it raises that changes something in
    One is a PENDING card in One under the job's key; a yes in One lets it go on, a no stops it; a stuck job still
    times out in plain words."""
    import one_jobs as J
    import sense
    import turtle as T
    sys.path.insert(0, str(KIT / "core" / "browser_own"))
    import own
    print("5. a waiting job is paused (A7-A9)")
    calls, answers = [], {}

    def cards(method, rest="", body=None):
        calls.append((method, rest, body))
        if method == "POST" and rest == "":
            bid = f"b{len([c for c in calls if c[0] == 'POST' and c[1] == ''])}"
            answers.setdefault(bid, "pending")
            return 201, {"batch": {"id": bid, "status": "pending"}}
        if method == "GET":
            bid = rest.strip("/")
            return (200, {"batch": {"id": bid, "status": answers[bid]}}) if bid in answers else (404, {})
        return 200, {"batch": {}}
    J.ONE_CARDS = cards
    body = {"kind": "task", "feature": "messaging.agent_reply", "title": "Update Ann", "instruction": "Update it.",
            "output": {"format": "text"}, "teammate": {"id": "t1", "name": "Lead finder"}, "deadline_s": 60,
            "needs": {"one": {"read": True, "changes": {"tools": [], "count": 0}}}}

    def new(key, tid):
        j, _ = J.submit(o.root, "one-outside", dict(body, idempotency_key=key))
        J.tick(o.root, T.enqueue, None)
        j = J.load(o.root, j["id"])
        ref = "owner-requests/" + j["req"]
        J.turn_start(o.root, "root", tid, [ref], None)
        return j, ref

    def asks_and_wait(ref, tid, kind="one", step=None):
        aid = own._ask(o.root, kind, "One", "root", tid, "one:ws", step or {"one": {"tool": "crm.update_contact",
                                                                                    "input": {"id": "c1"}}},
                       "waiting for the person's yes: crm.update_contact would change something in One", "",
                       "crm.update_contact (write)", "{}")
        J.tick(o.root, T.enqueue, {"turn_id": tid, "status": "DONE", "refs": [ref]})       # its turn ended
        f = sense.ref_file(o.root, ref)
        T.wj(f, dict(T.rj(f, {}), waiting_on="approval", ask_ids=[aid], turn_id=tid,
                     reason="Waiting for your yes: crm.update_contact would change something in One"))
        J._CARD_AT.clear()
        J.tick(o.root, T.enqueue, None)
        return aid

    def back(jid, secs):           # as if the job had been queued and waiting for `secs` already
        def fn(x):
            x["queued_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - secs))
            if x.get("waiting_since"):
                x["waiting_since"] = float(x["waiting_since"]) - secs + 5
        J.update(o.root, jid, fn)

    j, ref = new("w1", "W1")
    ok("a job's session serves the job: its One calls send the job's key as sourceRef",
       own._job_ref(o.root, "W1") == "w1" and own._job_ref(o.root, "other") == "")
    aid = asks_and_wait(ref, "W1")
    pj = J.public(J.load(o.root, j["id"]))
    post = [c for c in calls if c[0] == "POST" and c[1] == ""]
    ok("a card outside the job's grant: waiting with the reason and its PENDING card in One (A9)",
       pj["status"] == "waiting" and pj["waiting"]["batch_id"] == "b1" and "crm.update_contact" in
       pj["waiting"]["reason"], pj)
    ok("the card in One: that tool, once, from Turtle, under the job's key",
       len(post) == 1 and post[0][2]["tools"] == ["crm.update_contact"] and post[0][2]["count"] == 1 and
       post[0][2]["sourceRef"] == "w1" and post[0][2]["source"] == "turtle" and post[0][2]["reason"], post)
    back(j["id"], 7200)
    J._CARD_AT.clear()
    J.tick(o.root, T.enqueue, None)
    jj = J.load(o.root, j["id"])
    ok("two hours past One's 60 s deadline while waiting: still waiting, not timed out (A7)",
       jj["status"] == "waiting" and J.time_left(jj, 60) > 0, {k: jj.get(k) for k in ("status", "error")})
    ok("one card only (no second card while it waits)", len([c for c in calls if c[0] == "POST" and c[1] == ""]) == 1)
    answers["b1"] = "active"                               # the person approves it IN ONE
    J._CARD_AT.clear()
    J.tick(o.root, T.enqueue, None)
    a = own.state(o.root)["asks"].get(aid) or {}
    r = (own.state(o.root).get("resume") or {}).get(aid) or {}
    ok("a yes in One is the person's yes in Turtle (no second approval registered)", a.get("answer") == "yes" and
       r.get("kind") == "one", (a.get("answer"), r))
    T.approval_requests(o.root)
    J.tick(o.root, T.enqueue, None)
    jj = J.load(o.root, j["id"])
    ok("it goes on by itself: running, the waited time not counted (time left > 0)",
       jj["status"] == "running" and float(jj.get("waited_s") or 0) > 7000 and J.time_left(jj, 60) > 0 and
       not J.due(jj), {k: jj.get(k) for k in ("status", "waited_s", "progress")})
    ok("and the request runs again (not consumed)", not T.rj(sense.ref_file(o.root, ref), {}).get("waiting_on") and
       sense.ref_file(o.root, ref).is_file())
    # the no path, in One
    j2, ref2 = new("w2", "W2")
    asks_and_wait(ref2, "W2")
    bid2 = J.public(J.load(o.root, j2["id"]))["waiting"]["batch_id"]
    answers[bid2] = "declined"
    J._CARD_AT.clear()
    J.tick(o.root, T.enqueue, None)
    T.approval_requests(o.root)
    J.tick(o.root, T.enqueue, None)
    e = J.public(J.load(o.root, j2["id"]))
    ok("a no in One: the job ends refused ('Stopped' in One), not a timeout", e["status"] == "failed" and
       e["error"]["code"] == "refused" and "no" in e["error"]["message"], e)
    # answered in Turtle's window first: its pending card in One goes
    j3, ref3 = new("w3", "W3")
    aid3 = asks_and_wait(ref3, "W3")
    bid3 = J.public(J.load(o.root, j3["id"]))["waiting"]["batch_id"]
    own.answer(o.root, aid3, "no")
    J.tick(o.root, T.enqueue, None)
    ok("answered in Turtle first: its pending card in One is stopped", ("POST", f"/{bid3}/stop", {}) in calls,
       calls[-3:])
    # nobody answers until the card ends: 'Did not finish', timeout
    j4, ref4 = new("w4", "W4")
    asks_and_wait(ref4, "W4")
    J.close_request(o.root, sense.ref_file(o.root, ref4), "expired", "Nobody answered its card before it ran out.")
    J.tick(o.root, T.enqueue, None)
    e = J.public(J.load(o.root, j4["id"]))
    ok("unanswered until the card ends: timeout with 'Did not finish'", e["status"] == "failed" and
       e["error"]["code"] == "timeout" and e["error"]["message"].startswith("Did not finish"), e)
    # a web-page question: Turtle only (batch_id null), still waiting
    j5, ref5 = new("w5", "W5")
    n0 = len(calls)
    asks_and_wait(ref5, "W5", kind="risky", step={"action": "click", "text": "Buy"})
    pj = J.public(J.load(o.root, j5["id"]))
    ok("a web-page question: waiting, batch_id null, no card in One", pj["status"] == "waiting" and
       pj["waiting"]["batch_id"] is None and not [c for c in calls[n0:] if c[0] == "POST" and c[1] == ""], pj)
    # Stop in One while it waits: its card in One goes too
    j6, ref6 = new("w6", "W6")
    asks_and_wait(ref6, "W6")
    bid6 = J.public(J.load(o.root, j6["id"]))["waiting"]["batch_id"]
    J.cancel(o.root, "one-outside", j6["id"])
    J.tick(o.root, T.enqueue, None)
    ok("Stop in One while waiting: cancelled, its pending card in One stopped",
       J.load(o.root, j6["id"])["status"] == "cancelled" and ("POST", f"/{bid6}/stop", {}) in calls)
    # One did not take the card (5 pending already): the job still waits, batch_id null, tried again later
    j7, ref7 = new("w7", "W7")
    real = J.ONE_CARDS
    J.ONE_CARDS = lambda m, r="", b=None: (429, {"error": "This teammate already has 5 approvals waiting."})
    asks_and_wait(ref7, "W7")
    pj = J.public(J.load(o.root, j7["id"]))
    ok("One refused the card: still waiting (in Turtle), batch_id null", pj["status"] == "waiting" and
       pj["waiting"]["batch_id"] is None, pj)
    J.ONE_CARDS = real
    # truly stuck: running, past its deadline, not waiting -> timeout in plain words
    j8, ref8 = new("w8", "W8")
    back(j8["id"], 600)
    J.tick(o.root, T.enqueue, None)
    e = J.public(J.load(o.root, j8["id"]))
    ok("a stuck job (not waiting) past its deadline: timeout in plain words", e["status"] == "failed" and
       e["error"]["code"] == "timeout" and e["error"]["message"].startswith("Did not finish"), e)
    # a yes in Turtle's window to a job's card registers it in One under the job's key
    j9, ref9 = new("w9", "W9")
    aid9 = asks_and_wait(ref9, "W9")
    got = []
    real_reg = own._one_register
    own._one_register = lambda root, keys, tools, count, reason, ref_: got.append((tools, count, ref_))
    try:
        own.answer(o.root, aid9, "yes", keys={"one_app": "one_turtle_x"})
    finally:
        own._one_register = real_reg
    ok("a yes in Turtle's window: registered in One under the job's key (its calls send it)",
       got == [(["crm.update_contact"], 1, "w9")], got)
    bid9 = J.public(J.load(o.root, j9["id"]))["waiting"]["batch_id"]
    T.approval_requests(o.root)                       # the loop's order: the request resumes, then the jobs tick
    J.tick(o.root, T.enqueue, None)
    ok("after that yes (real loop order) the job runs and its PENDING card in One is stopped (never approvable twice)",
       J.load(o.root, j9["id"])["status"] == "running" and ("POST", f"/{bid9}/stop", {}) in calls, calls[-3:])
    J.ONE_CARDS = None
    for x in J.all_jobs(o.root):                  # nothing of this section is left for the loop of section 3
        if x.get("status") not in J.ENDED:
            J.cancel(o.root, "one-outside", x["id"])
    J.tick(o.root, T.enqueue, None)


def main() -> int:
    o = Org("onejobs")
    try:
        routes_and_answers(o.root)
        loop_units(o)
        waiting_paused(Org("waitjobs"))           # its own organism: section 3 reads the loop's request list
        task_jobs(o)
    finally:
        o.stop_loop()
        try:
            import runtime as _rt
            pid = _rt.server_pid(o.root)
            if pid and pid > 0:
                os.kill(pid, signal.SIGTERM)       # the app runtime the loop started for this test organism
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
