#!/usr/bin/env python3
"""Turtle 0.1.3: the design kit, the design step in every prompt, the design check loop (core/runtime/app_review.py)
and the vision projector next to Turtle's model.

Hermetic: a temp organism, no AI session, no network. The screenshots step (organism browser check, needs Chromium)
is replaced by a fake report; the review gate itself (integrations/browser/lib/review.mjs, Node.js) is the real one.
  python3 tests/runtime/test_app_design.py
"""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import http.client
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
W = Path(tempfile.mkdtemp(prefix="test-app-design-")).resolve()
FAILS: list[str] = []
N = 0
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")


def gguf(path: Path, kv: dict) -> None:
    """A header-only GGUF file with these key-values (str, int -> uint32, bool)."""
    import struct
    out = b"GGUF" + struct.pack("<IQQ", 3, 0, len(kv))
    for k, v in kv.items():
        out += struct.pack("<Q", len(k)) + k.encode()
        if isinstance(v, bool):
            out += struct.pack("<IB", 7, int(v))
        elif isinstance(v, int):
            out += struct.pack("<II", 4, v)
        else:
            out += struct.pack("<IQ", 8, len(v)) + v.encode()
    path.write_bytes(out)


def check(name: str, cond, detail="") -> None:
    global N
    N += 1
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f"\n       {str(detail)[:900]}"))
    if not cond:
        FAILS.append(name)


def get(port: int, path: str):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    c.request("GET", path, headers={"Host": f"127.0.0.1:{port}"})
    r = c.getresponse()
    body = r.read()
    ct = r.getheader("Content-Type") or ""
    c.close()
    return r.status, ct, body


