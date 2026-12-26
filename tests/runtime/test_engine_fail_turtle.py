#!/usr/bin/env python3
"""Engine fit 2, unit T (owner 2026-12-14): a broken model engine is not a member's crash; a copied organism never
shares the original's private state; Start Fresh moves (never deletes) everything into ~/turtle-reset-<UTC>/.

Owner's evidence: an MLX server answered /v1/models while every chat request 404'd ('generation thread died: Model type
qwen4_moe not supported'; OpenCode 'APIError Not Found: generation thread died'); the turn was recorded as 'The session
ended with an error' and two automatic 'recover' turns 3 s apart crashed the same way. After a reset by hand into
~/Turtle, the toolkit engine still running carried the OLD organism's key file (its id).

Hermetic: temp HOME / XDG state / machine dir, hand-written turn records and logs, stand-in processes and a stand-in
launchctl; no AI session, no model, no network.
  python3 tests/runtime/test_engine_fail_turtle.py
"""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
W = Path(tempfile.mkdtemp(prefix="test-engine-fail-")).resolve()
FAILS: list[str] = []
N = 0
LINE = "generation thread died: Model type qwen4_moe not supported"


def check(name: str, cond: bool, detail="") -> None:
    global N
    N += 1
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f"\n       {str(detail)[:900]}"))
    if not cond:
        FAILS.append(name)


def org_env() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ORGANISM_", "WATERING_"))}
    env.update({"HOME": str(W / "home"), "SEEDLING_DATA_HOME": str(W / "home" / ".local" / "share" / "seedling"),
                "XDG_STATE_HOME": str(W / "home" / ".local" / "state"), "ORGANISM_MACHINE_DIR": str(W / "machine"),
                "XDG_CONFIG_HOME": str(W / "home" / ".config")})
    return env


def run(*a, env=None, cwd=None):
    return subprocess.run([*organism_cmd.organism(KIT), *a], env=env or org_env(), capture_output=True, text=True,
                          cwd=str(cwd or W), timeout=300)


