#!/usr/bin/env python3
"""0.1.7 A3: the setup advisor (core/model/advice.py).

  - options: every catalog GGUF model at the largest context that fits this machine's model budget (8 / 16 / 32 GB),
    experimental and non-GGUF entries never offered, a model that does not fit is not an option;
  - no advice when the job fits the setup in use, and none when nothing MEASURED says another setup is better (facts
    about bigger windows are listed without a recommendation);
  - switch advice only from a measured row (advice.json) with a gain above noise, only when the better setup fits here,
    only for the matching job kind and starting setup; the advice carries the owner's one-tap command, never runs it;
  - small steps: when every model that fits is capped at 8K, the plain message from the plan;
  - the shipped advice.json holds no unmeasured row; the CLI runs (`organism model advise --json`);
  - the plan gate records the advice with an applied plan and the Turtle's 'split into parts' reason carries its text.

Hermetic (synthetic catalog numbers, temp organism; no download, no engine).  python3 tests/runtime/test_setup_advice.py
"""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
W = Path(tempfile.mkdtemp(prefix="test-setup-advice-")).resolve()
FAILS: list[str] = []
N = 0


def check(name: str, cond: bool, detail="") -> None:
    global N
    N += 1
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f"\n       {str(detail)[:900]}"))
    if not cond:
        FAILS.append(name)


GB = 1 << 30
CAT = [
    {"id": "qwen3.5-4b", "name": "Qwen3.5 4B", "format": "gguf", "size": int(2.55 * GB), "kv_mb_per_1k": 17, "context": 32768,
     "min_total_mb": 0},
    {"id": "qwen3.5-9b", "name": "Qwen3.5 9B", "format": "gguf", "size": int(5.29 * GB), "kv_mb_per_1k": 17, "context": 65536,
     "min_total_mb": 14500},
    {"id": "qwen3.5-35b-a3b", "name": "Qwen3.5 35B-A3B", "format": "gguf", "size": int(20.5 * GB), "kv_mb_per_1k": 11,
     "context": 65536, "min_total_mb": 45000},
    {"id": "lamq-x", "name": "LAMQ", "format": "lamq", "size": GB, "context": 32768, "experimental": True},
]


