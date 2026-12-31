#!/usr/bin/env python3
# test-timeout: 1500
"""0.2.4-test.2 (owner 2026-12-28, on 0.2.4-test.1): "After batch approval, none of my tasks are going through. I asked
it to continue multiple times. It looks like it's working for a bit and then shows that task is done."

A session that asks the person on a card ends its turn as it is told; that end is not the request being done.
A real turtle loop with stub agent CLIs:
  - a request whose session ended on an unanswered card shows "waiting for your yes" (never done) and does not run
    again by itself while the card waits;
  - after the person's yes the SAME request runs again with the approval named in its prompt, then is done;
  - after a no it ends as stopped, with "You said no to ..." (never done);
  - a request whose sessions tried changes and none went through ends as not finished, saying so (Results too);
  - answers in words (a question, a poem) are still simply done;
  - a yes given while the asking session still runs makes the request run again (not a fake done);
  - "Approved, go" while the card is open waits on the same card; one yes runs both;
  - an approved job attached to a session covers its re-ask in other words; a follow-up message keeps the earlier
    grant (minus what it refuses, counters kept); two cards from one session: one run after both are answered.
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
sys.path[:0] = [str(KIT / "core" / "turtle"), str(KIT / "lib"), str(KIT / "core" / "registry"),
                str(KIT / "core" / "pillars"), str(KIT / "core" / "model"), str(KIT / "core" / "browser_own")]
ORG = KIT / "bin" / "organism"
STUBS = KIT / "tests" / "runtime" / "stub_bin"
TMP = Path(tempfile.mkdtemp(prefix="seedling-nofakedone-test."))
os.environ["XDG_STATE_HOME"] = str(TMP / "state")
os.environ["ORGANISM_MACHINE_DIR"] = str(TMP / "machine")
PASS = FAIL = 0
ORGS: list = []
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
import organism_common as _oc  # noqa: E402
for _k in ("ORGANISM_TURN", *getattr(_oc, "SESSION_MARKERS", ())):     # this process answers as the person
    os.environ.pop(_k, None)
(TMP / "machine").mkdir(parents=True, exist_ok=True)
(TMP / "machine" / "machine.json").write_text('{"slot_scope": "organism"}\n')

# the session's card: what the One broker does when a session asks for a batch job (own._ask), for the turn running now
ASK_PY = TMP / "ask_card.py"
ASK_PY.write_text(f"""
import json, os, sys
from pathlib import Path
sys.path[:0] = [{str(KIT / 'core' / 'browser_own')!r}, {str(KIT / 'core' / 'turtle')!r}, {str(KIT / 'lib')!r}]
import own
root = Path(os.environ["ORGANISM_ROOT"])
cur = json.loads((root / ".organism" / "turtle" / "current.json").read_text())
spec = {{"what": "add the people to the CRM", "sites": [], "count": 3, "source": "", "also": []}}
aid = own._ask(root, "batch", "One", os.environ.get("ORGANISM_MEMBER") or "root", cur["turn_id"], "",
               {{"batch": spec, "key": own.spec_key(os.environ.get("ORGANISM_MEMBER") or "root", spec)}},
               "it is a batch job", "", "do a batch job: add the people to the CRM", "up to 3 changes")
(Path({str(TMP)!r}) / "asked.txt").open("a").write(aid + "\\n")
""")


ASK_WAIT_PY = TMP / "ask_card_wait.py"           # asks, then keeps the session alive 8 s (the person answers meanwhile)
ASK_WAIT_PY.write_text(ASK_PY.read_text() + "\nimport time\ntime.sleep(8)\n")
FAIL_PY = TMP / "one_change_failed.py"           # what the One broker logs when a change it tried did not go through
FAIL_PY.write_text(f"""
import os, sys
from pathlib import Path
sys.path[:0] = [{str(KIT / 'core' / 'one')!r}, {str(KIT / 'core' / 'browser_own')!r}, {str(KIT / 'core' / 'turtle')!r},
                {str(KIT / 'lib')!r}]
import one
one.log(Path(os.environ["ORGANISM_ROOT"]), member=os.environ.get("ORGANISM_MEMBER") or "root",
        tool="crm.create_contact", kind="write", result="One said 400: Give this contact a name.")