def engine_part(T, root: Path) -> None:
    import sense
    logs = root / "logs"
    logs.mkdir(exist_ok=True)
    # the turtle's own engine is a local endpoint (as `organism model use` writes it); m6: only local ones count
    (root / ".organism" / "open_endpoints.json").write_text(json.dumps(
        {"default": "engine", "endpoints": {"engine": {"base_url": "http://127.0.0.1:1/v1"}}}))
    t0 = time.time() - 3
    slog = logs / "root-20261214T152000Z.jsonl"
    slog.write_text(json.dumps({"type": "step_start"}) + "\n" + json.dumps(
        {"type": "error", "sessionID": "s1", "error": {"name": "APIError",
                                                       "data": {"message": "Not Found: generation thread died"}}}) + "\n")
    (logs / "model-engine.log").write_text(
        "INFO: 127.0.0.1 - GET /v1/models 200\nTraceback (most recent call last):\n"
        "ModuleNotFoundError: No module named 'mlx_lm.models.qwen4_moe'\n" + LINE + "\n"
        "INFO: 127.0.0.1 - POST /v1/chat/completions 404\n")
    cred = T.member_facts(root, "root").get("credential")
    p = T.enqueue(root, "root", "owner_input", why="make me a landing page", by="owner")
    ref = sense.OWNER_REF + p.name

    def turn(i: int, log=slog, outcome="crash"):
        cur = {"turn_id": f"t{i}", "member": "root", "pipe": "open:engine", "credential": cred, "kinds": ["owner"],
               "refs": [ref], "why": "root — make me a landing page", "started_at": T.oc.utc_now()}
        why = T.ended_why(root, cur, outcome, 1, str(log), t0)
        rec = {"turn_id": cur["turn_id"], "member": "root", "outcome": outcome, "seconds": 2.0, "rc": 1,
               "pipe": cur["pipe"], "credential": cred, "kinds": cur["kinds"], "why": cur["why"],
               "started_at": cur["started_at"], "ended_at": T.oc.utc_now(), "progress": {}, **why}
        T.add_turn(root, rec)
        T.Loop(root).account(rec, cur)
        return rec

    rec = turn(1)
    check("reason: the engine's own line, not 'The session ended with an error'",
          "qwen4_moe not supported" in (rec.get("reason") or "")
          and "session ended with an error" not in (rec.get("reason") or "").lower(), rec.get("reason"))
    check("record: marked as an engine problem, waiting on the model",
          rec.get("engine_problem") is True and rec.get("waiting_on") == "model", rec)
    st = T.rj(T.sdir(root) / "stats.json", {})
    ms = (st.get("members") or {}).get("root", {})
    check("no recovery: the member is not marked as needing a recover turn, no crash counted",
          not ms.get("needs_recovery") and not ms.get("crashes") and not ms.get("auto_hold"), ms)
    h = (st.get("holds") or {}).get(cred) or {}
    check("hold: work on the broken model waits (kind model, the engine's line, fix choose_model)",
          h.get("kind") == "model" and h.get("engine_problem") and "qwen4_moe" in (h.get("line") or "")
          and h.get("fix") == "choose_model", h)
    q = T.rj(p, {})
    check("request: still open (not consumed), waiting on the model with the reason",
          p.is_file() and q.get("waiting_on") == "model" and "qwen4_moe" in (q.get("reason") or ""), q)
    cands, _ = sense.candidates(root, T.cfg_of(root), st)
    check("no 'recover' turn is offered for the member", not any("recover" in c.get("kinds", []) for c in cands),
          [c.get("kinds") for c in cands])
    qq = T.queue(root)
    check("the queue does not run it now (blocked with the engine's line)",
          not any(c["member"] == "root" for c in qq["ready"])
          and any("qwen4_moe" in str(b.get("blocked")) for b in qq["blocked"]), qq["blocked"])
    for i in range(2, 8):      # more failures than the breaker allows: never parks, never holds the member
        turn(i)
    st = T.rj(T.sdir(root) / "stats.json", {})
    ctl = T.control(root)
    check("breaker: repeated engine failures neither park the turtle nor count as session failures",
          not ctl.get("parked_reason") and not st.get("fail_run"), (ctl, st.get("fail_run")))
    a = T.app_state(root)
    w = a.get("waiting_on") or {}
    check("app-state waiting_on: waiting on the model, the engine's line, a fix",
          w.get("waiting_on") == "model" and "qwen4_moe" in (w.get("reason") or "") and w.get("fix"), w)
    row = next((x for x in a["requests"] if x["id"] == p.stem), {})
    check("feed: your request is 'waiting' on the model with the engine's line",
          row.get("state") == "waiting" and row.get("waiting_on") == "model" and "qwen4_moe" in (row.get("reason") or ""),
          row)
    res = next((x for x in a["results"] if x["turn_id"] == "t1"), {})
    check("results: the row carries the engine's line and engine_problem",
          "qwen4_moe" in (res.get("reason") or "") and res.get("engine_problem") is True
          and res.get("reason_kind") == "engine_problem", res)
    check("app-state: engine_problem is null without the record", a.get("engine_problem") is None, a.get("engine_problem"))

    # the owner chooses another model: the hold lifts at the next check
    sd = T.slotmod.state_dir(root)
    (sd / "engine.json").write_text(json.dumps({"model": "other", "engine": "llama.cpp", "port": 1}))
    L = T.Loop(root)
    st = L.stats()
    L._probe_holds(st)
    check("a new model choice lifts the hold", cred not in (L.stats().get("holds") or {}), L.stats().get("holds"))

    # C1 present: any failure of a local turn is the engine's; app-state shows the record
    c1 = {"at": T.oc.utc_now(), "model": "other", "engine": "mlx-lm", "line": "Model type qwen4_moe not supported",
          "kind": "unsupported_model", "fix": "choose_model"}
    (sd / "engine_problem.json").write_text(json.dumps(c1))
    plain = logs / "root-20261214T153000Z.jsonl"
    plain.write_text("Error: something else\n")
    os.utime(logs / "model-engine.log", (t0 - 100, t0 - 100))
    w2 = T.ended_why(root, {"pipe": "open:engine"}, "crash", 1, str(plain), t0)
    check("C1: a failed local turn while the record exists takes its line",
          w2.get("engine_problem") is True and "qwen4_moe not supported" in (w2.get("reason") or ""), w2)
    check("app-state: engine_problem = the record", (T.app_state(root).get("engine_problem") or {}).get("kind")
          == "unsupported_model")
    eps = root / ".organism" / "open_endpoints.json"
    eps.write_text(json.dumps({"default": "engine", "endpoints": {"engine": {"base_url": "http://127.0.0.1:1/v1"}}}))
    prob = T.ensure_model(root, "open:engine", {}, T.cfg_of(root))
    check("ensure_model: a recent record is the problem (no new start per turn)",
          bool(prob) and "qwen4_moe" in prob, prob)
    (sd / "engine_problem.json").unlink()
    # a request error on a healthy engine (full context) stays a session failure
    ctx = logs / "root-20261214T154000Z.jsonl"
    ctx.write_text(json.dumps({"type": "error", "error": {"name": "APIError", "data": {
        "message": "request exceeds the available context size"}}}) + "\n")
    w3 = T.ended_why(root, {"pipe": "open:engine"}, "crash", 1, str(ctx), t0)
    check("a full-context API error is not an engine problem", not w3.get("engine_problem"), w3)
    w4 = T.ended_why(root, {"pipe": "claude"}, "crash", 1, str(slog), t0)
    check("a cloud pipe's failure is never an engine problem", not w4.get("engine_problem"), w4)
    # check m6: a hosted open provider (not on this machine) answering 404/500 is not a broken local engine
    eps.write_text(json.dumps({"default": "engine", "endpoints": {
        "engine": {"base_url": "http://127.0.0.1:1/v1"},
        "custom": {"base_url": "https://api.example.com/v1"},
        "trick": {"base_url": "http://localhost:1@api.example.com/v1"}}}))
    w5 = T.ended_why(root, {"pipe": "open:custom"}, "crash", 1, str(slog), t0)
    check("a hosted open provider's 'Not Found' is not an engine problem (no model hold)",
          not w5.get("engine_problem") and "could not run" not in (w5.get("reason") or ""), w5)
    os.utime(logs / "model-engine.log", None)        # a fresh local engine log must not be blamed either
    w5b = T.ended_why(root, {"pipe": "open:custom"}, "crash", 1, str(slog), t0)
    check("a hosted provider's failure is not blamed on the local engine's log", not w5b.get("engine_problem")
          and "engine stopped" not in (w5b.get("reason") or ""), w5b)
    os.utime(logs / "model-engine.log", (t0 - 100, t0 - 100))
    w6 = T.ended_why(root, {"pipe": "open:trick"}, "crash", 1, str(slog), t0)
    check("an address that only looks local is not local either", not w6.get("engine_problem"), w6)
    w7 = T.ended_why(root, {"pipe": "open:engine"}, "crash", 1, str(slog), t0)
    check("the same error from the local engine still is", w7.get("engine_problem") is True, w7)
    # an ordinary crash still asks for recovery (unchanged)
    st = T.rj(T.sdir(root) / "stats.json", {})
    st.get("holds", {}).clear()
    T.wj(T.sdir(root) / "stats.json", st)
    T.enqueue(root, "root", "owner_input", why="second thing", by="owner")
    cur = {"turn_id": "t-plain", "member": "root", "pipe": "open:engine", "credential": cred, "kinds": ["owner"],
           "refs": [], "why": "root — x"}
    why = T.ended_why(root, cur, "crash", 1, str(plain), t0)
    rec = {"turn_id": "t-plain", "member": "root", "outcome": "crash", "seconds": 5.0, "ended_at": T.oc.utc_now(),
           "progress": {}, **why}
    T.Loop(root).account(rec, cur)
    ms = (T.rj(T.sdir(root) / "stats.json", {}).get("members") or {}).get("root", {})
    check("an ordinary crash still marks the member for recovery", ms.get("needs_recovery") is True, ms)


