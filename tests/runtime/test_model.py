#!/usr/bin/env python3
"""Tests for core/model/model.py (organism model ...): the turtle's own engine and model manager.

Hermetic: a stand-in llama-server (a small Python HTTP server that checks --api-key-file and answers /v1/models and
chat completions with a tool call) packed into a local tarball, pinned by its real sha256 in a test engines.lock;
a test model catalog of small local files; temp data, state and organism; no network, no model.

  python3 tests/runtime/test_model.py
"""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import hashlib
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
ORG = organism_cmd.organism(KIT)
W = Path(tempfile.mkdtemp(prefix="test-model-"))
FAILS: list[str] = []
N = 0

FAKE_SERVER = r'''#!/usr/bin/env python3
import json, sys, http.server, time
a = sys.argv[1:]
def opt(n, d=None):
    return a[a.index(n) + 1] if n in a else d
port = int(opt("--port")); keyf = opt("--api-key-file"); alias = opt("-a", "m")
open(sys.argv[0] + ".argv", "w").write(json.dumps(a))
if open(opt("-m"), "rb").read(4) != b"GGUF":
    print("not a gguf", flush=True); sys.exit(1)
key = open(keyf).read().strip() if keyf else None
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *x): pass
    def ok(self):
        if key and self.headers.get("Authorization") != "Bearer " + key:
            self.send_response(401); self.end_headers(); self.wfile.write(b'{"error":"Invalid API Key"}'); return False
        return True
    def send(self, j):
        b = json.dumps(j).encode(); self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.ok(): self.send({"object": "list", "data": [{"id": alias}]})
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); body = json.loads(self.rfile.read(n))
        if not self.ok(): return
        time.sleep(0.05)
        open(sys.argv[0] + ".last", "w").write(json.dumps(body))
        if body.get("stream"):
            self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
            for i in range(20):
                self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": {"content": "w "}}]}).encode() + b"\n\n")
                self.wfile.flush(); time.sleep(0.01)
            self.wfile.write(b"data: " + json.dumps({"choices": [], "usage": {"completion_tokens": 20,
                             "prompt_tokens": 500}}).encode() + b"\n\ndata: [DONE]\n\n")
            return
        if body.get("tools"):
            msg = {"role": "assistant", "tool_calls": [{"id": "1", "type": "function",
                   "function": {"name": "add", "arguments": "{\"a\":2,\"b\":3}"}}]}
        else:
            msg = {"role": "assistant", "content": "word " * 40}
        self.send({"choices": [{"message": msg}], "usage": {"completion_tokens": 40, "prompt_tokens": 30},
                   "timings": {"predicted_per_second": 42.5, "prompt_per_second": 300.0}})
time.sleep(float(opt("--fake-delay", "0")))
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
'''


def check(name: str, cond: bool, detail: str = "") -> None:
    global N
    N += 1
    if cond:
        print(f"ok   {name}")
    else:
        FAILS.append(name)
        print(f"FAIL {name} {detail}")


def env(**kw) -> dict:
    e = {k: v for k, v in os.environ.items()
         if k not in ("ORGANISM_ROOT", "WATERING_DOMAIN", "ORGANISM_MEMBER", "ORGANISM_PIPE_USED", "ORGANISM_TURN")}
    e.update({"SEEDLING_DATA_HOME": str(W / "data"), "XDG_STATE_HOME": str(W / "state"),
              "ORGANISM_MACHINE_DIR": str(W / "state" / "m"), "HOME": str(W / "home"),
              "SEEDLING_ENGINES_LOCK": str(W / "engines.lock"), "SEEDLING_MODELS_CATALOG": str(W / "models.json"),
              "SEEDLING_ENGINE_PLATFORM": "linux-x64", "PYTHONDONTWRITEBYTECODE": "1",
              "SEEDLING_TEST_ENGINE_INTERPRETER": os.path.realpath(sys.executable),
              "ORGANISM_TEST_PRESSURE_WARN_SEC": "1"})
    e.update(kw)
    return e


