#!/usr/bin/env python3
"""providers.py: the AI providers (pipes) members run on, as the console's settings show them. Stdlib only.

For each pipe: is its CLI installed for the user that runs the console, which credentials are set (names only),
whether the Claude account is signed in, and the last real test. Credentials live in the organism's .env (mode 600),
the one place `organism water` reads them from; this module writes and removes them there and never returns a value:
callers get "set here" / "set in the server's environment" / "not set" only. Every value written is at least 8
characters, so lib/organism_secrets.py scrubs it from every gateway response, event and log from then on.

A test is a real, minimal call with the stored credential (an authenticated model list, and for Claude a one-line
answer through the same CLI and environment a watering uses). Provider error bodies are never passed on (some echo
part of the key); they are mapped to plain reasons. Results go to .organism/provider_checks.json (no values).

Claude account sign-in from the browser: `claude auth login` runs on the server in a pseudo-terminal; the console
shows the sign-in link it prints and passes the code the owner pastes back (ClaudeSignin below). The code is used
once and never stored or logged.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import select
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import commands  # noqa: F401  (sys.path: core/serve, lib, core/registry)
from commands import oc, events
import reg
import model_probe  # noqa: E402  (lib)

_ENV_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
VALUE_RX = re.compile(r"^[\x21-\x7e]{8,400}$")      # printable, no spaces or quotes trouble; >= 8 so it is scrubbed
CHECKS = ".organism/provider_checks.json"
TTL = 20.0
HTTP_TIMEOUT = 20

F = lambda name, label, hint="", secret=True: {"name": name, "label": label, "hint": hint, "secret": secret}
PROVIDERS = [
    {"id": "claude", "label": "Claude", "maker": "Anthropic", "bin_env": "CLAUDE_BIN", "bin": "claude",
     "account": True, "fields": [F("ANTHROPIC_API_KEY", "Anthropic API key", "starts with sk-ant-")],
     "install": "Claude Code: see claude.ai/code (install it for the user that runs the console)"},
    {"id": "codex", "label": "Codex", "maker": "OpenAI", "bin_env": "CODEX_BIN", "bin": "codex",
     "fields": [F("OPENAI_API_KEY", "OpenAI API key", "starts with sk-")],
     "install": "npm install -g @openai/codex (for the user that runs the console)"},
    {"id": "gemini", "label": "Gemini", "maker": "Google", "bin_env": "GEMINI_BIN", "bin": "gemini",
     "fields": [F("GEMINI_API_KEY", "Gemini API key", "from Google AI Studio")],
     "install": "npm install -g @google/gemini-cli (for the user that runs the console)"},
    {"id": "antigravity", "label": "Antigravity", "maker": "Google", "bin_env": "AGY_BIN", "bin": "agy",
     "fields": [F("GEMINI_API_KEY", "Gemini API key", "the same key Gemini uses")],
     "install": "Google's Antigravity CLI (agy), installed by you for the user that runs the console"},
    {"id": "open", "label": "Open models", "maker": "any OpenAI-compatible server", "bin_env": "OPENCODE_BIN",
     "bin": "opencode",
     "fields": [F("OPEN_PIPE_BASE_URL", "server address", "e.g. https://api.example.com/v1"),
                F("OPEN_PIPE_API_KEY", "API key", "if the server needs one"),
                F("OPEN_PIPE_MODEL", "model name", "as the server names it")],
     "install": "OpenCode (opencode), installed for the user that runs the console"},
]
BY_ID = {p["id"]: p for p in PROVIDERS}
ALL_FIELDS = {f["name"] for p in PROVIDERS for f in p["fields"]}
_cache: dict = {}
_lock = threading.Lock()


class ProviderError(Exception):
    def __init__(self, msg: str, status: int = 400):
        super().__init__(msg)
        self.status = status


# ------------------------------------------------------------------ .env (read names, write values, never return them)
def _env_file(root: Path) -> Path:
    return root / ".env"


def env_value(root: Path, name: str) -> str | None:
    """The value `organism water` would use for name: the environment wins, else the last non-empty .env line."""
    v = os.environ.get(name)
    if v:
        return v
    val = None
    try:
        for line in _env_file(root).read_text(errors="replace").splitlines():
            if line.lstrip().startswith("#"):
                continue
            m = _ENV_LINE.match(line)
            if m and m.group(1) == name:
                x = m.group(2).strip()
                if len(x) >= 2 and x[0] == x[-1] and x[0] in "\"'":
                    x = x[1:-1]
                if x:
                    val = x
    except OSError:
        pass
    return val


def source(root: Path, name: str) -> str | None:
    """'environment' (set for the server process; not changeable here), 'file' (.env) or None."""
    if os.environ.get(name):
        return "environment"
    return "file" if env_value(root, name) else None


def _write_env(root: Path, name: str, value: str | None) -> None:
    """Set (value) or remove (None) one name in .env: the first active line is replaced in place, other active lines
    for the name are dropped; comments and every other line stay. Atomic, mode 600."""
    f = _env_file(root)
    try:
        lines = f.read_text(errors="replace").splitlines()
    except FileNotFoundError:
        lines = []
    out, placed = [], False
    for line in lines:
        m = _ENV_LINE.match(line)
        if m and m.group(1) == name and not line.lstrip().startswith("#"):
            if value is not None and not placed:
                out.append(f"{name}={value}")
                placed = True
            continue
        out.append(line)
    if value is not None and not placed:
        out.append(f"{name}={value}")
    tmp = f.with_name(f".env.tmp.{os.getpid()}.{threading.get_ident()}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write("\n".join(out) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, f)
    os.chmod(f, 0o600)


# ------------------------------------------------------------------ checks (no values)
def _checks(root: Path) -> dict:
    try:
        d = json.loads((root / CHECKS).read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_check(root: Path, pid: str, rec: dict | None) -> None:
    d = _checks(root)
    if rec is None:
        d.pop(pid, None)
    else:
        d[pid] = rec
    oc.atomic_write(root / CHECKS, json.dumps(d, indent=1) + "\n")


def _bin(root: Path, p: dict) -> str | None:
    b = os.environ.get(p["bin_env"]) or env_value(root, p["bin_env"]) or p["bin"]
    return shutil.which(b)


def _child_env(root: Path, keys: list[str]) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in oc.SESSION_MARKERS and not k.startswith("ORGANISM_")}
    for k in keys:
        v = env_value(root, k)
        if v:
            env[k] = v
    return env


def claude_account(root: Path) -> dict:
    """`claude auth status` for the console's user (the API key is left out so the account itself is asked)."""
    path = _bin(root, BY_ID["claude"])
    if not path:
        return {"signed_in": False, "method": None, "known": True}
    env = _child_env(root, [])
    env.pop("ANTHROPIC_API_KEY", None)
    try:
        r = subprocess.run([path, "auth", "status"], capture_output=True, text=True, timeout=15, env=env,
                           stdin=subprocess.DEVNULL, cwd=str(root))
        j = json.loads(r.stdout)
        if isinstance(j, dict) and isinstance(j.get("loggedIn"), bool):
            meth = str(j.get("authMethod") or "")[:40] or None
            return {"signed_in": j["loggedIn"], "method": meth, "known": True}
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return {"signed_in": None, "method": None, "known": False}


