#!/usr/bin/env python3
# test-timeout: 600
"""The Mac app updates itself (Sparkle, owner 2026-12-15: "the app has native updates and can be updated directly from
the menu-bar"). Before the app folder is replaced nothing may run from inside it, and after the new version opens the
loop and the engine come back, with the Turtle folder, models and settings untouched (app_update.py).

Replayed with the stand-ins of test_engine_lifecycle (an engine that is a copy of Python inside the kit's .engines, the
loop in the launchd agent's environment):
  1. a Turtle folder with its engine answering and the loop running from the app's toolkit, plus a stand-in task
     helper running from the toolkit
  2. `turtle app-update hold`: loop, helper and engine stopped and checked gone; the loop's reason names the update
  3. during the hold, launchd's restarts start nothing (`turtle run` under the agent waits and exits 0; `ensure` 0;
     in a terminal `run` says why, exit 4); the hold is per toolkit path and expires
  4. the app folder is replaced by a new copy (the update); `release`; the loop runs again from the new copy, the engine
     answers again through `organism model start`, the Turtle folder is byte-identical where the update could touch it
  5. a task queued before the update is answered after it
Hermetic: temp HOME, local ports, no network, no model.
  python3 tests/runtime/test_app_update.py
"""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_engine_lifecycle as tel  # noqa: E402  (its stand-ins and temp HOME; its own main() is not run)

W, H = tel.W, tel.H
PROMPTS, SLOW = W / "prompts.log", W / "slow"
check, wait, org = tel.check, tel.wait, tel.org


def tree_hash(root: Path, skip=("logs", ".organism/turtle", ".swarms/state.json")) -> dict:
    """What the update must not change: every file of the organism except logs and the loop's own status."""
    out = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_dir() or any(rel == s or rel.startswith(s + "/") for s in skip):
            continue
        out[rel] = hashlib.sha256(p.read_bytes() if p.is_file() else b"").hexdigest()
    return out


def changed(a: dict, b: dict) -> list[str]:
    return sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))


def loop_pids(kit: Path) -> list[int]:
    out = []
    for d in Path("/proc").iterdir():
        if d.name.isdigit():
            try:
                av = (d / "cmdline").read_bytes().split(b"\0")
            except OSError:
                continue
            s = [x.decode(errors="replace") for x in av]
            if any(x.endswith("core/turtle/turtle.py") and x.startswith(str(kit)) for x in s) and "run" in s \
                    and tel.alive(int(d.name)):
                out.append(int(d.name))
    return out


def upd(kit: Path, env: dict, root: Path, *a) -> tuple[int, dict | str]:
    r = org(kit, "turtle", "app-update", *a, "--json", env=env, cwd=root, timeout=120)
    try:
        return r.returncode, json.loads(r.stdout)
    except ValueError:
        return r.returncode, r.stdout + r.stderr


