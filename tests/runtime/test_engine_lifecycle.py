#!/usr/bin/env python3
# test-timeout: 900
"""One owner of the model engine's lifecycle (U2, owner's Mac 2026-12-14: "The setup worked. The test response ... was
successful on Qwen4. Now that Turtle is started though, it says model isn't answering"; reproduced on a clean install:
"port 8481 of this organism's model engine is held by another program (pid 8190: llama-server)").

The Mac app keeps the engine in <toolkit>/.engines/llama.cpp/<tag>/; the toolkit recognised its own engine only under
'/engines/' (no dot), so the engine setup had just started was 'another program' to the loop. Replayed here:

  1. an old organism (~/Turtle) whose engine was started by an older app copy (since replaced: the binary is gone),
     plus an engine of another folder on the same model file whose key lives in another state folder
  2. Start Fresh from the new app stops both (and says so), moves the folder
  3. setup: a new ~/Turtle, the model chosen, `organism model start` = the first test answer
  4. the background loop takes over in a separate process with the launchd agent's environment (AgentPlan): it
     adopts the engine setup started (no second copy) and the owner's first task is answered through it
  5. WHY the model isn't answering, each reason: not running, starting, port held (by another program / by a
     leftover copy of Turtle's engine), key refused, crashed with its last line, out of memory, waiting on memory;
     the loop's hold and app-state carry it; choosing Unsloth's server lifts the hold at once and the waiting task
     runs there (F2); Restart the Model; one Turtle engine per model file; one log per engine start
  6. the loop's 'stopped' always has a reason

The stand-in engine is a copy of the Python interpreter named llama-server inside the kit's .engines folder (so the
kernel reports that path, as for the real binary), made into a small keyed OpenAI-compatible server by a
sitecustomize on PYTHONPATH (test-only plumbing; the agent's environment is otherwise exactly AgentPlan's).
Hermetic: temp HOME (state, data, machine dir all under it), local ports only, no network, no model.
  python3 tests/runtime/test_engine_lifecycle.py
"""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import sparse_files  # noqa: E402 - NTFS needs sparse marking for model-size stand-ins (Windows)
import json
import os
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
W = Path(tempfile.mkdtemp(prefix="test-engine-lifecycle-")).resolve()
H = W / "home"
FAILS: list[str] = []
N = 0
TAG = next(ln.split()[2] for ln in (KIT / "lib" / "install" / "engines.lock").read_text().splitlines()
           if ln.startswith("version llama.cpp"))
MODE = W / "engine-mode"          # ok | crash | oom | loading
ANSWERS = W / "answers.log"
STARTED: list[subprocess.Popen] = []


def check(name: str, cond, detail="") -> None:
    global N
    N += 1
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f"\n       {str(detail)[:1500]}"), flush=True)
    if not cond:
        FAILS.append(name)


# ------------------------------------------------------------------ stand-ins
ENGINE_SC = r'''
import os, sys
if os.path.basename(sys.executable) == "llama-server":
    import json, signal, time, http.server
    a = list(getattr(sys, "orig_argv", sys.argv))[1:]
    def opt(n, d=None):
        return a[a.index(n) + 1] if n in a and a.index(n) + 1 < len(a) else d
    try:
        mode = open(%(mode)r).read().strip()
    except OSError:
        mode = "ok"
    print("build: 13171 (stand-in)", flush=True)
    print("main: loading model", flush=True)
    print("load_model: loading model '%%s'" %% opt("-m"), flush=True)
    if mode == "crash":
        print("llama_model_load: error loading model: tensor 'blk.0.attn_q.weight' data is not within the file bounds",
              flush=True)
        os._exit(1)
    if mode == "oom":
        print("ggml_metal_buffer_init: error: failed to allocate buffer, size = 24000.00 MiB", flush=True)
        os._exit(1)
    key = open(opt("--api-key-file")).read().strip()
    class Hd(http.server.BaseHTTPRequestHandler):
        def log_message(self, *x):
            pass
        def send(self, code, j):
            b = json.dumps(j).encode()
            self.send_response(code); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
        def ok(self):
            if self.headers.get("Authorization") != "Bearer " + key:
                self.send(401, {"error": {"message": "Invalid API Key"}}); return False
            if mode == "loading":
                self.send(503, {"error": {"message": "Loading model"}}); return False
            return True
        def do_GET(self):
            if self.path.startswith("/props"):
                self.send(200, {"default_generation_settings": {"n_ctx": int(opt("-c", "4096"))}}); return
            if self.ok():
                self.send(200, {"object": "list", "data": [{"id": opt("-a", "m")}]})
        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            self.rfile.read(n)
            if self.ok():
                self.send(200, {"choices": [{"index": 0, "finish_reason": "stop", "message": {
                    "role": "assistant", "content": "OK from the stand-in engine on port %%s" %% opt("--port")}}],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 5}})
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", int(opt("--port"))), Hd)
    print("main: server is listening on http://127.0.0.1:%%s" %% opt("--port"), flush=True)
    if mode != "loading":
        print("srv  server_run_i: model loaded", flush=True)
    signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
    srv.serve_forever()
    os._exit(0)
'''

