#!/usr/bin/env python3
"""Coherent Turtle soak (docs/TURTLE.md): many turns in a row on one organism, with forced trouble in the middle.

Not part of run_all (it takes 15-30 minutes). Hermetic like tests/runtime/test_turtle.py: stub agent CLIs on three
providers (claude, codex, gemini), a temp organism, temp state, no network, no model, no money.

A driver keeps work arriving (member walls, owner messages, a member that starts another). Forced events, in order:
  1. a second loop is started              -> refused, the first keeps running
  2. an AI session opened by hand          -> the loop waits for it, then continues
  3. the loop is killed (kill -9) mid-turn -> restart waits for the orphan, records the recovery
  4. a provider usage limit                -> that provider's members wait until the stated reset, others run on
  5. a reboot (every process killed)       -> restart recovers, the interrupted member gets a recovery turn
  6. an owner decision mid-run             -> only that branch waits; the answer runs it next
Throughout, an independent monitor samples the process table every 50 ms (harness roots of this organism) and every
stub session writes its own start/end trace; both must show at most one session at any moment.

  python3 tests/soak/turtle_soak.py [--turns 200] [--out summary.json] [--seed 7]
"""
from __future__ import annotations

import argparse
import json
import os
import random
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "runtime"))
import test_turtle as T  # noqa: E402  (sets XDG_STATE_HOME and the hermetic harness names for this process)
import sense  # noqa: E402  (paths set by test_turtle)
import slot  # noqa: E402

MEMBERS = ["root", "steward-ops", "sub-billing", "sub-support", "sub-docs", "sub-data"]
PIPES = {"sub-support": "codex", "sub-docs": "codex", "sub-data": "gemini"}   # the rest use claude


class Monitor(T.Monitor):
    """The test's own monitor, minus sessions the test itself opens as 'the owner' (exclude): the turtle never starts
    those and, by design, does not kill them; it only refuses to start a turn while one is open."""

    def __init__(self, root):
        super().__init__(root)
        self.exclude: set[int] = set()
        self.over: list = []

    def run(self):
        while not self.stop.is_set():
            hs = self.watch.scan(self.root, self.oid)
            roots = [h for h in hs if h["root"] and h["pid"] not in self.exclude]
            if len(roots) > 1:
                self.over.append((time.time(), [(h["pid"], h.get("marker")) for h in roots]))
            self.max_roots = max(self.max_roots, len(roots))
            self.samples += 1
            time.sleep(0.05)


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


