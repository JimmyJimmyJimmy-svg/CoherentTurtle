#!/usr/bin/env python3
"""advice.py — the setup advisor (0.1.7 A3): would another model or context on THIS machine give a better result?

  organism model advise [--job-tokens N] [--kind code|write] [--json]

What it compares: the job's need (tokens, e.g. the plan gate's measured total) with the room one session has on the
model in use, and every text model this machine can run (catalog models and models already here), each at the largest
context that fits this machine's model budget (found.fit_context: the same rule recommend/use/refit use).

What it says (never acts; switching is the owner's tap: `organism model use <id> --context N`):
  - switch:      ONLY when lib/install/advice.json holds a MEASURED benchmark row showing that the other setup gave a
                 better result for this kind of job (mechanical score or judge score above noise), and that setup fits
                 here. Rows come from the 0.1.7 benchmark (bench/report.py); an unmeasured combination gives no switch
                 advice, ever (binder: quality on the user's setup, measured, not guessed).
  - small_steps: every model that fits this machine is capped at 8K of context: Turtle does the job in small checked
                 steps (the plan gate splits it), slower but checked step by step.
  - none:        the job fits the current setup, or nothing measured says another setup is better.
Options with a bigger window are listed as facts ("4B fits 16K here") without a recommendation.
Stdlib only; both run modes (it reads the machine and the organism's choice, never the run mode).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(KIT / "lib"), str(HERE)]
import found as fitmod  # noqa: E402

ADVICE_FILE = KIT / "lib" / "install" / "advice.json"
MECH_GAIN = 0.1          # the benchmark's noise floor (plan §2.3): a gain smaller than this is not a gain
JUDGE_GAIN = 1.0


def rows(path: Path | None = None) -> list[dict]:
    try:
        j = json.loads((path or ADVICE_FILE).read_text())
        return [r for r in j.get("rows", []) if isinstance(r, dict)]
    except (OSError, ValueError):
        return []


def options(catalog: list[dict], present: dict, ram_mb: int) -> list[dict]:
    """Every text model this machine can run, at the largest context that fits its model budget (None = does not fit).
    Experimental and non-GGUF catalog entries are left out (never recommended; 0.1.6)."""
    out = []
    for c in catalog:
        if c.get("experimental") or c.get("format") != "gguf":
            continue
        have = c["id"] in present
        cx = fitmod.fit_context(c["size"] / (1 << 20), c.get("kv_mb_per_1k"), ram_mb, c.get("context"))
        out.append({"id": c["id"], "name": c.get("name", c["id"]), "context": cx, "installed": have,
                    "size_mb": int(c["size"] / (1 << 20))})
    for mid, e in present.items():
        if any(o["id"] == mid for o in out) or e.get("format") != "gguf" or e.get("kind"):
            continue
        p = Path(e.get("path", ""))
        try:
            size = sum(x.stat().st_size for x in fitmod.split_parts(p) if x.is_file()) if p.is_file() else 0
            fit = fitmod.gguf_fit(p, size, ram_mb, e.get("context")) if size else {}
        except OSError:
            fit = {}
        out.append({"id": mid, "name": e.get("name", mid), "context": fit.get("context") if fit.get("ok") else None,
                    "installed": True, "size_mb": int(size / (1 << 20))})
    return out


def _gain(r: dict) -> bool:
    g = r.get("gain") or {}
    return float(g.get("mechanical") or 0) >= MECH_GAIN or float(g.get("judge") or 0) >= JUDGE_GAIN


def advise(current: dict | None, opts: list[dict], room: int | None = None, job_tokens: int | None = None,
           kind: str = "code", measured: list[dict] | None = None) -> dict:
    """current = {model, context}; opts from options(); room = one session's room on the current setup (tokens);
    job_tokens = what the job needs (None = unknown). Returns {advice, text, command?, options, evidence?}."""
    cur_id, cur_ctx = (current or {}).get("model"), int((current or {}).get("context") or 0)
    fits = [o for o in opts if o.get("context")]
    bigger = sorted((o for o in fits if o["context"] > cur_ctx), key=lambda o: -o["context"])
    facts = [f"{o['name']} fits {o['context'] // 1024}K of context on this machine"
             + ("" if o["installed"] else " (download needed)") for o in bigger[:3]]
    out = {"advice": "none", "text": None, "options": fits, "facts": facts, "current": current}
    if job_tokens is not None and room is not None and job_tokens <= room:
        return out                       # the job fits the setup in use: nothing to change
    for r in measured if measured is not None else rows():
        if r.get("kind", "code") != kind or not _gain(r):
            continue
        fr, to = r.get("from") or {}, r.get("to") or {}
        if fr.get("model") != cur_id or int(fr.get("context") or 0) != cur_ctx:
            continue                     # the row is about another starting setup
        o = next((x for x in fits if x["id"] == to.get("model") and x["context"] >= int(to.get("context") or 0)), None)
        if not o:
            continue                     # the better setup does not fit this machine
        ctx = int(to["context"])
        out.update(advice="switch", evidence=r.get("evidence"), command=f"organism model use {o['id']} --context {ctx}",
                   text=f"This {'coding ' if kind == 'code' else ''}job will work better with {o['name']} at "
                        f"{ctx // 1024}K than with your current model at {cur_ctx // 1024}K on this Mac (measured: "
                        f"{r.get('evidence') or 'Turtle benchmark'}). Switch?" + ("" if o["installed"] else
                                                                                  " It needs a download first."))
        return out
    top = max((o["context"] for o in fits), default=0)
    if fits and top <= fitmod.MIN_CTX:
        out.update(advice="small_steps",
                   text=f"This Mac can hold {top // 1024}K of context. Turtle will do this in small steps; it will "
                        "take longer and the result will be checked step by step.")
    return out


def for_root(root: Path, job_tokens: int | None = None, kind: str = "code", ram_mb: int | None = None,
             room: int | None = None) -> dict:
    """advise() for this organism's engine and this machine (used by the CLI and the plan gate). room: the working
    room of one session (the plan gate passes its own number, so both compare the same way)."""
    import model as mm
    import organism_proc as proc
    ram = ram_mb if ram_mb is not None else int(proc.memory().get("total_mb") or 0)
    ch = mm.choice(root) or {}
    if room is None:
        try:
            import plan_gate
            room = plan_gate.room(root, "open:engine")["part_max"]
        except Exception:      # noqa: BLE001
            room = None
    return advise({"model": ch.get("model"), "context": ch.get("context")}, options(mm.catalog(), mm.present(), ram),
                  room, job_tokens, kind)


def cli(root: Path | None, a: list[str], as_json: bool) -> int:
    if root is None:
        raise SystemExit("not inside an organism (cd into it, or --org DIR)")
    try:
        jt = int(a[a.index("--job-tokens") + 1]) if "--job-tokens" in a else None
        kind = a[a.index("--kind") + 1] if "--kind" in a else "code"
    except (IndexError, ValueError):
        raise SystemExit("usage: organism model advise [--job-tokens N] [--kind code|write] [--json]")
    r = for_root(root, jt, kind)
    if as_json:
        print(json.dumps(r, indent=1))
        return 0
    print(r["text"] or "No change needed: nothing measured says another setup here gives a better result.")
    if r.get("command"):
        print("  to switch: " + r["command"])
    for f in r["facts"]:
        print("  - " + f)
    return 0