def main() -> int:
    (W / "sc").mkdir(parents=True)
    (W / "sc" / "sitecustomize.py").write_text(tel.ENGINE_SC % {"mode": str(tel.MODE)})
    (W / "bin").mkdir()
    (W / "bin" / "opencode").write_text(tel.OPENCODE.replace(
        "a = sys.argv[1:]\n",
        "a = sys.argv[1:]\nopen(%r, 'a').write(a[-1].replace(chr(10), ' ') + chr(10))\n" % str(PROMPTS)
        + "import time\nwhile os.path.exists(%r): time.sleep(0.5)\n" % str(SLOW), 1) % {"answers": str(tel.ANSWERS)})
    (W / "bin" / "opencode").chmod(0o755)
    H.mkdir(parents=True, exist_ok=True)
    tel.mode("ok")
    app = W / "Applications" / "Coherent Turtle.app"
    kit = tel.make_kit(app / "Contents" / "Resources" / "toolkit")
    model_file = tel.gguf(H / ".cache" / "huggingface" / "Qwen4-35B-A3B-UD-IQ2_M-00001-of-00001.gguf")
    root = H / "Turtle"
    env = tel.new_org(kit, root, model_file)
    (root / "NOTES").mkdir(exist_ok=True)
    (root / "NOTES" / "mine.md").write_text("the owner's own notes\n")
    sup = H / "Library" / "Application Support" / "Coherent Turtle"
    sup.mkdir(parents=True)
    (sup / "app.json").write_text('{"firstRunDone": true}\n')
    (sup / "organism-path").write_text(str(root) + "\n")

    print("1. the engine answers, the loop runs from the app's toolkit, a task helper runs from it too")
    r = org(kit, "model", "start", "--timeout", "60", env=env, cwd=root)
    check("before: the engine answers", r.returncode == 0, r.stdout + r.stderr)
    eng0 = tel.stand_in_engines()
    check("before: one engine from the app", len(eng0) == 1, eng0)
    loop = tel.start_loop(kit, root)
    check("before: the loop runs", wait(lambda: loop_pids(kit), 30), loop_pids(kit))
    SLOW.write_text("1")
    r = org(kit, "turtle", "urgent", "Long task MARK-BEFORE-UPDATE: write a long report.", env=env, cwd=root)
    check("before: a long task is sent", r.returncode == 0, r.stdout + r.stderr)
    check("before: the long task is running (the agent works on it)",
          wait(lambda: "MARK-BEFORE-UPDATE" in PROMPTS.read_text(), 90), PROMPTS.read_text() if PROMPTS.exists() else "")
    sleeper = subprocess.Popen([sys.executable, "-B", "-c", "import time; time.sleep(600)", str(kit / "lib" / "x.py")],
                               env=env)          # argv: python3 -B -c CODE <kit>/lib/x.py -> its script arg is the code
    tool = kit / "lib" / "sleep_stand_in.py"
    tool.write_text("import time\ntime.sleep(600)\n")
    helper = subprocess.Popen([sys.executable, "-B", str(tool)], env=env)
    keep = ("logs", ".organism", ".swarms")
    before = tree_hash(root, skip=keep)
    models_before = hashlib.sha256(model_file.read_bytes()).hexdigest()
    st = json.loads(org(kit, "turtle", "app-update", "status", "--json", env=env, cwd=root).stdout)
    names = {x["pid"] for x in st["running_from_app"]}
    check("status: lists the loop, the engine and the helper as running from the app",
          helper.pid in names and set(eng0) <= names and set(loop_pids(kit)) <= names, st)
    check("status: a program that only mentions the app's path later on its command line is not from the app",
          sleeper.pid not in names, st)

    print("2. hold: everything from the app stops, and is checked gone")
    t0 = time.time()
    rc, out = upd(kit, env, root, "hold")
    check("hold: ok, nothing left running from the app", rc == 0 and isinstance(out, dict) and out.get("ok"), out)
    check("hold: the engine was running (the new app starts it again)", isinstance(out, dict) and out.get("engine_was_running"), out)
    check("hold: engine gone", not tel.stand_in_engines(), tel.stand_in_engines())
    check("hold: loop gone", wait(lambda: not loop_pids(kit), 10) and loop.poll() is not None, loop_pids(kit))
    check("hold: the helper from the app gone", wait(lambda: helper.poll() is not None, 5))
    check("hold: a program that is not from the app keeps running", sleeper.poll() is None)
    check("hold: done in well under a minute", time.time() - t0 < 60, time.time() - t0)
    log = (root / "logs" / "turtle.log").read_text()
    check("hold: the loop's last word names the update", "stopped by the app update" in log, log[-600:])

    print("3. during the hold nothing starts from the app")
    other = tel.make_kit(W / "elsewhere" / "toolkit")
    hf = H / ".local" / "state" / "organism" / "app-update-hold.json"
    t0 = time.time()
    r = subprocess.run([*organism_cmd.organism(kit), "turtle", "run"], env=tel.agent_env(kit, root), cwd=str(root),
                       capture_output=True, text=True, timeout=60)
    took = time.time() - t0
    check("hold: launchd's restart of the loop waits a little and exits 0, starting nothing",
          r.returncode == 0 and 5 <= took <= 20 and not loop_pids(kit) and not tel.stand_in_engines(),
          (r.returncode, took, r.stderr[-300:]))
    r = org(kit, "turtle", "run", env=env, cwd=root, timeout=30)
    check("hold: a loop started in a terminal says why and exits 4", r.returncode == 4 and "being updated" in r.stderr,
          (r.returncode, r.stderr))
    r = org(kit, "turtle", "ensure", env=env, cwd=root, timeout=30)
    check("hold: ensure starts nothing", r.returncode == 0 and not loop_pids(kit), (r.returncode, r.stderr))
    r = org(kit, "model", "start", "--timeout", "30", env=env, cwd=root, timeout=60)
    check("hold: no engine can be started from the app meanwhile (no orphan engine of the old copy)",
          r.returncode == 4 and "being updated" in r.stderr and not tel.stand_in_engines(), (r.returncode, r.stderr))
    waiter = subprocess.Popen([*organism_cmd.organism(kit), "turtle", "run"], env=tel.agent_env(kit, root),
                              cwd=str(root), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.5)
    rc, out = upd(kit, env, root, "hold")
    check("hold while launchd's restart waits: ok (a waiter starts nothing, it is not left running)",
          rc == 0 and out.get("ok") is True, out)
    waiter.wait(timeout=30)
    rc, out = upd(other, env, root, "release")
    check("release from another app copy leaves this app's hold", out.get("released") is False and hf.exists(), out)
    r = org(other, "turtle", "app-update", "status", "--json", env=env, cwd=root)
    check("hold: it is this app's hold only (another toolkit is not held)", json.loads(r.stdout)["held"] is False, r.stdout)
    h = json.loads(hf.read_text())
    check("hold: the hold file remembers the engine was running (for the new app)", h.get("engine_was_running") is True, h)
    rc, out = upd(kit, env, root, "hold")
    check("hold twice (the app quitting after Sparkle's hold): still remembers the engine",
          rc == 0 and out.get("engine_was_running") is True, out)
    h = json.loads(hf.read_text())
    hf.write_text(json.dumps({**h, "at": time.time() - 2000}) + "\n")
    st = json.loads(org(kit, "turtle", "app-update", "status", "--json", env=env, cwd=root).stdout)
    check("hold: an expired hold (the update never finished) no longer holds, and is removed",
          st["held"] is False and not hf.exists(), st)
    rc, out = upd(kit, env, root, "hold", "--max-sec", "120")
    check("hold again (as before a second try)", rc == 0 and out.get("max_sec") == 120, out)
    r = org(kit, "turtle", "urgent", "Write one line into NOTES/after.md.", env=env, cwd=root)
    check("a task sent during the update is kept", r.returncode == 0, r.stdout + r.stderr)

    SLOW.unlink()
    print("4. the app folder is replaced; release; loop and engine come back")
    new_app = W / "new" / "Coherent Turtle.app"
    tel.make_kit(new_app / "Contents" / "Resources" / "toolkit")
    shutil.rmtree(app)
    shutil.move(str(new_app), str(app))
    rc, out = upd(kit, env, root, "release")
    check("release: the hold is gone", rc == 0 and out.get("released") is True and not hf.exists(), out)
    rc, out = upd(kit, env, root, "release")
    check("release twice: harmless", rc == 0 and out.get("released") is False, out)
    loop = tel.start_loop(kit, root)
    check("after: the loop runs from the new copy", wait(lambda: loop_pids(kit), 30), loop_pids(kit))
    r = org(kit, "model", "start", "--timeout", "60", env=env, cwd=root)
    check("after: the engine answers again", r.returncode == 0 and len(tel.stand_in_engines()) == 1,
          r.stdout + r.stderr)
    check("after: the task sent during the update is answered", wait(lambda: tel.answers(), 120), tel.answers())
    check("after: the task that was running when the update came runs again and is answered",
          wait(lambda: "MARK-BEFORE-UPDATE" in PROMPTS.read_text().splitlines()[-1] and tel.answers(), 180),
          (PROMPTS.read_text()[-1500:], tel.answers()))
    tl = [json.loads(x) for x in (root / "logs" / "turns.jsonl").read_text().splitlines()]
    check("after: the cut-short turn says why (the update), not a crash, not 'you stopped it'",
          tl and tl[0].get("app_update") is True and tl[0].get("stopped_by_you") is False
          and "updated" in (tl[0].get("reason") or ""), tl[:1])
    check("after: the next session is told its previous one ended for the update",
          "the app was updated while it ran" in PROMPTS.read_text().splitlines()[-1])
    check("after: the update's turn marker is gone once used",
          not list((H / ".local" / "state" / "organism").glob("*/turtle/app_update_turn.json")))
    check("after: the Turtle folder is untouched (apart from logs and the loop's own state)",
          not changed(before, tree_hash(root, skip=keep))
          and (root / "NOTES" / "mine.md").read_text() == "the owner's own notes\n", changed(before, tree_hash(root, skip=keep)))
    check("after: the model file is untouched", hashlib.sha256(model_file.read_bytes()).hexdigest() == models_before)
    check("after: the app's settings are untouched", (sup / "app.json").read_text() == '{"firstRunDone": true}\n')
    sleeper.kill()
    return 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        for p in tel.STARTED:
            try:
                os.killpg(p.pid, 15)
            except OSError:
                pass
        for e in tel.stand_in_engines(""):
            try:
                os.kill(e, 9)
            except OSError:
                pass
        if not os.environ.get("KEEP"):
            shutil.rmtree(W, ignore_errors=True)
    print(f"\n{tel.N - len(tel.FAILS)}/{tel.N} passed" + (f"; FAILED: {tel.FAILS}" if tel.FAILS else ""))
    sys.exit(1 if tel.FAILS or rc else 0)