""")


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
        self.run("turtle", "on")
        for k, v in dict(idle_max_sec=1, watch_sec=0.5, stall_minutes=5, orphan_grace_sec=20,
                         max_turns_per_hour=10000, root_cadence="needed").items():
            self.run("turtle", "set", k, str(v))
        self.loop = None
        ORGS.append(self)

    def run(self, *a, env=None, cwd=None, check=True):
        r = subprocess.run([str(ORG), *a], capture_output=True, text=True, env=env or self.env,
                           cwd=str(cwd or self.root), timeout=180, stdin=subprocess.DEVNULL)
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


def asked() -> list[str]:
    p = TMP / "asked.txt"
    return p.read_text().split() if p.exists() else []


def unit() -> None:
    import turtle as T
    print("continue words")
    for w in ("continue", "Continue please", "ok continue", "please go on", "keep going", "go ahead",
              "I approved it, go ahead", "yes, carry on", "finish the job", "try again"):
        ok(f"'{w}' is a continue", T.continue_words(w))
    for w in ("continue to send the invoices to all clients in the folder and then also delete the old ones please now",
              "add Ann to my CRM", "what did you do?", "do not continue", ""):
        ok(f"'{w[:40]}' is not a continue", not T.continue_words(w))


def main() -> int:
    unit()
    import own
    import turtle as T
    o = Org("nfd")
    o.stub("root", STUB_PY=str(ASK_PY), STUB_NOOP="1", STUB_RESULT_TEXT="I asked for your approval on a card.")
    print("1. a session that ends on a card: the request waits for the person's yes, never 'done'")
    rid = o.ask("Add Ann, Bo and Cy to my CRM as contacts")
    o.start_loop()
    ok("the session ran and asked on a card", o.wait(lambda: len(o.turns()) >= 1 and asked(), 90), o.turns())
    ok("the request shows waiting for your yes",
       o.wait(lambda: o.row(rid).get("waiting_on") == "approval", 30), o.row(rid))
    r = o.row(rid)
    ok("its state is waiting, not done", r.get("state") == "waiting", r)
    ok("the reason names what it waits for", "Waiting for your yes" in str(r.get("reason")) and
       "add the people to the CRM" in str(r.get("reason")), r)
    time.sleep(6)
    ok("it does not run again while the card waits", len(o.turns()) == 1, [t["turn_id"] for t in o.turns()])
    ok("the app does not say the turtle cannot start", not (o.app().get("waiting_on") or {}).get("requests"),
       o.app().get("waiting_on"))
    res1 = next((x for x in o.app().get("results") or [] if x.get("turn_id") == o.turns()[0]["turn_id"]), {})
    ok("Results says it waits for your yes, not finished", res1.get("outcome") == "waiting_for_yes", res1)

    print("2. the person says yes: the same request runs again with the approval, then it is done")
    o.stub("root")                                        # this session does the work (writes, reports)
    a = own.answer(o.root, asked()[0], "yes")
    ok("the yes is recorded", a.get("answer") == "yes", a)
    ok("a second session runs", o.wait(lambda: len(o.turns()) >= 2, 60), o.turns())
    ok("the request is done", o.wait(lambda: o.row(rid).get("state") == "done", 60), o.row(rid))
    ok("the resumed session was told the person said yes", "said YES" in o.argv_text("root"), o.argv_text("root")[-800:])
    ok("the resumed session served the person's own request", any(rid in json.dumps(t.get("refs")) for t in
                                                                  o.turns()[1:]), [t.get("refs") for t in o.turns()])
    time.sleep(5)
    ok("no extra resume session after it", len(o.turns()) == 2, [t["turn_id"] for t in o.turns()])

    print("3. the person says no: it ends as stopped, with the reason")
    o.stub("root", STUB_PY=str(ASK_PY), STUB_NOOP="1")
    n0, k0 = len(o.turns()), len(asked())
    rid2 = o.ask("Add Dee to my CRM")
    ok("its session asked", o.wait(lambda: len(asked()) > k0 and len(o.turns()) > n0, 60))
    ok("waiting for the yes", o.wait(lambda: o.row(rid2).get("waiting_on") == "approval", 30), o.row(rid2))
    own.answer(o.root, asked()[-1], "no")
    ok("after the no it is stopped, not done", o.wait(lambda: o.row(rid2).get("state") == "stopped", 30), o.row(rid2))
    ok("it says you said no", "You said no" in str(o.row(rid2).get("reason")), o.row(rid2))
    time.sleep(4)
    ok("nothing runs after the no", len(o.turns()) == n0 + 1, len(o.turns()))

    print("3b. nobody answers the card: it ends as expired, not stopped by you")
    o.stub("root", STUB_PY=str(ASK_PY), STUB_NOOP="1")
    k0 = len(asked())
    ridx = o.ask("Add Ida to my CRM")
    ok("waiting for the yes", o.wait(lambda: o.row(ridx).get("waiting_on") == "approval" and len(asked()) > k0, 60))
    with own.state_lock(o.root):
        d = own.state(o.root)
        d["asks"][asked()[-1]]["ts"] = time.time() - own.BATCH_TTL - 5
        own._wj(own._sd(o.root) / own.STATE, d)
    ok("it ends as not finished with the reason", o.wait(lambda: o.row(ridx).get("state") == "failed", 30) and
       o.row(ridx).get("outcome") == "expired" and "Nobody answered" in str(o.row(ridx).get("reason")), o.row(ridx))

    print("4. it tried a change and nothing went through: not 'done'")
    o.stub("root", STUB_PY=str(FAIL_PY), STUB_NOOP="1", STUB_RESULT_TEXT="All set.")
    rid3 = o.ask("Add Eve to my CRM")
    ok("it ended", o.wait(lambda: o.row(rid3).get("state") in ("done", "failed", "stopped"), 60), o.row(rid3))
    r3 = o.row(rid3)
    ok("shown as not finished", r3.get("state") == "failed" and r3.get("outcome") == "no_change", r3)
    ok("the reason says nothing was changed and quotes it", "nothing was changed" in str(r3.get("reason")) and
       "All set." in str(r3.get("reason")), r3)
    res = next((x for x in o.app().get("results") or [] if x.get("turn_id") == r3.get("turn_id")), {})
    ok("Results does not say it finished", res.get("outcome") == "no_change", res)

    print("5. answers in words are simply done (a question; 'write me a poem'; a loop with nothing to do)")
    o.stub("root", STUB_NOOP="1", STUB_RESULT_TEXT="Here it is.")
    rid4 = o.ask("What is in my CRM?")
    ok("a question: done", o.wait(lambda: o.row(rid4).get("state") == "done", 60), o.row(rid4))
    rid5 = o.ask("Write me a short poem about turtles")
    ok("a poem: done", o.wait(lambda: o.row(rid5).get("state") == "done", 60), o.row(rid5))

    print("6. the yes comes while the session still runs: the request runs again for it (no fake done)")
    o.stub("root", STUB_PY=str(ASK_WAIT_PY), STUB_NOOP="1")
    n0, k0 = len(o.turns()), len(asked())
    rid6 = o.ask("Add Fay to my CRM")
    ok("its session asked", o.wait(lambda: len(asked()) > k0, 60))
    own.answer(o.root, asked()[-1], "yes")             # the session is still running (it waits 8 s)
    o.stub("root")
    ok("the request runs again and is done", o.wait(lambda: o.row(rid6).get("state") == "done", 90), o.row(rid6))
    ok("two sessions served it (asked, then carried out)", len(o.turns()) == n0 + 2, len(o.turns()) - n0)
    ok("the second was told the person said yes", "said YES" in o.argv_text("root"), o.argv_text("root")[-500:])

    print("7. 'Approved, go' while the card is open: the same card, one yes runs both")
    o.stub("root", STUB_PY=str(ASK_PY), STUB_NOOP="1")
    n0, k0 = len(o.turns()), len(asked())
    rid7 = o.ask("Add Gus and Hal to my CRM")
    ok("waiting for the yes", o.wait(lambda: o.row(rid7).get("waiting_on") == "approval", 60), o.row(rid7))
    rid8 = o.ask("Approved, go")
    ok("the 'go' waits for the same card", o.wait(lambda: o.row(rid8).get("waiting_on") == "approval", 60), o.row(rid8))
    ok("still one card", len(set(asked()[k0:])) == 1, asked()[k0:])
    o.stub("root")
    own.answer(o.root, asked()[-1], "yes")
    ok("both are done after one yes", o.wait(lambda: o.row(rid7).get("state") == "done" and
                                          o.row(rid8).get("state") == "done", 90), (o.row(rid7), o.row(rid8)))
    print("7b. the session hits its time limit with a card open: it waits for the yes, no recovery session meanwhile")
    o.run("turtle", "set", "turn_minutes", "1")
    LONG_PY = TMP / "ask_card_long.py"
    LONG_PY.write_text(ASK_PY.read_text() + "\nimport time\ntime.sleep(700)\n")
    o.stub("root", STUB_PY=str(LONG_PY), STUB_NOOP="1")
    n0, k0 = len(o.turns()), len(asked())
    rid9 = o.ask("Add Ivy to my CRM")
    ok("stopped at the limit, waiting for the yes", o.wait(lambda: o.row(rid9).get("waiting_on") == "approval", 560),
       o.row(rid9))
    time.sleep(8)
    ok("no recovery session while it waits", len(o.turns()) == n0 + 1, [t.get("why") for t in o.turns()[n0:]])
    o.run("turtle", "set", "turn_minutes", "45")
    o.stub("root")
    own.answer(o.root, asked()[-1], "yes")
    ok("after the yes it runs again and is done", o.wait(lambda: o.row(rid9).get("state") == "done", 90), o.row(rid9))

    print("7c. loop guard (owner 2026-12-29): still blocked after the person's yes twice -> one plain stop, no circling")
    RISKY_PY = TMP / "ask_risky.py"                  # every session pauses on a browser step (a new card each time)
    RISKY_PY.write_text(ASK_PY.read_text().split("spec = ")[0] + (
        'aid = own._ask(root, "risky", "mail.example", os.environ.get("ORGANISM_MEMBER") or "root", cur["turn_id"], '
        '"https://mail.example/", {"click": {"role": "button", "name": "Send"}}, "it may send or publish something", '
        '"", "press Send", "")\n'
        f'(Path({str(TMP)!r}) / "asked.txt").open("a").write(aid + "\\n")\n'))
    o.stub("root", STUB_PY=str(RISKY_PY), STUB_NOOP="1", STUB_RESULT_TEXT="Still pausing despite the YES note.")
    n0, k0 = len(o.turns()), len(asked())
    rid10 = o.ask("Send the update to Jo")
    ok("first card: waiting", o.wait(lambda: o.row(rid10).get("waiting_on") == "approval" and len(asked()) > k0, 60),
       o.row(rid10))
    own.answer(o.root, asked()[-1], "yes")
    ok("the same step blocked again after the yes: the request stops with one plain line", o.wait(
        lambda: o.row(rid10).get("outcome") == "blocked", 90), o.row(rid10))
    r10 = o.row(rid10)
    ok("it says it was still blocked after your yes", "still blocked after your yes" in str(r10.get("reason")), r10)
    ok("no card is left open for it", not [a for a in own.state(o.root)["asks"].values()
                                         if not a.get("answer") and a.get("kind") == "risky"],
       [a for a in own.state(o.root)["asks"].values() if not a.get("answer")])
    time.sleep(5)
    ok("the resumed session was told plainly it is approved", "APPROVED" in o.argv_text("root") and
       "do not look into how approvals work" in o.argv_text("root"), o.argv_text("root")[-600:])
    ok("nothing runs after the stop (2 sessions in all)", len(o.turns()) == n0 + 2, len(o.turns()) - n0)
    print("7d. a DIFFERENT new card after a yes still asks once (a legitimate second approval is not stopped)")
    n0, k0 = len(o.turns()), len(asked())
    RISKY2 = TMP / "ask_risky2.py"                   # each session asks about another site's button
    RISKY2.write_text(RISKY_PY.read_text().replace('"mail.example", ', 'cur["turn_id"][-6:] + ".example", '))
    o.stub("root", STUB_PY=str(RISKY2), STUB_NOOP="1")
    rid11 = o.ask("Send the update to Kim")
    ok("first card", o.wait(lambda: o.row(rid11).get("waiting_on") == "approval" and len(asked()) > k0, 60))
    own.answer(o.root, asked()[-1], "yes")
    ok("a different card after the yes: waiting again, not stopped", o.wait(
        lambda: len(asked()) > k0 + 1 and o.row(rid11).get("waiting_on") == "approval", 90), o.row(rid11))
    own.answer(o.root, asked()[-1], "no")
    ok("then a no ends it as stopped", o.wait(lambda: o.row(rid11).get("state") == "stopped", 60), o.row(rid11))
    o.stop_loop()

    print("8. units: re-ask in other words, follow-up keeps the grant, two cards one yes")
    sp = {"what": "Import 103 leads into One CRM", "sites": [], "count": 0, "source": "leads.csv", "also": [],
          "one": {"tools": ["crm.create_company", "crm.create_contact"],
                  "kinds": {"crm.create_company": "write", "crm.create_contact": "write"}, "count": 206}}
    key = own.spec_key("root", sp)
    with own.state_lock(o.root):
        d = own.state(o.root)
        d["batches"][key] = {**sp, "used": 0, "one_used": 0, "at": time.time(), "member": "root"}
        d["batch_active"]["tR"] = key                     # attached by the loop (resume / continue)
        own._wj(own._sd(o.root) / own.STATE, d)
    other = {"what": "Import 103 leads as companies and contacts only, no sends", "sites": [], "count": 0,
             "source": "leads.csv", "also": []}
    one_part = {"tools": ["crm.create_contact"], "kinds": {"crm.create_contact": "write"}, "count": 103}
    r = own.batch_request(o.root, "root", "tR", other, one_part)
    ok("the re-ask in other words is the attached job (no second card)", r.get("approved") and r.get("attached"), r)
    try:
        own.batch_request(o.root, "root", "tR", {**other, "source": "other.csv"}, one_part)
        ok("another file asks", False)
    except own.Paused:
        ok("another file asks", True)
    try:
        own.batch_request(o.root, "root", "tR", other, {"tools": ["crm.send_message"],
                                                         "kinds": {"crm.send_message": "send"}, "count": 1})
        ok("a tool not approved asks", False)
    except own.Paused:
        ok("a tool not approved asks", True)
    try:
        own.batch_request(o.root, "root", "tR", other, {**one_part, "count": 300})
        ok("more changes than approved asks", False)
    except own.Paused:
        ok("more changes than approved asks", True)
    # 0.2.4-test.3 (owner: "asked again for an already-approved import"): the same file's job, nothing more than
    # approved, in a session serving only the person's requests is the job they approved; with task-written input
    # (or another file: above) it asks
    own.note_turn_reqs(o.root, "tMIX", ["R9.json"], True)
    try:
        own.batch_request(o.root, "root", "tMIX", other, one_part)
        ok("a session with task-written input the job is not attached to asks", False)
    except own.Paused:
        ok("a session with task-written input the job is not attached to asks", True)
    try:
        own.batch_request(o.root, "root", "tNOT", other, one_part)       # no record of serving the person's request
        ok("a session with no record of the person's request asks", False)
    except own.Paused:
        ok("a session with no record of the person's request asks", True)
    own.note_turn_reqs(o.root, "tOWN", ["R8.json"], False)
    r = own.batch_request(o.root, "root", "tOWN", other, one_part)
    ok("a session of the person's own requests gets the same file's approved job", r.get("approved") and
       own.bkey(o.root, "tOWN") == key, r)
    g = own.set_grant(o.root, "root", "add all of these leads into my One CRM and email each of them", "tA")
    with own.state_lock(o.root):
        d = own.state(o.root)
        d["grants"]["root"]["left"] = 150
        own._wj(own._sd(o.root) / own.STATE, d)
    g2 = own.follow_grant(o.root, "root", "This is the csv with the leads\n\nFile: /x/received/leads.csv", "tB")
    ok("a follow-up that brings the file keeps the grant", g2 and g2["id"] == g["id"] and g2["turn"] == "tB" and
       set(g2["kinds"]) == {"write", "send"}, g2)
    ok("its counters go on (never renewed)", g2["left"] == 150, g2)
    g3 = own.follow_grant(o.root, "root", "continue", "tC", mixed=True, go_on=True)
    ok("'continue' keeps it, narrowed by mixed input", g3["id"] == g["id"] and g3["mixed"], g3)
    g4 = own.follow_grant(o.root, "root", "What is in my CRM? Summarize the newest leads", "tD")
    ok("a question or another topic gets no grant", g4["id"] != g["id"] and g4["kinds"] == [], g4)
    g5 = own.follow_grant(o.root, "root", "delete the old contacts", "tE")
    ok("new change words govern", g5["kinds"] == ["delete"], g5)
    sendjob = {"what": "send the intro to 3 leads", "sites": [], "count": 0, "source": "", "also": [],
               "one": {"tools": ["crm.send_message"], "kinds": {"crm.send_message": "send"}, "count": 3}}
    reqjob = {"what": "as you asked: add", "sites": [], "count": 0, "source": "", "also": [],
              "one": {"tools": ["crm.create_contact"], "kinds": {"crm.create_contact": "write"}, "count": 3}}
    with own.state_lock(o.root):
        d = own.state(o.root)
        d["batches"] = {"job:send": {**sendjob, "used": 0, "one_used": 0, "at": time.time() - 60, "member": "root"},
                        "asked:req": {**reqjob, "used": 0, "one_used": 0, "at": time.time() - 30, "member": "root",
                                      "by_request": True}}
        own._wj(own._sd(o.root) / own.STATE, d)
    own.set_grant(o.root, "root", "don't send anything yet, just add them", "tF")
    T.continue_batches(o.root, "root", "tG")
    ok("'continue' never revives a job the person's newer words refuse", own.bkey(o.root, "tG") == "asked:req",
       own.state(o.root)["batch_active"])
    T.continue_batches(o.root, "root", "tH", mixed=True)
    ok("a turn with task-written input gets no request-approved job", own.bkey(o.root, "tH") == "",
       own.state(o.root)["batch_active"])
    cA = {"what": "Import 103 leads into my CRM site", "sites": ["crm.example"], "count": 103, "source": "leads.csv",
          "also": []}
    cB = {**cA, "what": "Import the leads as contacts only"}
    k1 = own._ask(o.root, "batch", "One", "root", "tI", "", {"batch": cA, "key": own.spec_key("root", cA)}, "", "", "A", "")
    k2 = own._ask(o.root, "batch", "One", "root", "tJ", "", {"batch": cB, "key": own.spec_key("root", cB)}, "", "", "B", "")
    with own.state_lock(o.root):
        d = own.state(o.root)
        d["resume"] = {}
        own._wj(own._sd(o.root) / own.STATE, d)
    cC = {**cA, "what": "post 3 reminders named in a wall", "source": ""}
    k3 = own._ask(o.root, "batch", "One", "root", "tK", "", {"batch": cC, "key": own.spec_key("root", cC)}, "", "", "C", "")
    own.note_turn_reqs(o.root, "tI", ["R1.json"], False)
    own.note_turn_reqs(o.root, "tJ", ["R2.json", "R1.json"], False)     # "Approved, go" continues R1
    own.note_turn_reqs(o.root, "tK", ["R3.json"], True)                 # another task, with a wall
    own.answer(o.root, k1, "yes")
    st = own.state(o.root)
    ok("a yes also answers the open card of the same work asked in other words", st["asks"][k2].get("answer") ==
       "yes (same job)" and st["resume"].get(k2, {}).get("key") == own.spec_key("root", cA), st["asks"][k2])
    ok("never a card of other work that merely fits the job", not st["asks"][k3].get("answer"), st["asks"][k3])
    ok("a file in another folder is another file", not own.job_covers({**cA, "used": 0}, {**cA, "source": "/tmp/w/leads.csv"})
       and own.job_covers({**cA, "used": 0, "source": "/Users/x/leads.csv"}, {**cA, "source": "leads.csv"}), "")
    sendjob2 = {**sendjob, "what": "send intro (2)"}
    own.set_grant(o.root, "root", "add the leads and email each of them", "tL")
    with own.state_lock(o.root):
        d = own.state(o.root)
        d["batches"] = {"job:send2": {**sendjob2, "used": 0, "one_used": 0, "at": time.time() - 5, "member": "root"}}
        own._wj(own._sd(o.root) / own.STATE, d)
    own.follow_grant(o.root, "root", "Here is the csv, don't send anything yet\n\nFile: /x/leads.csv", "tM")
    own.follow_grant(o.root, "root", "continue", "tN", go_on=True)
    T.continue_batches(o.root, "root", "tN")
    ok("a refusal in a follow-up that kept the grant still stops the older send job", own.bkey(o.root, "tN") == "",
       own.state(o.root)["batch_active"])
    spx = {"what": "add 2 people", "sites": [], "count": 2, "source": "", "also": []}
    a1 = own._ask(o.root, "batch", "One", "root", "tX", "", {"batch": spx, "key": own.spec_key("root", spx)},
                  "it is a batch job", "", "do a batch job: add 2 people", "")
    a2 = own._ask(o.root, "batch", "One", "root", "tY", "", {"batch": spx, "key": own.spec_key("root", spx)},
                  "it is a batch job", "", "do a batch job: add 2 people", "")
    ok("a later session asking the same open card gets the same card", a1 == a2, (a1, a2))
    ok("both sessions wait on it", [x["id"] for x in T.pending_asks(o.root, "tY")] == [a1], T.pending_asks(o.root, "tY"))
    own.answer(o.root, a1, "yes")
    ok("the resume record knows both sessions", own.state(o.root)["resume"][a1].get("turns") == ["tX", "tY"],
       own.state(o.root)["resume"][a1])
    ok("a yes unused by the asking session goes to its request", T.unused_yes(o.root, "tY", "r.json") == [a1] and
       own.state(o.root)["resume"][a1]["req"] == "r.json", own.state(o.root)["resume"][a1])
    with own.state_lock(o.root):                       # (the records above point at a request file that is not there)
        d = own.state(o.root)
        d["resume"] = {}
        own._wj(own._sd(o.root) / own.STATE, d)
    spz = {"what": "two cards", "sites": [], "count": 1, "source": "", "also": []}
    b1 = own._ask(o.root, "batch", "One", "root", "tZ", "", {"batch": spz, "key": own.spec_key("root", spz)}, "", "", "c1", "")
    b2 = own._ask(o.root, "one", "One", "root", "tZ", "one:x", {"one": {"tool": "crm.create_contact", "input": {}}},
                  "", "", "c2", "")
    od = Path(os.environ["XDG_STATE_HOME"]) / "organism"
    rq = next(od.glob("*/turtle/requests")) / "2026-12-28T00-00-00Z_owner_input_root_twocards.json"
    rq.write_text(json.dumps({"member": "root", "kind": "owner_input", "why": "add one", "by": "owner",
                              "waiting_on": "approval", "ask_ids": [b1, b2], "turn_id": "tZ"}))
    own.answer(o.root, b1, "yes")
    ok("two cards, one yes: nothing runs yet (no separate resume session)", T.resume_after_yes(o.root) == [] and
       json.loads(rq.read_text()).get("waiting_on") == "approval", json.loads(rq.read_text()))
    own.answer(o.root, b2, "no")
    T.resume_after_yes(o.root)
    ok("after the second answer the request runs again (one run)", not json.loads(rq.read_text()).get("waiting_on"),
       json.loads(rq.read_text()))
    return 1 if FAIL else 0


if __name__ == "__main__":
    rc = 1
    try:
        rc = main()
    finally:
        for o_ in ORGS:
            o_.stop_loop()
        print(f"test_no_fake_done_024: {PASS} passed, {FAIL} failed")
        if os.environ.get("KEEP_TMP") != "1":
            shutil.rmtree(TMP, ignore_errors=True)
        else:
            print("kept", TMP)
    sys.exit(rc)