OPENCODE = r'''#!/usr/bin/env python3
# stand-in OpenCode: one real completion through the provider the turtle configured, as `opencode run` would make
import json, os, re, sys, urllib.request
c = json.loads(os.environ["OPENCODE_CONFIG_CONTENT"])
o = next(iter(c["provider"].values()))["options"]
m = re.fullmatch(r"\{env:([A-Za-z_][A-Za-z0-9_]*)\}", o.get("apiKey", ""))
key = os.environ.get(m[1], "") if m else ""
a = sys.argv[1:]
model = a[a.index("-m") + 1].split("/", 1)[-1] if "-m" in a else "m"
body = json.dumps({"model": model, "messages": [{"role": "user", "content": a[-1][:200]}]}).encode()
rq = urllib.request.Request(o["baseURL"].rstrip("/") + "/chat/completions", data=body, method="POST",
                            headers={"Content-Type": "application/json", "Authorization": "Bearer " + key})
print(json.dumps({"type": "step_start", "part": {"type": "step-start"}}), flush=True)
try:
    ans = json.loads(urllib.request.urlopen(rq, timeout=30).read())["choices"][0]["message"]["content"]
except Exception as e:
    print(json.dumps({"type": "error", "error": {"name": "APIError", "data": {"message": str(e)}}}), flush=True)
    sys.exit(1)
open(%(answers)r, "a").write(ans + "\n")
print(json.dumps({"type": "text", "part": {"type": "text", "text": ans}}), flush=True)
print(json.dumps({"type": "step_finish", "part": {"type": "step-finish", "reason": "stop", "tokens": {"output": 5}}}),
      flush=True)
'''


def make_kit(dst: Path, src: Path = KIT) -> Path:
    shutil.copytree(src, dst, symlinks=True, ignore=shutil.ignore_patterns(
        "__pycache__", ".build", "node_modules", "tests", "mac", ".engines", "browser-check", ".git"))
    eng = dst / ".engines" / "llama.cpp" / TAG
    eng.mkdir(parents=True)
    shutil.copy2(os.path.realpath(sys.executable), eng / "llama-server")
    (eng / ".complete").write_text("stand-in for the engine shipped with the app\n")
    return dst


def gguf(p: Path) -> Path:
    def s(x: str) -> bytes:
        b = x.encode()
        return struct.pack("<Q", len(b)) + b

    def kv(k, v) -> bytes:
        if isinstance(v, str):
            return s(k) + struct.pack("<I", 8) + s(v)
        if isinstance(v, list):
            return s(k) + struct.pack("<I", 9) + struct.pack("<IQ", 8, len(v)) + b"".join(s(x) for x in v)
        return s(k) + struct.pack("<I", 4) + struct.pack("<I", v)
    meta = {"general.architecture": "qwen3", "general.name": "Qwen4 stand-in", "qwen3.block_count": 4,
            "qwen3.context_length": 32768, "qwen3.embedding_length": 512, "tokenizer.ggml.model": "gpt2",
            "tokenizer.ggml.pre": "qwen2", "tokenizer.ggml.tokens": ["a", "b"]}
    head = b"GGUF" + struct.pack("<IQQ", 3, 1, len(meta)) + b"".join(kv(k, v) for k, v in meta.items())
    head += s("blk.0.attn_q.weight") + struct.pack("<I", 2) + struct.pack("<QQ", 64, 64) + struct.pack("<IQ", 1, 0)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "wb") as f:
        f.write(head)
        sparse_files.sparse(f)
        f.truncate(4 << 20)
    return p