def main() -> int:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ORGANISM_", "WATERING_", "TURTLE_"))}
    env.update({"HOME": str(W / "home"), "SEEDLING_DATA_HOME": str(W / "data"), "XDG_STATE_HOME": str(W / "state"),
                "ORGANISM_MACHINE_DIR": str(W / "state" / "m"), "BROWSER_REVIEW_LEDGER": str(W / "ledger")})
    (W / "home").mkdir()
    root = W / "org"
    r = subprocess.run([*organism_cmd.organism(KIT), "init", str(root)], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    env["ORGANISM_ROOT"] = str(root)
    os.environ.update({k: v for k, v in env.items() if k in ("HOME", "SEEDLING_DATA_HOME", "XDG_STATE_HOME",
                                                             "ORGANISM_MACHINE_DIR", "ORGANISM_ROOT",
                                                             "BROWSER_REVIEW_LEDGER")})
    for k in [k for k in os.environ if k.startswith(("ORGANISM_TURN", "ORGANISM_MEMBER", "WATERING_"))]:
        del os.environ[k]

    def org(*a, extra=None):
        return subprocess.run([*organism_cmd.organism(KIT), *a], env={**env, **(extra or {})}, capture_output=True,
                              text=True, cwd=str(root), timeout=120)

    sys.path[:0] = [str(KIT / "core" / "runtime"), str(KIT / "core" / "turtle"), str(KIT / "lib"),
                    str(KIT / "core" / "model")]
    import runtime as rt          # noqa: E402
    import app_review as ar       # noqa: E402

    # ---- the kit is in the toolkit, licensed, served at /_turtle/ui/
    ui = KIT / "core" / "runtime" / "ui"
    css = (ui / "turtle-ui.css").read_text()
    check("kit: turtle-ui.css loads the bundled Pico (relative, no internet)",
          '@import url("pico.min.css")' in css and "http" not in css.split("*/", 1)[1].split("{", 1)[0])
    check("kit: Pico 2.1.1 bundled with its MIT licence", "v2.1.1" in (ui / "pico.min.css").read_text()[:200]
          and "MIT License" in (ui / "LICENSE-pico.md").read_text())
    check("kit: THIRD_PARTY records Pico", "Pico CSS 2.1.1" in (KIT / "THIRD_PARTY.md").read_text())
    check("kit: the system font first (SF Pro on a Mac)", "-apple-system" in css and "SF Pro" in css)
    check("kit: light and dark, reduced motion", "prefers-color-scheme: dark" in css and "prefers-reduced-motion" in css)
    check("kit: no web address anywhere in the kit's CSS",
          "://" not in "\n".join(line for line in css.splitlines() if not line.lstrip().startswith(("*", "/*"))))
    starter = (ui / "starter.html").read_text()
    check("kit: the starter page uses the kit and shows the three states",
          "/_turtle/ui/turtle-ui.css" in starter and all(c in starter for c in ("t-empty", "t-loading", "t-error")))

    app = root / "apps" / "habits"
    app.mkdir(parents=True)
    (app / "index.html").write_text('<!doctype html><meta name="viewport" content="width=device-width">'
                                    '<link rel="stylesheet" href="/_turtle/ui/turtle-ui.css"><h1>Habits</h1>')
    (app / "DESIGN.md").write_text("Who: one person tracking habits. Screens: today. States: empty, loading, error.\n")
    r = org("app", "add", str(app), "--name", "Habits", "--uses", "none")
    check("add: --uses none serves an app that needs no AI", r.returncode == 0 and "uses: )" in r.stdout,
          r.stdout + r.stderr)
    lst = json.loads(org("app", "list", "--json").stdout)
    a = lst["apps"][0]
    aid, port = a["id"], int(a["url"].rsplit(":", 1)[1].strip("/"))
    check("serve: the app's address answers", rt.wait_for_port(a["url"], 20))
    st, ct, body = get(port, "/_turtle/ui/turtle-ui.css")
    check("serve: /_turtle/ui/turtle-ui.css (text/css) on the app's address",
          st == 200 and ct.startswith("text/css") and body.decode() == css, (st, ct))
    st, ct, body = get(port, "/_turtle/ui/pico.min.css")
    check("serve: /_turtle/ui/pico.min.css", st == 200 and ct.startswith("text/css") and len(body) > 50000)
    check("serve: the starter page", get(port, "/_turtle/ui/starter.html")[0] == 200)
    check("serve: only the kit's own files (no other name, no way out)",
          get(port, "/_turtle/ui/runtime.py")[0] == 404 and get(port, "/_turtle/ui/../runtime.py")[0] == 404
          and get(port, "/_turtle/ui/%2e%2e/runtime.py")[0] == 404 and get(port, "/_turtle/ui/")[0] == 404)
    r = org("app", "kit", str(W / "plain"))
    check("kit: organism app kit copies it for pages opened without Turtle's address",
          r.returncode == 0 and (W / "plain" / "turtle-ui" / "turtle-ui.css").is_file()
          and (W / "plain" / "turtle-ui" / "pico.min.css").is_file())

    # ---- the design step is in every session's prompt (both run modes: core/water/prompt.py uses build_hint)
    hint = "\n".join(rt.build_hint(root))
    check("prompt: design step, kit link, states, review start, guide",
          all(s in hint for s in ("DESIGN.md", "/_turtle/ui/turtle-ui.css", "?state=full", "?state=empty", "organism app review start",
                                  "APP_DESIGN.md", "separate checker session")), hint)

    # ---- the design check loop, with the real sealed review gate
    calls: list = []

    def fake_browser(args, timeout=1800):
        if args[0] == "check":
            out = Path(args[args.index("--out") + 1])
            out.mkdir(parents=True, exist_ok=True)
            shots = []
            for page in ("home", "state_empty"):
                for w in (1440, 390):
                    for th in ("light", "dark"):
                        for s in ("top", "scrolled", "full"):
                            f = out / f"{page}__{w}__{th}__{s}.png"
                            f.write_bytes(PNG)
                            shots.append(str(f))
            fail = calls.count("check") == 0           # the first round's automatic check finds a problem
            rep = {"tool": "organism browser check", "kind": "app", "pages": [{"url": "x", "screenshots": shots,
                   "grouped": [{"level": "FAIL", "check": "tap-target", "detail": "30x30px (44px minimum)"}] if fail else []}],
                   "counts": {"FAIL": 1 if fail else 0, "WARN": 0}, "verdict": "FAIL" if fail else "PASS"}
            (out / "report.json").write_text(json.dumps(rep))
            (out / "REPORT.md").write_text("# browser check\n")
            calls.append("check")
            return (1 if fail else 0), "browser check: done"
        calls.append(args[0] + ":" + args[1])
        rr = subprocess.run(["node", str(KIT / "integrations" / "browser" / "lib" / "cli.mjs"), *args],
                            capture_output=True, text=True, timeout=timeout, env=os.environ.copy())
        return rr.returncode, (rr.stdout + rr.stderr).strip()

    queued: list = []
    ar.run_browser = fake_browser
    # turtle mode: who runs a command is the turn the turtle records as running (its private state), not the variable
    om = json.loads((root / ".organism" / "organism.json").read_text())
    om["run_mode"] = "turtle"
    (root / ".organism" / "organism.json").write_text(json.dumps(om))
    import slot as slotmod

    def set_turn(tid: str, env_tid: str | None = None) -> None:
        (slotmod.state_dir(root) / "current.json").write_text(json.dumps({"turn_id": tid, "status": "RUNNING"}))
        os.environ["ORGANISM_TURN"] = "org/" + (env_tid or tid)
    ar.queue_session = lambda r_, mid, tf: (queued.append((mid, Path(tf).read_text())), "queued for the turtle")[1]
    set_turn("t-build-1")
    os.environ["ORGANISM_MEMBER"] = "root"
    rc = ar.main(["review", "start", aid])
    loop = ar.load_loop(root, aid)
    check("start: round 1 prepared, waiting for its checker", rc == 0 and loop.get("state") == "checking"
          and len(loop["rounds"]) == 1 and loop["turn"] == "t-build-1", loop)
    pdir = Path(loop["rounds"][0]["pass_dir"])
    brief = (pdir / "REVIEWER_BRIEF.md").read_text() if (pdir / "REVIEWER_BRIEF.md").is_file() else ""
    check("start: the app brief (not the landing-page one) with the design notes and phone + desktop shots",
          "Design check of an app" in brief and (pdir / "DIRECTION.md").is_file()
          and "home__390__dark__top.png" in brief and "home__1440__light__top.png" in brief, brief[:400])
    check("start: a separate checker session is queued with the round's brief",
          len(queued) == 1 and "You are the CHECKER" in queued[0][1] and str(pdir / "REVIEWER_BRIEF.md") in queued[0][1]
          and f"organism app review verdict {aid}" in queued[0][1], queued)
    check("start: the automatic check's failure is recorded for the builder",
          any("tap-target" in x for x in loop["rounds"][0]["auto_fails"]))
    check("start again while the checker is pending: nothing new", ar.main(["review", "start", aid]) == 0
          and len(ar.load_loop(root, aid)["rounds"]) == 1 and len(queued) == 1)

    def write_verdict(p: Path, v: str, defects: list, reviewer="checker model"):
        j = json.loads((p / "verdict.json").read_text())
        j.update(reviewer=reviewer, verdict=v, defects=defects, notes="calm colours",
                 hard_rules={str(i): "pass" if v == "PASS" else ("fail" if i == 2 else "pass") for i in range(1, 9)})
        (p / "verdict.json").write_text(json.dumps(j))

    defects = [{"where": "today / 390 / light", "screenshot": "home__390__light__top.png", "what": "buttons too small to tap",
                "fix": "use the kit's buttons (44 px)", "severity": "major"},
               {"where": "today / 1440", "what": "list stretched across the whole screen", "fix": "t-app container",
                "severity": "major"}]
    write_verdict(pdir, "FAIL", defects)
    try:
        ar.main(["review", "verdict", aid])
        same = False
    except SystemExit as e:
        same = "separate checker" in str(e)
    check("verdict: the session that prepared the round cannot judge it", same)
    try:
        set_turn("t-build-1", env_tid="t-check-1")     # the builder names another turn in its own environment
        ar.main(["review", "verdict", aid])
        spoof = False
    except SystemExit as e:
        spoof = "Turtle is running now" in str(e)
    check("verdict: a session cannot pass as another turn by setting ORGANISM_TURN", spoof
          and ar.load_loop(root, aid)["state"] == "checking")
    set_turn("t-check-1")
    rc = ar.main(["review", "verdict", aid])
    loop = ar.load_loop(root, aid)
    check("verdict FAIL: the builder is queued with the defects and their fixes", rc == 0 and loop["state"] == "fixing"
          and len(queued) == 2 and "buttons too small to tap" in queued[1][1] and "use the kit's buttons" in queued[1][1]
          and "tap-target" in queued[1][1] and f"organism app review start {aid}" in queued[1][1], queued[-1:])
    fd = ar.feed_details(root)
    check("feed: while it runs, the request shows the round", fd.get("t-build-1", {}).get("active") is True
          and fd["t-build-1"]["detail"] == "Design check, round 1 of 4: fixing 2 things the check found", fd)

    set_turn("t-fix-1")
    ar.main(["review", "start", aid])
    loop = ar.load_loop(root, aid)
    p2 = Path(loop["rounds"][1]["pass_dir"])
    check("round 2 prepared by the fixing session", loop["state"] == "checking" and p2.name == "pass_2"
          and loop["rounds"][1]["author"] == "session t-fix-1")
    set_turn("t-check-2")
    write_verdict(p2, "PASS", [{"where": "x", "what": "a caption could be shorter", "fix": "shorten", "severity": "minor"}],
                  reviewer="")
    try:
        ar.main(["review", "verdict", aid])
        nr = False
    except SystemExit as e:
        nr = "reviewer" in str(e)
    check("verdict: a verdict without who checked is refused", nr)
    write_verdict(p2, "PASS", [{"where": "x", "what": "a caption could be shorter", "fix": "shorten", "severity": "minor"}])
    rc = ar.main(["review", "verdict", aid])
    loop = ar.load_loop(root, aid)
    check("verdict PASS: the check ends and says what was improved", rc == 0 and loop["state"] == "passed"
          and "buttons too small to tap" in loop["improved"] and loop["fixed_count"] == 2 and len(queued) == 3, loop)
    fd = ar.feed_details(root)
    check("feed: the request shows what was improved", fd["t-build-1"]["active"] is False
          and fd["t-build-1"]["detail"] == "Design checked in 2 rounds: 2 things fixed, e.g. buttons too small to tap; list "
          "stretched across the whole screen", fd)

    # the turtle's feed: a done request whose turn started the check shows it (and stays working while it runs)
    import turtle as tt
    loop["state"] = "fixing"
    ar.save_loop(root, aid, loop)
    import sense
    d = sense.owner_requests_dir(root) / "done"
    d.mkdir(parents=True, exist_ok=True)
    (d / "20261216T000000Z_owner_input_root_abc.json").write_text(json.dumps(
        {"member": "root", "kind": "owner_input", "why": "Build me a habit app", "by": "owner",
         "created_at": "2026-12-16T00:00:00Z", "outcome": "ok", "turn_id": "t-build-1"}))
    rows = tt.feed(root, {}, None)
    row = next((x for x in rows if x.get("turn_id") == "t-build-1"), {})
    check("turtle feed: the request is working, with the round", row.get("state") == "working"
          and str(row.get("detail", "")).startswith("Design check, round 2 of 4"), rows)
    loop["state"] = "passed"
    ar.save_loop(root, aid, loop)
    row = next((x for x in tt.feed(root, {}, None) if x.get("turn_id") == "t-build-1"), {})
    check("turtle feed: done, with what was improved", row.get("state") == "done"
          and "things fixed" in str(row.get("detail")), row)

    # a new check later (the app changed): the old rounds are kept aside, round 1 again
    set_turn("t-build-2")
    ar.main(["review", "start", aid])
    loop = ar.load_loop(root, aid)
    check("a later check starts at round 1 and keeps the old rounds", loop["state"] == "checking"
          and len(loop["rounds"]) == 1 and loop["turn"] == "t-build-2"
          and len([x for x in ar.reviews_dir(root, aid).iterdir() if x.name.startswith("run_")]) == 2)
    nq = len(queued)
    check("start while the checker is fresh: not queued again", ar.main(["review", "start", aid]) == 0 and len(queued) == nq)
    loop = ar.load_loop(root, aid)
    loop["rounds"][-1]["queued_at"] = "2026-01-01T00:00:00Z"
    ar.save_loop(root, aid, loop)
    rq = root / ".organism" / "turtle" / "requests"
    rq.mkdir(parents=True, exist_ok=True)
    (rq / "x_water_root_1.json").write_text(json.dumps({"kind": "water", "task": "... " + loop["rounds"][-1]["pass_dir"]}))
    ar.main(["review", "start", aid])
    check("a checker still in the queue is not asked for twice", len(queued) == nq)
    (rq / "x_water_root_1.json").unlink()
    loop = ar.load_loop(root, aid)
    loop["rounds"][-1]["queued_at"] = "2026-01-01T00:00:00Z"
    ar.save_loop(root, aid, loop)
    ar.main(["review", "start", aid])
    loop = ar.load_loop(root, aid)
    check("a checker that never answered is asked again by the next start (same round)", len(queued) == nq + 1
          and len(loop["rounds"]) == 1 and loop["rounds"][-1].get("requeued") == 1, loop["rounds"][-1])
    p_loop = ar.reviews_dir(root, aid) / "loop.json"
    raw = json.loads(p_loop.read_text())
    raw["updated_at"] = "2026-01-01T00:00:00Z"
    p_loop.write_text(json.dumps(raw))
    fd = ar.feed_details(root)
    check("feed: a check with no step for hours shows as paused, not working", fd["t-build-2"]["active"] is False
          and fd["t-build-2"]["detail"].startswith("Design check paused after round 1"), fd)
    bad = ar.reviews_dir(root, "zz-broken")
    (bad / "loop.json").write_text('{"turn": "t-x", "state": "passed", "rounds": [1, 2], "improved": 5}')
    check("feed: one broken check does not hide the others", "t-build-2" in ar.feed_details(root))
    ev = ar.load_loop(root, aid)
    ev2 = dict(ev, dir="/tmp")
    ar.save_loop(root, aid, ev2)
    try:
        set_turn("t-check-9")
        ar.main(["review", "verdict", aid])
        esc = False
    except SystemExit as e:
        esc = "not where they should be" in str(e)
    check("verdict: a check folder outside the app's review folder is refused", esc)
    ar.save_loop(root, aid, ev)
    # the limit: after the last round without a PASS the check stops
    loop["max"] = 1
    ar.save_loop(root, aid, loop)
    set_turn("t-check-3")
    pl = Path(loop["rounds"][0]["pass_dir"])
    write_verdict(pl, "FAIL", defects)
    nq = len(queued)
    ar.main(["review", "verdict", aid])
    loop = ar.load_loop(root, aid)
    check("limit: after the last round the check stops and says what is open (no new session)",
          loop["state"] == "stopped" and len(queued) == nq and "still open" in ar.detail(loop), loop)

    saved = {k: os.environ.pop(k) for k in ("ORGANISM_TURN", "ORGANISM_MEMBER") if k in os.environ}
    check("owner's shell in turtle mode: not attached to the running turn", ar.turn_id(root) is None
          and ar.session_tag(root) == "owner")
    os.environ.update(saved)
    # ---- look: no model here can see pictures -> says so plainly, exit 3
    shot = W / "s.png"
    shot.write_bytes(PNG)
    (root / ".organism" / "open_endpoints.json").write_text(json.dumps({"default": "x", "endpoints": {"x": {
        "base_url": "http://127.0.0.1:9/v1", "model": "m"}}}))
    r = org("app", "look", str(shot), "--ask", "what is wrong?")
    check("look: without a model that can see pictures it says so (exit 3)",
          r.returncode == 3 and "No model here can see pictures" in r.stdout, r.stdout + r.stderr)
    r = org("app", "look", str(W / "nope.txt"))
    check("look: only PNG screenshots", r.returncode != 0 and "PNG" in (r.stderr + r.stdout))

    # ---- the vision projector next to Turtle's model is loaded with it
    import model as mm
    md = W / "models"
    md.mkdir()
    model_kv = {"general.architecture": "qwen35", "general.type": "model", "general.basename": "Qwen3.5-4B",
                "general.base_model.0.name": "Qwen3.5 4B", "qwen35.embedding_length": 2560, "qwen35.block_count": 32}
    proj_kv = {"general.architecture": "clip", "general.type": "mmproj", "general.basename": "Qwen3.5-4B",
               "clip.has_vision_encoder": True, "clip.vision.projection_dim": 2560}
    gguf(md / "Qwen3.5-4B-Q4_K_M.gguf", model_kv)
    gguf(md / "mmproj-F32.gguf", proj_kv)
    gguf(md / "mmproj-F16.gguf", proj_kv)
    gguf(md / "Gemma-mmproj-F16.gguf", {**proj_kv, "general.basename": "gemma-3-4b", "clip.vision.projection_dim": 2560})
    ch = {"path": str(md / "Qwen3.5-4B-Q4_K_M.gguf")}
    check("vision: the F16 projector next to the model is chosen", mm.projector_for(ch) == md / "mmproj-F16.gguf",
          mm.projector_for(ch))
    os.environ["SEEDLING_VISION"] = "0"
    check("vision: SEEDLING_VISION=0 turns it off", mm.projector_for(ch) is None)
    del os.environ["SEEDLING_VISION"]
    (md / "mmproj-F16.gguf").unlink()
    (md / "mmproj-F32.gguf").unlink()
    check("vision: another model's projector in the same folder is not used (the model starts as before)",
          mm.projector_for(ch) is None)
    gguf(md / "mmproj-BF16.gguf", {**proj_kv, "clip.vision.projection_dim": 2048})
    check("vision: a projector of the wrong size is not used", mm.projector_for(ch) is None)
    gguf(md / "mmproj-BF16.gguf", proj_kv)
    os.utime(md / "mmproj-BF16.gguf", (1.7e9, 1.7e9))      # the header cache is keyed by size + time
    orig_bin, orig_fit, orig_kf = mm.choice_bin, mm.engine_has_fit, mm._key_file
    mm.choice_bin, mm.engine_has_fit = (lambda c: Path("/x/llama-server")), (lambda b: True)
    mm._key_file = lambda r_: W / "engine.key"
    try:
        av = mm.serve_argv(root, {**ch, "engine": "llama.cpp", "port": 18080, "context": 8192, "model": "q"})
    finally:
        mm.choice_bin, mm.engine_has_fit, mm._key_file = orig_bin, orig_fit, orig_kf
    check("vision: llama.cpp is started with --mmproj <projector>",
          "--mmproj" in av and av[av.index("--mmproj") + 1] == str(md / "mmproj-BF16.gguf"), av)

    org("app", "remove", aid)
    try:
        pid = rt.server_pid(root)
        if pid and pid > 0:
            os.kill(pid, 15)
    except Exception:      # noqa: BLE001
        pass
    try:
        subprocess.run([*organism_cmd.organism(KIT), "app", "status"], env=env, capture_output=True, timeout=20)
        pid = rt.server_pid(root)
        if pid and pid > 0:
            os.kill(pid, 15)
    except Exception:      # noqa: BLE001
        pass
    print(f"\n{N - len(FAILS)}/{N} passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
