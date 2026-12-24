#!/usr/bin/env python3
"""local_model.py — find a model server on this machine, check it can use tools, and point an organism at it.
Used by install.sh; stdlib only; never prints a key. A model server's access key, when it has one, comes only from
the environment variable SEEDLING_MODEL_KEY (install.sh sets it for these calls; never on a command line).

  scan [--url URL ...]                  JSON list of servers that answer GET <base>/models like OpenAI:
                                        [{base_url, kind, needs_key, key_refused, models: [{id, context, context_note}]}]
                                        needs_key: it answered 401/403 (key_refused: even with SEEDLING_MODEL_KEY)
                                        Looks at the usual ports (llama.cpp 8080, Ollama 11434, vLLM 8000, LM Studio 1234,
                                        SGLang 30000, ...) and at every TCP port listening on this machine.
  toolcheck BASE_URL MODEL [KIND]       one small chat request offering one tool; JSON {ok, detail, fix}
  check ROOT NAME BASE_URL MODEL CONTEXT [KEY_ENV]
                                        exit 0: already the default with these values; 3: would change; 2: the file
                                        cannot be read (message on stderr; nothing should be changed)
  getenv ROOT KEY / setenv ROOT KEY VALUE
                                        read / set one KEY=value line in ROOT/.env (also `export KEY=`); setenv keeps
                                        every other line byte for byte, saves .env.before-install once, mode 600
  setkey ROOT KEY                       store SEEDLING_MODEL_KEY's value as KEY=value in ROOT/.env (as setenv); refuses
                                        a value .env cannot hold byte for byte
  write ROOT NAME BASE_URL MODEL CONTEXT [KEY_ENV]
                                        add/replace endpoint NAME in ROOT/.organism/open_endpoints.json (starting from the
                                        toolkit's list when the organism has none) and make it the default; KEY_ENV names
                                        the .env variable holding the server's key
  keyfor ROOT BASE_URL                  the key_env name the organism already uses for BASE_URL, if its .env has a value
  pyinfo KIT                            this Python: version, path, where it came from, the pinned one or not
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "lib"))
import organism_proc as proc  # noqa: E402
import model_probe  # noqa: E402
COMMON_PORTS = [8080, 11434, 8000, 1234, 30000, 8888, 5000, 5001, 7860, 8001, 8081, 8082, 4000, 9000]
FIX = {
    "llama.cpp": "restart llama-server with --jinja (it then uses the model's own tool-calling template)",
    "ollama": "pick a model whose Ollama page lists 'tools' (for example a Qwen3 model)",
    "vllm": "restart vLLM with --enable-auto-tool-choice --tool-call-parser hermes (the parser for Qwen models)",
    "lm-studio": "load a model LM Studio marks as supporting tool use",
    "sglang": "restart SGLang with --tool-call-parser qwen25 (or the parser for your model)",
    "mlx": "update mlx-lm (its server learned tool calls in newer versions) and use a model whose chat template "
           "supports tools (Qwen3 models do); or serve the same model with llama.cpp's llama-server --jinja",
}
FIX_DEFAULT = ("turn tool calling on in your model server. If it is built on llama.cpp (Unsloth, llama-server), "
               "start it with --jinja; for vLLM add --enable-auto-tool-choice --tool-call-parser hermes; "
               "for MLX (mlx_lm.server) update mlx-lm and use a Qwen3 model")


def key() -> str:
    return os.environ.get("SEEDLING_MODEL_KEY", "")


def get(url: str, timeout: float = 2.0):
    """(status, headers, parsed JSON or None), sending the server's key when one was given."""
    return model_probe.get(url, key() or None, timeout, ua="organism-installer-scan")


def listening_ports() -> list[int]:
    """TCP ports in LISTEN state on loopback or all addresses (Linux /proc; macOS lsof + netstat)."""
    return proc.listening_ports()


