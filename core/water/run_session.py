#!/usr/bin/env python3
"""run_session.py <member> <pipe> <model|-> <log> -- <agent command ...>  (started by `organism water`, not by hand)

Runs one member session and keeps the files that answer "is it alive, is it stuck, what did it cost":
  - the member's .swarms/state.json `heartbeat` at start and at exit (pid, pipe, started_at, ended_at, rc);
  - .organism/run/heartbeats/<member>.json every ORGANISM_PULSE_SEC seconds (default 30) while it runs:
    last_pulse plus last_output_at (when the session last wrote to its log; an old value on a live session = stuck);
  - at exit: logs/usage.jsonl (seconds, tokens/cost where the pipe reports them, and `outcome`: what happened in
    plain words, from lib/session_outcome.py), logs/water_audit.jsonl
    `exited`, and a `session_exited` event in .organism/events.jsonl.
Signals sent to this process (TERM, INT, HUP) are passed to the agent. Exit code = the agent's exit code.
The pulse goes to its own file because the member edits state.json itself; state.json is touched only twice.
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(KIT / "lib"), str(KIT / "core" / "registry")]
import organism_common as oc  # noqa: E402
import organism_events as events  # noqa: E402
import session_outcome  # noqa: E402


def _update_state_heartbeat(state: Path, hb: dict) -> None:
    """Merge hb into state.json's heartbeat without losing a concurrent edit by the member (retry on change)."""
    for _ in range(5):
        try:
            st0 = state.stat().st_mtime_ns
            obj = json.loads(state.read_text())
        except (OSError, ValueError):
            return            # no state file, or the member is mid-edit with broken JSON: skip, never clobber
        if not isinstance(obj, dict):
            return
        cur = obj.get("heartbeat") if isinstance(obj.get("heartbeat"), dict) else {}
        cur.update(hb)
        obj["heartbeat"] = cur
        tmp = state.with_name(f"{state.name}.tmp.{os.getpid()}")
        tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")
        try:
            if state.stat().st_mtime_ns != st0:
                tmp.unlink()
                time.sleep(0.05)
                continue
        except OSError:
            tmp.unlink()
            return
        os.replace(tmp, state)
        return


def parse_usage(log: Path, pipe: str) -> dict:
    """Tokens and cost from the session log, where the pipe reports them. Unknown fields stay null."""
    u = {"input_tokens": None, "output_tokens": None, "cache_read_tokens": None, "cache_write_tokens": None,
         "cost_usd_reported": None, "turns": None, "usage_source": None}
    try:
        size = log.stat().st_size
        with open(log, "rb") as fh:
            fh.seek(max(0, size - 2_000_000))
            text = fh.read().decode("utf-8", "replace")
    except OSError:
        return u
    last = None
    for line in text.splitlines():
        line = line.strip()
        if not (line.startswith("{") and line.endswith("}")):
            continue
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if isinstance(o, dict) and (isinstance(o.get("usage"), dict) or "total_cost_usd" in o):
            last = o
    if last is not None:
        us = last.get("usage") if isinstance(last.get("usage"), dict) else {}
        def num(*keys):
            for k in keys:
                v = us.get(k)
                if isinstance(v, (int, float)):
                    return v
            return None
        u.update({"input_tokens": num("input_tokens", "prompt_tokens", "input"),
                  "output_tokens": num("output_tokens", "completion_tokens", "output"),
                  "cache_read_tokens": num("cache_read_input_tokens", "cache_read"),
                  "cache_write_tokens": num("cache_creation_input_tokens", "cache_write"),
                  "cost_usd_reported": last.get("total_cost_usd") if isinstance(last.get("total_cost_usd"),
                                                                                (int, float)) else None,
                  "turns": last.get("num_turns") if isinstance(last.get("num_turns"), int) else None,
                  "usage_source": f"{pipe} json"})
        return u
    m = None
    for m in re.finditer(r"tokens used[:\s]*\n?\s*([\d,]+)", text, re.I):
        pass
    if m:
        u.update({"output_tokens": None, "input_tokens": None, "usage_source": f"{pipe} text (total only)",
                  "total_tokens": int(m.group(1).replace(",", ""))})
    return u


