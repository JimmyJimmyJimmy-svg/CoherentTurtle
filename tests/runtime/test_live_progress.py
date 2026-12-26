#!/usr/bin/env python3
"""The local model is never a silent wait (owner 2026-12-14: "the last step was just a loading screen for about 2m
without any context"; "The Watch window on task start is empty for the first little while"; "in between steps is very
slow and it doesn't show what's happening").

  - lib/live_tap.py passes requests and answers through unchanged (headers incl. the key, streamed bytes) and records
    the words as they come, token counts, whether the model is still reading, and when the answer ended
  - lib/pipes/open_config.py points a local endpoint at the tap only when both are on this machine
  - core/turtle/model_live.py reads the engine's own log (real llama-server line formats) and memory while loading
  - turtle live: from the first second the model is being made ready ('preparing'), then reading / writing with
    the text, tokens per second, and a stall only when nothing at all comes

Hermetic: stand-in servers on 127.0.0.1, a temp organism; no AI session, no real model.
  python3 tests/runtime/test_live_progress.py
"""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import sparse_files  # noqa: E402 - NTFS needs sparse marking for model-size stand-ins (Windows)
import http.client
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
W = Path(tempfile.mkdtemp(prefix="test-live-progress-")).resolve()
FAILS: list[str] = []
N = 0
SEEN: dict = {}

# real llama-server lines (b13171 format, from a run on a test machine); the time stamp (minutes.seconds.ms.us since
# start) is joined at run time so the release's address scan does not read it as an IP address
def ts(*p: str) -> str:
    return ".".join(p)


LOG_LOADING = (ts("0", "00", "013", "714") + " I srv  llama_server: initializing ...\n"
               + ts("0", "00", "016", "793") + " I srv    load_model: loading model '/m/Qwen3.5-4B-Q4_K_M.gguf'\n")
LOG_LOADED = (ts("0", "03", "844", "388") + " I srv  server_run_i: model loaded\n"
              + ts("0", "03", "844", "557") + " I srv  server_on_li: listening on http://127.0.0.1:18531\n")
LOG_PROMPT = (ts("0", "15", "298", "016") + " I slot print_timing: id  0 | task 0 | prompt processing, n_tokens =    539, "
              "progress = 0.51, t =  11.30 s / 47.70 tokens per second\n")
LOG_GEN = (ts("2", "25", "579", "667") + " I slot print_timing: id  0 | task 0 | n_gen =    100, tg =   0.85 t/s, "
           "tg_3s =   1.25 t/s\n")


def check(name: str, cond: bool, detail="") -> None:
    global N
    N += 1
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f"\n       {str(detail)[:700]}"))
    if not cond:
        FAILS.append(name)


