#!/usr/bin/env python3
"""A model loaded in LM Studio (GGUF or MLX) is used through LM Studio's own server: listed by `organism model found`,
chosen with `organism model use lmstudio[:<id>]`, never started, stopped or replaced by Turtle. Hermetic: a stand-in
server with the answers LM Studio documents (https://lmstudio.ai/docs/developer/rest/list), temp HOME.
python3 tests/runtime/test_lmstudio_server.py
"""
import http.server
import json
import os
import shutil
import sys
import threading
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "tests" / "runtime"))
import test_engine_fit2 as TE  # noqa: E402

N, FAILS = 0, []
MLX, GGUF = "qwen4-35b-a3b-mlx", "google/gemma-4-26b-a4b"
S = {"loaded": {}, "status": 200, "asked": [], "auth": [], "odd": False}      # what the stand-in LM Studio has loaded: {id: context}


def check(name, cond, detail=""):
    global N
    N += 1
    print(("  ok   " if cond else "  FAIL ") + name + ("" if cond else f"  [{str(detail)[:400]}]"))
    if not cond:
        FAILS.append(name)


class LMStudio(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, j):
        b = json.dumps(j).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        S["auth"].append(self.headers.get("Authorization"))
        if S["status"] != 200:
            return self.send(S["status"], {"error": {"message": "invalid token"}})
        on = S["loaded"]
        if self.path == "/api/v1/models" and S["odd"]:
            return self.send(200, {"models": ["x", None]})
        if self.path == "/api/v1/models":
            rows = [{"type": "llm", "key": k, "format": f, "max_context_length": 262144, "loaded_instances":
                     [{"id": k, "config": {"context_length": on[k]}}] if k in on else []}
                    for k, f in ((MLX, "mlx"), (GGUF, "gguf"))]
            rows.append({"type": "embedding", "key": "nomic", "format": "gguf", "max_context_length": 2048,
                         "loaded_instances": [{"id": "nomic", "config": {"context_length": 2048}}]})
            return self.send(200, {"models": rows})
        if self.path == "/api/v0/models":
            return self.send(200, {"data": [{"id": k, "state": "loaded", "loaded_context_length": c}
                                            for k, c in on.items()]})
        if self.path == "/v1/models":
            return self.send(200, {"object": "list", "data": [{"id": k} for k in (MLX, GGUF)]})
        self.send(404, {"error": "unexpected endpoint"})

    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        S["asked"].append(b.get("model"))
        if S["status"] != 200:
            return self.send(S["status"], {"error": {"message": "invalid token"}})
        self.send(200, {"choices": [{"message": {"role": "assistant", "content": "OK"}}]})