def kind_of(base: str, headers: dict, models_json) -> str:
    root = re.sub(r"/v1/?$", "", base)
    st, _, j = get(root + "/api/version", 1.5)
    if st == 200 and isinstance(j, dict) and "version" in j:
        return "ollama"
    st, _, j = get(root + "/props", 1.5)
    if st == 200 and isinstance(j, dict) and ("default_generation_settings" in j or "n_ctx" in j):
        return "llama.cpp"
    data = (models_json or {}).get("data") or []
    if any(isinstance(m, dict) and "max_model_len" in m for m in data):
        return "vllm" if any(m.get("owned_by") == "vllm" for m in data if isinstance(m, dict)) else "vllm-like"
    st, _, j = get(root + "/api/v0/models", 1.5)
    if st == 200 and isinstance(j, dict) and isinstance(j.get("data"), list):
        return "lm-studio"
    if any(isinstance(m, dict) and m.get("owned_by") == "sglang" for m in data):
        return "sglang"
    if any(isinstance(m, dict) and "mlx" in str(m.get("id", "")).lower() for m in data):
        return "mlx"           # mlx_lm.server (Apple's MLX): lists Hugging Face ids such as mlx-community/...
    # last resort only: Unsloth models are often served by Ollama or llama.cpp, which the probes above recognise
    blob = json.dumps(models_json or {}).lower() + " " + json.dumps(headers).lower()
    return "unsloth" if "unsloth" in blob else "server"


def contexts(base: str, kind: str, models_json) -> dict:
    """model id -> (context tokens or None, note)."""
    root = re.sub(r"/v1/?$", "", base)
    out = {}
    data = (models_json or {}).get("data") or []
    served = None
    if kind in ("llama.cpp", "unsloth", "server"):
        st, _, j = get(root + "/props", 1.5)
        if st == 200 and isinstance(j, dict):
            served = (j.get("default_generation_settings") or {}).get("n_ctx") or j.get("n_ctx")
    lms = {}
    if kind == "lm-studio":
        st, _, j = get(root + "/api/v0/models", 1.5)
        for m in (j or {}).get("data", []) if isinstance(j, dict) else []:
            if isinstance(m, dict):
                lms[m.get("id")] = m.get("loaded_context_length") or m.get("max_context_length")
    for m in data:
        if not isinstance(m, dict) or not m.get("id"):
            continue
        mid = m["id"]
        c, note = None, ""
        for k in ("max_model_len", "context_length", "context_window", "n_ctx", "max_context_length"):
            if isinstance(m.get(k), int):
                c = m[k]
                break
        if served:
            c = int(served)
        if lms.get(mid):
            c = int(lms[mid])
        if kind == "ollama":
            note = ("Ollama uses a short context window unless you set one: start it with OLLAMA_CONTEXT_LENGTH=32768 "
                    "(or more) and enter that number here")
            c = None
        out[mid] = (c, note)
    return out


def scan(extra: list[str]) -> list[dict]:
    groups = []          # each group: spellings of one server; the first that answers wins
    for u in extra:
        u = u.rstrip("/")
        groups.append([u] if u.endswith("/v1") else [u + "/v1", u])
    only = [int(x) for x in os.environ.get("SEEDLING_SCAN_PORTS", "").split(",") if x.strip().isdigit()]
    common = len(only) if only else len(COMMON_PORTS)    # SEEDLING_SCAN_PORTS: look only there (tests)
    if not key():        # with a key, look only at the servers named: the key goes to no other program
        for p in only or COMMON_PORTS + [p for p in listening_ports() if p not in COMMON_PORTS][:64]:
            groups.append([f"http://127.0.0.1:{p}/v1"])
    seen, found = set(), []
    for gi, g in enumerate(groups):
        explicit = gi < len(extra)
        for b in g:
            if b in seen:
                break
            seen.add(b)
            st, headers, j = get(b + "/models", 1.5)
            if st in (401, 403):
                # a server you named, or an API-style refusal on a usual model-server port (Unsloth Studio on 8888,
                # llama-server --api-key on 8080, ...). On other listening ports a 401 is usually some other web app.
                if explicit or (gi < len(extra) + common and model_probe.looks_like_api_refusal(j)):
                    found.append({"base_url": b, "kind": "server", "needs_key": True, "key_refused": bool(key()),
                                  "models": []})
                break
            if st != 200 or not isinstance(j, dict) or not isinstance(j.get("data"), list):
                continue
            k = kind_of(b, headers, j)
            ctx = contexts(b, k, j)
            found.append({"base_url": b, "kind": k, "needs_key": False, "key_refused": False,
                          "models": [{"id": mid, "context": c, "context_note": n} for mid, (c, n) in ctx.items()]})
            break
    return sorted(found, key=lambda s: (s["needs_key"], not s["models"]))