def _one(root: Path, p: dict, members: list[str], checks: dict) -> dict:
    pid = p["id"]
    installed = bool(_bin(root, p))
    fields = [{"name": f["name"], "label": f["label"], "hint": f["hint"], "set": bool(source(root, f["name"])),
               "where": source(root, f["name"])} for f in p["fields"]]
    have = {f["name"]: f["set"] for f in fields}
    out = {"id": pid, "label": p["label"], "maker": p["maker"], "installed": installed, "install": p["install"],
           "fields": fields, "swarms": members, "account": None, "uses": None}
    reason, ready = None, None
    if pid == "claude":
        acct = claude_account(root) if installed else {"signed_in": False, "method": None, "known": True}
        out["account"] = acct
        if have["ANTHROPIC_API_KEY"] and env_value(root, "CLAUDE_USE_SUBSCRIPTION") != "1":
            out["uses"] = "API key"
            ready = True
        elif acct["signed_in"]:
            out["uses"] = "Claude account"
            ready = True
        elif acct["signed_in"] is False:
            ready, reason = False, "not connected: sign in with your Claude account or add an API key"
        else:
            reason = "could not tell whether Claude is signed in"
    elif pid == "codex":
        has_login = (Path.home() / ".codex" / "auth.json").is_file()
        if have["OPENAI_API_KEY"]:
            out["uses"], ready = "API key", True
        elif has_login:
            out["uses"], ready = "Codex sign-in on the server", True
        else:
            ready, reason = False, "no OpenAI API key yet"
    elif pid in ("gemini", "antigravity"):
        acct_mode = pid == "antigravity" and env_value(root, "AGY_AUTH") == "account"
        if acct_mode:
            out["uses"], ready = "Google account signed in on the server", None
            reason = "uses a Google account signed in on the server; run a test to check it"
        elif have["GEMINI_API_KEY"]:
            out["uses"], ready = "API key", True
        else:
            ready, reason = False, "no Gemini API key yet"
    elif pid == "open":
        if have["OPEN_PIPE_BASE_URL"]:
            out["uses"] = "your server" + ("" if have["OPEN_PIPE_MODEL"] else " (model name missing)")
            ready = bool(have["OPEN_PIPE_MODEL"])
            if not ready:
                reason = "add the model name the server uses"
        else:
            out["uses"], ready = "a model server on this machine (port 8080)", None
            reason = "no server address set: it will try a model server on this machine; run a test to check it"
    if not installed:
        ready, reason = False, "not installed on the server"
    ck = checks.get(pid)
    if ck and ck.get("ok") is False and ready is not False:
        ready, reason = False, "the last test failed: " + str(ck.get("reason") or "")
    elif ck and ck.get("ok") is True and ready is None:
        ready, reason = True, None
    out.update(ready=ready, reason=reason, last_check=ck)
    return out