def copy_part(env: dict) -> None:
    sys.path.insert(0, str(KIT / "core" / "turtle"))
    import slot as SL
    a = W / "orgA"
    assert run("init", str(a), env=env).returncode == 0
    ida = SL.org_id(a)
    b = W / "orgB"
    shutil.copytree(a, b, symlinks=True)
    idb = SL.org_id(b)
    check("copy: a copied organism gets its own id (never the original's private state)", idb != ida, (ida, idb))
    check("copy: the original keeps its id", SL.org_id(a) == ida)
    check("copy: the copy's id is stable", SL.org_id(b) == idb)
    moved = W / "orgA-moved"
    os.rename(a, moved)
    check("move: a moved organism keeps its id", SL.org_id(moved) == ida, SL.org_id(moved))
    os.rename(moved, a)


def fresh_part(env: dict) -> None:
    import hashlib
    sys.path.insert(0, str(KIT / "core" / "turtle"))
    import slot as SL
    home = W / "home"
    root = home / "Turtle"
    assert run("init", str(root), env=env).returncode == 0
    oid = SL.org_id(root)
    sb = SL.state_base()
    (sb / oid / "turtle").mkdir(parents=True, exist_ok=True)
    (sb / oid / "turtle" / "engine.key").write_text("k\n")
    la = home / "Library" / "LaunchAgents"
    la.mkdir(parents=True, exist_ok=True)
    import plistlib
    for name in (f"to.organism.turtle.{oid}.plist", f"to.organism.turtle.{oid}.ensure.plist"):
        with open(la / name, "wb") as fh:
            plistlib.dump({"Label": name[:-6], "EnvironmentVariables": {"ORGANISM_ROOT": str(root)}}, fh)
    sup = home / "Library" / "Application Support" / "Coherent Turtle"
    sup.mkdir(parents=True)
    (sup / "app.json").write_text("{}")
    (sup / "organism-path").write_text(str(root) + "\n")
    models = home / ".local" / "share" / "seedling" / "models"
    models.mkdir(parents=True)
    (models / "m.gguf").write_text("x")
    other = home / ".unsloth" / "studio" / "auth"
    other.mkdir(parents=True)
    stub = W / "bin"
    stub.mkdir()
    (stub / "launchctl").write_text(f"#!/bin/sh\necho \"$@\" >> {W / 'launchctl.log'}\nexit 0\n")
    (stub / "launchctl").chmod(0o755)
    sleeper = "import time; time.sleep(120)"
    # check m3: an older organism that still exists, has no service (taken off by hand), and whose engine still runs
    old = home / "my-org"
    assert run("init", str(old), env=env).returncode == 0
    old_id = SL.org_id(old)
    (sb / old_id / "turtle").mkdir(parents=True, exist_ok=True)
    (sb / old_id / "turtle" / "engine.key").write_text("k\n")
    procs = {
        "old": subprocess.Popen([sys.executable, "-c", sleeper, "--api-key-file", str(sb / old_id / "turtle" / "engine.key")],
                                start_new_session=True),
        "ours": subprocess.Popen([sys.executable, "-c", sleeper, "--api-key-file", str(sb / oid / "turtle" / "engine.key")],
                                 start_new_session=True),
        "orphan": subprocess.Popen([sys.executable, "-c", sleeper, "--api-key-file",
                                    str(sb / "f8e277d26f02" / "turtle" / "engine.key")], start_new_session=True),
        "unsloth": subprocess.Popen([sys.executable, "-c", sleeper, "--api-key-file", str(other / "llama_api_key_x")],
                                    start_new_session=True)}
    fenv = dict(env, ORGANISM_SERVICE_PLATFORM="darwin", PATH=f"{stub}:{env.get('PATH', '')}")
    try:
        time.sleep(0.3)
        r = run("turtle", "engines", env=fenv, cwd=home)
        rows = json.loads(r.stdout or "{}").get("engines", [])
        byp = {e["pid"]: e for e in rows}
        check("engines: lists the toolkit's engines with their organism; the old organism's one is an orphan",
              procs["ours"].pid in byp and byp[procs["ours"].pid]["organism_id"] == oid
              and not byp[procs["ours"].pid]["orphan"] and byp.get(procs["orphan"].pid, {}).get("orphan") is True
              and procs["unsloth"].pid not in byp, r.stdout + r.stderr)
        r = run("turtle", "start-fresh", "--go", env=dict(fenv, ORGANISM_TURN="x/y"), cwd=home)
        check("start-fresh: refused inside a session", r.returncode == 2 and root.is_dir(), r.stderr)
        r = run("turtle", "start-fresh", "--dry-run", env=fenv, cwd=home)
        d = json.loads(r.stdout or "{}")
        whats = sorted(m["what"] for m in d.get("moves", []))
        check("dry-run: lists the organism, its private state, both agents and the app folder; models kept",
              r.returncode == 0 and whats == sorted(["organism", "turtle private state", "service file", "service file",
                                                       "app support folder"])
              and str(models.parent) in d.get("kept", []), r.stdout + r.stderr)
        check("dry-run: stops this organism's engine, the orphan and the unmoved old organism's (m3), never Unsloth's",
              {e["pid"] for e in d.get("engines_to_stop", [])} == {procs["ours"].pid, procs["orphan"].pid, procs["old"].pid}, d)
        eo = {e["pid"]: e for e in d.get("engines_to_stop", [])}
        check("dry-run: each engine says why it stops; the old organism's is marked other and is not moved",
              eo.get(procs["old"].pid, {}).get("other") is True and all(e.get("why") for e in eo.values())
              and not any(m["from"] == str(old.resolve()) for m in d.get("moves", [])), d)
        r2 = run("turtle", "start-fresh", "--dry-run", "--keep-other-engines", env=fenv, cwd=home)
        d2 = json.loads(r2.stdout or "{}")
        check("dry-run --keep-other-engines: the old organism's engine is left running",
              r2.returncode == 0 and {e["pid"] for e in d2.get("engines_to_stop", [])} == {procs["ours"].pid, procs["orphan"].pid},
              r2.stdout + r2.stderr)
        check("dry-run: nothing changed", root.is_dir() and sup.is_dir() and (sb / oid).is_dir()
              and procs["ours"].poll() is None and not list(home.glob("turtle-reset-*")))
        r = run("turtle", "start-fresh", "--go", "--include-models", env=fenv, cwd=home)
        out = json.loads(r.stdout or "{}")
        base = Path(out.get("backup") or "/nonexistent")
        check("go: ok, everything moved into ~/turtle-reset-<UTC>/", r.returncode == 0 and out.get("ok")
              and base.parent == home and base.name.startswith("turtle-reset-"), r.stdout + r.stderr)
        check("go: moved, not deleted (organism, state, agents, app folder, models)",
              not root.exists() and (base / "organisms" / "Turtle" / ".organism" / "organism.json").is_file()
              and (base / "turtle-state" / oid / "turtle" / "engine.key").is_file()
              and (base / "services" / f"to.organism.turtle.{oid}.plist").is_file() and not list(la.glob("*.plist"))
              and (base / "app-support" / "Coherent Turtle" / "app.json").is_file() and not sup.exists()
              and (base / "models" / "seedling" / "models" / "m.gguf").is_file(), sorted(str(p) for p in base.rglob("*"))[:40])
        check("go: manifest.json records each move", len(json.loads((base / "manifest.json").read_text())["moved"]) == 6)
        for _ in range(50):
            if procs["ours"].poll() is not None and procs["orphan"].poll() is not None and procs["old"].poll() is not None:
                break
            time.sleep(0.2)
        check("go: this organism's, the orphan's and the old organism's engines were stopped; Unsloth's server was not",
              procs["ours"].poll() is not None and procs["orphan"].poll() is not None and procs["old"].poll() is not None
              and procs["unsloth"].poll() is None)
        check("go: the old organism without a service stays where it is", (old / ".organism" / "organism.json").is_file())
        lc = (W / "launchctl.log").read_text() if (W / "launchctl.log").exists() else ""
        check("go: the launchd agents were booted out first", f"to.organism.turtle.{oid}.ensure" in lc
              and "bootout" in lc, lc)
        pins = json.loads((SL.machine_dir() / SL.PINS).read_text())
        check("go: the old folder's id pin is forgotten (a new organism there starts clean)", str(root) not in pins)
        r = run("init", str(root), env=env)
        check("after: a new organism in the same folder has a new id and empty private state",
              r.returncode == 0 and SL.org_id(root) != oid and not (SL.state_base() / SL.org_id(root) / "turtle" /
                                                                    "stats.json").exists())
        r = run("turtle", "start-fresh", "--bogus", env=fenv, cwd=home)
        check("usage: an unknown flag is refused", r.returncode == 2)
    finally:
        for p in procs.values():
            if p.poll() is None:
                p.kill()
            p.wait()


