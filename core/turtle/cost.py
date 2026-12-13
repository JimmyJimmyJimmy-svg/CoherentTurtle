"""cost.py — what a turn costs, measured live from its log while it runs (the turtle is the cost authority).

LiveMeter(log, pipe, model, cfg).poll() reads new log lines and keeps: steps (model steps), tokens in/out, the
cost the harness reported (if any), and sleep-polling tool calls. usd() = reported cost if the harness gave one,
else tokens x price table, else minutes x the pipe's conservative $/min. A turn's cost is never unknown.

Billing kinds (per credential): local (a model server on this machine: $0, machine time instead), subscription
(Claude with CLAUDE_USE_SUBSCRIPTION=1, Codex signed in with ChatGPT: tracked, not money), api (counts against the
owner's spending limit). Price table: dollars per million tokens (input, output), matched by substring of the model
name, conservative, dated; the owner can override it with the `prices` setting.
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

if str(Path(__file__).resolve().parents[2] / "lib") not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import model_probe  # noqa: E402

PRICES_DATE = "2026-12-11"
PRICES = [  # (substring, $/Mtok in, $/Mtok out) — first match wins; conservative where unsure
    ("opus", 15.0, 75.0), ("sonnet", 3.0, 15.0), ("haiku", 1.0, 5.0),
    ("gpt-5-mini", 0.25, 2.0), ("gpt-5", 1.25, 10.0), ("o3", 2.0, 8.0), ("o4-mini", 1.1, 4.4),
    ("gemini-2.5-pro", 1.25, 10.0), ("gemini-3-pro", 2.0, 12.0), ("flash", 0.3, 2.5),
]
DEFAULT_TOKEN_PRICE = {"claude": (15.0, 75.0),   # unknown Claude model: priced at the top rate (review C13) "codex": (1.25, 10.0), "gemini": (1.25, 10.0),
                       "antigravity": (1.25, 10.0), "open": (0.6, 2.4)}
USD_PER_MIN = {"claude": 0.30, "codex": 0.20, "gemini": 0.15, "antigravity": 0.15, "open": 0.05}
SLEEP_RX = re.compile(r'"(?:command|cmd)"\s*:\s*"\s*(?:sleep|while\b[^"]{0,80}sleep)\s', re.I)


def price_for(model: str | None, pipe: str, cfg: dict) -> tuple[float, float]:
    over = cfg.get("prices") or {}
    m = (model or "").lower()
    for k, v in over.items():
        if k.lower() in m and isinstance(v, (list, tuple)) and len(v) == 2:
            return float(v[0]), float(v[1])
    for sub, a, b in PRICES:
        if sub in m:
            return a, b
    return DEFAULT_TOKEN_PRICE.get(pipe.split(":")[0], (3.0, 15.0))


class LiveMeter:
    def __init__(self, log: str | Path | None, pipe: str, model: str | None, cfg: dict, billing: str):
        self.log = Path(log) if log else None
        self.pipe, self.model, self.cfg, self.billing = pipe, model, cfg, billing
        self.off = 0
        self.t0 = time.time()
        self.steps = 0
        self.tin = self.tout = 0
        self.reported = None       # the harness's own total, when it gives one
        self.reported_steps = 0.0  # sum of per-step costs some harnesses report (OpenCode)
        self.sleeps = 0
        self.per_msg: dict[str, tuple[int, int]] = {}
        self.buf = ""

    def attach(self, log: str | Path | None) -> None:
        if log and (self.log is None or str(self.log) != str(log)):
            self.log, self.off, self.buf = Path(log), 0, ""

    def poll(self) -> None:
        if not self.log:
            return
        try:
            with open(self.log, "rb") as fh:
                fh.seek(self.off)
                chunk = fh.read(4_000_000)
                self.off += len(chunk)
        except OSError:
            return
        text = self.buf + chunk.decode("utf-8", "replace")
        lines = text.split("\n")
        self.buf = lines.pop() if not text.endswith("\n") else ""
        for line in lines:
            self._line(line.strip())

    def _line(self, s: str) -> None:
        if not s:
            return
        self.sleeps += len(SLEEP_RX.findall(s))
        if not (s.startswith("{") and s.endswith("}")):
            m = re.search(r"tokens used[:\s]*([\d,]+)", s, re.I)
            if m:
                self.tout = max(self.tout, int(m.group(1).replace(",", "")))
            return
        try:
            o = json.loads(s)
        except ValueError:
            return
        if not isinstance(o, dict):
            return
        typ = str(o.get("type") or o.get("event") or "")
        # Claude stream-json: assistant messages carry usage; the same message id can repeat across lines
        msg = o.get("message") if isinstance(o.get("message"), dict) else None
        if typ == "assistant" and msg:
            mid = str(msg.get("id") or "")
            u = msg.get("usage") or {}
            tin = int(u.get("input_tokens") or 0) + int(u.get("cache_creation_input_tokens") or 0) \
                + int(0.1 * (u.get("cache_read_input_tokens") or 0))
            tout = int(u.get("output_tokens") or 0)
            if mid:       # the same message can repeat with growing usage: keep the largest figures (review C13)
                old = self.per_msg.get(mid)
                if old is None:
                    self.steps += 1
                    old = (0, 0)
                ni, no = max(old[0], tin), max(old[1], tout)
                self.tin += ni - old[0]
                self.tout += no - old[1]
                self.per_msg[mid] = (ni, no)
            return
        if typ == "result" and isinstance(o.get("total_cost_usd"), (int, float)):
            self.reported = float(o["total_cost_usd"])
            return
        # OpenCode --format json: step_finish parts carry tokens and cost
        part = o.get("part") if isinstance(o.get("part"), dict) else o
        if "step_finish" in typ or "step-finish" in str(part.get("type", "")):
            self.steps += 1
            tk = part.get("tokens") or {}
            if isinstance(tk, dict):
                cache = tk.get("cache") if isinstance(tk.get("cache"), dict) else {}
                self.tin += int(tk.get("input") or 0) + int(0.1 * (cache.get("read") or 0))
                self.tout += int(tk.get("output") or 0) + int(tk.get("reasoning") or 0)
            if isinstance(part.get("cost"), (int, float)):
                self.reported_steps += float(part["cost"])
            return
        # Codex exec --json: turn.completed carries usage
        if typ in ("turn.completed", "turn_completed") and isinstance(o.get("usage"), dict):
            u = o["usage"]
            self.steps += 1
            self.tin += int(u.get("input_tokens") or 0)
            self.tout += int(u.get("output_tokens") or 0)
            return
        if typ in ("item.completed", "step_update", "tool_call"):
            self.steps += 1

    def minutes(self) -> float:
        return (time.time() - self.t0) / 60

    def usd(self) -> tuple[float, str]:
        """(dollars, source). local billing is $0; subscription is tracked like api but not counted as money."""
        if self.billing == "local":
            return 0.0, "local"
        if self.reported is not None:
            return round(self.reported, 4), "reported"
        if self.reported_steps > 0:
            return round(self.reported_steps, 4), "reported"
        if self.tin or self.tout:
            a, b = price_for(self.model, self.pipe, self.cfg)
            return round(self.tin / 1e6 * a + self.tout / 1e6 * b, 4), "tokens x prices " + PRICES_DATE
        rate = float((self.cfg.get("usd_per_minute") or {}).get(self.pipe.split(":")[0],
                                                                 USD_PER_MIN.get(self.pipe.split(":")[0], 0.3)))
        return round(rate * self.minutes(), 4), "minutes x rate"


def billing_kind(root: Path, pipe: str, env: dict) -> str:
    """local | subscription | api for the credential a pipe uses (env = organism .env values merged with os.environ)."""
    base = pipe.split(":")[0]
    if base == "open":
        ep = pipe.split(":", 1)[1] if ":" in pipe else (env.get("OPEN_PIPE_ENDPOINT") or "")
        reg = _endpoints(root)
        name = ep or reg.get("default", "local")
        e = (reg.get("endpoints") or {}).get(name, {})
        url = e.get("base_url") or env.get(e.get("base_url_env") or "", "")
        return "local" if model_probe.is_local(url or "") else "api"
    if base == "claude":
        if env.get("CLAUDE_USE_SUBSCRIPTION") == "1" or not env.get("ANTHROPIC_API_KEY"):
            return "subscription"
        return "api"
    if base == "codex":
        return "api" if (env.get("OPENAI_API_KEY") or env.get("CODEX_API_KEY")) else "subscription"
    return "api"


def credential_key(root: Path, pipe: str, env: dict) -> str:
    """Holds are per credential: pipes that share a key or an account share a hold."""
    base = pipe.split(":")[0]
    if base == "open":
        ep = pipe.split(":", 1)[1] if ":" in pipe else (env.get("OPEN_PIPE_ENDPOINT") or _endpoints(root).get("default", "local"))
        return f"open:{ep}"
    if base in ("gemini", "antigravity"):
        return "gemini-key"
    if base == "claude":
        return "claude-api-key" if billing_kind(root, pipe, env) == "api" else "claude-account"
    if base == "codex":
        return "openai-key" if billing_kind(root, pipe, env) == "api" else "chatgpt-account"
    return base


def _endpoints(root: Path) -> dict:
    for p in (root / ".organism" / "open_endpoints.json",
              Path(__file__).resolve().parents[2] / "lib" / "pipes" / "open_endpoints.json"):
        try:
            return json.loads(p.read_text())
        except (OSError, ValueError):
            continue
    return {}


def endpoint(root: Path, pipe: str, env: dict) -> tuple[str, dict]:
    ep = pipe.split(":", 1)[1] if ":" in pipe else (env.get("OPEN_PIPE_ENDPOINT") or _endpoints(root).get("default", "local"))
    return ep, (_endpoints(root).get("endpoints") or {}).get(ep, {})
