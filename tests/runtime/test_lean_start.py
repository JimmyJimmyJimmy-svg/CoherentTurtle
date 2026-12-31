#!/usr/bin/env python3
"""A start that fits small windows (owner 2026-12-21: a turtle on an 8K model "fails over and over because it runs out
of context"; 0.1.7 plan A1). Measured on 0.1.6.1 with the Qwen3.5-4B tokenizer: OpenCode's first request was 8,388
tokens before any work (its generic system prompt, the inlined charter, the task prompt, the tool descriptions), so
an 8K engine refused it and OpenCode compacted in a loop; and the edit/write tools were missing in every session.

  - open_config never lists patch or multiedit (OpenCode 1.19.6 maps them to the same "edit" permission as edit and
    write: switching them off removed edit and write), at every window
  - a window of 32K or less loads lib/pipes/opencode/lean.js; a larger one does not; the rule is the model's window,
    never the run mode (both run modes give the same config)
  - lean.js: OpenCode's main system prompt -> a short one + the <env> block + a pointer to the charter files; any
    other system text (compaction, title) unchanged; known tools get one- or two-line descriptions, others unchanged
  - prompt: a budget under 12,000 tokens gets the tiny prompt (task, folder, handoff, URGENT, answer size, budget,
    plan, main-result lines; other verbs as pointers); 16K keeps the lean prompt; the same in both run modes apart from
    the turtle's own closing lines
  - prompt and config read the same window: an endpoint set to 64K whose engine runs at 8K gets the tiny prompt AND
    lean.js (review 2026-12-21: they used to read different numbers)
  - plugin URLs are percent-encoded file URLs (a toolkit inside "Coherent Turtle.app" has a space in its path)
  - with the pinned OpenCode (when installed; set OPENCODE_BIN), the first request at 8K offers bash, read, write, edit,
    grep and glob, and its system prompt and tool descriptions are short (characters, as a stand-in for tokens); the
    same from a toolkit copy whose path has a space (a raw file:// URL with a space made OpenCode hang)

Hermetic apart from the optional real-OpenCode part (a stand-in model server on 127.0.0.1; no AI session).
  python3 tests/runtime/test_lean_start.py
"""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
W = Path(tempfile.mkdtemp(prefix="test-lean-start-")).resolve()
FAILS: list[str] = []
N = 0
SEEN: list[dict] = []


def check(name: str, cond: bool, detail="") -> None:
    global N
    N += 1
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f"\n       {str(detail)[:800]}"))
    if not cond:
        FAILS.append(name)


