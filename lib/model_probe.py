#!/usr/bin/env python3
"""model_probe.py — ask a model server whether it answers, sending its access key when the endpoint has one.
One place for this so the installer, the turtle and doctor tell the same story. Stdlib only. Never prints a key.

  models(base, key, timeout) -> (status, JSON or None, body)   status 0 = nothing answered
  state(status)              -> "answering" | "refused the key" | "not answering"
  endpoint_key(ep, env)      -> the key value an endpoint names in key_env ("" when none)
  key_ok(value)              -> may this value be stored as KEY=value in .env and read back the same by every loader?

CLI (doctor):  model_probe.py doctor ROOT
  one line per check for the organism's default open endpoint when it is on this machine:
  "ok <text>" | "warn <text>" | "fail <text>" | "-- <text>" (nothing to check)
CLI:  model_probe.py endpoint ROOT      the open pipe's endpoint (name, address, whether the turtle uses it)
      model_probe.py keyed ROOT BASE    a local server that wants a key, asked with the key ROOT/.env keeps for it
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def is_local(url: str) -> bool:
    """A server on this machine: http(s) to 127.0.0.1, localhost or [::1], with no user:password@ part (which would
    let 'http://localhost:1@elsewhere/' pass a text match while the request goes elsewhere)."""
    try:
        u = urllib.parse.urlsplit(url or "")
        return u.scheme in ("http", "https") and "@" not in u.netloc and (u.hostname or "") in LOCAL_HOSTS
    except ValueError:
        return False


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A model server answers directly. A redirect (an auth proxy, a login page, another host) is not followed, so
    the key in the Authorization header never travels to wherever it points: the 3xx is reported as is."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_SAFE_ON_REDIRECT = {"accept", "user-agent", "content-type", "content-length"}


class _SameOriginCredentials(urllib.request.HTTPRedirectHandler):
    """Follow a redirect, but carry credentials (Authorization, x-api-key, cookies, any header but a few plain ones)
    only to the same scheme, host and port. urllib on its own copies them to wherever the redirect points."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            a, b = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(new.full_url)
            if (a.scheme, a.hostname, a.port) != (b.scheme, b.hostname, b.port):
                for hs in (new.headers, new.unredirected_hdrs):
                    for k in [k for k in hs if k.lower() not in _SAFE_ON_REDIRECT]:
                        del hs[k]
        return new


def safe_urlopen(req: urllib.request.Request, timeout: float):
    """urlopen for calls that carry a key to a provider or service: redirects allowed, credentials not forwarded
    to another origin."""
    hs = [_SameOriginCredentials()]
    if is_local(req.full_url):
        hs.append(urllib.request.ProxyHandler({}))      # a proxy from the environment would see the key
    return urllib.request.build_opener(*hs).open(req, timeout=timeout)


