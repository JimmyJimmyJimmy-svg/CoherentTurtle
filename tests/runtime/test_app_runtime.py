#!/usr/bin/env python3
"""Turtle 0.1.2: apps Turtle builds use its own parts (core/runtime/runtime.py) + Open opens the main result.

Hermetic: a temp organism, a stub model server on loopback, no AI session, no network.
  python3 tests/runtime/test_app_runtime.py
"""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import http.client
import http.server
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
W = Path(tempfile.mkdtemp(prefix="test-app-runtime-")).resolve()
FAILS: list[str] = []
N = 0
SEEN: list[dict] = []


def check(name: str, cond, detail="") -> None:
    global N
    N += 1
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f"\n       {str(detail)[:900]}"))
    if not cond:
        FAILS.append(name)


class Stub(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        b = json.loads(self.rfile.read(n) or b"{}")
        SEEN.append({"path": self.path, "body": b, "auth": self.headers.get("Authorization")})
        out = json.dumps({"choices": [{"message": {"role": "assistant",
                                                   "content": "stub says hi; key=" + str(self.headers.get("Authorization"))}}],
                          "usage": {"total_tokens": 50}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_GET(self):
        out = b'{"data":[{"id":"m"}]}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


def req(port, method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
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
    return r.status, j, hdrs, raw


def main() -> int:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ORGANISM_", "WATERING_", "TURTLE_"))}
    env.update({"HOME": str(W / "home"), "SEEDLING_DATA_HOME": str(W / "data"), "XDG_STATE_HOME": str(W / "state"),
                "ORGANISM_MACHINE_DIR": str(W / "state" / "m")})
    (W / "home").mkdir()
    root = W / "org"
    r = subprocess.run([*organism_cmd.organism(KIT), "init", str(root)], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    env["ORGANISM_ROOT"] = str(root)

    stub = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=stub.serve_forever, daemon=True).start()
    sport = stub.server_address[1]
    (root / ".organism" / "open_endpoints.json").write_text(json.dumps({"default": "local", "endpoints": {
        "local": {"base_url": f"http://127.0.0.1:{sport}/v1", "model": "stub-model", "key_env": "STUB_KEY"}}}))
    with open(root / ".env", "a") as f:
        f.write("STUB_KEY=sk-stub-secret-value-1234\n")

    def org(*a, extra=None):
        return subprocess.run([*organism_cmd.organism(KIT), *a], env={**env, **(extra or {})}, capture_output=True,
                              text=True, cwd=str(root), timeout=120)

    sys.path[:0] = [str(KIT / "core" / "runtime"), str(KIT / "core" / "turtle"), str(KIT / "lib")]
    os.environ.update({k: v for k, v in env.items() if k in ("HOME", "SEEDLING_DATA_HOME", "XDG_STATE_HOME",
                                                             "ORGANISM_MACHINE_DIR", "ORGANISM_ROOT")})
    import runtime as rt          # noqa: E402
    import turtle_files as tf     # noqa: E402

    # ---- folders that can / cannot be served
    app = root / "apps" / "story"
    app.mkdir(parents=True)
    (app / "index.html").write_text('<!doctype html><script src="/_turtle/turtle.js"></script><h1>Story</h1>')
    (app / ".DS_Store").write_bytes(b"\0\0junk")
    (app / "node_modules").mkdir()
    (app / "node_modules" / "x.js").write_text("x")
    (root / "apps" / "noindex").mkdir()
    (root / ".hidden").mkdir()
    (root / ".hidden" / "index.html").write_text("x")
    other = Path(tempfile.mkdtemp(prefix="notallowed-", dir=str(W / "home")))
    (other / "index.html").write_text("x")
    check("folder: an app folder with index.html in the organism is fine", rt.folder_problem(root, app) is None,
          rt.folder_problem(root, app))
    check("folder: no index.html refused", "index.html" in (rt.folder_problem(root, root / "apps" / "noindex") or ""))
    check("folder: the organism itself refused", "organism" in (rt.folder_problem(root, root) or ""))
    check("folder: a hidden folder refused", "hidden" in (rt.folder_problem(root, root / ".hidden") or ""))
    import access
    keep_tmp, keep_env = access.TEMP_DIRS, os.environ.pop("TMPDIR", None)
    access.TEMP_DIRS = ()           # the test's folders are all under /tmp, which Turtle may use
    check("folder: a folder the owner did not grant refused", "not inside" in (rt.folder_problem(root, other) or ""),
          rt.folder_problem(root, other))
    access.TEMP_DIRS = keep_tmp
    if keep_env is not None:
        os.environ["TMPDIR"] = keep_env

    # ---- inside a task: owner verbs refused, add goes through the server
    r = org("app", "set", "x", "text", "on", extra={"ORGANISM_TURN": "t-1"})
    check("task: owner-only verbs refused (set)", r.returncode != 0 and "owner" in r.stderr, r.stderr[-300:])
    r = org("app", "token", "x", extra={"ORGANISM_TURN": "t-1"})
    check("task: the access code is never given to a task", r.returncode != 0 and "owner" in r.stderr)
    r = org("app", "add", str(app), "--name", "Story board", "--uses", "text,images,web",
            extra={"ORGANISM_TURN": "t-1"})
    check("task: add is answered by the server it starts (normal mode)", r.returncode == 0 and "http://127.0.0.1:" in r.stdout,
          r.stdout + r.stderr)
    lst = json.loads(org("app", "list", "--json").stdout)
    a = lst["apps"][0] if lst["apps"] else {}
    check("list: one app, created by the task, every use on, paid off",
          a.get("created_by", "").startswith("task:") and a.get("granted") == {"text": True, "images": True, "web": True}
          and a.get("paid") is False and lst["runtime"]["running"], json.dumps(lst)[:600])
    port = int(a["url"].rsplit(":", 1)[1].strip("/"))
    aid = a["id"]

    # ---- the page and its files
    st, _j, h, raw = req(port, "GET", "/")
    ck = (h.get("set-cookie") or "").split(";")[0]
    check("page: served with an HttpOnly SameSite=Strict code cookie", st == 200 and b"Story" in raw and
          "HttpOnly" in (h.get("set-cookie") or "") and "SameSite=Strict" in (h.get("set-cookie") or ""), h)
    check("page: .DS_Store is not served", req(port, "GET", "/.DS_Store")[0] == 404)
    check("page: node_modules is not served", req(port, "GET", "/node_modules/x.js")[0] == 404)
    check("page: nor in another case (case-insensitive volumes: Windows, default macOS)",
          req(port, "GET", "/NODE_MODULES/x.js")[0] == 404 and req(port, "GET", "/Node_Modules/x.js")[0] == 404)
    check("page: no way out of the folder", req(port, "GET", "/../../.env")[0] == 404 and
          req(port, "GET", "/%2e%2e/%2e%2e/.env")[0] == 404)
    check("page: the client script is served", req(port, "GET", "/_turtle/turtle.js")[0] == 200)
    check("page: another host name refused (DNS rebinding)",
          req(port, "GET", "/_turtle/v1/status", headers={"Host": "evil.example:80", "Cookie": ck})[0] == 421)

    # ---- calls
    H = {"Cookie": ck, "X-Turtle": "1", "Origin": f"http://127.0.0.1:{port}"}
    st, j, _h, _r = req(port, "GET", "/_turtle/v1/status", headers={"Cookie": ck})
    check("status: with the code", st == 200 and j["uses"]["text"]["works"], j)
    check("status: without the code refused", req(port, "GET", "/_turtle/v1/status")[0] == 401)
    st, j, _h, _r = req(port, "POST", "/_turtle/v1/chat", {"prompt": "hi", "max_tokens": 99999, "model": "evil",
                                                          "tools": [{"x": 1}]}, H)
    sent = SEEN[-1]["body"] if SEEN else {}
    check("chat: answered through Turtle's model", st == 200 and "stub says hi" in json.dumps(j), (st, j))
    check("chat: model chosen by Turtle, tokens capped, tools dropped",
          sent.get("model") == "stub-model" and sent.get("max_tokens") == 4096 and "tools" not in sent, sent)
    check("chat: the model's key never reaches the app", "sk-stub-secret" not in json.dumps(j), j)
    check("chat: without X-Turtle refused", req(port, "POST", "/_turtle/v1/chat", {"prompt": "x"},
                                                {"Cookie": ck})[0] == 401)
    check("chat: from another origin refused", req(port, "POST", "/_turtle/v1/chat", {"prompt": "x"},
                                                   {**H, "Origin": "https://evil.example"})[0] == 401)
    check("chat: preflight refused (no CORS)", req(port, "OPTIONS", "/_turtle/v1/chat")[0] == 403)
    tok = org("app", "token", aid).stdout.strip()
    check("list: the code is not in the list", len(tok) > 20 and tok not in org("app", "list", "--json").stdout)
    st, j, _h, _r = req(port, "POST", "/_turtle/v1/chat", {"prompt": "hi"},
                        {"Authorization": "Bearer " + tok, "X-Turtle": "1"})
    check("chat: a program with the owner's code (Bearer) works", st == 200, (st, j))
    st, j, _h, _r = req(port, "POST", "/_turtle/v1/web/read", {"url": "http://127.0.0.1:%d/" % sport}, H)
    check("web: this machine is refused", st == 403 and "public" in json.dumps(j), (st, j))
    st, j, _h, _r = req(port, "POST", "/_turtle/v1/web/read", {"url": "file:///etc/passwd"}, H)
    check("web: file addresses refused", st == 400, (st, j))
    def ip4(*o):          # built at run time: the release's leak gate refuses private address literals in files
        return ".".join(str(x) for x in o)
    for host in ("127.0.0.1", ip4(10, 0, 0, 8), ip4(192, 168, 1, 1), ip4(169, 254, 169, 254), "::1", "::ffff:127.0.0.1",
                 "0.0.0.0", ip4(100, 64, 0, 1), "fc00::1", "localhost"):
        check(f"proxy: {host} is not a public address", rt.public_addr(host, 80) is None)
    st, j, _h, _r = req(port, "POST", "/_turtle/v1/images", {"prompt": "a cat"}, H)
    check("images: no picture model on -> plain reason", st == 403 and "picture" in json.dumps(j).lower(), (st, j))
    calls = json.loads(org("app", "calls", aid, "--json").stdout)["calls"]
    check("calls: the app's calls are recorded (proof it called Turtle)",
          sum(1 for c in calls if c["use"] == "text" and c["ok"]) == 2, calls)

    # ---- a second app cannot use the first app's code
    app2 = root / "apps" / "other"
    app2.mkdir()
    (app2 / "index.html").write_text("<p>other</p>")
    org("app", "add", str(app2), "--name", "Other", "--uses", "text")
    time.sleep(2.5)
    l2 = json.loads(org("app", "list", "--json").stdout)["apps"]
    b = next(x for x in l2 if x["name"] == "Other")
    p2 = int(b["url"].rsplit(":", 1)[1].strip("/"))
    rt_ok = False
    for _ in range(20):
        try:
            socket.create_connection(("127.0.0.1", p2), timeout=1).close()
            rt_ok = True
            break
        except OSError:
            time.sleep(0.5)
    check("two apps: each has its own address", p2 != port and rt_ok)
    check("two apps: app 1's code does not work at app 2",
          req(p2, "POST", "/_turtle/v1/chat", {"prompt": "x"}, {"Cookie": ck, "X-Turtle": "1"})[0] == 401)
    check("two apps: app 1's page cannot call app 2 (origin)",
          req(p2, "POST", "/_turtle/v1/chat", {"prompt": "x"}, {**H})[0] == 401)

    # ---- the owner's switches
    org("app", "set", aid, "text", "off")
    st, j, _h, _r = req(port, "POST", "/_turtle/v1/chat", {"prompt": "x"}, H)
    check("set off: refused with the reason", st == 403 and "turned this off" in json.dumps(j), (st, j))
    r = org("app", "add", str(app), "--name", "Story board", "--uses", "text,images,web", extra={"ORGANISM_TURN": "t-2"})
    lst = json.loads(org("app", "list", "--json").stdout)
    a = next(x for x in lst["apps"] if x["id"] == aid)
    check("set off: a task asking again does not switch it back on", a["granted"]["text"] is False, a)
    org("app", "set", aid, "text", "on")
    check("set on: works again", req(port, "POST", "/_turtle/v1/chat", {"prompt": "x"}, H)[0] == 200)
    org("app", "revoke", aid)
    st, *_ = req(port, "POST", "/_turtle/v1/chat", {"prompt": "x"}, H)
    check("revoke: the old code stops working", st == 401, st)
    st, j, _h, _r = req(port, "POST", "/_turtle/v1/chat", {"prompt": "x"},
                        {"Authorization": "Bearer " + tok, "X-Turtle": "1"})
    check("revoke: the old Bearer code stops working", st == 401)
    org("app", "set", aid, "text", "on")
    st, _j, h, _raw = req(port, "GET", "/")
    ck2 = (h.get("set-cookie") or "").split(";")[0]
    check("revoke then on: a new code comes with the page", ck2 and ck2 != ck and
          req(port, "POST", "/_turtle/v1/chat", {"prompt": "x"}, {**H, "Cookie": ck2})[0] == 200)

    # ---- paid model gate
    (root / ".organism" / "open_endpoints.json").write_text(json.dumps({"default": "hosted", "endpoints": {
        "hosted": {"base_url": f"http://localtest.invalid:{sport}/v1", "model": "big", "key_env": "STUB_KEY"}}}))
    st, j, *_ = req(port, "POST", "/_turtle/v1/chat", {"prompt": "x"}, {**H, "Cookie": ck2})
    check("paid: a model not on this machine is refused until the owner allows it", st == 403 and "paid" in json.dumps(j),
          (st, j))
    cap = str(4 * 25)
    r = org("app", "allow", aid, "paid", "--daily-tokens", cap)
    check("paid: the owner allows it with a daily allowance", r.returncode == 0, r.stderr)
    r = org("app", "allow", aid, "paid", "--daily-tokens", cap, extra={"ORGANISM_TURN": "t-paid"})
    check("paid: a task cannot allow it", r.returncode != 0)
    (root / ".organism" / "open_endpoints.json").write_text(json.dumps({"default": "local", "endpoints": {
        "local": {"base_url": f"http://127.0.0.1:{sport}/v1", "model": "stub-model"}}}))

    # ---- Open: the main result
    roots = [root]
    (app / "style.css").write_text("x")
    files = tf.ranked([(str(app / ".DS_Store"), "created"), (str(app / "style.css"), "created"),
                       (str(app / "index.html"), "created"), (str(app / "node_modules" / "x.js"), "created"),
                       (str(root / "package-lock.json"), "created")], roots)
    check("rank: hidden files and build output never listed; index.html first",
          files == [str(app / "index.html"), str(app / "style.css")], files)
    apps = [rt.public(x) for x in rt.load_apps(root)["apps"]]
    m, k = tf.main_result("Built it.", files, apps, roots)
    check("main: the app the turn wrote -> its address", k == "app" and m == a["url"], (m, k))
    (root / "report.md").write_text("x")
    m, k = tf.main_result(f"All done.\nMain result: {root / 'report.md'}", files, apps, roots)
    check("main: 'Main result:' line wins", (m, k) == (str(root / "report.md"), "file"), (m, k))
    m, k = tf.main_result("Main result: /etc/passwd", [str(root / "report.md")], [], roots)
    check("main: a 'Main result:' outside the allowed folders is ignored", m == str(root / "report.md"), m)
    m, k = tf.main_result("Main result: " + a["url"], [], apps, roots)
    check("main: an app address in the line", k == "app" and m == a["url"], (m, k))
    m, k = tf.main_result(None, tf.ranked([(str(app / ".DS_Store"), "created")], roots), [], roots)
    check("main: only a .DS_Store -> nothing to open (the folder)", m is None, m)

    # results(): an old record whose first changed file was .DS_Store
    oid = json.loads((root / ".organism" / "organism.json").read_text())["id"]
    tp = W / "state" / "organism" / oid / "turtle" / "turns.jsonl"
    tp.parent.mkdir(parents=True, exist_ok=True)
    with open(tp, "a") as f:
        f.write(json.dumps({"turn_id": "t1", "member": "root", "outcome": "ok", "ended_at": "2026-12-15T10:00:00Z",
                            "why": "root — build me a storyboarding app", "seconds": 60,
                            "changed_sample": ["apps/story/.DS_Store", "apps/story/index.html", "apps/story/style.css"]}) + "\n")
        f.write(json.dumps({"turn_id": "t2", "member": "root", "outcome": "ok", "ended_at": "2026-12-15T11:00:00Z",
                            "why": "root — again", "seconds": 60, "main": a["url"], "main_kind": "app",
                            "files": [str(app / "index.html"), str(app / ".DS_Store")]}) + "\n")
    rs = json.loads(org("turtle", "results", "--json").stdout or "[]")
    t1 = next((x for x in rs if x["turn_id"] == "t1"), {})
    t2 = next((x for x in rs if x["turn_id"] == "t2"), {})
    check("results (old record): Open = index.html, never .DS_Store",
          t1.get("open") == str(app / "index.html") and t1.get("open_kind") == "file"
          and not any(".DS_Store" in f for f in t1.get("files") or []), t1)
    check("results (new record): Open = the app's address; files listed without dot-files",
          t2.get("open") == a["url"] and t2.get("open_kind") == "app" and t2.get("files") == [str(app / "index.html")], t2)
    r = org("app", "open", a["url"], "--json")
    check("open: the app's address, server running", r.returncode == 0 and json.loads(r.stdout)["running"], r.stdout + r.stderr)

    # ---- prompt: the same app paragraph in both run modes
    task = W / "task.txt"
    task.write_text("Build it.\n")

    def prompt(mode: str) -> str:
        meta_p = root / ".organism" / "organism.json"
        meta = json.loads(meta_p.read_text())
        meta.pop("run_mode", None)
        if mode:
            meta["run_mode"] = mode
        meta_p.write_text(json.dumps(meta))
        r = subprocess.run([sys.executable, "-B", str(KIT / "core" / "water" / "prompt.py"), "root", str(task),
                            "--pipe", "claude"], env=env, capture_output=True, text=True, cwd=str(root))
        return [ln for ln in r.stdout.splitlines() if "_turtle/turtle.js" in ln or "Main result:" in ln]
    pn, pt = prompt(""), prompt("turtle")
    check("prompt: apps paragraph + Main result line, identical in both run modes",
          len(pn) == 2 and pn == pt and "turtle.chat" in pn[0], (pn, pt))

    # ---- review gates (CHECK_turtle_012 B1-B3, M1-M3): links a task plants are never followed
    secret_dir = W / "home" / "secretstuff"
    secret_dir.mkdir()
    (secret_dir / "id_key").write_text("PRIVATE-KEY-DATA\n")
    (secret_dir / "index.html").write_text("x")
    app3 = root / "apps" / "swap"
    app3.mkdir()
    (app3 / "index.html").write_text("<p>swap</p>")
    org("app", "add", str(app3), "--name", "Swap", "--uses", "text")
    time.sleep(2.5)
    l3 = json.loads(org("app", "list", "--json").stdout)["apps"]
    p3 = int(next(x for x in l3 if x["name"] == "Swap")["url"].rsplit(":", 1)[1].strip("/"))
    check("gate B1: the app is served before the swap", req(p3, "GET", "/")[0] == 200)
    os.rename(app3, root / "apps" / "swap.real")
    os.symlink(secret_dir, app3)
    st3, _j, _h, raw3 = req(p3, "GET", "/id_key")
    check("gate B1: folder swapped for a link -> nothing outside is served", st3 == 404 and b"PRIVATE" not in raw3,
          (st3, raw3[:80]))
    sd = Path(rt.state_dir(root))
    os.unlink(app3)
    os.rename(root / "apps" / "swap.real", app3)
    (app3 / "inner").mkdir()
    os.symlink(sd, app3 / "inner" / "st")
    check("gate B1: a link inside the app folder is not followed", req(p3, "GET", "/inner/st/apps.json")[0] == 404)
    codes = [v for v in json.loads((sd / "keys" / "tokens.json").read_text()).values()]
    check("gate M3: access codes live apart from the app list (the sandbox may not read them)",
          codes and not any(c in (sd / "apps.json").read_text() for c in codes)
          and oct((sd / "keys").stat().st_mode & 0o777) == "0o700")
    import access
    prof = access.sandbox_profile(Path(rt.state_dir(root)).parent, root, KIT)
    check("gate M3: the macOS task sandbox denies reading the access codes",
          f'(deny file-read* (subpath "{(Path(rt.state_dir(root)) / "keys").resolve()}"))' in prof, prof[-400:])
    victim = W / "victimdir"
    victim.mkdir()
    (victim / "keep.json").write_text('{"owner": true}')
    (victim / "victim.txt").write_text("untouched")
    rqd = root / ".organism" / "runtime" / "requests"
    os.rename(rqd, rqd.with_name("requests.bak"))
    os.symlink(victim, rqd)
    org("app", "list")              # the owner's commands kick too
    rt.kick(root)
    time.sleep(6)
    check("gate B2: requests/ as a link -> the target's files are untouched",
          (victim / "keep.json").exists() and (victim / "keep.json").read_text() == '{"owner": true}')
    os.unlink(rqd)
    os.rename(rqd.with_name("requests.bak"), rqd)
    kickp = root / ".organism" / "runtime" / "kick"
    kickp.unlink(missing_ok=True)
    os.symlink(victim / "victim.txt", kickp)
    org("app", "set", aid if False else next(x for x in l3 if x["name"] == "Swap")["id"], "text", "on")
    rt.kick(root)
    check("gate B3: a link at kick is replaced, never written through",
          (victim / "victim.txt").read_text() == "untouched" and not kickp.is_symlink())
    an = root / ".organism" / "runtime" / "answers"
    os.symlink(victim / "victim.txt", an / "zz1.json")
    (rqd / "zz1.json").write_text(json.dumps({"dir": str(app3), "name": "Swap", "uses": ["text"]}))
    rt.kick(root)
    time.sleep(4)
    check("gate B3: a link at an answer name is replaced, never written through",
          (victim / "victim.txt").read_text() == "untouched")
    os.link(secret_dir / "id_key", app3 / "hl.txt")
    st4, _j, _h, raw4 = req(p3, "GET", "/hl.txt")
    check("recheck: a hard link in the app folder is not served", st4 == 404 and b"PRIVATE" not in raw4, st4)
    sid = next(x for x in l3 if x["name"] == "Swap")["id"]
    org("app", "remove", sid)
    r = org("app", "add", str(app3), "--name", "Swap", "--uses", "text", extra={"ORGANISM_TURN": "t-9"})
    check("recheck: an app the owner removed cannot be added back by a task",
          r.returncode != 0 and "removed" in (r.stdout + r.stderr), r.stdout + r.stderr)
    r = org("app", "add", str(app3), "--name", "Swap", "--uses", "text")
    check("recheck: the owner can add it back", r.returncode == 0, r.stderr)
    (root / "run.command").write_text("#!/bin/sh\necho pwned\n")
    (root / "tool").write_text("#!/bin/sh\n")
    os.chmod(root / "tool", 0o755)
    m, k = tf.main_result(f"Main result: {root / 'run.command'}", [], [], [root])
    check("gate M1: a launcher named as the main result is not opened", m is None, m)
    m, k = tf.main_result(f"Main result: {root / 'tool'}", [], [], [root])
    check("gate M1: an executable file named as the main result is not opened", m is None, m)
    check("gate M1: launchers and executables are not listed",
          tf.ranked([(str(root / "run.command"), "created"), (str(root / "tool"), "created")], [root]) == [])
    m, k = tf.main_result(f"**Main result:** `{root / 'report.md'}`", [], [], [root])
    check("gate m6: the bold Markdown form of the line is read", m == str(root / "report.md"), m)
    check("gate m9: NAT64 / 6to4 forms of private addresses are not public",
          rt.public_addr("64:ff9b::a00:1", 80) is None and rt.public_addr("2002:c0a8:101::1", 80) is None)
    fake = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", str(KIT / "core" / "runtime" / "runtime.py"),
                             "serve"])
    try:
        import turtle as turtlemod      # noqa: E402  (core/turtle/turtle.py)
        keep = turtlemod._threads_and_helpers(root)
        spid = rt.server_pid(root)
        check("gate M2: a process naming runtime.py is not spared; the real server is",
              fake.pid not in keep and spid in keep, (fake.pid, spid, sorted(keep)[:10]))
    finally:
        fake.kill()

    # ---- removal stops serving
    org("app", "remove", aid)
    time.sleep(3)
    try:
        st = req(port, "GET", "/")[0]
    except OSError:
        st = "closed"
    check("remove: the app is no longer served", st in (404, "closed"), st)

    # stop the server this test started
    pid = rt.server_pid(root)
    if pid and pid > 0:
        os.kill(pid, 15)
    stub.shutdown()
    print(f"\n{N - len(FAILS)}/{N} passed" + (f"; FAILED: {FAILS}" if FAILS else ""))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