def serve(port=0):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), LMStudio)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def main() -> int:
    TE.setup()
    W, H, org = TE.W, TE.W / "home", TE.W / "org"
    os.environ.update({k: v for k, v in TE.env().items()
                       if k.startswith(("SEEDLING_", "XDG_", "ORGANISM_MACHINE")) or k == "HOME"})
    os.environ["ORGANISM_ROOT"] = str(org)
    sys.path[:0] = [str(KIT / "core" / "model"), str(KIT / "core" / "turtle"), str(KIT / "lib"),
                    str(KIT / "core" / "registry"), str(KIT / "core" / "pillars")]
    import model as M
    import turtle as T
    import context_budget
    srv = serve()
    port = srv.server_address[1]
    base = f"http://127.0.0.1:{port}/v1"
    try:
        check("no ~/.lmstudio: no server is looked for", M.lmstudio_models() == (0, []))
        conf = H / ".lmstudio" / ".internal" / "http-server-config.json"
        conf.parent.mkdir(parents=True)
        conf.write_text(json.dumps({"port": port}))

        # ---- nothing usable: a plain reason, nothing written
        r = TE.run("use", "lmstudio")
        check("no model loaded: says so", r.returncode != 0 and "no language model is loaded" in r.stderr, r.stderr)
        S["loaded"] = {GGUF: 4096, MLX: 65536}
        S["status"] = 401
        r = TE.run("use", "lmstudio")
        check("a server that wants a token: says so", r.returncode != 0 and "API token" in r.stderr, r.stderr)
        S["status"] = 404
        r = TE.run("use", "lmstudio")
        check("an older LM Studio: names the version needed", r.returncode != 0 and "0.4.0" in r.stderr, r.stderr)
        S["status"] = 200
        r = TE.run("use", "lmstudio:other")
        check("a model that is not loaded: named", r.returncode != 0 and "other is not loaded" in r.stderr, r.stderr)
        check("no choice was written by any of them", M.choice(org) is None, M.choice(org))

        S["odd"] = True
        r = TE.run("found", "--json")
        check("another program's odd answer on that port: nothing listed, no crash", (r.returncode, r.stdout.strip())
              == (0, "[]"), (r.stdout, r.stderr))
        S["odd"] = False

        # ---- listed
        rows = {x.get("use_id"): x for x in json.loads(TE.run("found", "--json").stdout or "[]")}
        mlx, gguf = rows.get("lmstudio:" + MLX) or {}, rows.get("lmstudio:" + GGUF) or {}
        check("found lists both loaded models, MLX too, and no embedding model",
              mlx.get("runs_here") is True and mlx.get("format") == "server" and gguf and len(rows) == 2, rows)
        check("a context too small for a turn is noted", "4096" in gguf.get("note", "") and mlx.get("note") == "", rows)

        # ---- used
        r = TE.run("use", "lmstudio")
        ids = [x["id"] for x in json.loads(TE.run("roster", "--json").stdout or "{}")["models"]]
        check("plain 'use lmstudio' takes the first loaded model and the roster holds its full id",
              r.returncode == 0 and M.choice(org)["model"] in ids and "lmstudio" not in ids, (r.stderr, ids))
        check("use does not say the turtle starts it", "starts it before" not in r.stdout, r.stdout)
        r = TE.run("use", "lmstudio:" + MLX)
        ch = M.choice(org) or {}
        ep = json.loads((org / ".organism" / "open_endpoints.json").read_text())["endpoints"]["engine"]
        check("use: the MLX model at LM Studio's address with the context it is loaded with",
              r.returncode == 0 and ch.get("engine") == "lmstudio" and ch.get("api_model") == MLX
              and (ep["base_url"], ep["model"], ep["context"], ep["key_env"]) == (base, MLX, 65536, None), (r.stderr, ep))
        S["asked"].clear()
        r = TE.run("ready", "--json")
        check("ready: a real completion from the chosen model", json.loads(r.stdout or "{}").get("ready") is True
              and S["asked"] == [MLX], (r.stdout, r.stderr, S["asked"]))
        cfg = dict(T.cfg_of(org), model_start_timeout=10)
        check("the turtle uses it without a start command", T.ensure_model(org, "open:engine", T.env_values(org), cfg) is None)
        w = context_budget.window(org, "open:engine")
        check("the session's context is the chosen model's, not the first one loaded", w["tokens"] == 65536, w)
        st = json.loads(TE.run("status", "--json").stdout or "{}")
        check("status names LM Studio", (st.get("engine"), st.get("state")) == ("lmstudio", "answering"), st)
        lst = [x for x in json.loads(TE.run("list", "--json").stdout or "[]") if x["in_use"]]
        check("list shows it in use", [x["name"] for x in lst] == [MLX], lst)
        rost = json.loads(TE.run("roster", "--json").stdout or "{}")["models"]
        check("the roster does not call it missing", rost and rost[0]["present"] is True, rost)

        # ---- follows LM Studio
        S["loaded"][MLX] = 32768
        TE.run("ready")
        check("reloaded with another context: followed", (M.choice(org) or {}).get("context") == 32768, M.choice(org))
        del S["loaded"][MLX]
        S["asked"].clear()
        TE.run("ready")
        check("unloaded there: still asked for by name (LM Studio loads it on request), no other model is used",
              S["asked"] == [MLX] and (M.choice(org) or {}).get("api_model") == MLX, S["asked"])

        # ---- never Turtle's
        TE.run("stop")
        check("organism model stop leaves LM Studio's server alone", M.model_probe.models(base)[0] == 200)
        srv.shutdown()
        srv.server_close()
        why = T.ensure_model(org, "open:engine", T.env_values(org), cfg) or ""
        check("server off: the reason names LM Studio, not a start command",
              "LM Studio" in why and "model_start" not in why, why)
        check("server off: recorded for the app with a fix", (M.engine_problem(org) or {}).get("engine") == "lmstudio"
              and M.engine_problem(org)["fix"] == "choose_model", M.engine_problem(org))
        q = TE.gguf(W / "q.gguf", 4 * TE.MB, {"general.architecture": "llama", "llama.block_count": 1})
        TE.run("import", str(q), "--name", "own")
        r = TE.run("use", "own")
        check("back to Turtle's own engine: LM Studio's port is not taken over",
              r.returncode == 0 and (M.choice(org) or {}).get("engine") == "llama.cpp"
              and M.choice(org)["port"] != port, (r.stdout, r.stderr, M.choice(org)))
        check("no key was ever sent to LM Studio", set(S["auth"]) == {None}, set(S["auth"]))
    finally:
        srv.server_close()
        shutil.rmtree(W, ignore_errors=True)
    print(f"{N - len(FAILS)}/{N} passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
