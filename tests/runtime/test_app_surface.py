#!/usr/bin/env python3
"""What the Mac app reads and runs in the toolkit: `organism turtle results|app-state|adopt`, download progress as
JSON lines (SEEDLING_PROGRESS=json), an engine that came with the toolkit (<kit>/.engines) used before any download,
and `turtle ensure` restarting the app's login item (ORGANISM_TURTLE_APP_LABEL) instead of starting a second loop.

Hermetic: temp organism, state, data and home; a toolkit copy at a path with a space (as inside the app); a stand-in
launchctl; no network, no model, no AI session.

  python3 tests/runtime/test_app_surface.py
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
W = Path(tempfile.mkdtemp(prefix="test-app-surface-"))
FAILS: list[str] = []
N = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global N
    N += 1
    print(f"{'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f" {detail}"))
    if not cond:
        FAILS.append(name)


def env(**kw) -> dict:
    e = {k: v for k, v in os.environ.items()
         if k not in ("ORGANISM_ROOT", "WATERING_DOMAIN", "ORGANISM_MEMBER", "ORGANISM_PIPE_USED", "ORGANISM_TURN")}
    e.update({"SEEDLING_DATA_HOME": str(W / "data"), "XDG_STATE_HOME": str(W / "state"),
              "ORGANISM_MACHINE_DIR": str(W / "state" / "m"), "HOME": str(W / "home"), "PYTHONDONTWRITEBYTECODE": "1"})
    e.update(kw)
    return e


def org(*a, kit: Path = KIT, root: Path | None = None, **kw) -> subprocess.CompletedProcess:
    r = root or W / "org"
    return subprocess.run([str(kit / "bin" / "organism"), *a], cwd=str(r), env=env(ORGANISM_ROOT=str(r), **kw),
                          capture_output=True, text=True, timeout=120)


def line(p: Path, o: dict) -> None:
    with open(p, "a") as fh:
        fh.write(json.dumps(o) + "\n")


def main() -> int:
    (W / "home").mkdir()
    r = subprocess.run([str(KIT / "bin" / "organism"), "init", str(W / "org"), "--no-git"], cwd=str(W), env=env(),
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    root = W / "org"
    logs = root / "logs"

    # ---- results: two finished turns (OpenCode log, Claude log), one refused (left out)
    (root / "NOTES").mkdir()
    (root / "NOTES" / "hello.md").write_text("hello\n")
    line(logs / "root-2026-12-14T01-00-00Z.jsonl", {"type": "step_start", "part": {"type": "step-start"}})
    line(logs / "root-2026-12-14T01-00-00Z.jsonl", {"type": "text", "part": {"type": "text",
         "text": "## Wrote a greeting into NOTES/hello.md for you\nmore"}})
    line(logs / "root-2026-12-14T02-00-00Z.jsonl", {"type": "result", "result": "Done."})
    line(logs / "usage.jsonl", {"turn": "t1", "member": "root", "log": "logs/root-2026-12-14T01-00-00Z.jsonl"})
    line(logs / "usage.jsonl", {"turn": "t2", "member": "root", "log": "logs/root-2026-12-14T02-00-00Z.jsonl"})
    line(logs / "usage.jsonl", {"turn": "t9", "member": "root", "log": "logs/../../etc/passwd"})
    base = {"member": "root", "seconds": 60}
    line(logs / "turns.jsonl", {**base, "turn_id": "t1", "outcome": "ok", "ended_at": "2026-12-14T01:05:00Z",
                                "why": "root — Write a greeting; marked urgent; you asked for it next",
                                "changed_sample": ["NOTES/hello.md", "NOTES/gone.md", "../outside.txt"]})
    line(logs / "turns.jsonl", {**base, "turn_id": "t2", "outcome": "stopped", "ended_at": "2026-12-14T02:05:00Z",
                                "why": "root — Tidy the folder", "changed_sample": []})
    line(logs / "turns.jsonl", {**base, "turn_id": "t3", "outcome": "refused", "ended_at": "2026-12-14T02:06:00Z",
                                "why": "root — x"})
    line(logs / "turns.jsonl", {**base, "turn_id": "t9", "outcome": "ok", "ended_at": "2026-12-14T02:07:00Z",
                                "why": "root — Escape", "changed_sample": []})
    (W / "outside.txt").write_text("not the organism's\n")
    r = org("turtle", "results", "--json")
    rs = json.loads(r.stdout) if r.returncode == 0 else []
    ids = [x["turn_id"] for x in rs]
    check("results: newest first, refused left out", ids == ["t9", "t2", "t1"], f"{ids} {r.stderr[-300:]}")
    t1 = next((x for x in rs if x["turn_id"] == "t1"), {})
    check("results: OpenCode's last text is the summary, title without markdown",
          t1.get("title") == "Wrote a greeting into NOTES/hello.md for you", str(t1))
    check("results: asked = the owner's words without the scheduling tail", t1.get("asked") == "Write a greeting", str(t1))
    check("results: only existing files inside the organism", t1.get("changed") == [str(root / "NOTES" / "hello.md")],
          str(t1.get("changed")))
    check("results: open = the first changed file", t1.get("open") == str(root / "NOTES" / "hello.md"))
    t2 = next((x for x in rs if x["turn_id"] == "t2"), {})
    check("results: a short reply ('Done.') is replaced by what was asked",
          t2.get("title") == "Stopped: Tidy the folder" and t2.get("summary") == "Done.", str(t2))
    check("results: nothing changed -> open the member's folder", t2.get("open") == str(root))
    t9 = next((x for x in rs if x["turn_id"] == "t9"), {})
    check("results: a log path outside logs/ is never read", t9.get("summary") is None, str(t9))
    r = org("turtle", "results", "--limit", "1", "--json")
    check("results: --limit", r.returncode == 0 and len(json.loads(r.stdout)) == 1)

    # ---- app-state: one read with everything; a decision with its options
    ab = ["--cite", "F-CT-6", "--anti-binder", "a", "--why-rejected", "b", "--resurrection", "c"]
    payload = {"question": "Which months should the table cover?", "input_type": "single-select",
               "context": {"background": "receipts from the whole year are in Downloads"},
               "urgency": "elevated", "options": [{"id": "q4", "label": "October to December", "recommended": True},
                                                  {"id": "year", "label": "The whole year"}]}
    w = org("wall", "write", "--from", "root", "--to", "owner", "--type", "OWNER_ADJUDICATION", "--payload-json",
            json.dumps(payload), *ab)
    check("setup: a decision wall", w.returncode == 0, w.stderr[-300:])
    org("wall", "write", "--from", "root", "--to", "owner", "--type", "REPORT", "--message", "fyi", *ab)
    (root / ".organism" / "turtle").mkdir(parents=True, exist_ok=True)
    line(root / ".organism" / "turtle" / "notices.jsonl", {"ts": "2026-12-14T02:00:00Z", "kind": "held", "text": "root is held"})
    r = org("turtle", "app-state")
    st = json.loads(r.stdout) if r.returncode == 0 else {}
    check("app-state: answers JSON", r.returncode == 0 and st.get("v") == 1, r.stderr[-400:])
    check("app-state: status fields", all(k in st for k in ("mode", "loop_running", "paused", "now", "spend", "model")),
          str(list(st)))
    check("app-state: results included", [x["turn_id"] for x in st.get("results", [])] == ["t9", "t2", "t1"])
    ds = st.get("decisions") or []
    check("app-state: only decisions, with question and options", len(ds) == 1 and ds[0]["question"].startswith(
        "Which months") and [o["id"] for o in ds[0]["options"]] == ["q4", "year"] and ds[0]["options"][0]["recommended"],
          json.dumps(ds)[:400])
    check("app-state: notices", (st.get("notices") or [{}])[-1].get("kind") == "held")
    if ds:
        d = org("decide", ds[0]["path"], "--option", "q4")
        check("decide with the option the app shows", d.returncode == 0, d.stderr[-300:])
        st2 = json.loads(org("turtle", "app-state").stdout)
        check("app-state: an answered decision is gone", st2.get("decisions") == [], str(st2.get("decisions")))

    # ---- adopt: an organism made by one toolkit, run from another (the app's, at a path with a space)
    app_kit = W / "Coherent Turtle.app" / "Contents" / "Resources" / "toolkit"
    shutil.copytree(KIT, app_kit, ignore=shutil.ignore_patterns("tests", "mac", ".git", "__pycache__", ".tools",
                                                                 ".engines", "browser-capture"))
    sd = W / "state"
    org("turtle", "set", "model_start", f"engine=exec {KIT}/bin/organism model serve --org {root}")
    import importlib.util
    spec = importlib.util.spec_from_file_location("slot", KIT / "core" / "turtle" / "slot.py")
    os.environ.update({"XDG_STATE_HOME": str(sd), "ORGANISM_MACHINE_DIR": str(sd / "m"), "HOME": str(W / "home")})
    sys.path.insert(0, str(KIT / "lib"))
    slot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(slot)
    (slot.state_dir(root) / "engine.json").write_text(json.dumps({"model": "m", "port": 8481}))
    r = org("turtle", "adopt", kit=app_kit)
    check("adopt: runs from a toolkit at a path with a space", r.returncode == 0, r.stderr[-400:] + r.stdout[-200:])
    meta = json.loads((root / ".organism" / "organism.json").read_text())
    check("adopt: organism.json records the app's toolkit", meta.get("kit") == str(app_kit), meta.get("kit"))
    hooks = (root / ".claude" / "settings.json").read_text()
    check("adopt: hooks point at the app's toolkit only", str(app_kit / "core" / "hooks") in hooks
          and str(KIT / "core" / "hooks") not in hooks, hooks[:300])
    r = org("turtle", "set", kit=app_kit)
    check("adopt: the engine start command uses the app's toolkit", f"'{app_kit}/bin/organism' model serve" in r.stdout,
          r.stdout[-400:])
    r = org("doctor", kit=app_kit)
    check("adopt: doctor finds toolkit, hooks and rules current",
          "ok    toolkit path matches" in r.stdout and "ok    hooks installed" in r.stdout
          and "ok    rules copies current" in r.stdout, r.stdout[-800:])
    check("adopt: refused inside a member session",
          org("turtle", "adopt", kit=app_kit, ORGANISM_MEMBER="root").returncode != 0)

    # ---- an engine that came with the toolkit is used first (nothing downloaded)
    lock = W / "engines.lock"
    lock.write_text("version llama.cpp b12815\nllama.cpp linux-x64 " + "0" * 64 + " file:///nonexistent.tgz\n")
    eng = app_kit / ".engines" / "llama.cpp" / "b12815"
    eng.mkdir(parents=True)
    (eng / "llama-server").write_text("#!/bin/sh\n")
    (eng / "llama-server").chmod(0o755)
    probe = ("import sys; sys.path.insert(0, sys.argv[1]); import model; "
             "print(model.engine_home('llama.cpp')); print(model.engine_ok('llama.cpp'))")
    pe = env(SEEDLING_ENGINES_LOCK=str(lock), SEEDLING_ENGINE_PLATFORM="linux-x64")
    r = subprocess.run([sys.executable, "-c", probe, str(app_kit / "core" / "model")], env=pe, capture_output=True, text=True)
    check("bundled engine: not used until marked complete", str(W / "data") in r.stdout and "False" in r.stdout, r.stdout + r.stderr)
    (eng / ".complete").write_text("llama.cpp b12815 linux-x64 (shipped with the app)\n")
    r = subprocess.run([sys.executable, "-c", probe, str(app_kit / "core" / "model")], env=pe, capture_output=True, text=True)
    check("bundled engine: used first, nothing to download", r.stdout.splitlines()[:2] == [str(eng), "True"],
          r.stdout + r.stderr)

    # ---- download progress as JSON lines
    src = W / "m.gguf"
    src.write_bytes(b"GGUF" + os.urandom(3_000_000))
    sha = hashlib.sha256(src.read_bytes()).hexdigest()
    cat = W / "models.json"
    cat.write_text(json.dumps({"models": [{"id": "tiny", "name": "Tiny", "format": "gguf", "licence": "x", "file": "m.gguf",
                                          "size": src.stat().st_size, "sha256": sha, "url": f"file://{src}",
                                          "min_total_mb": 0, "context": 4096, "for": "tests"}]}))
    r = org("model", "get", "tiny", SEEDLING_PROGRESS="json", SEEDLING_MODELS_CATALOG=str(cat))
    pl = [json.loads(x) for x in r.stdout.splitlines() if x.startswith('{"progress"')]
    check("progress: JSON lines with bytes and total", r.returncode == 0 and pl and pl[0]["total"] == src.stat().st_size
          and pl[0]["file"] == "m.gguf", r.stdout[-300:] + r.stderr[-300:])
    (W / "data" / "models" / "m.gguf").unlink()
    r = org("model", "get", "tiny", SEEDLING_MODELS_CATALOG=str(cat))
    check("progress: none without SEEDLING_PROGRESS", r.returncode == 0 and '{"progress"' not in r.stdout)

    # ---- ensure restarts the app's login item, not a second loop
    fake = W / "fakebin"
    fake.mkdir()
    (fake / "launchctl").write_text(f"#!/bin/sh\necho \"$@\" >> {W}/launchctl.log\nexit 0\n")
    (fake / "launchctl").chmod(0o755)
    sys.path.insert(0, str(KIT / "core" / "turtle"))
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import service; from pathlib import Path; "
            "print(service.managed_start(Path(sys.argv[2])))")
    se = env(ORGANISM_SERVICE_PLATFORM="darwin", PATH=f"{fake}:{os.environ['PATH']}",
             ORGANISM_TURTLE_APP_LABEL="to.organism.turtle.app.loop")
    r = subprocess.run([sys.executable, "-c", code, str(KIT / "core" / "turtle"), str(root)], env=se,
                       capture_output=True, text=True)
    lc = (W / "launchctl.log").read_text() if (W / "launchctl.log").exists() else ""
    check("service: the app's loop is kickstarted", r.stdout.strip() == "True" and
          f"kickstart gui/{os.getuid()}/to.organism.turtle.app.loop" in lc, r.stdout + r.stderr + lc)
    (W / "launchctl.log").unlink()
    se["ORGANISM_TURTLE_APP_LABEL"] = "bad label; rm -rf /"
    r = subprocess.run([sys.executable, "-c", code, str(KIT / "core" / "turtle"), str(root)], env=se,
                       capture_output=True, text=True)
    lc = (W / "launchctl.log").read_text() if (W / "launchctl.log").exists() else ""
    check("service: a malformed label is ignored", r.stdout.strip() == "False" and "rm -rf" not in lc, r.stdout + lc)

    print(f"\ntest_app_surface: {N - len(FAILS)} passed, {len(FAILS)} failed")
    shutil.rmtree(W, ignore_errors=True)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