def opener(url: str):
    """No redirects; and for a server on this machine no proxy from the environment (a proxy would see the key)."""
    hs = [_NoRedirect()]
    if is_local(url):
        hs.append(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener(*hs)


def inside(url: str) -> str:
    """The address a server on this machine has from where this process runs. Windows: a task runs in a jail
    (lib/win/winjail.py) whose loopback cannot reach the PC's; the turtle forwards each server the task needs to a
    port inside and says which in ORGANISM_JAIL_PORTS ({"<port outside>": <port inside>}). Elsewhere, and for any URL
    that is not 127.0.0.1/localhost or whose port is not forwarded, the URL is returned as it is."""
    raw = os.environ.get("ORGANISM_JAIL_PORTS")
    if not raw or not is_local(url):
        return url
    try:
        u = urllib.parse.urlsplit(url)
        to = json.loads(raw).get(str(u.port))
    except (ValueError, AttributeError):
        return url
    if not isinstance(to, int) or u.hostname == "::1":
        return url
    return urllib.parse.urlunsplit((u.scheme, f"127.0.0.1:{to}", u.path, u.query, u.fragment))


def urlopen(req: urllib.request.Request, timeout: float):
    if os.environ.get("ORGANISM_JAIL_PORTS"):
        req.full_url = inside(req.full_url)
    return opener(req.full_url).open(req, timeout=timeout)
_ENV_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


def key_ok(v: str) -> bool:
    """Printable ASCII without spaces, not starting or ending with a quote: every .env loader in the toolkit (bash
    load_env, Python load_env, open_config, water.sh envsel, secrets) then reads back exactly these bytes."""
    return bool(re.fullmatch(r"[\x21-\x7e]+", v or "")) and v[0] not in "\"'" and v[-1] not in "\"'"


def headers(key: str | None, ua: str = "organism-model-probe") -> dict:
    h = {"Accept": "application/json", "User-Agent": ua}
    if key:
        h["Authorization"] = f"Bearer {key}"
    return h


def get(url: str, key: str | None = None, timeout: float = 3.0, ua: str = "organism-model-probe"):
    """(status, headers, parsed JSON or None). Error statuses keep their JSON body (a keyed server says why)."""
    try:
        with urlopen(urllib.request.Request(url, headers=headers(key, ua)), timeout=timeout) as r:
            body = r.read(2_000_000)
            try:
                return r.status, dict(r.headers), json.loads(body)
            except ValueError:
                return r.status, dict(r.headers), None
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read(20_000))
        except Exception:
            j = None
        return e.code, dict(e.headers or {}), j
    except Exception:
        return 0, {}, None


def models(base: str, key: str | None = None, timeout: float = 3.0):
    st, _, j = get(base.rstrip("/") + "/models", key, timeout)
    return st, j


def state(status: int) -> str:
    if status == 200:
        return "answering"
    if status in (401, 403):
        return "refused the key"
    return "not answering"


def looks_like_api_refusal(j) -> bool:
    """A 401/403 from an API server carries a JSON error ({"error": ...} from llama.cpp, vLLM, OpenAI-style servers;
    {"detail": ...} from FastAPI ones such as Unsloth Studio). A login page or another web app usually does not."""
    return isinstance(j, dict) and ("error" in j or "detail" in j or "message" in j)


def env_file(root: Path) -> dict:
    out = {}
    try:
        for line in (Path(root) / ".env").read_text(errors="replace").splitlines():
            m = _ENV_RE.match(line)
            if not m or line.lstrip().startswith("#"):
                continue
            v = m[2].strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            if v:
                out[m[1]] = v
    except OSError:
        pass
    return out


def endpoint_key(ep: dict, env: dict) -> str:
    k = ep.get("key_env") or ""
    return (env.get(k) or "") if k else ""


def _endpoints(root: Path) -> dict:
    for p in (Path(root) / ".organism" / "open_endpoints.json", Path(__file__).resolve().parent / "pipes" / "open_endpoints.json"):
        try:
            return json.loads(p.read_text())
        except (OSError, ValueError):
            continue
    return {}


def endpoint_line(root: Path) -> str:
    """One line for doctor's open-pipe entry: the endpoint the organism's open pipe uses, and whether it is the
    turtle's (turtle mode with open as the default pipe). Never the key."""
    root = Path(root)
    try:
        meta = json.loads((root / ".organism" / "organism.json").read_text())
        reg = json.loads((root / ".organism" / "registry.json").read_text())
    except (OSError, ValueError):
        return ""
    env = {**env_file(root), **{k: v for k, v in os.environ.items() if v}}
    eps = _endpoints(root)
    name = env.get("OPEN_PIPE_ENDPOINT") or eps.get("default") or "local"
    ep = (eps.get("endpoints") or {}).get(name) or {}
    base = ep.get("base_url") or env.get(ep.get("base_url_env") or "", "") or "(no address set)"
    turtle = meta.get("run_mode") == "turtle" and str(reg.get("default_pipe", "claude")).split(":", 1)[0] == "open"
    return f"endpoint '{name}' at {base}" + (", the one the turtle uses" if turtle else "")