def status(root: Path, refresh: bool = False) -> dict:
    now = time.time()
    with _lock:
        hit = _cache.get(str(root))
        if hit and not refresh and now - hit[0] < TTL:
            return hit[1]
    r = reg.load(root)
    by: dict = {p["id"]: [] for p in PROVIDERS}
    for m in r.get("members", []):
        if m.get("status", "ACTIVE") == "RETIRED":
            continue
        by.setdefault(reg.effective_pipe(r, m).split(":", 1)[0], []).append(m["id"])
    checks = _checks(root)
    provs = [_one(root, p, by.get(p["id"], []), checks) for p in PROVIDERS]
    follow = [m["id"] for m in r.get("members", []) if (m.get("pipe") or reg.FOLLOW) == reg.FOLLOW
              and m.get("status", "ACTIVE") != "RETIRED"]
    own = [m["id"] for m in r.get("members", []) if (m.get("pipe") or reg.FOLLOW) != reg.FOLLOW
           and m.get("status", "ACTIVE") != "RETIRED"]
    out = {"default": reg.default_pipe(r), "providers": provs, "follow_default": follow, "own_choice": own,
           "concierge": {"provider": "claude", "follows_default": False,
                         "note": "the assistant in the console always runs on Claude"},
           "env_file": str(_env_file(root)), "checked_at": oc.utc_now()}
    with _lock:
        _cache[str(root)] = (now, out)
    return out


def invalidate(root: Path) -> None:
    with _lock:
        _cache.pop(str(root), None)


# ------------------------------------------------------------------ change credentials
def _field(pid: str, name: str) -> dict:
    p = BY_ID.get(pid)
    if p is None:
        raise ProviderError(f"unknown provider '{pid}'")
    f = next((f for f in p["fields"] if f["name"] == name), None)
    if f is None:
        raise ProviderError(f"'{pid}' has no setting '{name}'")
    return f


def set_credential(root: Path, pid: str, name: str, value: str, actor: str, via: str) -> dict:
    _field(pid, name)
    if not isinstance(value, str):
        raise ProviderError("value required")
    value = value.strip()
    if not VALUE_RX.fullmatch(value):
        raise ProviderError("that doesn't look right: paste the whole value, 8 to 400 characters, no spaces")
    if os.environ.get(name):
        raise ProviderError(f"{name} is set in the server's own environment, which wins over this setting; "
                            "remove it there first", 409)
    if name == "OPEN_PIPE_BASE_URL" and not re.match(r"^https?://", value):
        raise ProviderError("the server address starts with http:// or https://")
    _write_env(root, name, value)
    if name == "OPEN_PIPE_BASE_URL":
        _write_env(root, "OPEN_PIPE_ENDPOINT", "custom")
    for p in PROVIDERS:
        if any(f["name"] == name for f in p["fields"]):
            _save_check(root, p["id"], None)        # an old test result no longer says anything about the new value
    invalidate(root)
    events.emit(root, "member_changed", setting="credential", provider=pid, name=name, action="set", by=actor, via=via)
    return {"ok": True, "provider": pid, "name": name, "set": True}


