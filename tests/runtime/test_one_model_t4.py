#!/usr/bin/env python3
"""Turtle x One T4 (plans/ONE_MAC_TURTLE_INTEGRATION.md s5, s7): One's AI teammates think with Turtle's model.

The pairing registers One as an OUTSIDE app in Turtle's app runtime (text only, own port, own code, owner only);
One calls it OpenAI-shaped (POST /v1/chat/completions, Bearer, x-turtle: 1, no Origin, as one-core's services.ts);
status carries context_tokens + max_output_tokens (N2); while a turn thinks with Turtle's engine One's call waits for a
gap between the turn's model requests, else 503 + Retry-After (D-T4, R3); unpair closes it. Apps a task built keep
today's behaviour (parity).

Hermetic: temp organism, stub model server on loopback, runtime in-process, no AI session, no network.
  python3 tests/runtime/test_one_model_t4.py
"""
from __future__ import annotations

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
W = Path(tempfile.mkdtemp(prefix="test-one-t4-")).resolve()
FAILS: list[str] = []
N = 0
SEEN: list[dict] = []
USAGE = dict(zip(("prompt_tokens", "completion_tokens", "total_tokens"), (4, 1, 5)))   # the stub model's counts


def check(name: str, cond, detail="") -> None:
    global N
    N += 1
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f"\n       {str(detail)[:900]}"), flush=True)
    if not cond:
        FAILS.append(name)


