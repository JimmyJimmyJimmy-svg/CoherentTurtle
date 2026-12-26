#!/usr/bin/env python3
"""Every task that ends without finishing says why, with the last log lines to look at; 'Stopped' only when the
owner stopped it (regression: an owner's Mac, 2026-12, showed tasks ending after ~5 s as 'Stopped' / 'Did not
finish' with no reason and no way to investigate).

Hermetic: a temp organism, hand-written turn records and logs; no AI session, no model.
  python3 tests/runtime/test_turn_reason.py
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
W = Path(tempfile.mkdtemp(prefix="test-turn-reason-")).resolve()
FAILS: list[str] = []
N = 0


def check(name: str, cond: bool, detail="") -> None:
    global N
    N += 1
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f"\n       {str(detail)[:700]}"))
    if not cond:
        FAILS.append(name)


def main() -> int:
    env = {k: v for k, v in os.environ.items() if k not in ("ORGANISM_ROOT", "WATERING_DOMAIN", "ORGANISM_MEMBER")}
    env.update({"HOME": str(W / "home"), "SEEDLING_DATA_HOME": str(W / "data"), "XDG_STATE_HOME": str(W / "state"),
                "ORGANISM_MACHINE_DIR": str(W / "state" / "m")})
    (W / "home").mkdir()
    r = subprocess.run([*organism_cmd.organism(KIT), "init", str(W / "org")], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    os.environ.update({k: env[k] for k in ("HOME", "SEEDLING_DATA_HOME", "XDG_STATE_HOME", "ORGANISM_MACHINE_DIR")})
    for k in ("ORGANISM_ROOT", "WATERING_DOMAIN", "ORGANISM_MEMBER"):
        os.environ.pop(k, None)
    root = W / "org"
    sys.path.insert(0, str(KIT / "core" / "turtle"))
    import turtle as T

    logs = root / "logs"
    logs.mkdir(exist_ok=True)
    t0 = time.time() - 5
    slog = logs / "root-20261214T071500Z.jsonl"
    slog.write_text('{"type":"step_start"}\nError: Model not found: engine/qwen4-14b\n')
    mlog = logs / "model-engine.log"
    mlog.write_text("main: loading model\nllama_model_load: error loading model: error loading model architecture: "
                    "unknown model architecture: 'qwen4zz'\nmain: exiting due to model loading error\n")

    # a turn on the local model whose engine fell over: the engine's reason, its log lines too
    w = T.ended_why(root, {"pipe": "open:engine"}, "crash", 1, str(slog), t0)
    check("why: the engine's own reason (an architecture it does not know), not 'Did not finish'",
          "qwen4zz" in (w.get("reason") or "") and "engine" in w["reason"], w)
    check("why: the last lines of the logs kept for 'Show details'",
          any("Model not found" in x for x in w["log_tail"]) and any("qwen4zz" in x for x in w.get("model_log_tail", [])), w)
    check("why: not marked as stopped by you", w["stopped_by_you"] is False)
    # without a model failure: the session's own last error
    os.utime(mlog, (t0 - 100, t0 - 100))
    w = T.ended_why(root, {"pipe": "open:engine"}, "crash", 1, str(slog), t0)
    check("why: otherwise the session's error line", "Model not found" in (w.get("reason") or ""), w)
    # a limit the turtle applied is a reason, not 'Stopped'
    w = T.ended_why(root, {"pipe": "claude", "stop_reason": "reached the turn limit (45 min)"}, "stopped", 143,
                    str(slog), t0)
    check("why: a limit says which limit; not stopped by you", w["reason"].startswith("Reached the turn limit")
          and w["stopped_by_you"] is False, w)
    w = T.ended_why(root, {"pipe": "claude", "stop_reason": "stopped by you"}, "stopped", 143, str(slog), t0)
    check("why: your stop is the only 'stopped by you'", w["stopped_by_you"] is True, w)
    w = T.ended_why(root, {"pipe": "claude"}, "crash", 1, None, t0)
    check("why: a session that wrote nothing still gets a reason", bool(w.get("reason")) and "no log" in w["reason"], w)
    w = T.ended_why(root, {"pipe": "claude"}, "ok", 0, str(slog), t0)
    check("why: a finished task has no reason", w.get("reason") is None)

    # results + the request feed: the reason shows, the word is right
    os.utime(mlog, None)
    fail = {"turn_id": "t-fail", "member": "root", "outcome": "crash", "why": "root — make a page", "ended_at": "x",
            **T.ended_why(root, {"pipe": "open:engine"}, "crash", 1, str(slog), t0)}
    stop = {"turn_id": "t-stop", "member": "root", "outcome": "stopped", "why": "root — write notes", "ended_at": "x",
            **T.ended_why(root, {"pipe": "claude", "stop_reason": "stopped by you"}, "stopped", 143, str(slog), t0)}
    with open(T.turns_path(root), "a") as fh:
        for x in (fail, stop):
            fh.write(json.dumps(x) + "\n")
    rs = {x["turn_id"]: x for x in T.results(root)}
    f, s = rs.get("t-fail", {}), rs.get("t-stop", {})
    check("results: a failed task is 'Did not finish' with its reason and details",
          f.get("title", "").startswith("Did not finish: ") and "qwen4zz" in (f.get("reason") or "")
          and f.get("details"), f)
    check("results: a task you stopped says Stopped", s.get("title", "").startswith("Stopped: ")
          and s.get("stopped_by_you") is True, s)
    done = T.sdir(root) / "requests" / "done"      # the owner's private queue (review M10)
    done.mkdir(parents=True, exist_ok=True)
    for rid, tid, out in (("r1", "t-fail", "crash"), ("r2", "t-stop", "stopped")):
        (done / f"{rid}.json").write_text(json.dumps({"by": "owner", "why": "x", "created_at": "2026-12-14T07:00:00Z",
                                                      "outcome": out, "turn_id": tid, "ended_at": "x"}))
    fd = {x["id"]: x for x in T.feed(root, {}, None)}
    check("feed: your failed request is 'failed' with the reason", fd.get("r1", {}).get("state") == "failed"
          and "qwen4zz" in (fd["r1"].get("reason") or ""), fd.get("r1"))
    check("feed: your stopped request is 'stopped'", fd.get("r2", {}).get("state") == "stopped", fd.get("r2"))

    # review M2: secrets in the log never reach Show Details
    with open(root / ".env", "a") as fh:
        fh.write("\nMY_API_KEY=sk-test-SECRETVALUE-1234567890abcdef\n")
    slog.write_text("running: cat .env\nMY_API_KEY=sk-test-SECRETVALUE-1234567890abcdef\nError: boom\n")
    w = T.ended_why(root, {"pipe": "claude"}, "crash", 1, str(slog), t0)
    check("details: secrets from .env are redacted", not any("SECRETVALUE" in x for x in w["log_tail"])
          and any("[redacted]" in x for x in w["log_tail"]), w["log_tail"])
    # review M1: a running engine's request error is not 'the engine stopped'
    mlog.write_text("main: loading model\nsrv  load_model: loaded\nmain: server is listening on http://127.0.0.1:8080\n"
                    "srv  send_error: task id = 3, error: request exceeds the available context size\n")
    w = T.ended_why(root, {"pipe": "open:engine"}, "crash", 1, str(slog), t0)
    check("why: a request error on a healthy engine is not reported as the engine stopping",
          "engine stopped" not in (w.get("reason") or ""), w.get("reason"))
    # review m8: urgent input is the owner's stop, not a failure
    w = T.ended_why(root, {"pipe": "claude", "stop_reason": "you sent urgent input"}, "stopped", 143, str(slog), t0)
    check("why: urgent input is your stop, not a failure", w["stopped_by_you"] is True, w)
    # review M3: a picture that was not made says why, in the results and on your request
    ilog = logs / "image-x.log"
    ilog.write_text("[ERROR] stable-diffusion.cpp: out of memory\n")
    with open(T.turns_path(root), "a") as fh:
        fh.write(json.dumps({"turn_id": "t-pic", "member": "root", "kind": "image", "outcome": "failed",
                             "why": "root — a picture: a cat", "ended_at": "x", "image": None, "log": "logs/image-x.log",
                             "error": "SystemExit: the picture model 'here-x' is no longer on this machine"}) + "\n")
    pr = {x["turn_id"]: x for x in T.results(root)}.get("t-pic", {})
    check("results: a picture not made has a plain reason (no exception names) and details",
          "no longer on this machine" in (pr.get("reason") or "") and "SystemExit" not in pr.get("reason", "")
          and any("out of memory" in x for x in pr.get("details") or []), pr)
    jobs = root / ".organism" / "turtle" / "images"
    jobs.mkdir(parents=True, exist_ok=True)
    (done / "r3.json").write_text(json.dumps({"by": "owner", "why": "draw a cat", "created_at": "2026-12-14T07:01:00Z",
                                              "outcome": "ok", "turn_id": "t-ok", "ended_at": "x"}))
    (jobs / "2026-12-14T07-01-00Z_abcdef.json").write_text(json.dumps({
        "id": "2026-12-14T07-01-00Z_abcdef", "status": "FAILED", "member": "root", "prompt": "a cat",
        "for_requests": ["r3"], "result": {"ok": False, "error": "the image engine stopped (exit 3)"}}))
    fd = {x["id"]: x for x in T.feed(root, {}, None)}
    check("feed: a request whose picture failed is not a green 'done'", fd.get("r3", {}).get("state") == "failed"
          and "image engine stopped" in (fd["r3"].get("reason") or ""), fd.get("r3"))
    rs = {x["turn_id"]: x for x in T.results(root)}
    check("results: an older failed turn without a reason says so",
          T._old_reason({"outcome": "crash"}) == "No reason was recorded for this older task.")

    print(f"{N - len(FAILS)}/{N} passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