def remove_credential(root: Path, pid: str, name: str, actor: str, via: str) -> dict:
    _field(pid, name)
    if os.environ.get(name):
        raise ProviderError(f"{name} is set in the server's own environment; it can only be removed there", 409)
    _write_env(root, name, None)
    if name == "OPEN_PIPE_BASE_URL" and env_value(root, "OPEN_PIPE_ENDPOINT") == "custom":
        _write_env(root, "OPEN_PIPE_ENDPOINT", None)
    for p in PROVIDERS:
        if any(f["name"] == name for f in p["fields"]):
            _save_check(root, p["id"], None)
    invalidate(root)
    events.emit(root, "member_changed", setting="credential", provider=pid, name=name, action="removed", by=actor,
                via=via)
    return {"ok": True, "provider": pid, "name": name, "set": False}


# ------------------------------------------------------------------ tests: one real, minimal call each
def _http(url: str, headers: dict, body: dict | None = None) -> tuple[int | None, dict | None]:
    data = json.dumps(body).encode() if body is not None else None
    rq = urllib.request.Request(url, data=data, headers=dict(headers, **({"Content-Type": "application/json"}
                                                                         if data else {})),
                                method="POST" if data else "GET")
    try:
        with model_probe.safe_urlopen(rq, timeout=HTTP_TIMEOUT) as r:
            try:
                return r.status, json.loads(r.read(2_000_000) or b"null")
            except ValueError:
                return r.status, None
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read(200_000) or b"null")
        except ValueError:
            j = None
        return e.code, j if isinstance(j, dict) else None
    except (urllib.error.URLError, OSError, ValueError):
        return None, None


def _reason(code: int | None, body: dict | None, who: str) -> str:
    txt = json.dumps(body).lower() if body else ""
    if code is None:
        return f"could not reach {who} from the server (network or address problem)"
    if code in (401, 403) or "api key not valid" in txt or "invalid_api_key" in txt or "authentication" in txt:
        return "the key was refused (wrong, expired or revoked)"
    if code == 402 or "insufficient_quota" in txt or "credit" in txt or "billing" in txt:
        return "the account is out of credit"
    if code == 429:
        return "the account hit its usage limit; try again later"
    if code == 404:
        return f"{who} answered 'not found' (check the address or model name)"
    return f"{who} answered with an error (HTTP {code})"


def _test_claude(root: Path) -> dict:
    path = _bin(root, BY_ID["claude"])
    if not path:
        return {"ok": False, "reason": "Claude Code is not installed on the server"}
    env = _child_env(root, ["ANTHROPIC_API_KEY"])
    if env_value(root, "CLAUDE_USE_SUBSCRIPTION") == "1":
        env.pop("ANTHROPIC_API_KEY", None)
    what = "the API key" if env.get("ANTHROPIC_API_KEY") else "the Claude account sign-in"
    try:
        import slot as turtle_slot    # Coherent Turtle: this test is a model session too (one at a time)
        r = turtle_slot.run_model_session(
            root, "provider test", [path, "-p", "Reply with the single word OK.", "--model", "haiku", "--output-format",
                                    "json", "--tools", "", "--no-session-persistence"],
            capture_output=True, text=True, timeout=90, env=env, stdin=subprocess.DEVNULL, cwd=str(root))
        if r is None:
            return {"ok": False, "reason": "your swarms are working right now (one AI session at a time); the test runs "
                                           "when you try again after this turn"}
    except subprocess.TimeoutExpired:
        return {"ok": False, "reason": "Claude did not answer within 90 seconds"}
    except OSError:
        return {"ok": False, "reason": "could not start Claude Code on the server"}
    j = None
    for line in reversed((r.stdout or "").splitlines()):
        try:
            j = json.loads(line)
            break
        except ValueError:
            continue
    if r.returncode == 0 and isinstance(j, dict) and not j.get("is_error"):
        return {"ok": True, "reason": None}
    import session_outcome
    hay = ((j.get("result") if isinstance(j, dict) and isinstance(j.get("result"), str) else "") + " "
           + (r.stderr or "")[-2000:]).lower()
    for kind, pat in session_outcome.PATTERNS:
        if re.search(pat, hay):
            return {"ok": False, "reason": {"no_credential": f"Claude refused {what} (wrong, expired or signed out)",
                                            "credit": "the account is out of credit",
                                            "rate_limit": "the account hit its usage limit; try again later",
                                            "not_installed": "Claude Code is not installed on the server"}[kind]}
    return {"ok": False, "reason": "Claude answered with an error"}