class Driver(threading.Thread):
    """Keeps work arriving: a wall to a random member every 1-3 s while fewer than 6 member walls are open."""

    def __init__(self, o, rng):
        super().__init__(daemon=True)
        self.o, self.rng = o, rng
        self.stop = threading.Event()
        self.paused = threading.Event()
        self.sent = 0
        self.skip = set()

    def open_walls(self):
        r = self.o.run("wall", "list", "--status", "PENDING", "--json", check=False)
        try:
            # addressee from the path walls/<from>-to-<to>/<file>; walls to the owner (reports, questions) are not work
            return [w for w in json.loads(r.stdout or "[]")
                    if not Path(w["file"]).parent.name.endswith("-to-owner")]
        except ValueError:
            return []

    def run(self):
        while not self.stop.is_set():
            time.sleep(self.rng.uniform(1, 3))
            if self.paused.is_set() or len(self.open_walls()) >= 6:
                continue
            to = self.rng.choice([m for m in MEMBERS[1:] if m not in self.skip])
            try:
                if self.rng.random() < 0.12:
                    self.o.run("wall", "write", "--from", "owner", "--to", to, "--type", "OWNER_INPUT", "--message",
                               f"owner note {self.sent}", "--cite", "F-CT-6: owner", "--anti-binder", "a",
                               "--why-rejected", "b", "--resurrection", "c")
                else:
                    src = "root" if to == "steward-ops" else self.rng.choice(["root", "steward-ops"])
                    self.o.wall(src, to, f"job {self.sent}")
                self.sent += 1
            except RuntimeError as e:
                log(f"driver: {str(e)[:200]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--turns", type=int, default=200)
    ap.add_argument("--out", default=str(T.TMP / "soak_summary.json"))
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    rng = random.Random(a.seed)
    t_start = time.time()
    events = []
    o = T.Org("soak")

    def event(name, ok_, extra=""):
        events.append({"event": name, "ok": bool(ok_), "at_turn": len(o.turns()), "extra": str(extra)[:300]})
        T.ok(name, ok_, extra)

    for n in ("sub-docs", "sub-data"):
        o.run("speciate", "subroot", n, "--binder", f"{n} works.", "--parent", "steward-ops")
    for m, p in PIPES.items():
        o.run("pipe", "set", m, p)
    o.set(root_turns_per_day=100000)
    for m in MEMBERS:
        o.stub(m, STUB_ACK="1", STUB_SLEEP="0.3")
    o.stub("sub-data", STUB_ACK="1", STUB_SLEEP="0.3", STUB_WATER="sub-docs")    # starts another (queued)
    mon = Monitor(o.root)
    mon.start()
    drv = Driver(o, rng)
    o.start_loop()
    drv.start()
    restarts = 0

    def at(n, secs=1800):
        return o.wait(lambda: len(o.turns()) >= n, secs)

    def until_working(member, after, secs=180):
        """a turn of member that STARTED after `after` (a status left from an earlier short turn does not count)"""
        return o.wait(lambda: o.loop_state().get("member") == member and o.loop_state().get("status") == "working"
                      and (sense._ts(o.loop_state().get("started_at")) or 0) >= int(after), secs)

    # 1. second loop
    at(25)
    log(f"event 1 at {len(o.turns())} turns: second loop")
    r = subprocess.run([str(T.ORG), "turtle", "run"], env=o.env, cwd=str(o.root), capture_output=True, text=True,
                       timeout=60)
    event("a second loop is refused, the first keeps running", r.returncode != 0 and o.loop.poll() is None,
          (r.returncode, r.stdout[-200:], r.stderr[-200:]))

    # 2. a session opened by hand
    at(40)
    log(f"event 2 at {len(o.turns())} turns: session opened by hand")
    hand = subprocess.Popen([str(T.STUBS / "claude")], cwd=str(o.root), env=dict(T.BASE_ENV, STUB_SLEEP="12"),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    mon.exclude.add(hand.pid)        # the owner's own session: not one the turtle started
    t_hand = time.time()
    event("the loop waits while a hand-opened session is open",
          o.wait(lambda: "already open" in str(o.loop_state().get("why")), 40), o.loop_state())
    hand.wait()
    t_hand_end = time.time()
    event("no turn started while the hand-opened session was open", not any(
        t_hand + 1 < (sense._ts(x["started_at"]) or 0) < t_hand_end - 1 for x in o.turns()))
    n0 = len(o.turns())
    event("it continues after that session closes", o.wait(lambda: len(o.turns()) > n0, 60))

    # 3. loop crash mid-turn
    at(60)
    log(f"event 3 at {len(o.turns())} turns: loop kill -9 mid-turn")
    t_set = time.time() + 1
    o.stub("sub-support", STUB_ACK="1", STUB_SLEEP="12")
    o.wall("root", "sub-support", "long job before the crash")
    event("long turn started", until_working("sub-support", t_set), o.loop_state())
    os.kill(o.loop.pid, signal.SIGKILL)
    o.loop.wait()
    o.stub("sub-support", STUB_ACK="1", STUB_SLEEP="0.3")
    o.start_loop()
    restarts += 1
    event("restart records the interrupted sub-support turn as recovered", o.wait(lambda: any(
        x.get("crashed_loop") and x["member"] == "sub-support" for x in o.turns()), 120))

    # 4. usage limit on the claude account
    at(90)
    log(f"event 4 at {len(o.turns())} turns: claude usage limit (reset in 20 s; held to reset + 2 min)")
    reset = int(time.time()) + 20
    o.stub("sub-billing", STUB_LIMIT=str(reset))
    o.wall("root", "sub-billing", "hits the limit")
    event("limit recorded", o.wait(lambda: any(x["member"] == "sub-billing" and x["outcome"] == "rate_limit"
                                               for x in o.turns()), 180))
    o.stub("sub-billing", STUB_ACK="1", STUB_SLEEP="0.3")
    hold = o.status()["holds"].get("claude-account", {})
    event("claude held until the stated reset (+2 min margin)", abs((hold.get("until") or 0) - (reset + 120)) < 5, hold)
    n_lim = len(o.turns())
    o.wall("root", "steward-ops", "claude member during the hold")
    for m in ("sub-support", "sub-docs", "sub-data"):          # work for the other providers during the hold
        o.wall("root" if m != "sub-data" else "steward-ops", m, "work while claude is held")
    o.wait(lambda: time.time() > reset + 125, 400)
    during = [x for x in o.turns()[n_lim:] if (sense._ts(x["started_at"]) or 0) < reset + 118]
    event("no claude member ran during the hold", not any(x["pipe"] == "claude" for x in during),
          [(x["member"], x["pipe"]) for x in during])
    event("codex and gemini members kept working during the hold", sum(1 for x in during if x["outcome"] == "ok") >= 3,
          len(during))
    event("after the reset the claude members run again without help", o.wait(
        lambda: any(x["pipe"] == "claude" and x["outcome"] == "ok" for x in o.turns()[n_lim:]), 180))

    # 5. reboot
    at(130)
    log(f"event 5 at {len(o.turns())} turns: reboot simulation")
    t_set = time.time() + 1
    o.stub("sub-docs", STUB_ACK="1", STUB_SLEEP="15")
    o.wall("root", "sub-docs", "interrupted by the reboot")
    event("turn running before the reboot", until_working("sub-docs", t_set), o.loop_state())
    drv.paused.set()
    for p in slot.marked(o.root, own=True):       # never another organism's session (review S7)
        try:
            os.kill(p, signal.SIGKILL)
        except ProcessLookupError:
            pass
    time.sleep(0.5)
    # SIGKILL skips the stubs' exit trap: write the end lines for killed sessions (they are dead now)
    for line in o.trace.read_text().splitlines():
        t_, k_, m_, pid_ = line.split()[:4]
        if k_ == "start" and f" end {m_} {pid_}" not in o.trace.read_text() and not os.path.exists(f"/proc/{pid_}"):
            with open(o.trace, "a") as fh:
                fh.write(f"{time.time()} end {m_} {pid_}\n")
    os.killpg(o.loop.pid, signal.SIGKILL)
    o.loop.wait()
    time.sleep(1)
    event("nothing holds the slot after the reboot", not slot.is_held(o.root))
    o.stub("sub-docs", STUB_ACK="1", STUB_SLEEP="0.3")
    n0 = len(o.turns())
    o.start_loop()
    restarts += 1
    drv.paused.clear()
    event("after the reboot the interrupted member gets a recovery turn", o.wait(
        lambda: any(x["member"] == "sub-docs" and "recover" in (x.get("kinds") or []) for x in o.turns()[n0:]), 120))

    # 6. owner decision mid-run
    at(160)
    log(f"event 6 at {len(o.turns())} turns: owner decision")
    drv.skip.add("sub-billing")
    o.stub("sub-billing", STUB_ACK="1", STUB_SLEEP="0.3", STUB_ASK="1", STUB_AGAIN="continue after the owner answers")
    o.wall("root", "sub-billing", "needs the owner")
    event("decision asked", o.wait(lambda: list((o.root / "walls/sub-billing-to-owner").glob("*OWNER_ADJUDICATION*")),
                                   180))
    o.stub("sub-billing", STUB_ACK="1", STUB_SLEEP="0.3")
    t_ask = time.time() + 1           # the asking turn itself started before this
    n_ask = len(o.turns())
    at(n_ask + 12)
    after = [x for x in o.turns() if (sense._ts(x["started_at"]) or 0) > t_ask]
    event("the waiting branch does not run while the decision is open",
          len(after) >= 8 and not any(x["member"] == "sub-billing" for x in after), [x["member"] for x in after])
    dec = sorted((o.root / "walls/sub-billing-to-owner").glob("*OWNER_ADJUDICATION*"))[-1]
    o.run("decide", str(dec.relative_to(o.root)), "--yes")
    t_dec = time.time() + 1           # a turn already running when the answer landed is not 'next'
    nxt = lambda: [x for x in o.turns() if (sense._ts(x["started_at"]) or 0) > t_dec]   # noqa: E731
    event("the answer runs that member next", o.wait(lambda: len(nxt()) >= 1, 90)
          and nxt()[0]["member"] == "sub-billing" and "owner" in nxt()[0]["kinds"],
          [(x["member"], x["kinds"]) for x in nxt()[:2]])
    drv.skip.discard("sub-billing")

    at(a.turns, 3600)
    log(f"reached {len(o.turns())} turns; draining")
    drv.stop.set()
    drv.join()
    o.wait(o.resting, 300)
    o.stop_loop()
    mon.stop.set()
    mon.join()

    turns = o.turns()
    per = {m: sum(1 for x in turns if x["member"] == m) for m in MEMBERS}
    outcomes = {}
    for x in turns:
        outcomes[x["outcome"]] = outcomes.get(x["outcome"], 0) + 1
    loop_rss = [x["memory"]["loop_rss_mb"] for x in turns if (x.get("memory") or {}).get("loop_rss_mb")]
    first, last = (loop_rss[:20], loop_rss[-20:]) if loop_rss else ([0], [0])
    left = drv.open_walls()
    T.ok(f"at least {a.turns} turns", len(turns) >= a.turns, len(turns))
    T.ok("monitor: never more than one session (process table)", mon.max_roots <= 1, (mon.max_roots, mon.samples))
    T.ok("trace: never more than one session (sessions' own start/end)", T.overlap(o.trace) <= 1, T.overlap(o.trace))
    T.ok("every turn has a one-line reason", all(x.get("why") for x in turns))
    T.ok("every member had turns (no starvation)", all(v >= 5 for v in per.values()), per)
    T.ok("no turn ended unknown", "unknown" not in outcomes, outcomes)
    T.ok("loop memory flat (last 20 vs first 20 turns, +8 MB max)", max(last) <= max(first) + 8, (first, last))
    T.ok("work sent was done (no open member walls left)", not left, left[:5])
    summary = {"turns": len(turns), "per_member": per, "outcomes": outcomes, "monitor_samples": mon.samples,
               "monitor_max_roots": mon.max_roots, "monitor_over": mon.over[:5], "trace_max_overlap": T.overlap(o.trace),
               "walls_sent_by_driver": drv.sent, "events": events, "loop_restarts": restarts,
               "loop_rss_mb": {"min": min(loop_rss or [0]), "max": max(loop_rss or [0])},
               "seconds": round(time.time() - t_start), "passed": T.PASS, "failed": T.FAIL}
    Path(a.out).write_text(json.dumps(summary, indent=1))
    print(json.dumps(summary, indent=1))
    print(f"turtle_soak: {T.PASS} passed, {T.FAIL} failed")
    return 1 if T.FAIL else 0


if __name__ == "__main__":
    rc = 1
    try:
        rc = main()
    finally:
        for org in T.ORGS:
            try:
                org.stop_loop()
            except Exception:
                pass
        if not os.environ.get("KEEP_TMP"):
            import shutil
            shutil.rmtree(T.TMP, ignore_errors=True)
        else:
            print(f"kept {T.TMP}")
    sys.exit(rc)