def main() -> int:
    env = org_env()
    (W / "home").mkdir()
    os.environ.update({k: env[k] for k in ("HOME", "SEEDLING_DATA_HOME", "XDG_STATE_HOME", "ORGANISM_MACHINE_DIR",
                                           "XDG_CONFIG_HOME")})
    for k in [k for k in os.environ if k.startswith(("ORGANISM_ROOT", "WATERING_", "ORGANISM_MEMBER", "ORGANISM_TURN"))]:
        os.environ.pop(k, None)
    root = W / "org"
    r = run("init", str(root), env=env)
    assert r.returncode == 0, r.stderr
    r = run("turtle", "on", "--local", env=dict(env, ORGANISM_ROOT=str(root)))
    assert r.returncode == 0, r.stderr
    os.environ["ORGANISM_ROOT"] = str(root)
    sys.path.insert(0, str(KIT / "core" / "turtle"))
    import turtle as T
    print("engine problem is not a member crash (C3)")
    engine_part(T, root)
    os.environ.pop("ORGANISM_ROOT", None)
    print("a copied organism never shares the original's id")
    copy_part(env)
    print("start fresh")
    fresh_part(env)
    print(f"{N - len(FAILS)}/{N} passed")
    if not os.environ.get("KEEP_TMP"):
        shutil.rmtree(W, ignore_errors=True)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