def _test_http(root: Path, pid: str) -> dict:
    if pid == "codex":
        k = env_value(root, "OPENAI_API_KEY")
        if not k:
            return {"ok": False, "reason": "no OpenAI API key to test"}
        code, body = _http("https://api.openai.com/v1/models", {"Authorization": f"Bearer {k}"})
        return {"ok": True, "reason": None} if code == 200 else {"ok": False, "reason": _reason(code, body, "OpenAI")}
    if pid in ("gemini", "antigravity"):
        k = env_value(root, "GEMINI_API_KEY")
        if not k:
            return {"ok": False, "reason": "no Gemini API key to test"}
        base = "https://generativelanguage.googleapis.com/v1beta"
        code, body = _http(f"{base}/models?pageSize=100", {"x-goog-api-key": k})
        if code != 200:
            return {"ok": False, "reason": _reason(code, body, "Google")}
        names = [m.get("name") for m in (body or {}).get("models", []) if isinstance(m, dict)
                 and "generateContent" in (m.get("supportedGenerationMethods") or [])]
        pick = next((n for n in names if n and "flash" in n and "lite" in n), None) or \
            next((n for n in names if n and "flash" in n), None)
        if pick:      # one token of generation catches an account that lists models but has no credit
            code, body = _http(f"{base}/{pick}:generateContent", {"x-goog-api-key": k},
                               {"contents": [{"parts": [{"text": "Say OK"}]}],
                                "generationConfig": {"maxOutputTokens": 1}})
            if code in (402, 429) or (code in (401, 403)):
                return {"ok": False, "reason": _reason(code, body, "Google")}
        return {"ok": True, "reason": None}
    if pid == "open":
        base = env_value(root, "OPEN_PIPE_BASE_URL") or "http://127.0.0.1:8080/v1"
        k = env_value(root, "OPEN_PIPE_API_KEY")
        code, body = _http(base.rstrip("/") + "/models", {"Authorization": f"Bearer {k}"} if k else {})
        if code != 200:
            return {"ok": False, "reason": _reason(code, body, "the model server")}
        want = env_value(root, "OPEN_PIPE_MODEL")
        ids = [m.get("id") for m in (body or {}).get("data", []) if isinstance(m, dict)]
        if want and ids and want not in ids:
            return {"ok": False, "reason": "the server does not list that model name"}
        return {"ok": True, "reason": None}
    return {"ok": False, "reason": "no test for this provider"}


def test(root: Path, pid: str, actor: str, via: str) -> dict:
    p = BY_ID.get(pid)
    if p is None:
        raise ProviderError(f"unknown provider '{pid}'")
    if pid == "claude":
        res = _test_claude(root)
    elif not _bin(root, p):
        res = {"ok": False, "reason": f"{p['label']} is not installed on the server"}
    else:
        res = _test_http(root, pid)
    rec = {"ok": res["ok"], "reason": res["reason"], "at": oc.utc_now()}
    _save_check(root, pid, rec)
    invalidate(root)
    events.emit(root, "member_changed", setting="provider_test", provider=pid, ok=res["ok"], by=actor, via=via)
    return {"ok": True, "provider": pid, "passed": res["ok"], "reason": res["reason"], "at": rec["at"]}