def upstream() -> int:
    """A stand-in model server: streams reasoning then content (SSE), or answers whole JSON."""
    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_GET(self):
            b = b'{"data":[{"id":"m"}]}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            SEEN["auth"] = self.headers.get("Authorization")
            SEEN["body"] = body
            if not body.get("stream"):
                b = json.dumps({"choices": [{"message": {"content": "whole answer"}}],
                                "usage": {"completion_tokens": 2}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            time.sleep(float(body.get("_delay", 0)))            # the model still reading the request
            pieces = [{"reasoning_content": "Let me think"}, {"reasoning_content": " about it."},
                      {"content": "Hello"}, {"content": " there"}, {"content": "!"}]
            for i, d in enumerate(pieces):
                c = b"data: " + json.dumps({"choices": [{"delta": d}]}).encode() + b"\n\n"
                self.wfile.write(b"%x\r\n%s\r\n" % (len(c), c))
                self.wfile.flush()
                time.sleep(float(body.get("_gap", 0.05)))
                if body.get("_die") and i == 1:       # the engine dies in the middle of its answer
                    import socket
                    import struct
                    self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                    self.connection.close()
                    self.close_connection = True
                    return
            end = b'data: {"choices":[],"usage":{"completion_tokens":5}}\n\ndata: [DONE]\n\n'
            self.wfile.write(b"%x\r\n%s\r\n0\r\n\r\n" % (len(end), end))
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s.server_address[1]


def post(port: int, body: dict, key="Bearer k-test") -> tuple[int, bytes]:
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    c.request("POST", "/v1/chat/completions", body=json.dumps(body), headers={"Authorization": key,
                                                                              "Content-Type": "application/json"})
    r = c.getresponse()
    return r.status, r.read()


def tap_part() -> None:
    up = upstream()
    out, pf = W / "tap.json", W / "tap.port"
    bad = subprocess.run([sys.executable, str(KIT / "lib" / "live_tap.py"), "--upstream", "http://example.com:80",
                          "--out", str(out)], capture_output=True, text=True, timeout=20)
    check("tap: refuses an upstream that is not on this machine", bad.returncode == 2, bad.stderr)
    tp = subprocess.Popen([sys.executable, str(KIT / "lib" / "live_tap.py"), "--upstream", f"http://127.0.0.1:{up}",
                           "--out", str(out), "--port-file", str(pf)], stdout=subprocess.DEVNULL)
    try:
        for _ in range(50):
            if pf.is_file() and pf.read_text().strip():
                break
            time.sleep(0.1)
        port = int(pf.read_text())
        check("tap: writes its file private (600)", (out.stat().st_mode & 0o777) == 0o600, oct(out.stat().st_mode))
        direct = post(up, {"stream": True, "_gap": 0})
        res: dict = {}
        th = threading.Thread(target=lambda: res.update(r=post(port, {"stream": True, "_delay": 1.2, "_gap": 0.3})))
        th.start()
        time.sleep(0.7)
        mid = json.loads(out.read_text())
        check("tap: while the model reads the request: in flight, no token yet",
              mid.get("in_flight") is True and mid.get("first_token_at") is None and mid.get("sent_at"), mid)
        time.sleep(1.3)
        mid2 = json.loads(out.read_text())
        check("tap: words arrive as they are written (reasoning first, marked thinking)",
              (mid2.get("tokens") or 0) >= 1 and "Let me think" in (mid2.get("text") or ""), mid2)
        th.join(20)
        st, body = res["r"]
        check("tap: the answer passes through byte for byte", st == 200 and body == direct[1], (body[:200], direct[1][:200]))
        check("tap: the caller's key reaches the server unchanged", SEEN.get("auth") == "Bearer k-test", SEEN.get("auth"))
        check("tap: the request body reaches the server unchanged", SEEN.get("body", {}).get("_delay") == 1.2)
        def settled() -> dict:        # the tap marks the answer done just after the last bytes reach the caller
            for _ in range(40):
                j = json.loads(out.read_text())
                if j.get("in_flight") is False:
                    return j
                time.sleep(0.05)
            return j
        end = settled()
        check("tap: after the answer: 5 pieces, the text, usage, done, not in flight",
              end.get("tokens") == 5 and "Hello there!" in end.get("text", "") and end.get("total_tokens") == 5
              and end.get("in_flight") is False and end.get("done_at") and end.get("thinking") is False, end)
        res2: dict = {}
        th2 = threading.Thread(target=lambda: res2.update(r=post(port, {"stream": True, "_delay": 1.0, "_gap": 0.2})))
        th2.start()
        time.sleep(0.3)
        post(port, {"stream": False})          # a short request alongside (OpenCode's title): the answer stays in flight
        time.sleep(0.2)
        mid3 = json.loads(out.read_text())
        check("tap: a second request alongside does not end the first one's 'in flight', and the new answer starts "
              "with fresh text", mid3.get("in_flight") is True and "Hello there!" not in (mid3.get("text") or ""), mid3)
        th2.join(20)
        check("tap: in flight ends when the last request ends", settled().get("in_flight") is False)
        st2, b2 = post(port, {"stream": False})
        w = settled()
        check("tap: a whole (not streamed) answer passes through and is recorded",
              st2 == 200 and json.loads(b2)["choices"][0]["message"]["content"] == "whole answer"
              and "whole answer" in w.get("text", "") and w.get("in_flight") is False, w)
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request("GET", "/v1/models", headers={"Authorization": "Bearer k-test"})
        g = c.getresponse()
        check("tap: other requests (GET /v1/models) pass through", g.status == 200 and b"data" in g.read())
        check("tap: no key or header is written to its file", "k-test" not in out.read_text())
        t0 = time.time()
        try:
            st3, b3 = post(port, {"stream": True, "_die": True})
            broke = False
        except (OSError, http.client.HTTPException):
            broke = True
        check("tap: an engine that dies mid-answer breaks the caller's connection at once (as a direct one would)",
              broke and time.time() - t0 < 10, (time.time() - t0))
    finally:
        tp.terminate()
        tp.wait(10)
    # MAJOR-1 (check r3): the engine stopped: the session sees the same 'connection refused' it would see directly
    import socket
    sk = socket.socket()
    sk.bind(("127.0.0.1", 0))
    dead = sk.getsockname()[1]
    sk.close()
    pf2 = W / "tap2.port"
    tp = subprocess.Popen([sys.executable, str(KIT / "lib" / "live_tap.py"), "--upstream", f"http://127.0.0.1:{dead}",
                           "--out", str(W / "tap2.json"), "--port-file", str(pf2), "--parent", str(os.getpid())],
                          stdout=subprocess.DEVNULL)
    try:
        for _ in range(50):
            if pf2.is_file() and pf2.read_text().strip():
                break
            time.sleep(0.1)
        st, body = post(int(pf2.read_text()), {"stream": True})
        check("tap: a stopped engine answers 502 'connection refused' (read as a broken engine, not a member crash)",
              st == 502 and b"ECONNREFUSED" in body, (st, body[:200]))
        sys.path.insert(0, str(KIT / "core" / "turtle"))
        import turtle as T0
        check("tap: that answer matches the turtle's engine-broken rule",
              bool(T0.ENGINE_API_BROKEN.search("APIError " + json.loads(body)["error"]["message"])))
    finally:
        tp.terminate()
        tp.wait(10)


def config_part() -> None:
    org = W / "oc"
    (org / ".organism").mkdir(parents=True)
    (org / ".organism" / "open_endpoints.json").write_text(json.dumps({"default": "engine", "endpoints": {
        "engine": {"base_url": "http://127.0.0.1:8481/v1", "model": "m"},
        "hosted": {"base_url": "https://api.example.com/v1", "model": "m"}}}))

    def base(ep: str, tap: str | None) -> str:
        e = dict(os.environ)
        e.pop("ORGANISM_OPEN_TAP", None)
        if tap:
            e["ORGANISM_OPEN_TAP"] = tap
        r = subprocess.run([sys.executable, str(KIT / "lib" / "pipes" / "open_config.py"), ep, "", str(org)],
                           capture_output=True, text=True, env=e)
        return json.loads(r.stdout.splitlines()[1])["provider"][f"organism-{ep}"]["options"]["baseURL"]
    check("open_config: a local endpoint goes through the tap (path kept)",
          base("engine", "http://127.0.0.1:5555") == "http://127.0.0.1:5555/v1")
    check("open_config: no tap set: unchanged", base("engine", None) == "http://127.0.0.1:8481/v1")
    check("open_config: a hosted endpoint never goes through a tap",
          base("hosted", "http://127.0.0.1:5555") == "https://api.example.com/v1")
    check("open_config: a tap that is not on this machine is ignored",
          base("engine", "http://example.com:5555") == "http://127.0.0.1:8481/v1")

    def tools(dotenv: str, extra: dict | None = None) -> tuple[dict, str]:
        (org / ".env").write_text(dotenv)
        e = {k: v for k, v in os.environ.items() if not k.startswith("ORGANISM_WEB")}
        e.update(extra or {})
        r = subprocess.run([sys.executable, str(KIT / "lib" / "pipes" / "open_config.py"), "engine", "", str(org)],
                           capture_output=True, text=True, env=e)
        sh = subprocess.run(["bash", "-c", f'source "{KIT}/lib/pipes/open.sh"; build_cmd_open x "hi" "{org}" engine '
                             '&& printf "%s\\n" "${DISPATCH_CMD[@]}"'], capture_output=True, text=True, env=e)
        return json.loads(r.stdout.splitlines()[1])["tools"], sh.stdout
    t, cmd = tools("")
    check("web tools: on by default for an open-pipe session (both run modes); search switched on in OpenCode",
          t["websearch"] is True and t["webfetch"] is True and "OPENCODE_ENABLE_EXA=1" in cmd, (t, cmd[-300:]))
    t, cmd = tools("ORGANISM_WEB_SEARCH=0\nORGANISM_WEB_FETCH=0\n")
    check("web tools: .env ORGANISM_WEB_SEARCH=0 / ORGANISM_WEB_FETCH=0 switch them off (check r3 MAJOR-2)",
          t["websearch"] is False and t["webfetch"] is False and "OPENCODE_ENABLE_EXA=1" not in cmd, (t, cmd[-300:]))
    t, cmd = tools("ORGANISM_WEB_SEARCH=0\n", {"ORGANISM_WEB_SEARCH": "1"})
    check("web tools: the environment (the turtle's owner switch) wins over .env", t["websearch"] is True
          and "OPENCODE_ENABLE_EXA=1" in cmd, t)
    (org / ".env").unlink()


def live_part(env: dict) -> None:
    root = W / "org"
    sys.path.insert(0, str(KIT / "core" / "turtle"))
    import turtle as T
    import model_live as ML
    import model as MM
    logs = root / "logs"
    logs.mkdir(exist_ok=True)
    lg = logs / "model-engine.log"
    big = W / "Qwen3.5-4B-Q4_K_M.gguf"
    with open(big, "wb") as f:              # a model 4x this test process's memory: loading shows a percentage
        import organism_proc
        sparse_files.sparse(f)
        f.truncate(max(64 << 20, 4 * (organism_proc.rss_kb(os.getpid()) or 0) * 1024))
    ch = {"model": "qwen3.5-4b", "name": "Qwen3.5 4B", "engine": "llama.cpp", "path": str(big), "format": "gguf",
          "port": 1}
    MM.choice = lambda r: ch                               # the engine choice and its process (this test process)
    MM.engine_pids = lambda r, c: [os.getpid()]
    lg.write_text("old run\n" + LOG_LOADING)
    ld = ML.load_status(root)
    check("load: while the engine loads: phase loading, the model's name, a percentage from memory",
          ld and ld["phase"] == "loading" and ld["model"] == "Qwen3.5 4B" and isinstance(ld["pct"], int)
          and 1 <= ld["pct"] <= 99 and ld["pct_from"] == "memory" and "GB read into memory" in (ld["detail"] or ""), ld)
    check("load: the time since the engine started, from its own line stamps (m.ss.mmm)",
          isinstance(ld.get("since_sec"), int) and 0 <= ld["since_sec"] <= 3, ld)
    lg.write_text(LOG_LOADING + LOG_LOADED)
    check("load: 'model loaded' -> ready", ML.load_status(root)["phase"] == "ready")
    MM.engine_pids = lambda r, c: []
    check("load: no engine process -> stopped", ML.load_status(root)["phase"] == "stopped")
    MM.engine_pids = lambda r, c: [os.getpid()]
    lg.write_text(LOG_LOADING + LOG_LOADED + "old start\n" + LOG_LOADING)
    check("load: a new start after an earlier one reads only the new start's lines",
          ML.load_status(root)["phase"] == "loading")

    # in a turn: the tap file and the engine log
    tf = ML.tap_file(root)
    now = time.time()
    lg.write_text(LOG_LOADING + LOG_LOADED + LOG_PROMPT)
    tf.write_text(json.dumps({"in_flight": True, "sent_at": now - 20, "first_token_at": None, "tokens": 0,
                              "at": now}))
    a = ML.answer_status(root, now - 60)
    check("answer: reading the request, with the engine's own progress (51%)",
          a["phase"] == "reading" and a["prompt_pct"] == 51 and a["since_sec"] >= 19, a)
    lg.write_text(LOG_LOADING + LOG_LOADED + LOG_PROMPT.replace("progress = 0.51", "progress = 1.00"))
    tf.write_text(json.dumps({"in_flight": True, "sent_at": now - 20, "first_token_at": None, "tokens": 0,
                              "at": now}))
    a = ML.answer_status(root, now - 60)
    check("answer: a 100% line left by the previous request is not shown as this one's progress",
          a["phase"] == "reading" and a["prompt_pct"] is None, a)
    tf.write_text(json.dumps({"in_flight": True, "sent_at": now - 20, "first_token_at": now - 10, "tokens": 50,
                              "last_token_at": now - 0.5, "thinking": False, "text": "Here is the plan", "at": now}))
    a = ML.answer_status(root, now - 60)
    check("answer: writing, the words so far, tokens per second from the tap",
          a["phase"] == "writing" and a["text"] == "Here is the plan" and a["tokens"] == 50
          and 4.5 <= (a["tokens_per_sec"] or 0) <= 5.5 and a["last_token_sec"] == 0, a)
    tf.write_text(json.dumps({"in_flight": True, "sent_at": now - 20, "first_token_at": now - 10, "tokens": 5,
                              "last_token_at": now - 1, "thinking": True, "text": "hmm", "at": now}))
    check("answer: thinking", ML.answer_status(root, now - 60)["phase"] == "thinking")
    tf.write_text(json.dumps({"in_flight": False, "done_at": now - 3, "at": now}))
    a = ML.answer_status(root, now - 60)
    check("answer: between answers (the agent is using a tool): idle, since when", a["phase"] == "idle"
          and a["since_sec"] >= 2, a)
    tf.write_text(json.dumps({"in_flight": True, "at": now - 999}))
    tf.unlink()
    lg.write_text(LOG_LOADING + LOG_LOADED + LOG_PROMPT + LOG_GEN)
    a = ML.answer_status(root, now - 60)
    check("answer: no tap (older turn): the engine's own counter (n_gen, tg_3s)",
          a["phase"] == "writing" and a["tokens"] == 100 and a["tokens_per_sec"] == 1.25, a)

    # turtle live: the preparing view from the first second
    sd = T.sdir(root)
    T.wj(sd / "heartbeat.json", {"pid": os.getpid(), "at": T.oc.utc_now(), "status": "preparing", "member": "root",
                                 "since": T.oc.utc_now(), "why_asked": "root — make me a landing page",
                                 "request": "make me a landing page"})
    lg.write_text(LOG_LOADING)
    lv = T.live(root)
    check("live: while the model loads before a task, the Watch window has something from the first second",
          lv.get("running") is True and lv.get("preparing") is True and lv.get("request") == "make me a landing page"
          and (lv.get("model") or {}).get("phase") == "loading" and (lv.get("model") or {}).get("name") == "Qwen3.5 4B"
          and isinstance((lv.get("model") or {}).get("pct"), int), lv)
    r = subprocess.run([*organism_cmd.organism(KIT), "turtle", "loading", "--json"], cwd=str(root), env=env,
                       capture_output=True, text=True)
    j = json.loads(r.stdout or "{}") if r.returncode == 0 else {}
    check("cli: organism turtle loading prints the load status as JSON", r.returncode == 0 and "load" in j,
          r.stdout + r.stderr)


def main() -> int:
    env = {k: v for k, v in os.environ.items() if k not in ("ORGANISM_ROOT", "WATERING_DOMAIN", "ORGANISM_MEMBER")}
    env.update({"HOME": str(W / "home"), "SEEDLING_DATA_HOME": str(W / "data"), "XDG_STATE_HOME": str(W / "state"),
                "ORGANISM_MACHINE_DIR": str(W / "state" / "m")})
    (W / "home").mkdir()
    r = subprocess.run([*organism_cmd.organism(KIT), "init", str(W / "org")], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    os.environ.update({k: env[k] for k in ("HOME", "SEEDLING_DATA_HOME", "XDG_STATE_HOME", "ORGANISM_MACHINE_DIR")})
    for k in ("ORGANISM_ROOT", "WATERING_DOMAIN", "ORGANISM_MEMBER"):
        os.environ.pop(k, None)
    print("tap")
    tap_part()
    print("open pipe config")
    config_part()
    print("model live status")
    live_part(env)
    print(f"{N - len(FAILS)}/{N} passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