class Stub(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        b = json.loads(self.rfile.read(n) or b"{}")
        SEEN.append({"path": self.path, "body": b})
        if "THINKLONG" in json.dumps(b) and (b.get("chat_template_kwargs") or {}).get("enable_thinking") is not False:
            msg, fin = {"role": "assistant", "content": "", "reasoning_content": "hmm " * 300}, "length"
        else:
            msg, fin = {"role": "assistant", "content": "<tool>crm.search</tool>"}, "stop"
        out = json.dumps({"choices": [{"message": msg, "finish_reason": fin}],
                          "usage": USAGE}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_GET(self):
        out = json.dumps({"data": [{"id": "m", "meta": {"n_ctx_train": 262144}}]}).encode() if self.path.endswith(
            "/models") else json.dumps({"default_generation_settings": {"n_ctx": 16384}}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


def req(port, method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    h = {"Host": f"127.0.0.1:{port}"}
    h.update(headers or {})
    data = json.dumps(body).encode() if body is not None else None
    if data is not None:
        h["Content-Length"] = str(len(data))
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    raw = r.read()
    hdrs = {k.lower(): v for k, v in r.getheaders()}
    c.close()
    try:
        j = json.loads(raw)
    except ValueError:
        j = None
    return r.status, j, hdrs


def main() -> int:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ORGANISM_", "WATERING_", "TURTLE_"))}
    env.update({"HOME": str(W / "home"), "SEEDLING_DATA_HOME": str(W / "data"), "XDG_STATE_HOME": str(W / "state"),
                "ORGANISM_MACHINE_DIR": str(W / "state" / "m")})
    (W / "home").mkdir()
    root = W / "org"
    r = subprocess.run([str(KIT / "bin" / "organism"), "init", str(root)], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    env["ORGANISM_ROOT"] = str(root)
    stub = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=stub.serve_forever, daemon=True).start()
    sport = stub.server_address[1]
    for k in list(os.environ):
        if k.startswith(("ORGANISM_", "WATERING_", "TURTLE_")):
            del os.environ[k]
    os.environ.update({k: v for k, v in env.items() if k in ("HOME", "SEEDLING_DATA_HOME", "XDG_STATE_HOME",
                                                             "ORGANISM_MACHINE_DIR", "ORGANISM_ROOT")})
    sys.path[:0] = [str(KIT / "core" / "runtime"), str(KIT / "core" / "one"), str(KIT / "core" / "turtle"),
                    str(KIT / "lib"), str(KIT / "core" / "model")]
    import runtime as rt          # noqa: E402
    import model_live             # noqa: E402

    # Turtle's own engine on this Mac (the stub stands in for llama-server)
    BE = {"base": f"http://127.0.0.1:{sport}/v1", "key": "engine-key-never-leaves", "model": "qwen-4b", "local": True,
          "engine": True}
    rt.text_backend = lambda _root: dict(BE)
    rt.Runtime.ensure_engine = lambda self: None
    rt.ensure = lambda _root, wait=5.0: None      # the pairing would start a real server process: this test runs one in-process
    TURN = {"on": False}
    rt.turn_on_engine = lambda _root: TURN["on"]
    rt.current_turn = lambda _root: ({"status": "RUNNING", "started_at": TURN.get("started_at"), "pipe": "open"}
                                     if TURN["on"] else None)
    rt.GAP_WAIT = 1.5

    # ---- registration: owner only, text only, its own port and code
    os.environ["ORGANISM_TURN"] = "id/turn-1"
    try:
        rt.register_outside(root, "one")
        check("a task cannot register One (owner only)", False, "registered from inside a turn")
    except SystemExit as e:
        check("a task cannot register One (owner only)", "owner" in str(e), e)
    del os.environ["ORGANISM_TURN"]
    row, code = rt.register_outside(root, "one")
    row2, code2 = rt.register_outside(root, "one")
    check("outside app: text only, no folder, own port", row["uses"] == ["text"] and row.get("dir") is None
          and row["outside"] and row["port"] > 1024, row)
    check("the code stays the same across the pairing polls", code == code2 and len(code) >= 20 and
          row2["port"] == row["port"])
    R0 = rt.Runtime(root)
    R0.sync()
    try:
        socket_ok = http.client.HTTPConnection("127.0.0.1", row["port"], timeout=3)
        socket_ok.request("GET", "/_turtle/v1/status")
        socket_ok.getresponse()
        served = True
    except OSError:
        served = False
    check("pending (One has not accepted yet): the port is not served (review T4 M2)", not served)
    check("a code One did not get activates nothing (T4 recheck m3)", not rt.activate_outside(root, "one", "x" * 32))
    check("only after One accepts (with that code) is it served", rt.activate_outside(root, "one", code) and
          not rt.activate_outside(root, "one", code))
    try:
        rt.register_outside(root, "evil")
        check("only known outside apps", False)
    except SystemExit:
        check("only known outside apps", True)

    R = R0
    R.sync()
    # the runtime moves an app whose port is taken (another Turtle on this machine): read where it is now
    port = next(a for a in rt.load_apps(root)["apps"] if a["id"] == "one-outside")["port"]
    one = {"Authorization": f"Bearer {code}", "x-turtle": "1", "Content-Type": "application/json"}
    body = {"model": "qwen-4b", "max_tokens": 900, "messages": [{"role": "system", "content": "You are Sales."},
                                                                {"role": "user", "content": "find Ada"}]}

    # ---- One's call shape (one-core services.ts): /v1/chat/completions, Bearer, x-turtle, no Origin
    st, j, _ = req(port, "POST", "/v1/chat/completions", body, one)
    check("One's OpenAI-shaped call is answered by Turtle's model", st == 200 and
          j["choices"][0]["message"]["content"] == "<tool>crm.search</tool>" and j.get("usage"), (st, j))
    check("Turtle sends its own model name and caps the answer", SEEN and SEEN[-1]["body"]["model"] == "qwen-4b"
          and SEEN[-1]["body"]["max_tokens"] == 900)
    st, j, _ = req(port, "POST", "/_turtle/v1/chat", {"prompt": "hi"}, one)
    check("Turtle's own chat path works too", st == 200, (st, j))
    st, _, _ = req(port, "POST", "/v1/chat/completions", body, {"Authorization": f"Bearer {code}"})
    check("without x-turtle: refused", st == 401)
    st, _, _ = req(port, "POST", "/v1/chat/completions", body, {"Authorization": "Bearer wrong-code-xxxxxxxxxxxx",
                                                                 "x-turtle": "1"})
    check("wrong code: refused", st == 401)
    st, _, _ = req(port, "POST", "/v1/chat/completions", body, {**one, "Origin": "http://evil.example"})
    check("a web page (Origin) cannot call it", st == 401)
    st, _, _ = req(port, "POST", "/_turtle/v1/images", {"prompt": "x"}, one)
    check("pictures: not for an outside app", st == 404)
    st, _, _ = req(port, "POST", "/_turtle/v1/web/read", {"url": "https://example.com"}, one)
    check("browser: not for an outside app", st == 404)
    st, _, _ = req(port, "GET", "/", None, one)
    check("no page is served on One's port", st == 404)
    st, j, _ = req(port, "GET", "/_turtle/v1/status", None, one)
    check("status: context_tokens from the loaded engine + max_output_tokens (N2)", st == 200 and
          j.get("context_tokens") == 16384 and j.get("max_output_tokens") == 4096, j)

    # ---- T4 measured: a thinking model spent One's whole answer budget on reasoning -> asked once more without it
    n0 = len(SEEN)
    st, j, _ = req(port, "POST", "/v1/chat/completions", {**body, "messages": [{"role": "user", "content": "THINKLONG"}]},
                   one)
    check("empty answer cut at the cap: asked again without thinking, One gets the answer", st == 200 and
          j["choices"][0]["message"]["content"] == "<tool>crm.search</tool>" and len(SEEN) == n0 + 2 and
          SEEN[-1]["body"].get("chat_template_kwargs") == {"enable_thinking": False}, (st, j, SEEN[-2:]))

    # ---- two of One's calls at once (two teammate jobs): the second waits its turn in Turtle, both answered
    import concurrent.futures as cf
    with cf.ThreadPoolExecutor(2) as ex:
        fs = [ex.submit(req, port, "POST", "/v1/chat/completions", body, one) for _ in range(2)]
        sts = [f.result()[0] for f in fs]
    check("two teammate calls at once: both answered (queued in Turtle, not refused)", all(x == 200 for x in sts) and len(sts) == 2, sts)

    # ---- D-T4: while a turn thinks with the engine, One waits for a gap between the turn's steps
    tap = model_live.tap_file(root)
    tap.parent.mkdir(parents=True, exist_ok=True)
    TURN.update(on=True, started_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 30)))
    tap.write_text(json.dumps({"requests": 3, "in_flight": True}))
    n0 = len(SEEN)
    t0 = time.time()
    st, j, h = req(port, "POST", "/v1/chat/completions", body, one)
    check("turn's request in flight: 503 + Retry-After, the model is not called", st == 503 and
          h.get("retry-after") == str(rt.BUSY_RETRY) and len(SEEN) == n0 and time.time() - t0 >= 1.4, (st, j, h))

    def gap_soon():
        time.sleep(0.6)
        tap.write_text(json.dumps({"requests": 3, "in_flight": False}))
    threading.Thread(target=gap_soon, daemon=True).start()
    st, j, _ = req(port, "POST", "/v1/chat/completions", body, one)
    check("the turn's step ends within the wait: One's call is answered in that gap", st == 200 and len(SEEN) == n0 + 1,
          (st, j))
    os.utime(tap, (time.time() - 3600, time.time() - 3600))      # a tap left by an EARLIER turn
    st, _, _ = req(port, "POST", "/v1/chat/completions", body, one)
    check("an earlier turn's tap is no gap", st == 503)
    tap.unlink()
    st, _, _ = req(port, "POST", "/v1/chat/completions", body, one)
    check("no tap (live view off): One waits for the turn to end", st == 503)
    TURN["on"] = False
    st, _, _ = req(port, "POST", "/v1/chat/completions", body, one)
    check("the turn ended: answered (a call made during the turn is answered after it)", st == 200)

    # ---- parity: an app a task built keeps today's behaviour during a turn
    app = root / "apps" / "story"
    app.mkdir(parents=True)
    (app / "index.html").write_text("<h1>x</h1>")
    arow = rt.register(root, str(app), "Story", ["text"], "task")
    acode = rt.app_token(root, arow["id"])
    R.sync()
    TURN["on"] = True
    st, _, _ = req(arow["port"], "POST", "/_turtle/v1/chat", {"prompt": "hi"},
                   {"Authorization": f"Bearer {acode}", "X-Turtle": "1"})
    check("parity: a built app's call during a turn is unchanged (not held for a gap)", st == 200, st)
    n0 = len(SEEN)
    st, j, _ = req(arow["port"], "POST", "/_turtle/v1/chat", {"prompt": "THINKLONG"},
                   {"Authorization": f"Bearer {acode}", "X-Turtle": "1"})
    check("parity: a built app gets the model's answer as it is (no second call)", st == 200 and len(SEEN) == n0 + 1,
          (st, len(SEEN) - n0))
    TURN["on"] = False

    # ---- a paid model is never offered to One (no silent cloud use)
    import one as onemod
    rt.text_backend = lambda _root: {**BE, "local": False, "engine": False}
    check("a paid model: nothing offered in the pairing", onemod.share_model(root) == {})
    rt.text_backend = lambda _root: dict(BE)
    offered = onemod.share_model(root)
    check("pairing offers One its own address, a NEW code, model name and context", offered.get("modelUrl") ==
          f"http://127.0.0.1:{port}" and len(offered.get("modelKey") or "") >= 20 and offered.get("modelKey") != code
          and offered.get("modelName") == "qwen-4b" and offered.get("contextTokens") == 16384, offered)
    check("the engine's own key is never offered", "engine-key-never-leaves" not in json.dumps(offered))
    st, _, _ = req(port, "POST", "/v1/chat/completions", body, one)
    check("a new pairing under way: the paired One keeps working with its code (T4 recheck Major 1)", st == 200, st)
    onemod._next_drop(root)
    st, _, _ = req(port, "POST", "/v1/chat/completions", body, one)
    check("that pairing fails: the paired One still works, the new code opens nothing", st == 200 and
          req(port, "POST", "/v1/chat/completions", body, {**one, "Authorization": f"Bearer {offered['modelKey']}"})[0]
          == 401, st)
    offered = onemod.share_model(root)
    rt.activate_outside(root, "one", offered["modelKey"])
    st_old, _, _ = req(port, "POST", "/v1/chat/completions", body, one)
    code = offered["modelKey"]
    one = {**one, "Authorization": f"Bearer {code}"}
    st_new, _, _ = req(port, "POST", "/v1/chat/completions", body, one)
    check("the new pairing accepted: the new code works, the old one stops", st_old == 401 and st_new == 200,
          (st_old, st_new))

    # ---- unpair closes it
    rt.remove_outside(root, "one")
    R.sync()
    time.sleep(0.3)
    try:
        st, _, _ = req(port, "POST", "/v1/chat/completions", body, one)
    except OSError:
        st = "closed"
    check("unpaired: One's port is closed and its code gone", st in ("closed", 401, 404) and
          rt.peek_token(root, "one-outside") is None, st)
    _row3, code3 = rt.register_outside(root, "one")
    check("a new pairing gets a new code", code3 != code)
    rt.activate_outside(root, "one", code3)
    _row4, code4 = rt.register_outside(root, "one")
    check("pairing again while paired: a new code too (review T4 m3)", code4 != code3)
    rt.remove_outside(root, "one")

    # ---- review T4 M3/m4: Turtle's own engine only; no paid model; no page review
    rt.text_backend = lambda _root: {**BE, "engine": False}       # an endpoint from the list a task can write
    check("an endpoint that is not Turtle's own engine is never offered", onemod.share_model(root) == {})
    rt.text_backend = lambda _root: dict(BE)
    rowx, _c = rt.register_outside(root, "one")
    rt.activate_outside(root, "one", _c)
    env_owner = {k: v for k, v in os.environ.items() if k != "ORGANISM_TURN"}
    DAILY = str(len("one hundred"))
    r = subprocess.run([str(KIT / "bin" / "organism"), "app", "allow", "one-outside", "paid", "--daily-tokens", DAILY],
                       env=env_owner, capture_output=True, text=True, timeout=60)
    check("organism app allow paid: refused for an outside program", r.returncode != 0 and "never a paid" in
          (r.stderr + r.stdout), r.stderr[-300:])
    import app_review
    try:
        app_review.find_app(root, "one-outside")
        check("organism app review: refused for an outside program", False)
    except SystemExit as e:
        check("organism app review: refused for an outside program", "outside" in str(e), e)
    rt.remove_outside(root, "one")

    print(f"\n{N - len(FAILS)}/{N} checks passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