def toolcheck(base: str, model: str, kind: str = "server") -> dict:
    body = {
        "model": model, "max_tokens": 2048, "temperature": 0,
        "messages": [{"role": "user", "content": "Use the add tool to add 2 and 3. Do not answer in text."}],
        "tools": [{"type": "function", "function": {
            "name": "add", "description": "Add two integers.",
            "parameters": {"type": "object", "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
                           "required": ["a", "b"]}}}],
        "tool_choice": "auto",
    }
    fix = FIX.get(kind, FIX_DEFAULT)
    hd = {"Content-Type": "application/json"}
    if key():
        hd["Authorization"] = f"Bearer {key()}"
    req = urllib.request.Request(base.rstrip("/") + "/chat/completions", data=json.dumps(body).encode(),
                                 headers=hd, method="POST")
    t0 = time.time()
    try:
        with model_probe.urlopen(req, timeout=float(os.environ.get("INSTALL_TOOLCHECK_TIMEOUT", "300"))) as r:
            j = json.loads(r.read(4_000_000))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return {"ok": False, "detail": f"the model server refused the key (HTTP {e.code})",
                    "fix": "give the server's current key (run ./install.sh again; it asks)"}
        txt = ""
        try:
            txt = e.read(400).decode("utf-8", "replace")
        except Exception:
            pass
        return {"ok": False, "detail": f"the server refused a request that offers a tool (HTTP {e.code}: "
                                      f"{' '.join(txt.split())[:200]})", "fix": fix}
    except Exception as e:
        if "timed out" in str(e).lower() or isinstance(e, TimeoutError):
            lim = os.environ.get("INSTALL_TOOLCHECK_TIMEOUT", "300")
            return {"ok": False, "detail": f"the model did not answer a small request within {lim} s",
                    "fix": "on a slow machine allow more time: INSTALL_TOOLCHECK_TIMEOUT=900 ./install.sh"}
        return {"ok": False, "detail": f"no answer to a small test request ({type(e).__name__}: {str(e)[:120]})",
                "fix": "check the server is running and the model id is right"}
    secs = time.time() - t0
    try:
        msg = j["choices"][0]["message"]
    except (KeyError, IndexError, TypeError):
        return {"ok": False, "detail": "the answer was not in the usual chat format", "fix": fix}
    for c in msg.get("tool_calls") or []:
        fn = (c or {}).get("function") or {}
        if fn.get("name") == "add":
            return {"ok": True, "detail": f"the model called the test tool ({secs:.0f} s)", "fix": ""}
    text = (msg.get("content") or "")
    if "<tool_call>" in text or '"name": "add"' in text or "'name': 'add'" in text:
        return {"ok": False, "detail": "the model tried to call the tool, but the server passed it on as plain text",
                "fix": fix}
    return {"ok": False, "detail": "the model answered in text instead of calling the tool", "fix": fix}


def _load(root: Path):
    p = root / ".organism" / "open_endpoints.json"
    if not p.exists():
        return p, None
    try:
        reg = json.loads(p.read_text())
        if not isinstance(reg, dict):
            raise ValueError("not a JSON object")
        eps = reg.get("endpoints", {})
        if not isinstance(eps, dict) or not all(isinstance(v, dict) for v in eps.values()):
            raise ValueError("'endpoints' must map each name to an object")
        if "default" in reg and not isinstance(reg["default"], str):
            raise ValueError("'default' must be a name")
    except (OSError, ValueError) as e:
        raise SystemExit(f"{p} cannot be read ({e}); it was left as it is. Fix or move it, then run install.sh again.")
    return p, reg