def main() -> int:
    sys.path[:0] = [str(KIT / "core" / "model"), str(KIT / "lib")]
    import advice as A
    import found as F

    print("options on 8 / 16 / 32 GB")
    o8 = {o["id"]: o["context"] for o in A.options(CAT, {}, 8192)}
    o16 = {o["id"]: o["context"] for o in A.options(CAT, {}, 16384)}
    o32 = {o["id"]: o["context"] for o in A.options(CAT, {}, 32768)}
    check("experimental / non-GGUF models are never options", "lamq-x" not in o8 and "lamq-x" not in o32, o8)
    check("8 GB: the 4B fits at 8K (the 0.1.6 fit), bigger models do not fit", o8.get("qwen3.5-4b") == 8192
          and o8.get("qwen3.5-9b") is None and o8.get("qwen3.5-35b-a3b") is None, o8)
    check("16 GB: 4B and 9B both fit at their own full context (32K / 64K); 35B-A3B does not",
          o16.get("qwen3.5-4b") == 32768 and o16.get("qwen3.5-9b") == 65536 and o16.get("qwen3.5-35b-a3b") is None, o16)
    check("32 GB: 9B fits its full 64K; 35B-A3B fits at some context", o32.get("qwen3.5-9b") == 65536
          and (o32.get("qwen3.5-35b-a3b") or 0) >= F.MIN_CTX, o32)
    check("each option's context is the found.fit_context rule (one source)",
          o16["qwen3.5-9b"] == F.fit_context(CAT[1]["size"] / (1 << 20), 17, 16384, 65536))

    print("advice")
    opts16 = A.options(CAT, {}, 16384)
    r = A.advise({"model": "qwen3.5-9b", "context": o16["qwen3.5-9b"]}, opts16, room=20000, job_tokens=5000, measured=[])
    check("the job fits the setup in use: no advice", r["advice"] == "none" and r["text"] is None, r)
    r = A.advise({"model": "qwen3.5-9b", "context": 8192}, opts16, room=4700, job_tokens=9000, measured=[])
    check("nothing measured: no switch advice (never guessed), bigger windows only listed as facts",
          r["advice"] == "none" and any("4B fits" in f for f in r["facts"]), r)
    row = {"kind": "code", "from": {"model": "qwen3.5-9b", "context": 8192}, "to": {"model": "qwen3.5-4b", "context": 16384},
           "gain": {"mechanical": 0.35, "judge": 2.0}, "evidence": "bench L2 16 GB M-class, 3 repeats"}
    r = A.advise({"model": "qwen3.5-9b", "context": 8192}, opts16, room=4700, job_tokens=9000, measured=[row])
    check("measured gain + the better setup fits: switch advice in plain words, with the owner's one-tap command",
          r["advice"] == "switch" and "Qwen3.5 4B at 16K" in r["text"] and "9B" not in r["text"].split("than")[0]
          and r["command"] == "organism model use qwen3.5-4b --context 16384" and "Switch?" in r["text"], r)
    r = A.advise({"model": "qwen3.5-9b", "context": 8192}, opts16, 4700, 9000,
                 measured=[dict(row, gain={"mechanical": 0.05, "judge": 0.5})])
    check("a gain inside noise is not advice", r["advice"] == "none", r)
    r = A.advise({"model": "qwen3.5-9b", "context": 8192}, opts16, 4700, 9000, kind="write", measured=[row])
    check("a row for another kind of job is not used", r["advice"] == "none", r)
    r = A.advise({"model": "qwen3.5-4b", "context": 16384}, opts16, 4700, 9000, measured=[row])
    check("a row about another starting setup is not used", r["advice"] == "none", r)
    opts8 = A.options(CAT, {}, 8192)
    r = A.advise({"model": "qwen3.5-9b", "context": 8192}, opts8, 4700, 9000,
                 measured=[dict(row, to={"model": "qwen3.5-4b", "context": 16384})])
    check("the better setup does not fit this machine: no switch; 8K everywhere: small steps",
          r["advice"] == "small_steps" and "This Mac can hold 8K of context" in r["text"]
          and "small steps" in r["text"], r)
    r = A.advise({"model": "qwen3.5-4b", "context": 8192}, opts8, 4700, 3000, measured=[])
    check("8 GB but the job fits: no message", r["advice"] == "none", r)

    print("shipped data and CLI")
    shipped = json.loads((KIT / "lib" / "install" / "advice.json").read_text())
    check("advice.json ships only measured rows (each row names its evidence and a gain)",
          all(x.get("evidence") and x.get("gain") for x in shipped.get("rows", [])), shipped)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ORGANISM_", "TURTLE_"))}
    env.update(HOME=str(W / "h"), SEEDLING_DATA_HOME=str(W / "d"), XDG_STATE_HOME=str(W / "s"),
               ORGANISM_MACHINE_DIR=str(W / "m"))
    subprocess.run([*organism_cmd.organism(KIT), "init", str(W / "o")], env=env, capture_output=True)
    cp = subprocess.run([*organism_cmd.organism(KIT), "model", "advise", "--job-tokens", "50000", "--json"],
                        env=dict(env, ORGANISM_ROOT=str(W / "o")), capture_output=True, text=True)
    try:
        j = json.loads(cp.stdout)
    except ValueError:
        j = {}
    check("organism model advise --json answers (agent-callable)", cp.returncode == 0 and j.get("advice") in
          ("none", "switch", "small_steps") and "options" in j, cp.stdout[-300:] + cp.stderr[-300:])

    print("plan gate + Turtle carry the advice")
    sys.path[:0] = [str(KIT / "core" / "registry"), str(KIT / "core" / "turtle")]
    os.environ.update({k: env[k] for k in ("HOME", "SEEDLING_DATA_HOME", "XDG_STATE_HOME", "ORGANISM_MACHINE_DIR")})
    root = W / "o"
    os.environ["ORGANISM_ROOT"] = str(root)
    import plan_gate as pg
    rec = {"member": "root", "status": "parts", "hash": "x", "core": [], "parts": [
        {"name": "a", "member": "aa", "owns": ["a/**"], "check": "true", "task": "t", "status": "open"}],
        "advice": {"advice": "small_steps", "text": "This Mac can hold 8K of context. Turtle will do this in small steps; "
                   "it will take longer and the result will be checked step by step.", "command": None}}
    pg.save(root, "root", rec)
    import turtle as T
    why = T.ended_why(root, {"turn_id": "t", "member": "root", "pipe": "open:engine"}, "ok", 0, None, 0)
    check("Turtle: the 'split into parts' reason carries the advisor's plain text",
          why.get("plan_wait") and "small steps" in (why.get("reason") or ""), why)
    rec["advice"] = {"advice": "switch", "text": "Switch?", "command": "organism model use qwen3.5-4b --context 16384"}
    pg.save(root, "root", rec)
    why = T.ended_why(root, {"turn_id": "t", "member": "root", "pipe": "open:engine"}, "ok", 0, None, 0)
    check("Turtle: a switch advice carries the one-tap command (shown, never run)",
          why.get("advice_command") == "organism model use qwen3.5-4b --context 16384", why)
    print(f"{N - len(FAILS)}/{N} passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