def main(argv: list[str]) -> int:
    if "--" not in argv or argv.index("--") != 4:
        print(__doc__, file=sys.stderr)
        return 2
    member, pipe, model, log = argv[:4]
    cmd = argv[5:]
    model = None if model == "-" else model
    root = oc.org_root()
    log_p = Path(log)
    sys.path.insert(0, str(KIT / "core" / "registry"))
    import reg
    m = reg.get(reg.load(root), member) or {}
    state = reg.member_dir(root, m) / ".swarms" / "state.json" if m else None
    pulse_f = root / ".organism" / "run" / "heartbeats" / f"{member}.json"
    pulse_f.parent.mkdir(parents=True, exist_ok=True)
    started, t0 = oc.utc_now(), time.time()
    me = os.getpid()
    if state:
        _update_state_heartbeat(state, {"agent_id": f"{member}@{me}", "pid": me, "pipe": pipe, "model": model,
                                        "session_type": "water", "started_at": started, "last_pulse": started,
                                        "ended_at": None, "rc": None, "log": os.path.relpath(log, root)})

    task = " ".join(os.environ.pop("ORGANISM_SESSION_TASK", "").split())[:300]   # what the session was asked
    # Coherent Turtle: this runner keeps the slot lock descriptor it inherited (the slot stays taken while it lives); the
    # agent never gets it (close_fds), nor the one-time launch ticket, so tool children cannot hold or reuse them.
    for k in ("TURTLE_TICKET", "ORGANISM_SLOT_FD"):
        os.environ.pop(k, None)
    child = subprocess.Popen(cmd)

    def fwd(sig, _frame):
        try:
            child.send_signal(sig)
        except OSError:
            pass
    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(s, fwd)

    stop = threading.Event()
    period = max(1.0, float(os.environ.get("ORGANISM_PULSE_SEC", "30") or 30))

    def pulse():
        while True:
            try:
                out_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(log_p.stat().st_mtime))
            except OSError:
                out_at = None
            oc.atomic_write(pulse_f, json.dumps({"member": member, "pid": me, "pipe": pipe, "started_at": started,
                                                 "last_pulse": oc.utc_now(), "last_output_at": out_at,
                                                 "running": True, "task": task}) + "\n")
            if stop.wait(period):
                return
    th = threading.Thread(target=pulse, daemon=True)
    th.start()
    while True:
        try:
            rc = child.wait()
            break
        except InterruptedError:
            continue
    stop.set()
    th.join(timeout=2)
    if rc < 0:
        rc = 128 + (-rc)
    ended = oc.utc_now()
    secs = round(time.time() - t0, 1)
    oc.atomic_write(pulse_f, json.dumps({"member": member, "pid": me, "pipe": pipe, "started_at": started,
                                         "last_pulse": ended, "ended_at": ended, "rc": rc, "running": False}) + "\n")
    if state:
        _update_state_heartbeat(state, {"last_pulse": ended, "ended_at": ended, "rc": rc})
    usage = {"ts": ended, "member": member, "pipe": pipe, "model": model, "started_at": started, "ended_at": ended,
             "seconds": secs, "rc": rc, "log": os.path.relpath(log, root), "task": task}
    if os.environ.get("ORGANISM_TURN"):
        usage["turn"] = os.environ["ORGANISM_TURN"].split("/", 1)[-1]
    usage.update(parse_usage(log_p, pipe))
    try:
        oc_ = session_outcome.classify(log_p, rc, pipe)
        outcome = {k: oc_[k] for k in ("kind", "text", "next", "detail")}
    except Exception:  # never lose the exit record over a summary
        outcome = {"kind": "unknown", "text": "the session ended", "next": "", "detail": ""}
    usage["outcome"] = outcome
    (root / "logs").mkdir(exist_ok=True)
    with oc.open_append(root / "logs" / "usage.jsonl") as fh:
        fh.write(json.dumps(usage) + "\n")
    with oc.open_append(root / "logs" / "water_audit.jsonl") as fh:
        fh.write(json.dumps({"ts": ended, "event": "exited", "member": member, "pipe": pipe, "model": model,
                             "log": log, "pid": me, "rc": rc}) + "\n")
    events.emit(root, "session_exited", member=member, pid=me, rc=rc, seconds=secs, pipe=pipe,
                outcome=outcome["kind"], by=member, via="water")
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
