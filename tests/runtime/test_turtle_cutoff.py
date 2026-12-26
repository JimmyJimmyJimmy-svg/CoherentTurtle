#!/usr/bin/env python3
"""A local model's answer cut at its length limit (owner 2026-12-14, the Snake game: the 8192-token output cap stopped
the model in the middle of writing a file and the request was dropped).

  - the cap for a model on this machine is as much as its context allows (half the context, at most 32,000), not 8192;
    a hosted endpoint keeps its own setting
  - every session on such a model is told to write long files in parts (both run modes)
  - a turn whose last answer stopped with finish reason 'length' is not a crash and not a finished request: the
    owner's request stays open with a plain reason (the feed shows it), the member is started again to continue, no
    recovery turn and no crash count; after 8 continuations the request ends with a plain reason

Hermetic: a temp organism and hand-written OpenCode logs; no AI session.  python3 tests/runtime/test_turtle_cutoff.py
"""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
W = Path(tempfile.mkdtemp(prefix="test-turtle-cutoff-")).resolve()
FAILS: list[str] = []
N = 0


def check(name: str, cond: bool, detail="") -> None:
    global N
    N += 1
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f"\n       {str(detail)[:800]}"))
    if not cond:
        FAILS.append(name)


def step(reason: str) -> str:
    return json.dumps({"type": "step_finish", "part": {"type": "step-finish", "reason": reason,
                                                        "tokens": {"output": 16384}}})


