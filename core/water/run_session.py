#!/usr/bin/env python3
"""run_session.py <member> <pipe> <model|-> <log> -- <agent command ...>  (started by `organism water`, not by hand)

Runs one member session and keeps the files that answer "is it alive, is it stuck, what did it cost":
  - the member's .swarms/state.json `heartbeat` at start and at exit (pid, pipe, started_at, ended_at, rc);
  - .organism/run/heartbeats/<member>.json every ORGANISM_PULSE_SEC seconds (default 30) while it runs:
    last_pulse plus last_output_at (when the session last wrote to its log; an old value on a live session = stuck);
  - the session's context budget (lib/context_budget.py: the context the model holds minus a buffer). After every
    model step it reads how much context is in use (from the log). At 70% of the budget the session is told to write
    its handoff and end (URGENT signal); at 85% it is ended between two steps. Either way the exit record says
    outcome `context_budget`, and the next session continues from .swarms/HANDOFF.md: the turtle queues it (one
    session at a time), otherwise this runner starts it (`organism water`). At most 8 in a row (ORGANISM_CONTEXT_CHAIN).
    The same in both run modes; only who schedules the next session differs.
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
import launch  # noqa: E402 - how to start the organism command on this OS (lib/launch.py)
import organism_events as events  # noqa: E402
import session_outcome  # noqa: E402
import context_budget  # noqa: E402

CHAIN_MAX = 8


def swarms_dir(root: Path, member: str) -> str:
    """The member's .swarms folder as an absolute path: notes that said '.swarms/HANDOFF.md' were read relative to
    wherever the model had gone (bench v4: handoffs written into the work folder's .swarms, the next session lost them)."""
    try:
        import reg
        return str(reg.member_dir(root, reg.must_get(reg.load(root), member)) / ".swarms")
    except (Exception, SystemExit):      # noqa: BLE001
        return str(Path(root) / ".swarms") if member == "root" else ".swarms"


def given_folders() -> str:
    """With the turtle: the folders the person gave it (ORGANISM_GIVEN_FOLDERS, set per turn), as one sentence."""
    try:
        fs = [f for f in json.loads(os.environ.get("ORGANISM_GIVEN_FOLDERS") or "[]") if isinstance(f, str)]
    except ValueError:
        fs = []
    return (f"The work itself goes in the folder the task names (folders you were given: {', '.join(fs)}). "
            if fs else "")


def _wrap_message(b: dict, used: int, end_at: int, sw: str = ".swarms") -> str:
    return (f"Context budget: this session has used about {used:,} of its {b['budget']:,}-token context budget. Do not "
            f"start anything new. Write {sw}/HANDOFF.md now (what is done, what is left, the exact next step, files "
            f"in progress, with full paths) and update {sw}/state.json, then end the session. The next session "
            f"continues from your handoff. At {end_at:,} tokens this session is ended between two steps. "
            + given_folders()).strip()


SPLIT = "The job did not fit one session: if more than one independent part is left (e.g. pages, game logic, tests), do not go on alone part by part; write a ## Plan with parts in .swarms/HANDOFF.md now (one line each: - <name>: owns <files>; <what>; check <command>), write the shared core, and end: the harness makes one member per part, runs each in its own session and gives you the join (canon SA-2 (ii), SA-1, SA-4). "


def _continue_task(b: dict, peak: int, ended: bool, n: int, member: str = "<you>", sw: str = ".swarms") -> str:
    how = "was ended between two steps" if ended else "wrapped up"
    return (f"Continuation {n} of at most {CHAIN_MAX}: your previous session used its context budget (about {peak:,} of "
            f"{b['budget']:,} tokens) and {how}. Continue the same work: read {sw}/HANDOFF.md and {sw}/state.json "
            "first, check files the previous session was writing (they may be half-written), then do the next step. "
            + given_folders() + "Keep reads small (read files in parts, search before reading). "
            + SPLIT.replace("<you>", member).replace(".swarms/HANDOFF.md", f"{sw}/HANDOFF.md")
            + f"If the work is finished, say so in {sw}/HANDOFF.md and end.")


def _session_procs(child) -> list[int]:
    """The agent and every process below this runner (the runner is a subreaper on Linux, so tools the agent started
    in their own session, and their orphans, are still below it), plus anything left in the runner's process group."""
    import organism_proc as proc
    if hasattr(child, "jail"):           # Windows: the agent's jail lists its own processes (core/turtle/winturn.py)
        return child.pids()
    me = os.getpid()
    try:
        ps = proc.procs(all_users=False)
    except Exception:      # noqa: BLE001
        return [child.pid]
    kids: dict[int, list[int]] = {}
    for p, q in ps.items():
        kids.setdefault(q.get("ppid"), []).append(p)
    out, todo = set(), [me]
    while todo:
        for c in kids.get(todo.pop(), []):
            if c not in out:
                out.add(c)
                todo.append(c)
    try:
        if os.getpgid(0) == me:
            out |= {p for p, q in ps.items() if q.get("pgid") == me}
    except OSError:
        pass
    out.discard(me)
    return [p for p in out if (ps.get(p) or {}).get("state") != "Z"] or ([child.pid] if child.poll() is None else [])


def _reap(pids, child) -> None:
    """Reap orphans that were re-parented to this runner (never the agent itself: its exit code is Popen's)."""
    for p in pids:
        if p == child.pid:
            continue
        try:
            os.waitpid(p, os.WNOHANG)
        except (ChildProcessError, OSError):
            pass


def _end_group(child, grace: float = 20.0) -> None:
    """End the session between two steps: TERM to the agent and every process it started (below this runner, or in
    its process group), KILL what is left after the grace period. The runner itself stays to write the exit record."""
    if hasattr(child, "jail"):           # Windows: the jail's job ends every process of the agent at once
        child.kill()
        return
    pids = _session_procs(child)
    for p in pids:
        try:
            os.kill(p, signal.SIGTERM)
        except OSError:
            pass
    t_end = time.time() + grace
    while time.time() < t_end:
        _reap(pids, child)
        left = [p for p in _session_procs(child) if p in pids or child.poll() is None]
        if not left:
            return
        time.sleep(0.5)
    for p in _session_procs(child):
        try:
            os.kill(p, signal.SIGKILL)
        except OSError:
            pass
    time.sleep(0.2)
    _reap(pids, child)


def _urgent_mine(root: Path, member: str) -> dict | None:
    try:
        return json.loads((root / "walls" / f"URGENT_{member}.json").read_text())
    except (OSError, ValueError):
        return None


def _budget_watch(root: Path, member: str, pipe: str, log_p: Path, child, stop: threading.Event, ctx: dict) -> None:
    """Follow the session log; warn at the wrap mark, end the session at a step boundary past the end mark.
    A step boundary: OpenCode's step_finish (the step's tools have run); Claude Code: the main thread's tool result
    (a `user` line) after the message, or the next assistant message. Claude subagent lines are not counted."""
    b = ctx["budget"]
    claude = str(pipe).split(":", 1)[0] == "claude"
    pos = 0
    buf = b""
    pending = False          # past the end mark; end at the next step boundary
    last_ids = set()
    open_tools: set = set()  # Claude: tool calls of the main thread still waiting for their result

    def end_now():
        ctx["ended"] = True
        events.emit(root, "context_budget_end", member=member, used=ctx["now"], budget=b["budget"], by=member,
                    via="water")
        ctx["end_thread"] = threading.Thread(target=_end_group, args=(child,), daemon=True)
        ctx["end_thread"].start()

    while True:
        done = stop.wait(1.0)
        try:
            with open(log_p, "rb") as fh:
                fh.seek(pos)
                chunk = fh.read(4_000_000)
        except OSError:
            chunk = b""
        pos += len(chunk)
        buf += chunk
        lines = buf.split(b"\n")
        buf = lines.pop()
        for raw in lines:
            s = raw.strip()
            if not (s.startswith(b"{") and s.endswith(b"}")):
                continue
            try:
                o = json.loads(s)
            except ValueError:
                continue
            if not isinstance(o, dict) or o.get("parent_tool_use_id"):
                continue
            if claude and o.get("type") == "user":
                for c in ((o.get("message") or {}).get("content") or []) if isinstance(o.get("message"), dict) else []:
                    if isinstance(c, dict) and c.get("type") == "tool_result":
                        open_tools.discard(c.get("tool_use_id"))
                if pending and not open_tools and not ctx["ended"]:
                    end_now()                   # every tool of the last message has run: between two steps
                continue
            if claude and o.get("type") == "assistant" and isinstance(o.get("message"), dict):
                for c in o["message"].get("content") or []:
                    if isinstance(c, dict) and c.get("type") == "tool_use" and c.get("id"):
                        open_tools.add(c["id"])
            n = context_budget.step_context(o)
            if not n:
                continue
            mid = str(((o.get("message") or {}) if isinstance(o.get("message"), dict) else {}).get("id") or "")
            if claude and mid:
                if mid in last_ids:
                    continue                    # one message is several lines with the same usage
                last_ids.add(mid)
                if pending and not ctx["ended"]:
                    end_now()                   # a new message after the end mark (no tool in between)
                    continue
            ctx["now"] = n
            ctx["peak"] = max(ctx["peak"], n)
            ctx["steps"] += 1
            if ctx["marks"] is None:
                ctx["marks"] = context_budget.session_marks(b, context_budget.step_context(o, input_only=True) or n)
                if ctx["marks"]["too_small"]:
                    events.emit(root, "context_too_small", member=member, first=ctx["marks"]["first"],
                                budget=b["budget"], by=member, via="water")
                    if ctx["marks"].get("hopeless") and not ctx["ended"]:
                        # 0.1.8-test.4: no room for one step of work: end now, say why, never continue (it would loop)
                        ctx["hopeless"] = True
                        end_now()
                        continue
            mk = ctx["marks"]
            if mk["too_small"] or ctx["ended"]:
                continue
            if n >= mk["end_at"]:
                if claude:
                    pending = True              # end once this message's tool has run (or the next one starts)
                else:
                    end_now()                   # OpenCode: step_finish comes after the step's tools
            elif n >= mk["wrap_at"] and not ctx["warned"]:
                if (root / "walls" / f"URGENT_{member}.json").exists():
                    continue                    # never overwrite a signal not yet delivered; try at the next step
                ctx["warned"] = True
                events.emit(root, "context_budget_wrap", member=member, used=n, budget=b["budget"], by=member,
                            via="water")
                subprocess.run([*launch.organism(KIT), "urgent", "send", member, "--from", "root",
                                "--message", _wrap_message(b, n, mk["end_at"], swarms_dir(root, member))], capture_output=True,
                               env={**os.environ, "ORGANISM_ROOT": str(root)})
                ctx["wrap_signal"] = (_urgent_mine(root, member) or {}).get("_hmac")
        if done:
            return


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
    try:
        chain = max(0, int(os.environ.pop("ORGANISM_CONTEXT_CHAIN", "0") or 0))
    except ValueError:
        chain = 0
    cached_budget = os.environ.pop("ORGANISM_CONTEXT_BUDGET", None)     # read once by organism water (same numbers)
    stop_mark = root / ".organism" / "run" / "stopped" / member
    try:
        stop_mark.unlink()               # a new session of the member: an earlier stop is over
    except OSError:
        pass
    try:     # 0.1.7 A2: a planner's writes to its open parts' files are found at the end (lib/plan_gate.py)
        import plan_gate
        _deny = plan_gate.denied_globs(root, member)
        plan_before = plan_gate.snapshot(root, _deny) if _deny else None
    except Exception:          # noqa: BLE001  never lose a session over the plan gate
        plan_gate, plan_before = None, None
    import organism_proc as _proc
    _proc.set_subreaper()            # Linux: tools started in their own session stay below this runner (review N1)
    os.environ["ORGANISM_RUNNER_PID"] = str(os.getpid())    # the PATH shims let exactly this runner's child through
    spec = os.environ.pop("ORGANISM_WIN_JAIL", None)
    if spec and os.name == "nt":
        # Windows: the agent runs in the turn's jail; this runner stays outside (core/turtle/winturn.py agent())
        sys.path.insert(0, str(KIT / "core" / "turtle"))
        import winturn
        sys.stdout.flush()
        child = winturn.agent(cmd, spec, out_fd=sys.stdout.fileno())
    else:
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
    ctx = {"budget": None, "now": 0, "peak": 0, "steps": 0, "warned": False, "ended": False, "marks": None,
           "wrap_signal": None}
    try:
        env_b = {"ORGANISM_CONTEXT_BUDGET": cached_budget} if cached_budget else {}
        ctx["budget"] = context_budget.budget(root, pipe, {**os.environ, **env_b}, model)
    except Exception:                    # noqa: BLE001  never lose a session over the budget reader
        ctx["budget"] = None
    if ctx["budget"] and ctx["budget"].get("metered"):
        wt = threading.Thread(target=_budget_watch, args=(root, member, pipe, log_p, child, stop, ctx), daemon=True)
        wt.start()
    else:
        wt = None

    def pulse():
        while True:
            try:
                out_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(log_p.stat().st_mtime))
            except OSError:
                out_at = None
            cb = ctx["budget"] or {}
            oc.atomic_write(pulse_f, json.dumps({"member": member, "pid": me, "pipe": pipe, "started_at": started,
                                                 "last_pulse": oc.utc_now(), "last_output_at": out_at,
                                                 "running": True, "task": task,
                                                 "context": {"used": ctx["now"], "budget": cb.get("budget"),
                                                             "window": cb.get("window"), "source": cb.get("source")}
                                                 if cb else None}) + "\n")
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
    if hasattr(child, "jail"):
        child.close()                    # what the agent left running ends with its jail (the leftover sweep)
    stop.set()
    th.join(timeout=2)
    if wt is not None:
        wt.join(timeout=5)               # it reads the session's last lines first
    if ctx["ended"]:
        # tools the agent left running are ended (TERM, KILL after 20 s) before the next session starts
        et = ctx.get("end_thread")
        if et is not None:
            et.join(timeout=30)
        else:
            _end_group(child)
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
    b = ctx["budget"]
    if b:
        mk = ctx["marks"] or {}
        usage["context"] = {"window": b["window"], "source": b["source"], "budget": b["budget"], "peak": ctx["peak"],
                            "first": mk.get("first"), "wrap_at": mk.get("wrap_at"), "end_at": mk.get("end_at"),
                            "too_small": mk.get("too_small", False), "warned": ctx["warned"], "ended": ctx["ended"]}
    # our own wrap-up signal, if the session never read it, is withdrawn (else the next session would start by
    # winding down); another sender's signal is left alone
    cur_u = _urgent_mine(root, member)
    if ctx.get("wrap_signal") and isinstance(cur_u, dict) and cur_u.get("_hmac") == ctx["wrap_signal"]:
        try:
            dest = root / "walls" / "consumed" / f"{oc.utc_stamp()}_withdrawn_URGENT_{member}.json"
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.replace(root / "walls" / f"URGENT_{member}.json", dest)
        except OSError:
            pass
    stopped = False                      # the owner (or the turtle) stopped this member: never continued (review B1)
    try:
        stopped = stop_mark.is_file() and float(json.loads(stop_mark.read_text()).get("t") or 0) >= t0 - 1
    except (OSError, ValueError):
        stopped = False
    if b and not stopped and ctx.get("hopeless"):
        first = int((ctx["marks"] or {}).get("first") or 0)
        outcome = {"kind": "context_too_small", "detail": outcome.get("detail", ""),
                   "text": f"the model's context is too small for this work: the start of the session alone used "
                           f"about {first:,} of its {b['budget']:,} tokens",
                   "next": "choose a model that runs here with at least 32K of context (Settings > Model); not "
                           "continued (it would only start again and run out)"}
    elif b and not stopped and (ctx["ended"] or (ctx["warned"] and outcome["kind"] == "ok")):
        outcome = {"kind": "context_budget", "detail": outcome.get("detail", ""),
                   "text": f"the session used its context budget (about {ctx['peak']:,} of {b['budget']:,} tokens)"
                           + (" and was ended between two steps" if ctx["ended"] else " and wrapped up"),
                   "next": "the next session continues from HANDOFF.md" if chain < CHAIN_MAX else
                           f"{CHAIN_MAX} continuations in a row: not continued again; split the work into smaller "
                           "pieces or use a model with a larger context"}
    usage["outcome"] = outcome
    pg = {}
    if plan_gate is not None and not stopped:
        # 0.1.7 A2 (both run modes): the harness reads the session's ## Plan, checks and measures it, makes one member
        # per part, runs a part's check when its session ends, and gives the planner the join (lib/plan_gate.py)
        try:
            ho = reg.member_dir(root, m) / ".swarms" / "HANDOFF.md" if m else None
            rm = plan_gate.room(root, pipe, b=b) if b else None
            pg = plan_gate.at_session_end(root, member, ho.read_text(encoding="utf-8", errors="replace")
                                          if ho and ho.is_file() else None, outcome["kind"], rm, me, plan_before,
                                          final=not (outcome["kind"] == "context_budget" and chain < CHAIN_MAX))
        except Exception as e:     # noqa: BLE001
            pg = {"action": "error", "error": str(e)[:200]}
        if pg.get("action") not in (None, "none"):
            usage["plan"] = {k: v for k, v in pg.items() if k in ("action", "parts", "part", "errors", "violations",
                                                                  "error")}
    (root / "logs").mkdir(exist_ok=True)
    with oc.open_append(root / "logs" / "usage.jsonl") as fh:
        fh.write(json.dumps(usage) + "\n")
    with oc.open_append(root / "logs" / "water_audit.jsonl") as fh:
        fh.write(json.dumps({"ts": ended, "event": "exited", "member": member, "pipe": pipe, "model": model,
                             "log": log, "pid": me, "rc": rc}) + "\n")
    events.emit(root, "session_exited", member=member, pid=me, rc=rc, seconds=secs, pipe=pipe,
                outcome=outcome["kind"], by=member, via="water")
    if outcome["kind"] == "context_budget" and chain < CHAIN_MAX and not pg.get("takes_over"):
        _continue(root, member, _continue_task(b, ctx["peak"], ctx["ended"], chain + 1, member,
                                                  swarms_dir(root, member)), chain + 1, pipe, model)
    return rc