# hermetic on a shared machine: real agent sessions of this box (this test may run inside one) are not this
# organism's (watch.py: '=' replaces the known CLI list, only together with ORGANISM_TURTLE_TEST=1)
TEST_ONLY = {"PYTHONPATH": str(W / "sc"), "ORGANISM_MIN_FREE_MB": "1", "ORGANISM_TURTLE_SCOPE": "0",
             "ORGANISM_TURTLE_TEST": "1", "ORGANISM_TURTLE_HARNESS_NAMES": "=opencode"}


def app_env(kit: Path, root: Path | None = None, **kw) -> dict:
    """What the Mac app's Toolkit.environment() gives a command, plus the test-only stand-in plumbing."""
    e = {"HOME": str(H), "USER": os.environ.get("USER", "u"), "LOGNAME": os.environ.get("USER", "u"),
         "SHELL": "/bin/bash", "LANG": "en_US.UTF-8", "PYTHONDONTWRITEBYTECODE": "1",
         "PATH": f"{kit}/.tools/bin:{kit}/bin:/usr/bin:/bin:/usr/sbin:/sbin", **TEST_ONLY}
    if root:
        e["ORGANISM_ROOT"] = str(root)
    e.update(kw)
    return e


def agent_env(kit: Path, root: Path) -> dict:
    """mac/Sources/TurtleCore/AgentPlan.swift: what launchd's turtle-agent runs `organism turtle run` with."""
    return {"HOME": str(H), "USER": os.environ.get("USER", "u"), "LOGNAME": os.environ.get("USER", "u"),
            "SHELL": "/bin/bash", "LANG": "en_US.UTF-8", "XPC_SERVICE_NAME": "to.organism.turtle.app.loop",
            "PATH": f"{kit}/.tools/bin:{kit}/bin:/usr/bin:/bin:/usr/sbin:/sbin", "ORGANISM_ROOT": str(root),
            "ORGANISM_TURTLE_SERVICE": "1", "ORGANISM_TURTLE_APP_LABEL": "to.organism.turtle.app.loop",
            "PYTHONDONTWRITEBYTECODE": "1", **TEST_ONLY}


def org(kit: Path, *a, env=None, cwd=None, timeout=300) -> subprocess.CompletedProcess:
    return subprocess.run([*organism_cmd.organism(kit), *a], env=env, cwd=str(cwd or H), capture_output=True,
                          text=True, timeout=timeout)


def mode(m: str) -> None:
    MODE.write_text(m + "\n")