def main() -> int:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ORGANISM_", "WATERING_", "TURTLE_"))}
    env.update({"HOME": str(W / "home"), "SEEDLING_DATA_HOME": str(W / "data"), "XDG_STATE_HOME": str(W / "state"),
                "ORGANISM_MACHINE_DIR": str(W / "state" / "m")})
    (W / "home").mkdir()
    root = W / "org"
    assert subprocess.run([*organism_cmd.organism(KIT), "init", str(root)], env=env, capture_output=True).returncode == 0
    os.environ.update({k: env[k] for k in ("HOME", "SEEDLING_DATA_HOME", "XDG_STATE_HOME", "ORGANISM_MACHINE_DIR")})
    for k in [k for k in os.environ if k.startswith(("ORGANISM_", "WATERING_", "TURTLE_"))]:
        os.environ.pop(k, None)
    (root / ".organism" / "open_endpoints.json").write_text(json.dumps({"default": "engine", "endpoints": {
        "engine": {"base_url": "http://127.0.0.1:8481/v1", "model": "m", "context": 32768, "output": 8192},
        "big": {"base_url": "http://127.0.0.1:8482/v1", "model": "m", "context": 262144, "output": 8192},
        "hosted": {"base_url": "https://api.example.com/v1", "model": "m", "context": 131072, "output": 8192}}}))

    # the cap
    sys.path.insert(0, str(KIT / "lib" / "pipes"))
    from open_limits import output_cap
    eps = json.loads((root / ".organism" / "open_endpoints.json").read_text())["endpoints"]
    check("cap: a local model with 32K context answers up to 16384 tokens (was 8192)", output_cap(eps["engine"]) == 16384)
    check("cap: a large local context is capped at 32000", output_cap(eps["big"]) == 32000)
    check("cap: a hosted endpoint keeps its own setting", output_cap(eps["hosted"]) == 8192)
    r = subprocess.run([sys.executable, "-B", str(KIT / "lib" / "pipes" / "open_config.py"), "engine", "", str(root)],
                       capture_output=True, text=True, env=env)
    lim = json.loads(r.stdout.splitlines()[1])["provider"]["organism-engine"]["models"]["m"]["limit"]
    # since the context budget (owner 2026-12-14, test_context_budget.py): OpenCode is told the budget (the engine's
    # context minus 10%; here the engine is not running, so the 32768 it is started with), and one answer may be half
    # of it; its compaction sits past the session runner's end point
    sys.path.insert(0, str(KIT / "lib"))
    import context_budget
    bud = context_budget.budget(root, "open:engine", env)
    check("open_config: OpenCode is given the larger cap (half the budget)",
          lim["output"] == bud["budget"] // 2 > 8192 and lim["context"] == bud["budget"] == int(32768 * 0.9), lim)
    cfgj = json.loads(r.stdout.splitlines()[1])
    check("open_config: OpenCode compacts only past the runner's end (limit.input = budget)",
          lim.get("input") == bud["budget"] and lim["input"] - (cfgj.get("compaction") or {}).get("reserved", 0)
          == bud["compact_at"], (lim, cfgj.get("compaction")))
    r2 = subprocess.run([sys.executable, "-B", str(KIT / "lib" / "pipes" / "open_config.py"), "hosted", "", str(root)],
                        capture_output=True, text=True, env=dict(env, HOSTED_KEY="x"))
    c2 = json.loads(r2.stdout.splitlines()[1]) if r2.returncode == 0 else {}
    l2 = c2.get("provider", {}).get("organism-hosted", {}).get("models", {}).get("m", {}).get("limit", {})
    check("open_config: a hosted endpoint keeps its own answer limit; its context is its setting minus the buffer",
          l2.get("output") == 8192 and l2.get("context") == int(131072 * 0.9), r2.stdout[-300:] + r2.stderr[-300:])

    # the prompt (both run modes, by the model)
    task = W / "t.txt"
    task.write_text("Build it.\n")
    for mode in ("parallel", "turtle"):
        meta = json.loads((root / ".organism" / "organism.json").read_text())
        meta.pop("run_mode", None)
        if mode == "turtle":
            meta["run_mode"] = "turtle"
        (root / ".organism" / "organism.json").write_text(json.dumps(meta))
        out = subprocess.run([sys.executable, "-B", str(KIT / "core" / "water" / "prompt.py"), "root", str(task),
                              "--pipe", "open:engine"], env=dict(env, ORGANISM_ROOT=str(root)), capture_output=True,
                             text=True, cwd=str(root)).stdout
        check(f"prompt ({mode}): long files are written in parts, with the model's limit",
              f"about {bud['budget'] // 2} tokens" in out and "Write a long file in parts" in out, out[-500:])
        check(f"prompt ({mode}): no promise only the turtle keeps", "started again to continue" not in out)
    out = subprocess.run([sys.executable, "-B", str(KIT / "core" / "water" / "prompt.py"), "root", str(task), "--pipe",
                          "claude"], env=dict(env, ORGANISM_ROOT=str(root)), capture_output=True, text=True,
                         cwd=str(root)).stdout
    check("prompt: a cloud pipe gets no such line", "Write a long file in parts" not in out)

    sys.path.insert(0, str(KIT / "core" / "turtle"))
    import turtle as T
    import sense
    logs = root / "logs"
    logs.mkdir(exist_ok=True)
    cut = logs / "root-20261214T200000Z.jsonl"
    cut.write_text(json.dumps({"type": "step_start"}) + "\n" + step("tool-calls") + "\n" + step("length") + "\n")
    fine = logs / "root-20261214T200500Z.jsonl"
    fine.write_text(step("length") + "\n" + step("stop") + "\n")
    check("detect: last answer stopped at 'length' -> cut off", T.cut_off(str(cut)))
    check("detect: a later answer that finished -> not cut off", not T.cut_off(str(fine)))
    cred = T.member_facts(root, "root").get("credential")
    p = T.enqueue(root, "root", "owner_input", why="build me a Snake web game", by="owner")
    ref = sense.OWNER_REF + p.name
    t0 = time.time() - 5

    def turn(i: int, outcome="ok"):
        cur = {"turn_id": f"t{i}", "member": "root", "pipe": "open:engine", "credential": cred, "kinds": ["owner"],
               "refs": [ref], "why": "root — build me a Snake web game", "started_at": T.oc.utc_now()}
        why = T.ended_why(root, cur, outcome, 0, str(cut), t0)
        rec = {"turn_id": cur["turn_id"], "member": "root", "outcome": outcome, "seconds": 60.0, "rc": 0,
               "pipe": cur["pipe"], "credential": cred, "kinds": cur["kinds"], "why": cur["why"],
               "started_at": cur["started_at"], "ended_at": T.oc.utc_now(), "progress": {}, **why}
        T.add_turn(root, rec)
        T.Loop(root).account(rec, cur)
        return rec

    rec = turn(1)
    check("turn: the reason says the answer reached the length limit and will be continued",
          rec.get("cut_off") is True and "length limit" in (rec.get("reason") or "") and str(bud["budget"] // 2) in rec["reason"]
          and "continues it" in rec["reason"], rec)
    q = T.rj(p, {})
    check("request: still open, waiting to be continued, with the reason", p.is_file()
          and q.get("waiting_on") == "continue" and "length limit" in (q.get("reason") or "")
          and q.get("continuations") == 1, q)
    st = T.rj(T.sdir(root) / "stats.json", {})
    ms = (st.get("members") or {}).get("root", {})
    check("member: no recovery turn, no crash counted", not ms.get("needs_recovery") and not ms.get("crashes")
          and ms.get("last_outcome") == "cut_off", ms)
    again = [q2 for f2, q2 in sense.open_requests(root) if q2.get("kind") == "again" and q2.get("member") == "root"]
    check("queue: a continuation turn is queued for the member, saying to continue and write files in parts",
          len(again) == 1 and "cut off" in again[0].get("why", "") and "parts" in again[0].get("why", ""), again)
    row = next((x for x in T.app_state(root)["requests"] if x["id"] == p.stem), {})
    check("feed: your request reads 'waiting' with the plain reason (not failed, not done)",
          row.get("state") == "waiting" and row.get("waiting_on") == "continue" and "length limit" in (row.get("reason") or ""),
          row)
    rec2 = turn(2, outcome="crash")
    check("a cut answer that ended the session with an error is also a cut, not a crash",
          rec2.get("cut_off") is True and not ((T.rj(T.sdir(root) / "stats.json", {}).get("members") or {})
                                               .get("root", {}).get("crashes")), rec2)
    for i in range(3, 10):
        turn(i)
    done = sense.owner_requests_dir(root) / "done" / p.name
    q = T.rj(done, {})
    check("after 8 continuations the request ends with a plain reason (no endless loop)",
          not p.exists() and q.get("outcome") == "cut_off" and "kept reaching" in (q.get("reason") or ""), q)
    row = next((x for x in T.app_state(root)["requests"] if x["id"] == p.stem), {})
    check("feed: the ended request shows that final plain reason (check snake Major 1)",
          row.get("state") == "failed" and "kept reaching" in (row.get("reason") or ""), row)
    again = [q2 for f2, q2 in sense.open_requests(root) if q2.get("kind") == "again" and q2.get("continuation")]
    check("no continuation job is left once the request has ended (check snake m5)", not again, again)
    # an engine that died after a cut step is an engine problem, not a cut (check snake m3)
    dead = logs / "root-20261214T201000Z.jsonl"
    dead.write_text(step("length") + "\n" + json.dumps({"type": "error", "error": {"name": "APIError", "data": {
        "message": "connect ECONNREFUSED 127.0.0.1:8481"}}}) + "\n")
    w = T.ended_why(root, {"pipe": "open:engine"}, "crash", 1, str(dead), t0)
    check("an engine that stopped after a cut step is an engine problem first", w.get("engine_problem") is True
          and not w.get("cut_off"), w)
    print(f"{N - len(FAILS)}/{N} passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