def check(root: Path, name: str, base: str, model: str, context: int, key_env: str | None = None) -> int:
    try:
        _, reg = _load(root)
    except SystemExit as e:
        print(e, file=sys.stderr)
        return 2
    if not reg or reg.get("default") != name:
        return 3
    ep = (reg.get("endpoints") or {}).get(name) or {}
    same = (ep.get("base_url") == base.rstrip("/") and ep.get("model") == model and ep.get("context") == int(context)
            and (ep.get("key_env") or None) == (key_env or None))
    return 0 if same else 3


ENV_RE = re.compile(rb"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


def getenv(root: Path, key: str) -> str:
    try:
        lines = (root / ".env").read_bytes().splitlines()
    except OSError:
        return ""
    val = ""
    for ln in lines:
        m = ENV_RE.match(ln)
        if m and m[1].decode() == key:
            val = m[2].strip().strip(b"\"'").decode("utf-8", "replace")
    return val


def setenv(root: Path, key: str, value: str) -> None:
    f = (root / ".env").resolve()          # a symlinked .env is edited where it really is
    try:
        old = f.read_bytes() if f.exists() else b""
    except OSError as e:
        raise SystemExit(f"cannot read {f} ({e.strerror}); it was left as it is")
    keep = [ln for ln in old.splitlines(keepends=True) if not ((m := ENV_RE.match(ln.rstrip(b"\r\n"))) and m[1].decode() == key)]
    if keep and not keep[-1].endswith(b"\n"):
        keep[-1] += b"\n"
    new = b"".join(keep) + f"{key}={value}\n".encode()
    bak = f.parent / (f.name + ".before-install")
    if old and not bak.exists():
        fd = os.open(bak, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(old)
    tmp = f.parent / (f.name + ".install-tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(new)
    os.replace(tmp, f)
    os.chmod(f, 0o600)


def setkey(root: Path, name: str) -> None:
    v = key()
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise SystemExit(f"'{name}' cannot be a variable name in .env")
    if not model_probe.key_ok(v):
        raise SystemExit("this key cannot be stored in .env as it is (it is empty, or has spaces, control characters "
                         "or quotes at either end); nothing was written")
    setenv(root, name, v)
    if getenv(root, name) != v:          # read it back the way the loaders do
        raise SystemExit("the key did not read back the same from .env; check that file by hand")


def keyfor(root: Path, base: str) -> str:
    """The key_env name the organism already uses for this server, when its .env holds a value (re-runs ask no more)."""
    try:
        _, reg = _load(root)
    except SystemExit:
        return ""
    for ep in ((reg or {}).get("endpoints") or {}).values():
        k = ep.get("key_env") or ""
        if k and (ep.get("base_url") or "").rstrip("/") == base.rstrip("/") and getenv(root, k):
            return k
    return ""


def write(root: Path, name: str, base: str, model: str, context: int, key_env: str | None = None,
          where: str | None = None) -> str:
    p, reg = _load(root)
    if reg is not None:
        bak = p.parent / "open_endpoints.json.before-install"      # the original, kept once
        if not bak.exists():
            bak.write_text(p.read_text())
    else:
        reg = json.loads((KIT / "lib" / "pipes" / "open_endpoints.json").read_text())
    reg.setdefault("endpoints", {})
    reg["endpoints"][name] = {
        "base_url": base.rstrip("/"), "key_env": key_env or None, "model": model,
        "context": int(context), "output": max(1024, min(16384, int(context) // 4)),
        "where": where or ("your model server, found by install.sh on " + time.strftime("%Y-%m-%d")
                           + ". The turtle does not start it: keep it running (or: organism turtle set model_start "
                           + f"'{name}=<command that starts it>')."),
    }
    reg["default"] = name
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(reg, indent=2) + "\n")
    os.replace(tmp, p)
    try:              # 0.2 M4: a model choice outside a task is the person's, not an outside change (organism_common)
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import organism_common
        organism_common._settings_written(p)
    except Exception:      # noqa: BLE001
        pass
    return str(p)


def pyinfo(kit: Path) -> str:
    """Which Python runs the toolkit here, where it came from, and whether it is the toolkit's pinned one (tools.lock).
    The installer links an installed Python 3.8+ when it finds one, and downloads the pinned one only when it does not."""
    exe = os.path.realpath(sys.executable)
    ver = "%d.%d.%d" % sys.version_info[:3]
    pinned = ""
    try:
        for ln in (kit / "lib" / "install" / "tools.lock").read_text().splitlines():
            f = ln.split()
            if f[:2] == ["version", "python"] and len(f) > 2:
                pinned = f[2]
    except OSError:
        pass
    if sys.platform != "darwin" and not (kit / ".tools").exists():
        return f"{ver} at {exe}"           # Linux: the system's Python (the pinned one is for Macs without one)
    tools = os.path.realpath(kit / ".tools" / "python")
    if exe.startswith(tools + os.sep):
        return f"{ver} at {exe} (the toolkit's pinned Python{', ' + pinned if pinned else ''})"
    where = ("uv" if "/uv/python/" in exe else "python.org" if "/Library/Frameworks/Python.framework/" in exe
             else "Homebrew" if exe.startswith(("/opt/homebrew/", "/usr/local/Cellar/")) or "/homebrew/" in exe
             else "conda" if re.search(r"/(mini|ana)conda|/miniforge|/mambaforge", exe)
             else "pyenv" if "/.pyenv/" in exe else "the system" if exe.startswith("/usr/") else "")
    link = kit / ".tools" / "bin" / "python3"
    via = f"; linked as {link}" if os.path.islink(link) and os.path.realpath(link) == exe else ""
    return (f"{ver} at {exe} (your own Python{', from ' + where if where else ''}{via}; not the toolkit's pinned "
            f"{pinned or 'one'}, which the installer downloads only when it finds no Python 3.8+)")


def main(a: list[str]) -> int:
    if not a or a[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if a[0] == "pyinfo" and len(a) == 2:
        print(pyinfo(Path(a[1])))
        return 0
    if a[0] == "scan":
        extra = [a[i + 1] for i, x in enumerate(a) if x == "--url" and i + 1 < len(a)]
        print(json.dumps(scan(extra)))
        return 0
    if a[0] == "toolcheck" and len(a) >= 3:
        print(json.dumps(toolcheck(a[1], a[2], a[3] if len(a) > 3 else "server")))
        return 0
    if a[0] == "check" and len(a) in (6, 7):
        try:
            return check(Path(a[1]), a[2], a[3], a[4], int(a[5]), a[6] if len(a) == 7 else None)
        except Exception as e:      # anything unexpected counts as "cannot be read": change nothing
            print(f"the organism's model server list cannot be read ({type(e).__name__}: {e})", file=sys.stderr)
            return 2
    if a[0] == "getenv" and len(a) == 3:
        print(getenv(Path(a[1]), a[2]))
        return 0
    if a[0] == "setenv" and len(a) == 4:
        setenv(Path(a[1]), a[2], a[3])
        return 0
    if a[0] == "setkey" and len(a) == 3:
        setkey(Path(a[1]), a[2])
        return 0
    if a[0] == "islocal" and len(a) == 2:
        sys.exit(0 if model_probe.is_local(a[1]) else 1)
    if a[0] == "keyfor" and len(a) == 3:
        print(keyfor(Path(a[1]), a[2]))
        return 0
    if a[0] == "write" and len(a) in (6, 7):
        try:
            print(write(Path(a[1]), a[2], a[3], a[4], int(a[5]), a[6] if len(a) == 7 and a[6] else None))
        except SystemExit:
            raise
        except Exception as e:
            raise SystemExit(f"could not write the model server list ({type(e).__name__}: {e})")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