def listening(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def wait(cond, secs: float = 30.0) -> bool:
    end = time.time() + secs
    while time.time() < end:
        try:
            if cond():
                return True
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(0.3)
    return False


def alive(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


def stand_in_engines(under: str = "/.engines/") -> list[int]:
    """Running stand-in engines (by the program the kernel says they run)."""
    out = []
    for d in Path("/proc").iterdir():
        if d.name.isdigit():
            try:
                exe = os.readlink(d / "exe")
            except OSError:
                continue
            if exe.startswith(str(W)) and under in exe and alive(int(d.name)):
                out.append(int(d.name))
    return sorted(out)


def new_org(kit: Path, root: Path, model_file: Path, port: int | None = None, extra_env: dict | None = None) -> dict:
    """What setup does: init, turtle on --local, OpenCode's path in .env, model import + use. Returns the env."""
    env = app_env(kit, **(extra_env or {}))
    r = org(kit, "init", str(root), "--name", "Turtle", "--binder", "Do what the owner asks.", env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    env = app_env(kit, root, **(extra_env or {}))
    for a in (["turtle", "on", "--local"], ["model", "import", str(model_file), "--name", "qwen4-standin"],
              ["model", "use", "qwen4-standin"] + (["--port", str(port)] if port else [])):
        r = org(kit, *a, env=env, cwd=root)
        assert r.returncode == 0, (a, r.stdout + r.stderr)
    r = subprocess.run([sys.executable, "-B", str(kit / "lib" / "install" / "local_model.py"), "setenv", str(root),
                        "OPENCODE_BIN", str(W / "bin" / "opencode")], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return env


def status(kit: Path, env: dict, root: Path) -> dict:
    return json.loads(org(kit, "model", "status", "--json", env=env, cwd=root).stdout or "{}")


def why(kit: Path, env: dict, root: Path) -> dict:
    return (json.loads(org(kit, "model", "why", "--json", env=env, cwd=root).stdout or "{}") or {}).get("why") or {}


def serve_bg(kit: Path, env: dict, root: Path) -> subprocess.Popen:
    """An engine started the way the turtle starts one (organism model serve, its own session), without waiting."""
    (root / "logs").mkdir(exist_ok=True)
    p = subprocess.Popen([*organism_cmd.organism(kit), "model", "serve", "--org", str(root)], env=env, cwd=str(root),
                         stdout=open(root / "logs" / "model-engine.log", "a"), stderr=subprocess.STDOUT,
                         stdin=subprocess.DEVNULL, start_new_session=True)
    STARTED.append(p)
    return p


def start_loop(kit: Path, root: Path) -> subprocess.Popen:
    p = subprocess.Popen([*organism_cmd.organism(kit), "turtle", "run"], env=agent_env(kit, root), cwd=str(root),
                         stdout=open(root / "logs" / "turtle.log", "a"), stderr=subprocess.STDOUT,
                         stdin=subprocess.DEVNULL, start_new_session=True)
    STARTED.append(p)
    return p


def port_of(kit: Path, env: dict, root: Path) -> int:
    return int(status(kit, env, root)["base_url"].rsplit(":", 1)[1].split("/")[0])


def answers() -> list[str]:
    return ANSWERS.read_text().splitlines() if ANSWERS.exists() else []


# ------------------------------------------------------------------ the owner's sequence
def owner_sequence() -> dict:
    # OLD_TOOLKIT=<folder of an earlier toolkit release> plays the old app with that release (e.g. the owner's 2a98a6f)
    old_src = Path(os.environ["OLD_TOOLKIT"]) if os.environ.get("OLD_TOOLKIT") else KIT
    old_kit = make_kit(W / "Old" / "Coherent Turtle.app" / "Contents" / "Resources" / "toolkit", old_src)
    new_kit = make_kit(W / "New" / "Coherent Turtle.app" / "Contents" / "Resources" / "toolkit")
    model_file = gguf(H / ".cache" / "huggingface" / "Qwen4-35B-A3B-UD-IQ2_M-00001-of-00001.gguf")
    mode("ok")

    print("1. an old organism and its engine, started by an older app copy; another folder's engine on the same file")
    o1 = H / "Turtle"
    e_old = new_org(old_kit, o1, model_file)
    r = org(old_kit, "model", "start", "--timeout", "60", env=e_old, cwd=o1)
    check("old: the old app's setup starts the engine and gets an answer", r.returncode == 0, r.stdout + r.stderr)
    st = status(old_kit, e_old, o1)
    if old_src == KIT:
        check("old: the app's engine (<toolkit>/.engines/...) is recognised as the organism's own",
              len(st.get("pids") or []) == 1 and st.get("state") == "answering", st)
    else:      # the earlier release: its own engine is 'held by another program' (the owner's bug, F1)
        print(f"  info old release's view of its own engine: {st.get('state')}")
    o0 = H / "my-org"
    e_other = new_org(old_kit, o0, model_file, extra_env={"XDG_STATE_HOME": str(H / ".other-state")})
    serve_bg(old_kit, e_other, o0)
    p0 = port_of(old_kit, e_other, o0)
    check("old: a second copy of the same model runs for another folder (its key in another state folder)",
          wait(lambda: listening(p0), 20) and len(stand_in_engines()) == 2, stand_in_engines())
    sup = H / "Library" / "Application Support" / "Coherent Turtle"
    sup.mkdir(parents=True)
    (sup / "organism-path").write_text(str(o1) + "\n")
    shutil.rmtree(W / "Old")          # the app was updated: the old copy, with the engines' binary, is gone
    check("old: both engines keep running after the old app copy was replaced", len(stand_in_engines()) == 2)

    print("2. Start Fresh from the new app")
    r = org(new_kit, "turtle", "start-fresh", "--go", env=app_env(new_kit, o1), cwd=H)
    out = json.loads(r.stdout or "{}")
    check("start fresh: ok, nothing left running", r.returncode == 0 and out.get("ok") is True
          and out.get("engines_still_running") == [], r.stdout + r.stderr)
    check("start fresh: both engines stopped (the old organism's and the other folder's copy of the same model) (D1)",
          wait(lambda: not stand_in_engines(), 20), stand_in_engines())
    check("start fresh: says it stopped them", any("stopped model engines" in x for x in out.get("stopped", [])), out)
    check("start fresh: the old folder moved", not o1.exists() and Path(out.get("backup", "/x")).is_dir())

    print("3. setup: a new Turtle folder, the model, the first test answer (organism model start)")
    o2 = H / "Turtle"
    e_setup = new_org(new_kit, o2, model_file)
    r = org(new_kit, "model", "start", "--timeout", "60", env=e_setup, cwd=o2)
    check("setup: the first test answer", r.returncode == 0 and "answers" in r.stdout, r.stdout + r.stderr)
    st = status(new_kit, e_setup, o2)
    e2 = st.get("pids") or []
    check("setup: the engine setup started is this organism's own, not 'held by another program' (D2, F1)",
          st.get("state") == "answering" and len(e2) == 1 and (st.get("why") or {}).get("state") == "answering", st)
    lg = (o2 / "logs" / "model-engine.log").read_text()
    check("setup: its log is its own, starting with who started it (D4)",
          lg.startswith("turtle: engine start ") and "by organism model start" in lg.splitlines()[0], lg[:300])

    print("4. the background loop takes over (agent environment, separate process); the first task is answered")
    loop = start_loop(new_kit, o2)

    def tstat() -> dict:
        return json.loads(org(new_kit, "turtle", "status", "--json", env=e_setup, cwd=o2).stdout or "{}")
    check("loop: running", wait(lambda: tstat().get("loop_running") is True, 30), tstat())
    r = org(new_kit, "turtle", "urgent", "Say hello", env=e_setup, cwd=o2)
    check("owner: the task is sent", r.returncode == 0, r.stdout + r.stderr)
    done = wait(lambda: any("OK from the stand-in engine" in x for x in answers()), 120)
    check("first task: answered by the model through the loop's turn", done,
          "" if done else (o2 / "logs" / "turtle.log").read_text()[-2500:] + json.dumps(tstat())[:1500])
    tj = o2 / "logs" / "turns.jsonl"
    check("first task: the turn ended ok", wait(lambda: any(json.loads(x).get("outcome") == "ok"
                                                          for x in tj.read_text().splitlines()), 60),
          tj.read_text()[-800:] if tj.exists() else "no turns")
    check("one engine: the loop used the engine setup started (same pid, no second copy) (D2/D5)",
          stand_in_engines() == e2, (stand_in_engines(), e2))
    run = json.loads(org(new_kit, "model", "why", "--json", env=e_setup, cwd=o2).stdout).get("engine_run") or {}
    check("what Turtle tried is recorded: the start by setup, the loop's last check (answered)",
          run.get("by") == "organism model start" and "answered" in str((run.get("last_check") or {}).get("result")),
          run)
    a = json.loads(org(new_kit, "turtle", "app-state", env=e_setup, cwd=o2).stdout)
    check("app-state: loop running, nothing waiting on the model", a.get("loop_running") and not a.get("waiting_on"),
          {k: a.get(k) for k in ("loop_running", "waiting_on", "loop_why")})

    print("6a. the loop's 'stopped' has a reason (D3)")
    loop.send_signal(signal.SIGTERM)
    loop.wait(60)
    s = tstat()
    check("stopped by a signal: the reason names it (never an empty 'stopped:')",
          not s.get("loop_running") and "SIGTERM" in str(s.get("loop_why")) and "SIGTERM" in str(s["loop"].get("why")),
          s.get("loop"))
    txt = org(new_kit, "turtle", "status", env=e_setup, cwd=o2).stdout
    check("status text: 'now: not running: <why>'", "now: not running: stopped by a SIGTERM" in txt, txt)
    return {"kit": new_kit, "root": o2, "env": e_setup, "model": model_file}


# ------------------------------------------------------------------ every WHY
def why_reasons(c: dict) -> None:
    kit, o2, env, model_file = c["kit"], c["root"], c["env"], c["model"]
    port = port_of(kit, env, o2)
    print("5. why the model isn't answering")
    check("answering", why(kit, env, o2).get("state") == "answering", why(kit, env, o2))
    r = org(kit, "model", "stop", env=env, cwd=o2)
    w = why(kit, env, o2)
    check("not running: after a stop (not taken for a crash)", r.returncode == 0 and w.get("state") == "not_running"
          and "not running" in w.get("text", ""), w)
    r = org(kit, "model", "start", "--timeout", "60", env=env, cwd=o2)
    for pid in stand_in_engines():          # quit from outside (Activity Monitor), no error line: not a crash
        os.kill(pid, signal.SIGKILL)
    wait(lambda: not stand_in_engines(), 10)
    w = why(kit, env, o2)
    check("not running: an engine quit from outside without an error is not called a crash",
          w.get("state") == "not_running", w)

    # a program that is not Turtle's holds the port: the loop's hold and app-state say by what
    foreign = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={"PATH": "/usr/bin:/bin"})
    STARTED.append(foreign)
    wait(lambda: listening(port), 10)
    w = why(kit, env, o2)
    check("port held by another program: says by what (pid and program)", w.get("state") == "port_held"
          and f"pid {foreign.pid}" in w.get("text", "") and str(port) in w.get("text", ""), w)
    loop = start_loop(kit, o2)
    org(kit, "turtle", "urgent", "Say hello again", env=env, cwd=o2)

    def wo() -> dict:
        return json.loads(org(kit, "turtle", "app-state", env=env, cwd=o2).stdout).get("waiting_on") or {}
    ok = wait(lambda: wo().get("engine_state") == "port_held", 60)
    check("app-state waiting_on: model_down with engine_state port_held and the plain why (F3)",
          ok and wo().get("kind") == "model_down" and f"pid {foreign.pid}" in wo().get("engine_text", ""), wo())
    check("the other program was left alone", foreign.poll() is None)

    # F2: the owner picks Unsloth Studio's server: the hold lifts at once, the waiting task runs there
    ub = H / ".unsloth" / "llama.cpp" / "build" / "bin" / "llama-server"
    ub.parent.mkdir(parents=True)
    shutil.copy2(os.path.realpath(sys.executable), ub)
    auth = H / ".unsloth" / "studio" / "auth"
    auth.mkdir(parents=True)
    (auth / "llama_api_key").write_text("unsloth-key-0123456789abcdef0123456789\n")
    uport = port + 40
    us = subprocess.Popen([str(ub), "-m", str(model_file), "--port", str(uport), "-a", "qwen4-unsloth", "-c", "32768",
                           "--api-key-file", str(auth / "llama_api_key")], env={"PATH": "/usr/bin:/bin", **TEST_ONLY},
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    STARTED.append(us)
    wait(lambda: listening(uport), 20)
    n0 = len(answers())
    r = org(kit, "model", "use", "unsloth", env=env, cwd=o2)
    check("use Unsloth's server: chosen", r.returncode == 0, r.stdout + r.stderr)
    done = wait(lambda: any(f"port {uport}" in x for x in answers()[n0:]), 90)
    check("F2: the loop uses Unsloth's server right away (hold lifted), the waiting task is answered there", done,
          "" if done else json.dumps(json.loads(org(kit, "turtle", "status", "--json", env=env, cwd=o2).stdout))[:1500])
    loop.send_signal(signal.SIGTERM)
    loop.wait(60)
    foreign.terminate()
    foreign.wait()
    us.terminate()
    us.wait()
    wait(lambda: not listening(port), 10)
    r = org(kit, "model", "use", "qwen4-standin", "--port", str(port), env=env, cwd=o2)
    check("back on Turtle's own engine", r.returncode == 0, r.stdout + r.stderr)

    # a leftover copy of Turtle's engine (another folder's, idle) on this port: Turtle's own, stopped, never 'foreign'
    o3 = H / "Other"
    e3 = new_org(kit, o3, model_file, port=port)
    serve_bg(kit, e3, o3)
    wait(lambda: listening(port), 20)
    w = why(kit, env, o2)
    check("port held by a leftover copy of Turtle's engine: said so", w.get("state") == "port_held"
          and "another copy of Turtle's model engine" in w.get("text", ""), w)
    r = org(kit, "model", "start", "--timeout", "60", env=env, cwd=o2)
    check("start: stops the leftover copy and starts this organism's engine (one owner of the lifecycle)",
          r.returncode == 0 and "leftover copy" in r.stdout and len(stand_in_engines()) == 1
          and why(kit, env, o2).get("state") == "answering", r.stdout + r.stderr + str(stand_in_engines()))

    # one Turtle engine per model file: another folder's engine of the same file on its own port is stopped
    org(kit, "model", "use", "qwen4-standin", "--port", str(port + 7), env=e3, cwd=o3)
    serve_bg(kit, e3, o3)
    wait(lambda: listening(port + 7), 20)
    st = status(kit, env, o2)
    check("status: names another Turtle engine of the same model file", len(st.get("duplicates") or []) == 1, st)
    # while that folder runs a task on it (its loop's heartbeat next to its key file says 'working'), it is left alone
    kf = Path((st.get("duplicates") or [{}])[0].get("key_file", str(W / "none")))
    hb = kf.parent / "heartbeat.json"
    hb.write_text(json.dumps({"pid": os.getpid(), "status": "working",
                              "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}))
    org(kit, "model", "stop", env=env, cwd=o2)
    r = org(kit, "model", "start", "--timeout", "60", env=env, cwd=o2)
    check("start: another folder's copy that is running a task is never stopped", r.returncode == 0
          and "same model file" not in r.stdout and len(stand_in_engines()) == 2, r.stdout + str(stand_in_engines()))
    hb.unlink()
    org(kit, "model", "stop", env=env, cwd=o2)
    r = org(kit, "model", "start", "--timeout", "60", env=env, cwd=o2)
    check("start: stops the other copy of the same model file (never two in memory) (D5)",
          r.returncode == 0 and "same model file" in r.stdout and len(stand_in_engines()) == 1, r.stdout + r.stderr)
    first = (o2 / "logs" / "model-engine.log").read_text().splitlines()[0]
    prev = o2 / "logs" / "model-engine.prev.log"
    check("one log per engine start: the previous start's log is model-engine.prev.log (D4)",
          prev.is_file() and first.startswith("turtle: engine start") and prev.read_text().startswith("turtle: engine"),
          first)

    # key refused: the engine runs with a key the organism no longer has
    envf = o2 / ".env"
    envf.write_text("\n".join(("ORGANISM_ENGINE_KEY=a-different-key-0123456789abcdef0123" if ln.startswith(
        "ORGANISM_ENGINE_KEY=") else ln) for ln in envf.read_text().splitlines()) + "\n")
    w = why(kit, env, o2)
    check("key refused: said so, with what fixes it", w.get("state") == "key_refused" and "Restart" in w.get("text", ""),
          w)
    r = org(kit, "model", "restart", "--timeout", "60", env=env, cwd=o2)
    check("Restart the Model: answering again with the organism's key", r.returncode == 0
          and why(kit, env, o2).get("state") == "answering", r.stdout + r.stderr)

    # starting: the engine is loading (503)
    org(kit, "model", "stop", env=env, cwd=o2)
    mode("loading")
    serve_bg(kit, env, o2)
    wait(lambda: listening(port), 20)
    w = why(kit, env, o2)
    check("starting: loading into memory", w.get("state") == "starting" and "loading" in w.get("text", ""), w)
    org(kit, "model", "stop", env=env, cwd=o2)

    # crashed, with its last line; out of memory
    mode("crash")
    r = org(kit, "model", "restart", "--timeout", "20", env=env, cwd=o2)
    w = why(kit, env, o2)
    check("crashed: the engine's own last line", r.returncode != 0 and w.get("state") == "crashed"
          and "error loading model" in w.get("text", ""), (r.stderr, w))
    mode("oom")
    r = org(kit, "model", "restart", "--timeout", "20", env=env, cwd=o2)
    w = why(kit, env, o2)
    check("out of memory: said so with the engine's line", r.returncode != 0 and w.get("state") == "out_of_memory"
          and "failed to allocate" in w.get("text", ""), (r.stderr, w))
    # waiting on memory: the turtle gave the memory back under macOS memory pressure
    mode("ok")
    org(kit, "model", "problem", "clear", env=env, cwd=o2)
    code = ("import sys, json; sys.path.insert(0, sys.argv[1]); import model as M; "
            "M.note_run(M.Path(sys.argv[2]), released_for_memory_at=M.oc.utc_now(), stopped_by='the turtle'); "
            "M.proc.memory = lambda: {'pressure': 'warn', 'total_mb': 32768, 'available_mb': 900}; "
            "print(json.dumps(M.engine_why(M.Path(sys.argv[2]))))")
    r = subprocess.run([sys.executable, "-B", "-c", code, str(kit / "core" / "model"), str(o2)], env=env,
                       capture_output=True, text=True)
    w = json.loads(r.stdout or "{}")
    check("waiting on memory: Turtle stopped the model to give memory back", w.get("state") == "waiting_on_memory",
          r.stdout + r.stderr)
    r = org(kit, "model", "why", env=env, cwd=o2)
    check("Show Details text: model, now, last start, the engine log's last lines",
          r.returncode == 0 and "Now:" in r.stdout and "Engine log" in r.stdout and "Last start" in r.stdout, r.stdout)

    print("6b. a stop with a reason")
    loop = start_loop(kit, o2)
    wait(lambda: json.loads(org(kit, "turtle", "status", "--json", env=env, cwd=o2).stdout).get("loop_running"), 30)
    r = subprocess.run([sys.executable, "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import slot; "
                        "slot.note_stop(slot.Path(sys.argv[2]), 'Start Fresh', 'this Turtle folder was moved')",
                        str(kit / "core" / "turtle"), str(o2)], env=env, capture_output=True, text=True)
    loop.send_signal(signal.SIGTERM)
    loop.wait(60)
    s = json.loads(org(kit, "turtle", "status", "--json", env=env, cwd=o2).stdout)
    check("stopped by who asked, with their reason", s.get("loop_why") == "stopped by Start Fresh: this Turtle folder "
          "was moved", (r.stderr, s.get("loop_why")))


def main() -> int:
    (W / "sc").mkdir(parents=True)
    (W / "sc" / "sitecustomize.py").write_text(ENGINE_SC % {"mode": str(MODE)})
    (W / "bin").mkdir()
    (W / "bin" / "opencode").write_text(OPENCODE % {"answers": str(ANSWERS)})
    (W / "bin" / "opencode").chmod(0o755)
    H.mkdir()
    # hermetic on a shared machine: the slot is per organism here, so a real session of another organism on this box
    # (its turn marker) does not keep this test's turn from starting (the Mac default is one slot per machine)
    md = H / ".local" / "state" / "organism"
    md.mkdir(parents=True)
    (md / "machine.json").write_text(json.dumps({"slot_scope": "organism"}))
    try:
        why_reasons(owner_sequence())
    finally:
        for p in STARTED:
            if p.poll() is None:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except OSError:
                    p.kill()
        for pid in stand_in_engines("/"):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    print(f"{N - len(FAILS)}/{N} passed")
    if not FAILS and not os.environ.get("KEEP_TMP"):
        shutil.rmtree(W, ignore_errors=True)
    else:
        print(f"kept: {W}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