class Stand(http.server.BaseHTTPRequestHandler):
    """Records each chat request and answers 'done' (streamed or not)."""
    def log_message(self, *a):
        pass

    def do_GET(self):
        b = json.dumps({"data": [{"id": "m", "object": "model"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        SEEN.append(req)
        if req.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for d, fin in (({"role": "assistant", "content": "done"}, None), ({}, "stop")):
                c = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": "m",
                     "choices": [{"index": 0, "delta": d, "finish_reason": fin}]}
                if fin:
                    c["usage"] = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
                self.wfile.write(f"data: {json.dumps(c)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
        else:
            b = json.dumps({"id": "x", "object": "chat.completion", "created": 0, "model": "m",
                            "choices": [{"index": 0, "message": {"role": "assistant", "content": "done"},
                                         "finish_reason": "stop"}],
                            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)


def config(root: Path, env: dict, window: int, web: str = "1", kit: Path = KIT) -> dict:
    r = subprocess.run([sys.executable, "-B", str(kit / "lib" / "pipes" / "open_config.py"), "engine", "", str(root)],
                       capture_output=True, text=True, env={**env, "ORGANISM_CONTEXT_WINDOW": str(window),
                                                            "ORGANISM_WEB_SEARCH": web, "ORGANISM_WEB_FETCH": web})
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.splitlines()[1])


def prompt(root: Path, env: dict, window: int, task: Path) -> str:
    r = subprocess.run([sys.executable, "-B", str(KIT / "core" / "water" / "prompt.py"), "root", str(task),
                        "--pipe", "open"], capture_output=True, text=True, cwd=root,
                       env={**env, "ORGANISM_ROOT": str(root), "ORGANISM_CONTEXT_WINDOW": str(window)})
    assert r.returncode == 0, r.stderr
    return r.stdout


def node_hooks() -> None:
    """lean.js hook behaviour, run in Node (the plugin is an ES module)."""
    if not shutil.which("node"):
        print("  (node not found: lean.js hook checks skipped)")
        return
    sample = ("You are opencode, an interactive CLI tool ... (generic guidance, examples) ...\n"
              "Here is some useful information about the environment you are running in:\n<env>\n  Working directory: "
              "/w\n  Platform: darwin\n</env>\nInstructions from: /w/AGENTS.md\n# root charter\nlong charter text\n"
              "<!-- BEGIN rules -->rules<!-- END rules -->")
    js = f"""
import {{ OrganismLean }} from {json.dumps((KIT / 'lib' / 'pipes' / 'opencode' / 'lean.js').as_uri())}
const h = await OrganismLean()
const out = {{ system: [{json.dumps(sample)}, "Summarize the conversation so far."] }}
await h["experimental.chat.system.transform"]({{}}, out)
const tools = {{}}
for (const id of ["bash", "read", "write", "edit", "glob", "grep", "webfetch", "codesearch"]) {{
  const o = {{ description: "LONG ORIGINAL " + id, parameters: {{}} }}
  await h["tool.definition"]({{ toolID: id }}, o)
  tools[id] = o.description
}}
console.log(JSON.stringify({{ system: out.system, tools }}))
"""
    f = W / "hooks.mjs"
    f.write_text(js)
    r = subprocess.run(["node", str(f)], capture_output=True, text=True, timeout=60)
    try:
        o = json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:
        check("lean.js loads in Node", False, r.stdout + r.stderr)
        return
    s0 = o["system"][0]
    check("lean.js: OpenCode's generic prompt replaced", "You are opencode" not in s0 and "careful agent" in s0, s0)
    check("lean.js: the <env> block kept as is", "<env>\n  Working directory: /w\n  Platform: darwin\n</env>" in s0, s0)
    check("lean.js: the charter is a pointer to its file, not inlined", "/w/AGENTS.md" in s0 and "long charter text"
          not in s0 and "rules<!--" not in s0, s0)
    check("lean.js: other system text (compaction, title) unchanged",
          o["system"][1] == "Summarize the conversation so far.", o["system"])
    t = o["tools"]
    check("lean.js: bash/read/write/edit/glob/grep get short descriptions",
          all(not t[k].startswith("LONG ORIGINAL") and len(t[k]) < 260 for k in ("bash", "read", "write", "edit",
                                                                                   "glob", "grep")), t)
    check("lean.js: web tools (on only by the owner's switch) get short descriptions too",
          not t["webfetch"].startswith("LONG ORIGINAL"), t)
    check("lean.js: an unknown tool keeps its description", t["codesearch"] == "LONG ORIGINAL codesearch", t)


def real_opencode(root: Path, env: dict, port: int, kit: Path = KIT, label: str = "") -> None:
    oc = os.environ.get("OPENCODE_BIN") or shutil.which("opencode")
    if not oc:
        print("  (no OpenCode found: set OPENCODE_BIN to the pinned 1.19.6 binary to run the real-harness checks)")
        return
    cfg = config(root, env, 8192, web="0", kit=kit)
    for p in cfg["provider"].values():
        p["options"]["baseURL"] = f"http://127.0.0.1:{port}/v1"
        p["options"]["apiKey"] = "none"
    SEEN.clear()
    e = {**env, "OPENCODE_CONFIG_CONTENT": json.dumps(cfg), "OPENCODE_DISABLE_AUTOUPDATE": "1",
         "OPENCODE_DISABLE_MODELS_FETCH": "1", "OPENCODE_DISABLE_LSP_DOWNLOAD": "1", "ORGANISM_ROOT": str(root)}
    try:
        r = subprocess.run([oc, "run", "--format", "json", "--auto", "--title", "t", "-m", cfg["model"], "Say done."],
                           env=e, cwd=root, capture_output=True, text=True, timeout=180, start_new_session=True,
                           stdin=subprocess.DEVNULL)   # opencode run reads a piped stdin into the message
    except subprocess.TimeoutExpired:
        check(f"real OpenCode{label}: the session starts (no hang)", False, "timed out after 180 s")
        return
    first = next((q for q in SEEN if q.get("tools")), None)
    if first is None:
        check(f"real OpenCode{label}: a session request reached the stand-in", False, r.stdout[-600:] + r.stderr[-600:])
        return
    names = sorted(t["function"]["name"] for t in first["tools"])
    check(f"real OpenCode at 8K{label}: bash, edit, glob, grep, read, write offered (edit and write back)",
          names == ["bash", "edit", "glob", "grep", "read", "write"], names)
    sysmsg = next((m["content"] for m in first["messages"] if m["role"] == "system"), "")
    sysmsg = sysmsg if isinstance(sysmsg, str) else json.dumps(sysmsg)
    check(f"real OpenCode at 8K{label}: the system prompt is short (< 2,500 characters; 0.1.6.1: ~19,000)",
          len(sysmsg) < 2500 and "You are opencode" not in sysmsg, len(sysmsg))
    desc = sum(len(t["function"]["description"]) for t in first["tools"])
    check(f"real OpenCode at 8K{label}: all tool descriptions together < 1,500 characters (0.1.6.1: ~8,900)", desc < 1500,
          desc)


def main() -> int:
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Stand)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ORGANISM_", "WATERING_", "TURTLE_", "OPEN_PIPE"))}
    env.update({"HOME": str(W / "home"), "SEEDLING_DATA_HOME": str(W / "data"), "XDG_STATE_HOME": str(W / "state"),
                "ORGANISM_MACHINE_DIR": str(W / "state" / "m")})
    (W / "home").mkdir()
    root = W / "org"
    assert subprocess.run([*organism_cmd.organism(KIT), "init", str(root)], env=env,
                          capture_output=True).returncode == 0
    # the engine endpoint is down (port 1): the window is the one set by hand, as on a Mac before the engine starts
    (root / ".organism" / "open_endpoints.json").write_text(json.dumps({"default": "engine", "endpoints": {
        "engine": {"base_url": "http://127.0.0.1:1/v1", "model": "m", "context": 8192, "output": 8192}}}))
    task = root / "task.txt"
    task.write_text("Fix the two bugs in /tmp/x/ledger.py so its tests pass.")

    print("OpenCode config")
    for w in (8192, 16384, 32768, 65536, 131072):
        cfg = config(root, env, w)
        plug = [Path(p).name for p in cfg.get("plugin", [])]
        lean = "lean.js" in plug
        check(f"{w}: patch and multiedit never listed (edit and write stay on)",
              "patch" not in cfg["tools"] and "multiedit" not in cfg["tools"] and cfg["tools"].get("edit") is not False
              and cfg["tools"].get("write") is not False, cfg["tools"])
        check(f"{w}: lean start {'on' if w <= 32768 else 'off'} (32K or less)", lean == (w <= 32768), plug)
        check(f"{w}: urgent.js still first", plug[:1] == ["urgent.js"], plug)
    from urllib.parse import unquote, urlparse
    urls = config(root, env, 8192)["plugin"]
    check("plugin URLs: file URLs with no raw space, each pointing at its file",
          all(u.startswith("file://") and " " not in u and Path(unquote(urlparse(u).path)).is_file() for u in urls),
          urls)
    on, off = config(root, env, 8192, "1")["tools"], config(root, env, 8192, "0")["tools"]
    check("8K: the owner's web switch is honoured (lean start never turns web tools on or off)",
          on.get("webfetch") is True and on.get("websearch") is True and off.get("webfetch") is False
          and off.get("websearch") is False, (on, off))
    lp = KIT / "lib" / "pipes" / "opencode" / "lean.js"
    check("lean.js exists next to urgent.js", lp.is_file())
    # A local engine sends headers only when it starts writing: OpenCode must not drop a call whose prompt takes more
    # than 5 minutes to read (measured 2026-12-28: ProviderHeaderTimeoutError every 300 s, the turn never answered)
    opts = next(iter(config(root, env, 8192)["provider"].values()))["options"]
    check("local engine: OpenCode waits for the first answer (headerTimeout off)", opts.get("headerTimeout") is False,
          opts)
    eps = root / ".organism" / "open_endpoints.json"
    keep = eps.read_text()
    eps.write_text(json.dumps({"default": "engine", "endpoints": {"engine": {
        "base_url": "https://models.example.com/v1", "model": "m", "context": 8192, "output": 8192}}}))
    try:
        copts = next(iter(config(root, env, 8192)["provider"].values()))["options"]
    finally:
        eps.write_text(keep)
    check("cloud endpoint: OpenCode's own header timeout kept", "headerTimeout" not in copts, copts)
    eps.write_text(json.dumps({"default": "engine", "endpoints": {"engine": {
        "base_url": "http://localhost:1@models.example.com/v1", "model": "m", "context": 8192, "output": 8192}}}))
    try:
        uopts = next(iter(config(root, env, 8192)["provider"].values()))["options"]
    finally:
        eps.write_text(keep)
    check("a remote host behind 'localhost:1@' is not local (header timeout kept)", "headerTimeout" not in uopts, uopts)

    print("same config in both run modes (keyed on the window)")
    a = config(root, env, 8192)
    subprocess.run([*organism_cmd.organism(KIT), "turtle", "on", "--local"], env=env, cwd=root, capture_output=True)
    b = config(root, env, 8192)
    check("turtle mode and organism mode: identical OpenCode config at 8K", a == b,
          json.dumps(a)[:300] + " vs " + json.dumps(b)[:300])

    print("prompt")
    pt = prompt(root, env, 8192, task)
    subprocess.run([*organism_cmd.organism(KIT), "turtle", "off"], env=env, cwd=root, capture_output=True)
    po = prompt(root, env, 8192, task)
    for name, p in (("turtle", pt), ("organism", po)):
        check(f"8K tiny prompt ({name} mode): task, folder, handoff, URGENT, budget, plan and main-result lines",
              all(x in p for x in ("ledger.py", "your folder:", "HANDOFF.md", "URGENT", "CONTEXT BUDGET",
                                   "## Plan", "Main result:")), p)
        check(f"8K tiny prompt ({name} mode): other verbs are pointers, not full command lines",
              "organism wall write --from" not in p and "organism wall --help" in p, p)
    strip = lambda p: p.split("\nYou are the only session running")[0]
    check("8K: same prompt in both run modes apart from the turtle's closing lines", strip(pt) == strip(po),
          [x for x in pt.splitlines() if x not in po.splitlines()][:5])
    check("8K tiny prompt is much shorter than 0.1.6.1's lean prompt (< 4,000 characters; was ~5,700)",
          len(po) < 4000, len(po))
    p16 = prompt(root, env, 16384, task)
    check("16K keeps the lean prompt (full command lines)", "organism wall write --from" in p16, p16[:300])

    print("prompt and config read the same window (endpoint says 64K, the engine holds 8K)")
    epf = root / ".organism" / "open_endpoints.json"
    ep0 = epf.read_text()
    ep = json.loads(ep0)
    ep["endpoints"]["engine"]["context"] = 65536
    epf.write_text(json.dumps(ep))
    pm = prompt(root, env, 8192, task)
    cm = config(root, env, 8192)
    check("mismatch: tiny prompt (the 8K window, not the endpoint's 64K setting)",
          "organism wall --help" in pm and "organism wall write --from" not in pm, pm[:400])
    check("mismatch: lean.js loaded for the same window", any(u.endswith("lean.js") for u in cm["plugin"]),
          cm["plugin"])
    epf.write_text(ep0)

    print("lean.js hooks (Node)")
    node_hooks()
    print("real OpenCode (optional)")
    real_opencode(root, env, port)
    spaced = W / "Coherent Turtle.app" / "toolkit"          # the Mac app's layout: a space in the toolkit's path
    shutil.copytree(KIT, spaced, symlinks=True, ignore=shutil.ignore_patterns(".git", ".engines", ".tools", "mac",
                                                                              "__pycache__", "node_modules"))
    real_opencode(root, env, port, kit=spaced, label=" (toolkit path with a space)")
    print(f"\n{N - len(FAILS)}/{N} passed" + (f"; FAILED: {FAILS}" if FAILS else ""))
    shutil.rmtree(W, ignore_errors=True) if not FAILS else None
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
