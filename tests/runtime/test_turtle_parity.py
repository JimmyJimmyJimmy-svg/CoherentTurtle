#!/usr/bin/env python3
"""Owner principle (2026-12-14): "the only difference between how Turtle delivers and the organism does is that Turtle
is limited to one session at a time". A session on the same model gets the same prompt in both run modes; the turtle
only appends its sequencing/limits block. The lean prompt (small-context local models) is chosen by the engine and
keeps every channel (surprise, patch, owner decision, canon, urgent). Web tools default the same in both modes.

Hermetic: a temp organism; no AI session.  python3 tests/runtime/test_turtle_parity.py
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
W = Path(tempfile.mkdtemp(prefix="test-turtle-parity-")).resolve()
FAILS: list[str] = []
N = 0


def check(name: str, cond: bool, detail="") -> None:
    global N
    N += 1
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f"\n       {str(detail)[:900]}"))
    if not cond:
        FAILS.append(name)


def main() -> int:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ORGANISM_", "WATERING_", "TURTLE_"))}
    env.update({"HOME": str(W / "home"), "SEEDLING_DATA_HOME": str(W / "data"), "XDG_STATE_HOME": str(W / "state"),
                "ORGANISM_MACHINE_DIR": str(W / "state" / "m")})
    (W / "home").mkdir()
    root = W / "org"
    assert subprocess.run([*organism_cmd.organism(KIT), "init", str(root)], env=env, capture_output=True).returncode == 0
    (root / ".organism" / "open_endpoints.json").write_text(json.dumps({"default": "engine", "endpoints": {
        "engine": {"base_url": "http://127.0.0.1:8481/v1", "model": "m", "context": 32768},
        "big": {"base_url": "http://127.0.0.1:8482/v1", "model": "m", "context": 131072}}}))
    task = W / "task.txt"
    task.write_text("Write the plan.\n")

    def prompt(pipe: str) -> str:
        e = dict(env, ORGANISM_ROOT=str(root), ORGANISM_TURTLE_LIMITS="30m/60")
        r = subprocess.run([sys.executable, "-B", str(KIT / "core" / "water" / "prompt.py"), "root", str(task),
                            "--pipe", pipe], env=e, capture_output=True, text=True, cwd=str(root))
        return r.stdout + r.stderr

    meta_p = root / ".organism" / "organism.json"
    meta = json.loads(meta_p.read_text())
    meta.pop("run_mode", None)
    meta_p.write_text(json.dumps(meta))
    par_small, par_big = prompt("open:engine"), prompt("open:big")
    meta["run_mode"] = "turtle"
    meta_p.write_text(json.dumps(meta))
    tur_small, tur_big = prompt("open:engine"), prompt("open:big")

    check("small-context model: the organism gets the lean prompt too (the engine decides, not the run mode)",
          len(par_small) < len(par_big) / 2 and "YOUR TASK" in par_small, (len(par_small), len(par_big)))
    base = tur_small.split("\n\nYou are the only session running")[0]
    check("small-context model: same prompt in both modes apart from the turtle's sequencing line",
          base.strip() == par_small.strip(), (tur_small[-600:], par_small[-600:]))
    for word, what in (("organism surprise file", "surprise channel"), ("organism patch create", "patch channel"),
                       ("OWNER_ADJUDICATION", "owner decision"), ("Read CANON.md before any design", "canon first"),
                       ("URGENT_root.json", "urgent signals")):
        check(f"lean prompt keeps the {what}", word in par_small, par_small[-900:])
    import re
    cut = re.sub(r"\n\nHOW THIS ORGANISM RUNS \(Coherent Turtle\).*?Limits for this turn: [^\n]*", "", tur_big,
                 flags=re.S)
    check("large-context model: same full prompt in both modes apart from the turtle's sequencing block",
          cut.strip() == par_big.strip() and cut != tur_big, (len(cut), len(par_big)))
    check("the turtle block no longer narrows the work ('one coherent piece')", "one coherent piece" not in tur_big)
    for t in (tur_small, tur_big):
        check("the turtle text tells no session to leave commands running in the background",
              "in the background" not in t.lower())

    sys.path.insert(0, str(KIT / "core" / "turtle"))
    tt = (KIT / "core" / "turtle" / "turtle.py").read_text()
    check("stall advice: no 'run in the background' (a turn's leftovers are stopped at its end)",
          "Run long commands in the background" not in tt)
    print(f"{N - len(FAILS)}/{N} passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