# ------------------------------------------------------------------ Claude account sign-in from the browser
class ClaudeSignin:
    """One `claude auth login` at a time, in a pseudo-terminal, for at most WINDOW seconds."""
    WINDOW = 600
    URL_RX = re.compile(r"https://[^\s\x07\x1b]+oauth/authorize\?[^\s\x07\x1b]+")

    def __init__(self):
        self.lock = threading.Lock()
        self.proc = None
        self.fd = None
        self.url = None
        self.started = 0.0

    def _close(self):
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, 15)
            except OSError:
                pass
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(self.proc.pid, 9)
                except OSError:
                    pass
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
        self.proc, self.fd, self.url = None, None, None

    def _read(self, until, seconds: float) -> tuple[str, bool]:
        buf, end = b"", time.time() + seconds
        while time.time() < end:
            r, _, _ = select.select([self.fd], [], [], 0.3)
            if r:
                try:
                    d = os.read(self.fd, 8192)
                except OSError:
                    return buf.decode("utf-8", "replace"), True
                if not d:
                    return buf.decode("utf-8", "replace"), True
                buf += d
                if until and until(buf.decode("utf-8", "replace")):
                    return buf.decode("utf-8", "replace"), False
            elif self.proc.poll() is not None:
                return buf.decode("utf-8", "replace"), True
        return buf.decode("utf-8", "replace"), False

    def start(self, root: Path) -> dict:
        path = _bin(root, BY_ID["claude"])
        if not path:
            raise ProviderError("Claude Code is not installed on the server for the user that runs the console", 409)
        with self.lock:
            self._close()
            import pty
            master, slave = pty.openpty()
            env = _child_env(root, [])
            env.pop("ANTHROPIC_API_KEY", None)
            env.update(TERM="dumb", BROWSER="/bin/false", NO_COLOR="1")
            try:
                self.proc = subprocess.Popen([path, "auth", "login", "--claudeai"], stdin=slave, stdout=slave,
                                             stderr=slave, env=env, cwd=str(root), start_new_session=True,
                                             close_fds=True)
            except OSError:
                os.close(master)
                os.close(slave)
                raise ProviderError("could not start Claude Code's sign-in on the server", 500)
            os.close(slave)
            fl = fcntl.fcntl(master, fcntl.F_GETFL)
            fcntl.fcntl(master, fcntl.F_SETFL, fl | os.O_NONBLOCK)
            self.fd, self.started = master, time.time()
            text, eof = self._read(lambda t: bool(self.URL_RX.search(t)) and "code" in t.lower(), 25)
            m = self.URL_RX.search(text)
            if not m:
                self._close()
                raise ProviderError("Claude Code did not give a sign-in link; try again in a minute", 502)
            self.url = m.group(0)
            threading.Timer(self.WINDOW, self._expire, args=(self.started,)).start()
            return {"ok": True, "url": self.url, "expires_in": self.WINDOW}

    def _expire(self, started: float):
        with self.lock:
            if self.started == started:
                self._close()

    def finish(self, root: Path, code: str, actor: str, via: str) -> dict:
        code = (code or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_\-#.~]{10,600}", code):
            raise ProviderError("paste the whole code from the sign-in page (letters, digits and - _ # only)")
        with self.lock:
            if not self.proc or self.proc.poll() is not None or self.fd is None:
                self._close()
                raise ProviderError("no sign-in is waiting (it lasts 10 minutes): start again", 409)
            os.write(self.fd, code.encode() + b"\r")
            text, eof = self._read(lambda t: "login successful" in t.lower() or "failed" in t.lower()
                                   or "error" in t.lower(), 60)
            if not eof:
                text2, _ = self._read(None, 3)
                text += text2
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
            rc = self.proc.poll()
            self._close()
        invalidate(root)
        acct = claude_account(root)
        ok = bool(acct.get("signed_in"))
        low = text.lower().replace(code.lower(), "")
        if ok:
            reason = None
        elif "wasn't accepted" in low or "not accepted" in low or "invalid" in low:
            reason = "that code wasn't accepted (it may be incomplete, expired or already used): press 'sign in with Claude' to get a new one"
        else:
            reason = "the sign-in did not finish" + (f" (exit {rc})" if rc not in (None, 0) else "") + ": start again"
        if ok:
            _save_check(root, "claude", None)       # a wrong code says nothing about a stored key: keep its test
        events.emit(root, "member_changed", setting="claude_account", action="sign_in", ok=ok, by=actor, via=via)
        return {"ok": True, "signed_in": ok, "reason": reason}

    def cancel(self) -> dict:
        with self.lock:
            self._close()
        return {"ok": True}


SIGNIN = ClaudeSignin()


def claude_signout(root: Path, actor: str, via: str) -> dict:
    path = _bin(root, BY_ID["claude"])
    if not path:
        raise ProviderError("Claude Code is not installed on the server", 409)
    env = _child_env(root, [])
    env.pop("ANTHROPIC_API_KEY", None)
    try:
        subprocess.run([path, "auth", "logout"], capture_output=True, text=True, timeout=30, env=env,
                       stdin=subprocess.DEVNULL, cwd=str(root))
    except (OSError, subprocess.SubprocessError):
        raise ProviderError("could not run claude auth logout on the server", 500)
    _save_check(root, "claude", None)
    invalidate(root)
    events.emit(root, "member_changed", setting="claude_account", action="sign_out", by=actor, via=via)
    acct = claude_account(root)
    return {"ok": True, "signed_in": bool(acct.get("signed_in"))}