def _continue(root: Path, member: str, task: str, n: int, pipe: str, model: str | None) -> None:
    """The next session of the same member, from its handoff. With the turtle, the turtle queues it itself (it keeps
    the owner's request open while the work continues); otherwise this runner starts it, as `organism wake` would."""
    try:
        mode = json.loads((root / ".organism" / "organism.json").read_text()).get("run_mode")
    except (OSError, ValueError):
        mode = None
    if mode == "turtle":
        return
    env = {k: v for k, v in os.environ.items() if k not in ("ORGANISM_TURN",)}
    env.update(ORGANISM_ROOT=str(root), ORGANISM_CONTEXT_CHAIN=str(n), CONT_PID=str(os.getpid()),
               CONT_ORG=str(KIT / "bin" / "organism"), CONT_MEMBER=member, CONT_TASK=task, CONT_PIPE=pipe,
               CONT_MODEL=model or "", CONT_STOP=str(root / ".organism" / "run" / "stopped" / member))
    # started once this runner has exited (water refuses while this member's session is alive), detached from it
    log = root / "logs" / "context_continue.log"
    with oc.open_append(log) as fh:
        subprocess.Popen(["/bin/sh", "-c", 'i=0; while kill -0 "$CONT_PID" 2>/dev/null && [ $i -lt 600 ]; do '
                          'sleep 0.2; i=$((i+1)); done; [ -e "$CONT_STOP" ] && exit 0; '
                          'exec "$CONT_ORG" water "$CONT_MEMBER" --pipe "$CONT_PIPE" '
                          '${CONT_MODEL:+--model "$CONT_MODEL"} --task "$CONT_TASK"'],
                         env=env, stdin=subprocess.DEVNULL, stdout=fh, stderr=fh, start_new_session=True)
    events.emit(root, "context_continue_requested", member=member, chain=n, by=member, via="water")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