def run(*a, cwd=None, **kw) -> subprocess.CompletedProcess:
    return subprocess.run([*ORG, "model", *a], cwd=str(cwd or W / "org"), env=env(**kw), capture_output=True,
                          text=True, timeout=120)


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def setup() -> None:
    (W / "home").mkdir()
    # stand-in engine tarball (top folder stripped like the real llama-b12815/ one)
    srv = W / "build" / "llama-b12815" / "llama-server"
    srv.parent.mkdir(parents=True)
    srv.write_text(FAKE_SERVER)
    srv.chmod(0o755)
    (srv.parent / "LICENSE").write_text("MIT\n")
    tgz = W / "engine.tgz"
    with tarfile.open(tgz, "w:gz") as t:
        t.add(srv.parent, arcname="llama-b12815")
    (W / "engines.lock").write_text(
        "version llama.cpp b12815\nversion mlx-lm 0.32.2\n"
        f"llama.cpp linux-x64 {sha(tgz)} file://{tgz}\n"
        f"llama.cpp darwin-arm64 {'0' * 64} file://{W}/missing.tgz\n")
    # catalog: one small gguf served from a local file
    src = W / "src-models"
    src.mkdir()
    g = src / "Tiny-Q4.gguf"
    g.write_bytes(b"GGUF" + os.urandom(300_000))
    bad = src / "Bad.gguf"
    bad.write_bytes(b"GGUF" + b"x" * 1000)
    (W / "models.json").write_text(json.dumps({"models": [
        {"id": "tiny", "name": "Tiny", "format": "gguf", "licence": "Apache-2.0", "file": "Tiny-Q4.gguf",
         "size": g.stat().st_size, "sha256": sha(g), "url": f"file://{g}", "min_total_mb": 0, "context": 4096,
         "for": "tests"},
        {"id": "bad", "name": "Bad", "format": "gguf", "licence": "x", "file": "Bad.gguf", "size": 1004,
         "sha256": "0" * 64, "url": f"file://{bad}", "min_total_mb": 999_999_999, "context": 4096, "for": "tests"}]}))
    r = subprocess.run([*ORG, "init", str(W / "org")], cwd=str(W), env=env(), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def models_listening(port: int) -> bool:
    import socket
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def main() -> int:
    setup()
    org = W / "org"
    # ---- formats
    sys.path.insert(0, str(KIT / "core" / "model"))
    os.environ.update({k: v for k, v in env().items() if k.startswith(("SEEDLING_", "XDG_", "ORGANISM_MACHINE",
                                                                         "ORGANISM_TEST_"))})
    import model as M
    d = W / "fmt"
    d.mkdir()
    (d / "a.gguf").write_bytes(b"GGUF....")
    (d / "mmproj-a.gguf").write_bytes(b"GGUF....")
    check("detect: gguf file", M.detect(d / "a.gguf")["format"] == "gguf")
    check("detect: mmproj refused with reason", "projector" in M.detect(d / "mmproj-a.gguf").get("why", ""))
    check("detect: folder with one gguf (+mmproj) -> that file", M.detect(d).get("path", "").endswith("a.gguf"))
    (d / "x-00002-of-00003.gguf").write_bytes(b"GGUF")
    check("detect: later shard points at the first", "00001-of-00003" in M.detect(d / "x-00002-of-00003.gguf")["why"])
    st = W / "st"
    st.mkdir()
    (st / "model.safetensors").write_bytes(b"\x08\x00")
    check("detect: safetensors without config.json refused", M.detect(st)["format"] is None)
    (st / "config.json").write_text("{}")
    check("detect: safetensors folder", M.detect(st)["format"] == "safetensors")
    check("detect: lone .safetensors file explained", "folder" in M.detect(st / "model.safetensors")["why"])
    (W / "tf").mkdir()
    (W / "tf" / "w.tensorfold").write_bytes(b"TFLD")
    r = M.detect(W / "tf")
    check("detect: unknown format says plainly", r["format"] is None and ".tensorfold" in r["why"], str(r))
    check("detect: missing path", "does not exist" in M.detect(W / "nope")["why"])

    # ---- get: sha256 refused, resume, ok
    r = run("get", "bad")
    check("get: wrong sha256 refused, nothing kept", r.returncode != 0 and "REFUSED" in (r.stderr + r.stdout)
          and not (W / "data" / "models" / "Bad.gguf").exists() and not (W / "data" / "models" / "Bad.gguf.part").exists(),
          r.stderr)
    part = W / "data" / "models" / "Tiny-Q4.gguf.part"
    part.parent.mkdir(parents=True, exist_ok=True)
    part.write_bytes((W / "src-models" / "Tiny-Q4.gguf").read_bytes()[:1000])     # an interrupted download
    r = run("get", "tiny")
    check("get: ok after a partial file (sha256 checked)", r.returncode == 0 and
          (W / "data" / "models" / "Tiny-Q4.gguf").is_file() and not part.exists(), r.stderr + r.stdout)
    r = run("list", "--json")
    rows = {x["id"]: x for x in json.loads(r.stdout)}
    check("list: downloaded model is here", rows["tiny"]["here"] and not rows["bad"]["here"])

    # ---- import
    r = run("import", str(W / "tf"))
    check("import: unsupported format refused plainly", r.returncode != 0 and "not supported" not in "" and
          ".tensorfold" in r.stderr, r.stderr)
    r = run("import", str(d / "a.gguf"), "--name", "Mine")
    check("import: gguf linked (not copied)", r.returncode == 0 and "mine" in r.stdout and
          not list((W / "data" / "models").glob("a.gguf")), r.stdout + r.stderr)

    # ---- owner only
    r = run("use", "tiny", WATERING_DOMAIN="x")
    check("use: refused inside a member session", r.returncode != 0 and "owner" in r.stderr, r.stderr)

    # ---- use
    r = run("use", "tiny", "--port", "18481")
    check("use: ok", r.returncode == 0, r.stderr + r.stdout)
    eps = json.loads((org / ".organism" / "open_endpoints.json").read_text())
    ep = eps["endpoints"].get("engine") or {}
    check("use: endpoint 'engine' is the default, keyed, at the port", eps.get("default") == "engine" and
          ep.get("base_url") == "http://127.0.0.1:18481/v1" and ep.get("key_env") == "ORGANISM_ENGINE_KEY")
    envtxt = (org / ".env").read_text()
    check("use: key in .env (mode 600)", "ORGANISM_ENGINE_KEY=" in envtxt and
          (org / ".env").stat().st_mode & 0o777 == 0o600)
    key = [ln.split("=", 1)[1] for ln in envtxt.splitlines() if ln.startswith("ORGANISM_ENGINE_KEY=")][0]
    check("use: key not printed", key not in r.stdout + r.stderr)
    t = subprocess.run([sys.executable, str(KIT / "core" / "turtle" / "turtle.py"), "set"], cwd=str(org),
                       env=env(ORGANISM_ROOT=str(org)), capture_output=True, text=True)
    check("use: the turtle's start command is 'organism model serve'", "model serve --org" in t.stdout, t.stdout)
    check("use: engine installed from the pinned tarball", (W / "data" / "engines" / "llama.cpp" / "b12815" /
                                                             ".complete").is_file())
    choice_files = list((W / "state").glob("organism/*/turtle/engine.json"))
    check("use: choice kept in the turtle's private state (not the organism tree)", len(choice_files) == 1 and
          not list(org.rglob("engine.json")))
    r = run("use", "tiny", "--port", "18481")
    check("use again: same key kept", f"ORGANISM_ENGINE_KEY={key}" in (org / ".env").read_text())

    # ---- engine tamper: a wrong pin is refused
    (W / "engines.lock2").write_text("version llama.cpp b12815\n"
                                     f"llama.cpp linux-x64 {'f' * 64} file://{W / 'engine.tgz'}\n")
    r = subprocess.run([*ORG, "model", "engines", "install", "llama.cpp"], cwd=str(org),
                       env=env(SEEDLING_ENGINES_LOCK=str(W / "engines.lock2"), SEEDLING_DATA_HOME=str(W / "data2")),
                       capture_output=True, text=True)
    check("engine: tarball not matching its pin refused", r.returncode != 0 and "REFUSED" in r.stderr + r.stdout and
          not (W / "data2" / "engines" / "llama.cpp" / "b12815").exists(), r.stderr + r.stdout)
    r = subprocess.run([*ORG, "model", "engines", "install", "mlx-lm"], cwd=str(org), env=env(),
                       capture_output=True, text=True)
    check("engine: mlx-lm refused off Apple silicon with advice", r.returncode != 0 and "GGUF" in r.stderr, r.stderr)

    # ---- start / status / bench / stop (stand-in engine)
    r = run("start", "--timeout", "30")
    check("start: answers", r.returncode == 0 and "answers" in r.stdout, r.stdout + r.stderr)
    argv = json.loads((W / "data" / "engines" / "llama.cpp" / "b12815" / "llama-server.argv").read_text())
    check("serve: --jinja, localhost only, key by file", "--jinja" in argv and argv[argv.index("--host") + 1] ==
          "127.0.0.1" and "--api-key-file" in argv and key not in " ".join(argv))
    kf = Path(argv[argv.index("--api-key-file") + 1])
    check("serve: key file mode 600, outside the organism", kf.stat().st_mode & 0o777 == 0o600 and
          org not in kf.parents)
    r = run("status", "--json")
    s = json.loads(r.stdout)
    pids = s.get("pids") or []
    check("status: answering with the engine pid", s.get("state") == "answering" and len(pids) == 1, r.stdout)
    if pids:
        sys.path.insert(0, str(KIT / "lib"))
        import organism_proc                # macOS has no /proc (mac-app runs 50008465000 / 50155834914 read [] here)
        a0 = organism_proc.argv(pids[0]) or []
        check("serve: the start command became the engine (same process, no wrapper left)",
              any(x.endswith("llama-server") for x in a0[:2]), str(a0[:2]))
    r = subprocess.run(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", "http://127.0.0.1:18481/v1/models"],
                       capture_output=True, text=True)
    check("engine refuses a request without the key", r.stdout == "401", r.stdout)
    r = run("bench", "--runs", "2", "--json")
    b = json.loads(r.stdout or "{}")
    check("bench: streamed measurement (tokens/s after the first token, prompt tokens/s)", b.get("ok") and
          b.get("gen_tps") and b.get("prompt_tps") and len(b.get("runs") or []) == 2, r.stdout + r.stderr)
    last = json.loads((W / "data" / "engines" / "llama.cpp" / "b12815" / "llama-server.last").read_text())
    check("bench: fresh prompt, no cache", last.get("cache_prompt") is False and last.get("stream") is True)
    r = run("bench", "--url", "http://127.0.0.1:18481/v1", "--key-env", "ORGANISM_ENGINE_KEY", "--runs", "2")
    check("bench --url without --model (the owner script's comparison) works", r.returncode == 0 and
          "tokens/s" in r.stdout, r.stdout + r.stderr)
    r = run("bench", "--url", "https://example.com/v1")
    check("bench: refuses a server not on this machine", r.returncode != 0)
    lm = subprocess.run([sys.executable, str(KIT / "lib" / "install" / "local_model.py"), "toolcheck",
                         "http://127.0.0.1:18481/v1", "tiny", "llama.cpp"], env=env(SEEDLING_MODEL_KEY=key),
                        capture_output=True, text=True)
    check("tool calling check passes through the engine", json.loads(lm.stdout).get("ok") is True, lm.stdout)
    r = run("serve")
    check("serve: a second engine on a busy port refused", r.returncode != 0 and "in use" in r.stderr, r.stderr)
    # an engine upgrade (new version in engines.lock) does not orphan the running engine (recheck N1)
    (W / "engines.lock3").write_text((W / "engines.lock").read_text().replace("version llama.cpp b12815",
                                                                             "version llama.cpp b13000"))
    r = run("status", "--json", SEEDLING_ENGINES_LOCK=str(W / "engines.lock3"))
    check("after an engine version bump the running engine is still ours", json.loads(r.stdout).get("state") ==
          "answering", r.stdout)
    # a process that only claims to be the engine in its argv is not ours (recheck N3)
    kfp = str(next((W / "state").glob("organism/*/turtle/engine.key")))
    eng = str(W / "data" / "engines" / "llama.cpp" / "b12815" / "llama-server")
    spoof = subprocess.Popen(["bash", "-c", f"exec -a {eng} sleep 30 --api-key-file {kfp}"])
    time.sleep(0.5)
    check("argv spoof of the engine is not ours", not M.is_ours(spoof.pid, org, {"engine": "llama.cpp"}) and
          M.is_ours(json.loads(run("status", "--json").stdout)["pids"][0], org, {"engine": "llama.cpp"}))
    spoof.kill()
    # --port that is taken is refused before anything is stopped (recheck N8)
    blk = subprocess.Popen([sys.executable, "-m", "http.server", "18494", "--bind", "127.0.0.1"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        if models_listening(18494):
            break
        time.sleep(0.1)
    r = run("use", "tiny", "--port", "18494")
    check("use --port taken: refused, running engine kept", r.returncode != 0 and models_listening(18481) and
          "stopped the previous" not in r.stdout, r.stdout + r.stderr)
    blk.terminate()
    # switching context stops the running engine first and reuses its port (P1 review M5)
    r = run("use", "tiny", "--context", "2048")
    check("use again while running: previous engine stopped, same port", r.returncode == 0 and "stopped the previous"
          in r.stdout and not models_listening(18481) and "18481" in r.stdout, r.stdout + r.stderr)
    r = run("start", "--timeout", "30")
    check("start after switch", r.returncode == 0, r.stdout + r.stderr)
    r = run("stop")
    check("stop: engine gone", r.returncode == 0 and not models_listening(18481), r.stdout + r.stderr)
    r = run("stop", WATERING_DOMAIN="x")
    check("stop: refused inside a member session", r.returncode != 0)

    # another program on the engine's port is never taken for the engine (P1 review M2)
    foreign = subprocess.Popen([sys.executable, "-m", "http.server", "18481", "--bind", "127.0.0.1"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        if models_listening(18481):
            break
        time.sleep(0.1)
    r = run("status", "--json")
    check("foreign: status says the port is held by another program", json.loads(r.stdout).get("state") ==
          "port held by another program", r.stdout)
    r = run("start", "--timeout", "10")
    check("foreign: start refuses and names it", r.returncode != 0 and "another program" in r.stderr, r.stderr)
    r = run("stop")
    check("foreign: stop leaves it alone", foreign.poll() is None and "left alone" in r.stdout, r.stdout)
    sys.path.insert(0, str(KIT / "core" / "turtle"))
    os.environ["ORGANISM_ROOT"] = str(org)
    os.environ.pop("WATERING_DOMAIN", None)
    import turtle as TT0
    cf0 = TT0.cfg_of(org)
    prob = TT0.ensure_model(org, "open", TT0.env_values(org), cf0)
    check("foreign: the turtle does not use it (no key sent) and says why", prob and "another program" in prob, str(prob))
    foreign.terminate()
    foreign.wait()

    # ---- the turtle's own start path (ensure_model) starts the engine via model_start
    sys.path.insert(0, str(KIT / "core" / "turtle"))
    os.environ["ORGANISM_ROOT"] = str(org)
    for k in ("WATERING_DOMAIN",):
        os.environ.pop(k, None)
    import turtle as TT
    cfg = TT.cfg_of(org)
    cfg["model_start_timeout"] = 30
    prob = TT.ensure_model(org, "open", TT.env_values(org), cfg)
    check("turtle ensure_model starts the engine and gets an answer with the key", prob is None and
          models_listening(18481), str(prob))
    started = set(TT.MODEL_PIDS)

    # ---- memory pressure between turns: only the turtle's own server is stopped
    real = TT.proc.memory
    TT.proc.memory = lambda: {"total_mb": 32768, "available_mb": 900, "pressure": "normal"}
    check("pressure normal: engine kept", TT.release_model_on_pressure(org) == [] and models_listening(18481))
    TT.proc.memory = lambda: {"total_mb": 32768, "available_mb": 900, "pressure": "warn"}
    check("pressure warn, briefly: kept warm", TT.release_model_on_pressure(org) == [] and
          TT.release_model_on_pressure(org) == [] and models_listening(18481))
    time.sleep(1.2)
    gone = TT.release_model_on_pressure(org)
    time.sleep(1.5)
    check("pressure warn lasting the set time: the turtle's engine stopped, notice written", set(gone) == started and
          not models_listening(18481) and "memory pressure warn" in
          (TT.sdir(org) / "notices.jsonl").read_text())
    TT.proc.memory = real
    prob = TT.ensure_model(org, "open", TT.env_values(org), cfg)
    check("next turn starts it again", prob is None and models_listening(18481), str(prob))
    for p in TT.MODEL_PIDS:
        try:
            os.killpg(p, signal.SIGTERM)
        except OSError:
            pass
    # a server the person runs themselves is never stopped
    TT.MODEL_PIDS.clear()
    own = subprocess.Popen([sys.executable, "-m", "http.server", "18499", "--bind", "127.0.0.1"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    TT.proc.memory = lambda: {"pressure": "critical"}
    check("pressure critical: a server the turtle did not start is left alone",
          TT.release_model_on_pressure(org) == [] and own.poll() is None)
    TT.proc.memory = real
    own.terminate()

    # ---- the start command ends at once: ensure_model says so instead of waiting the whole timeout (m8)
    TT.MODEL_PIDS.clear()
    ctl = TT.control(org)
    ctl["settings"]["model_start"] = {"engine": "echo broken engine; exit 3"}
    TT.save_control(org, ctl)
    cfg = TT.cfg_of(org)
    cfg["model_start_timeout"] = 60
    t0 = time.time()
    prob = TT.ensure_model(org, "open", TT.env_values(org), cfg)
    check("a start command that exits is reported at once with its log line", prob and "stopped while starting" in prob
          and "broken engine" in prob and time.time() - t0 < 15, str(prob))

    # ---- interrupted download keeps the .part and resumes (M3)
    import http.server
    import threading
    blob = os.urandom(3_000_000)
    state = {"cut": True}

    class DL(http.server.BaseHTTPRequestHandler):
        def log_message(self, *x):
            pass

        def do_GET(self):
            rng = self.headers.get("Range")
            start = int(rng.split("=")[1].split("-")[0]) if rng else 0
            self.send_response(206 if rng else 200)
            self.send_header("Content-Length", str(len(blob) - start))
            self.end_headers()
            data = blob[start:]
            if state["cut"]:
                self.wfile.write(data[:1_000_000])
                state["cut"] = False
                return
            self.wfile.write(data)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 18497), DL)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    dest = W / "dl" / "blob.bin"
    dest.parent.mkdir()
    h = hashlib.sha256(blob).hexdigest()
    try:
        M.download("http://127.0.0.1:18497/b", dest, h, len(blob), quiet=True)
        cut = "no error"
    except SystemExit as e:
        cut = str(e)
    part = dest.with_name("blob.bin.part")
    check("download cut short: .part kept, says run again", "interrupted" in cut and part.exists() and
          part.stat().st_size == 1_000_000, cut)
    M.download("http://127.0.0.1:18497/b", dest, h, len(blob), quiet=True)
    check("download resumes to the full, checked file", dest.read_bytes() == blob and not part.exists())
    srv.shutdown()

    # ---- unsafe archives refused (m1)
    def chain(t, f):        # q -> . ; p -> q/.. ; then a file through p (recheck N6)
        for nm, ln in (("top/q", "."), ("top/p", "q/..")):
            ti = tarfile.TarInfo(nm)
            ti.type = tarfile.SYMTYPE
            ti.linkname = ln
            t.addfile(ti)
        t.add(f, arcname="top/p/escape.txt")
    for name, build in (("dotdot", lambda t, f: t.add(f, arcname="top/../../escape.txt")),
                        ("abslink", None), ("linkchain", chain)):
        tgz = W / f"{name}.tgz"
        with tarfile.open(tgz, "w:gz") as t:
            f = W / "payload.txt"
            f.write_text("x")
            if build:
                build(t, f)
            else:
                ti = tarfile.TarInfo("top/out")
                ti.type = tarfile.SYMTYPE
                ti.linkname = "/tmp"
                t.addfile(ti)
        out = W / f"x-{name}"
        out.mkdir()
        try:
            M._untar(tgz, out)
            res = "extracted"
        except SystemExit as e:
            res = str(e)
        check(f"archive with {name} refused", "REFUSED" in res and not (W / "escape.txt").exists(), res)

    # ---- import: same name for a different file refused; same file not added twice; forget (m2)
    (W / "fmt2").mkdir()
    (W / "fmt2" / "a.gguf").write_bytes(b"GGUF....")
    r = run("import", str(W / "fmt2" / "a.gguf"), "--name", "Mine")
    check("import: a taken name for another file is refused", r.returncode != 0 and "taken" in r.stderr, r.stderr)
    r = run("import", str(d / "a.gguf"), "--name", "other")
    check("import: the same file is not added twice", r.returncode == 0 and "already here as mine" in r.stdout, r.stdout)
    r = run("import", str(W / "fmt2" / "a.gguf"), WATERING_DOMAIN="x")
    check("import: refused inside a member session", r.returncode != 0)
    r = run("forget", "mine")
    check("forget: removed from the list, file kept", r.returncode == 0 and (d / "a.gguf").exists() and
          "mine" not in json.dumps(json.loads(run("list", "--json").stdout)))

    # ---- organism id that is not a plain name cannot move the private state (M1)
    import slot as S
    meta = json.loads((org / ".organism" / "organism.json").read_text())
    meta2 = dict(meta, id="../../evil")
    (org / ".organism" / "organism.json").write_text(json.dumps(meta2))
    sd = S.state_dir(org)
    check("organism id '../../evil' ignored (path hash used)", "evil" not in str(sd) and
          sd.resolve().parent.parent == (W / "state" / "organism").resolve(), str(sd))
    (org / ".organism" / "organism.json").write_text(json.dumps(meta))

    # ---- keyed proxy in front of a keyless server (the mlx-lm path, M6)
    up_srv = W / "upstream.py"
    up_srv.write_text('''import http.server, json, sys
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *x): pass
    def do_GET(self):
        b = json.dumps({"data": [{"id": "x"}]}).encode(); self.send_response(200)
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); body = self.rfile.read(n)
        open(sys.argv[2], "wb").write(body)
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
        for i in range(3):
            self.wfile.write(b"data: {\\"n\\": %d}\\n\\n" % i); self.wfile.flush()
http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
''')
    kf = W / "proxy.key"
    kf.write_text("sekret-key-123\n")
    kf.chmod(0o600)
    seen = W / "upstream.last"
    px = subprocess.Popen([sys.executable, str(KIT / "core" / "model" / "keyed_proxy.py"), "--listen", "18495",
                           "--key-file", str(kf), "--upstream-port", "18496", "--", sys.executable, str(up_srv),
                           "18496", str(seen)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          start_new_session=True)
    import urllib.request
    import urllib.error

    def call(path, body=None, hd=None):
        req = urllib.request.Request("http://127.0.0.1:18495" + path, data=body, headers=hd or {},
                                     method="POST" if body is not None else "GET")
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
        except OSError:
            return 0, b""
    for _ in range(50):
        if call("/v1/models", hd={"Authorization": "Bearer sekret-key-123"})[0] == 200:
            break
        time.sleep(0.1)
    check("proxy: no key -> 401", call("/v1/models")[0] == 401)
    import socket as _so
    with _so.create_connection(("127.0.0.1", 18495)) as cs:
        cs.sendall(b"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer sekret-key-123\r\n"
                   b"Transfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n0\r\n\r\n")
        resp = cs.recv(200)
    check("proxy: chunked request body refused (411), not passed on empty", b" 411 " in resp, resp[:60])
    check("proxy: wrong key -> 401", call("/v1/models", hd={"Authorization": "Bearer nope"})[0] == 401)
    check("proxy: a web page (Origin) -> 403", call("/v1/models", hd={"Authorization": "Bearer sekret-key-123",
                                                                       "Origin": "https://evil.example"})[0] == 403)
    st, body = call("/v1/chat/completions", json.dumps({"model": "/other/model", "adapters": "/x", "draft_model": "/y",
                                                        "stream": True, "messages": []}).encode(),
                    {"Authorization": "Bearer sekret-key-123", "Content-Type": "application/json"})
    fwd = json.loads(seen.read_text()) if seen.exists() else {}
    check("proxy: key ok -> passed on, stream relayed", st == 200 and body.count(b"data:") == 3, f"{st} {body[:80]}")
    check("proxy: model forced to default_model, adapters/draft dropped", fwd.get("model") == "default_model" and
          "adapters" not in fwd and "draft_model" not in fwd, str(fwd))
    os.killpg(px.pid, signal.SIGTERM)
    px.wait(timeout=10)
    time.sleep(0.5)
    check("proxy: stopping it stops the server behind it", not models_listening(18496))

    # ---- recommend
    r = run("recommend", "--json")
    check("recommend: picks from the catalog by machine memory", json.loads(r.stdout)["model"]["id"] == "tiny")
    # F10 (0.1.6.1): when nothing fits, the fallback (smallest) model is never marked "recommended" in the list
    code = ("import sys, json, io, contextlib; sys.path.insert(0, sys.argv[1]); import model as M; "
            "real = M.recommend; M.recommend = lambda *a, **k: dict(real(*a, **k), fits=sys.argv[2] == '1'); "
            "buf = io.StringIO()\nwith contextlib.redirect_stdout(buf): M.cmd_list(None, True)\n"
            "print(json.dumps([r['id'] for r in json.loads(buf.getvalue()) if r.get('recommended')]))")
    marked = {}
    for f in ("1", "0"):
        rr = subprocess.run([sys.executable, "-B", "-c", code, str(KIT / "core" / "model"), f], env=env(),
                            capture_output=True, text=True, timeout=60, cwd=str(W / "org"))
        marked[f] = json.loads(rr.stdout.strip().splitlines()[-1]) if rr.returncode == 0 else rr.stderr[-300:]
    check("list: recommended only when it fits (F10)", marked == {"1": ["tiny"], "0": []}, str(marked))
    print(f"\n{N - len(FAILS)}/{N} passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        subprocess.run(["pkill", "-f", str(W / "data")], capture_output=True)
        shutil.rmtree(W, ignore_errors=True)
    sys.exit(rc)