def same_server(a: str, b: str) -> bool:
    """Two addresses of one server on this machine: localhost / 127.0.0.1 / ::1 alike, with or without /v1 and a
    trailing slash (review M1: the scan reports 127.0.0.1:PORT/v1, an endpoint may say localhost:PORT)."""
    try:
        ua, ub = urllib.parse.urlsplit(a), urllib.parse.urlsplit(b)
        pa = (ua.port or (443 if ua.scheme == "https" else 80)); pb = (ub.port or (443 if ub.scheme == "https" else 80))
    except ValueError:
        return False
    norm = lambda p: re.sub(r"/v1$", "", p.rstrip("/"))    # noqa: E731
    return (is_local(a) and is_local(b) and ua.scheme == ub.scheme and pa == pb and norm(ua.path) == norm(ub.path))


def keyed_line(root: Path, base: str) -> str:
    """For a server on this machine that wants a key (owner_check's scan): ask it once more with the key the organism
    keeps for it. Never prints the key. "" when the organism has no endpoint at that address."""
    root = Path(root)
    if not is_local(base):
        return ""
    env = {**env_file(root), **{k: v for k, v in os.environ.items() if v}}
    for name, ep in ((_endpoints(root).get("endpoints") or {}).items()):
        eb = ep.get("base_url") or env.get(ep.get("base_url_env") or "", "")
        if not eb or not same_server(eb, base):
            continue
        kenv = ep.get("key_env") or ""
        key = endpoint_key(ep, env)
        if not key:
            return f"wants a key; {root}/.env holds none for endpoint '{name}'" + (f" ({kenv} is empty)" if kenv else "")
        s = state(models(base, key)[0])
        if s == "answering":
            return f"answers with the key in {root}/.env ({kenv})"
        if s == "refused the key":
            return f"refused the key in {root}/.env ({kenv})"
        return f"did not answer when asked with the key in {root}/.env ({kenv})"
    return ""


def doctor(root: Path) -> list[str]:
    root = Path(root)
    try:
        meta = json.loads((root / ".organism" / "organism.json").read_text())
        reg = json.loads((root / ".organism" / "registry.json").read_text())
    except (OSError, ValueError):
        return []
    if meta.get("run_mode") != "turtle" or reg.get("default_pipe", "claude") != "open":
        return []
    env = {**env_file(root), **{k: v for k, v in os.environ.items() if v}}
    eps = _endpoints(root)
    name = env.get("OPEN_PIPE_ENDPOINT") or eps.get("default") or "local"
    ep = (eps.get("endpoints") or {}).get(name) or {}
    base = ep.get("base_url") or env.get(ep.get("base_url_env") or "", "")
    if not base or not is_local(base):
        return [f"-- model server '{name}' is not on this machine: not checked"]
    kenv = ep.get("key_env") or ""
    key = endpoint_key(ep, env)
    if kenv and not key:
        return [f"fail model server '{name}' needs its key in .env ({kenv}): run ./install.sh --org {root} again"]
    st, j = models(base, key or None)
    s = state(st)
    if s == "answering":
        ids = [m.get("id") for m in (j or {}).get("data", []) if isinstance(m, dict)] if isinstance(j, dict) else []
        want = ep.get("model") or env.get(ep.get("model_env") or "", "")
        if want and ids and want not in ids:
            return [f"warn model server '{name}' answers at {base} but does not list the model '{want}' "
                    f"(it lists: {', '.join(map(str, ids[:5]))})"]
        return [f"ok model server '{name}' answers at {base}" + (f" (with its key, {kenv})" if key else "")]
    if s == "refused the key":
        if key:
            return [f"fail the model server at {base} refused the key in .env ({kenv}): put the server's current key "
                    f"there (./install.sh --org {root} asks for it)"]
        return [f"fail the model server at {base} wants an access key: ./install.sh --org {root} asks for it"]
    return [f"warn model server '{name}' is not answering at {base} (start it; the turtle waits for it)"]


def main(a: list[str]) -> int:
    if len(a) == 3 and a[0] == "keyed":
        print(keyed_line(Path(a[1]), a[2]))
        return 0
    if len(a) == 2 and a[0] == "endpoint":
        print(endpoint_line(Path(a[1])))
        return 0
    if len(a) == 2 and a[0] == "doctor":
        for line in doctor(Path(a[1])):
            print(line)
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
