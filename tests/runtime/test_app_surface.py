#!/usr/bin/env python3
"""What the Mac app reads and runs in the toolkit: `organism turtle results|app-state|adopt`, download progress as
JSON lines (SEEDLING_PROGRESS=json), an engine that came with the toolkit (<kit>/.engines) used before any download,
and `turtle ensure` restarting the app's login item (ORGANISM_TURTLE_APP_LABEL) instead of starting a second loop.

Hermetic: temp organism, state, data and home; a toolkit copy at a path with a space (as inside the app); a stand-in
launchctl; no network, no model, no AI session.

  python3 tests/runtime/test_app_surface.py
"""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import hashlib
import json
import time
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
W = Path(tempfile.mkdtemp(prefix="test-app-surface-")).resolve()  # macOS: /var is a link to /private/var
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
    return subprocess.run([*organism_cmd.organism(kit), *a], cwd=str(r), env=env(ORGANISM_ROOT=str(r), **kw),
                          capture_output=True, text=True, timeout=120)


def line(p: Path, o: dict) -> None:
    with open(p, "a") as fh:
        fh.write(json.dumps(o) + "\n")


def main() -> int:
    (W / "home").mkdir()
    r = subprocess.run([*organism_cmd.organism(KIT), "init", str(W / "org"), "--no-git"], cwd=str(W), env=env(),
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
    oid = json.loads((root / ".organism" / "organism.json").read_text())["id"]
    tpriv = W / "state" / "organism" / oid / "turtle" / "turns.jsonl"     # the turtle's own records (review M10)
    tpriv.parent.mkdir(parents=True, exist_ok=True)
    line(tpriv, {**base, "turn_id": "t1", "outcome": "ok", "ended_at": "2026-12-14T01:05:00Z",
                                "why": "root — Write a greeting; marked urgent; you asked for it next",
                                "changed_sample": ["NOTES/hello.md", "NOTES/gone.md", "../outside.txt"]})
    line(tpriv, {**base, "turn_id": "t2", "outcome": "stopped", "ended_at": "2026-12-14T02:05:00Z",
                                "why": "root — Tidy the folder", "changed_sample": []})
    line(tpriv, {**base, "turn_id": "t3", "outcome": "refused", "ended_at": "2026-12-14T02:06:00Z",
                                "why": "root — x"})
    line(tpriv, {**base, "turn_id": "t9", "outcome": "ok", "ended_at": "2026-12-14T02:07:00Z",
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
    oidn = json.loads((root / ".organism" / "organism.json").read_text())["id"]
    line(W / "state" / "organism" / oidn / "turtle" / "notices.jsonl",       # the turtle's own notices are private
         {"ts": "2026-12-14T02:00:00Z", "kind": "held", "text": "root is held"})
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
    r = org("turtle", "adopt", "--if-moved", kit=app_kit)
    check("adopt --if-moved: nothing to do when this toolkit already runs it", r.returncode == 0 and r.stdout == "",
          r.stdout + r.stderr)
    link = W / "link-to-app"
    link.symlink_to(W / "Coherent Turtle.app")
    m2 = json.loads((root / ".organism" / "organism.json").read_text())
    m2["kit"] = str(link / "Contents" / "Resources" / "toolkit")      # same toolkit, other path form (/var vs /private/var)
    (root / ".organism" / "organism.json").write_text(json.dumps(m2))
    r = org("turtle", "adopt", "--if-moved", kit=app_kit)
    check("adopt --if-moved: the same toolkit under another path form is not a move", r.stdout == "", r.stdout)
    m2["kit"] = "/nonexistent/old/toolkit"
    (root / ".organism" / "organism.json").write_text(json.dumps(m2))
    r = org("turtle", "adopt", "--if-moved", kit=app_kit)
    meta = json.loads((root / ".organism" / "organism.json").read_text())
    check("adopt --if-moved: a moved app takes the folder over again", r.returncode == 0 and meta.get("kit") == str(app_kit),
          r.stdout + r.stderr)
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

    # ---- a task that waits says why (a model server not answering), instead of looking dropped
    st0 = json.loads(org("turtle", "app-state").stdout)
    check("waiting_on: none while nothing you asked waits", st0.get("waiting_on") is None, str(st0.get("waiting_on")))
    org("turtle", "urgent", "Summarise the notes")
    sp = slot.state_dir(root) / "stats.json"
    stats = json.loads(sp.read_text()) if sp.exists() else {}
    ck = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import turtle as t; "
                         "from pathlib import Path; print(t.member_facts(Path(sys.argv[2]), 'root')['credential'])",
                         str(KIT / "core" / "turtle"), str(root)], env=env(ORGANISM_ROOT=str(root)),
                        capture_output=True, text=True).stdout.strip() or "open:unsloth"
    stats.setdefault("holds", {})["claude-account-of-a-member"] = {"until": time.time() + 540, "kind": "rate_limit",
                                                                   "why": "not root's"}
    stats["holds"][ck] = {"until": time.time() + 540, "kind": "model_down",
                                                     "why": "the local model server for 'unsloth' is not answering"}
    sp.write_text(json.dumps(stats))
    w = json.loads(org("turtle", "app-state").stdout).get("waiting_on") or {}
    check("waiting_on: a held model server is named as the reason", w.get("kind") == "model_down"
          and w.get("requests", 0) >= 1 and 0 < (w.get("retry_in_sec") or 0) <= 540 and w.get("server") == "unsloth", str(w))
    fd = json.loads(org("turtle", "app-state").stdout).get("requests") or []
    check("feed: what you asked shows, waiting, with the reason", bool(fd) and fd[0].get("asked") == "Summarise the notes"
          and fd[0].get("state") == "waiting" and fd[0].get("reason_kind") == "model_down", str(fd)[:300])
    rq = sorted((tpriv.parent / "requests").glob("*.json"))[-1]      # the owner's private queue (review M10)
    dn = rq.parent / "done" / rq.name
    dn.parent.mkdir(exist_ok=True)
    qd = json.loads(rq.read_text())
    qd.update({"turn_id": "t-feed", "outcome": "ok", "ended_at": qd["created_at"]})
    dn.write_text(json.dumps(qd))
    rq.unlink()
    fd = json.loads(org("turtle", "app-state").stdout).get("requests") or []
    check("feed: an answered request stays, done, with its turn", bool(fd) and fd[0].get("state") == "done"
          and fd[0].get("turn_id") == "t-feed", str(fd)[:300])
    stats["holds"][ck]["until"] = time.time() - 1
    sp.write_text(json.dumps(stats))
    w = json.loads(org("turtle", "app-state").stdout).get("waiting_on")
    check("waiting_on: an expired hold is not a reason", w is None or w.get("kind") != "model_down", str(w))

    # ---- live view of the running task: last actions in plain words, and how long since the last one
    import datetime
    now_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    curf = tpriv.parent / "current.json"      # the turtle's private copy of the running turn (review M10)
    curf.write_text(json.dumps({"status": "RUNNING", "turn_id": "t-live", "member": "root",
                                "why": "Sort the receipts", "started_at": now_iso}))
    (root / "logs").mkdir(exist_ok=True)
    lg = root / "logs" / ("root-" + now_iso.replace(":", "-") + ".jsonl")
    ev = [{"type": "step_start", "timestamp": 1797024524455, "part": {"type": "step-start"}},
          {"type": "tool_use", "timestamp": 1797024596986, "part": {"type": "tool", "tool": "read", "state": {
              "status": "completed", "input": {"filePath": str(root / "notes" / "receipts.md")}, "output": "x" * 500}}},
          {"type": "tool_use", "timestamp": 1797024597986, "part": {"type": "tool", "tool": "bash", "state": {
              "input": {"command": "ls -la receipts"}}}},
          {"type": "text", "timestamp": 1797024598986, "part": {"type": "text", "text": "I found 14 receipts."}},
          {"type": "assistant", "message": {"id": "m1", "content": [{"type": "tool_use", "name": "Write",
                                                                     "input": {"file_path": str(root / "out.md")}}]}}]
    lg.write_text("\n".join(json.dumps(e) for e in ev) + "\n")
    r = org("turtle", "live")
    lv = json.loads(r.stdout or "{}")
    texts = [e["text"] for e in lv.get("events", [])]
    check("live: the running task's actions in plain words",
          lv.get("running") and texts == ["Read notes/receipts.md", "Ran: ls -la receipts", "I found 14 receipts.",
                                          "Wrote out.md"], r.stdout[-500:] + r.stderr[-300:])
    check("live: last activity is measured", isinstance(lv.get("last_activity_sec"), int)
          and lv["last_activity_sec"] < 60 and lv.get("stall_after_sec", 0) > 0, str(lv)[:300])
    check("live: tool output is never shown", "xxxx" not in r.stdout)
    check("live: shell runs are marked as technical steps (kept behind a disclosure in the app)",
          [e["kind"] for e in lv.get("events", [])] == ["action", "command", "said", "action"], str(lv)[:400])
    # your own words as the title when the running step is for something you asked (UX round 3 M4)
    rq = tpriv.parent / "requests"
    rq.mkdir(parents=True, exist_ok=True)
    rf = rq / "20261214T060000Z_request_root_live.json"
    rf.write_text(json.dumps({"member": "root", "kind": "owner_input", "by": "owner",
                              "why": "Sort the receipts in Downloads", "created_at": now_iso}))
    curf.write_text(json.dumps({"status": "RUNNING", "turn_id": "t-live", "member": "root", "why": "Sort the receipts",
                                "started_at": now_iso, "refs": ["owner-requests/" + rf.name]}))
    lv2 = json.loads(org("turtle", "live").stdout or "{}")
    check("live: the request you made is the title", lv2.get("request") == "Sort the receipts in Downloads", str(lv2)[:300])
    rf.unlink()
    curf.unlink()
    check("live: nothing running", json.loads(org("turtle", "live").stdout).get("running") is False)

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
