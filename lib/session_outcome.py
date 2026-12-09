#!/usr/bin/env python3
"""session_outcome.py: what happened in one member session, in plain words, read from its log and exit code.

classify(log_path, rc, pipe) -> {"kind", "ok", "text", "next", "detail"}
  kind: ok | no_credential | rate_limit | credit | not_installed | stopped | crash | unknown
  text: one plain sentence for the owner ("Claude is not connected"); next: what to do about it; detail: the agent's
  own last words (shortened, secrets redacted by the caller where it shows them).
Used by core/water/run_session.py at exit (stored in logs/usage.jsonl and the session_exited event) and by the snapshot
for older sessions that ended before outcomes were recorded. Reads only the last 256 KB of the log.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

AGENT_WORD = {"claude": "Claude", "codex": "Codex", "gemini": "Gemini", "antigravity": "Antigravity", "open": "the open model"}

# (kind, pattern) checked in order against the agent's error text; the first match wins
PATTERNS = [
    ("no_credential", r"no_credential|not logged in|please run /login|authentication_failed|invalid x-api-key|"
                      r"invalid api key|api key not (found|set)|missing api key|unauthori[sz]ed|\b401\b|"
                      r"oauth token (has )?expired|not authenticated|login required|api key not valid|"
                      r"api_key_invalid|incorrect api key|missing (environment variable|env var).{0,40}(api_key|key)|"
                      r"(openai|gemini|codex|google)_api_key.{0,40}(not (found|set)|missing|required)|"
                      r"please (log ?in|sign ?in|authenticate)|no auth credentials"),
    ("credit", r"credit balance|insufficient[_ ]quota|billing|payment required|\b402\b|out of credits?|"
               r"exceeded your current quota|prepaid credits?|resource_exhausted[^\n]*(billing|credit|prepay)"),
    ("rate_limit", r"rate[_ ]limit|\b429\b|usage limit|limit reached|too many requests|overloaded|\b529\b"),
    ("not_installed", r"command not found|no such file or directory: '?[^ ]*(claude|codex|gemini|agy|opencode)|"
                      r"not installed"),
]

TEXT = {
    "no_credential": ("{agent} is not connected", "connect {agent} in settings > AI providers, then water again"),
    "credit": ("the {agent} account is out of credit", "add credit to the account or connect another one, then water again"),
    "rate_limit": ("{agent} hit its usage limit", "wait for the limit to reset, then water again"),
    "not_installed": ("{agent} is not installed on this machine", "install it for the user that runs the console, "
                      "or pick another AI provider for this swarm"),
    "stopped": ("the session was stopped", "water it again when you want it to continue"),
    "crash": ("the session ended with an error", "read the last session below; water again to retry"),
    "unknown": ("the session ended without saying why", "water again; if it repeats, look at the session log"),
    "ok": ("the session finished", ""),
}


def _tail(log: Path, limit: int = 262144) -> str:
    try:
        size = log.stat().st_size
        with open(log, "rb") as fh:
            fh.seek(max(0, size - limit))
            return fh.read().decode("utf-8", "replace")
    except OSError:
        return ""


def _short(s: str, n: int = 240) -> str:
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + "..."


def classify(log: Path | str | None, rc, pipe: str | None = None) -> dict:
    base = str(pipe or "claude").split(":", 1)[0]
    agent = AGENT_WORD.get(base, base)
    text = _tail(Path(log)) if log else ""
    result, is_error, errbits, plain = None, False, [], []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                o = json.loads(s)
            except ValueError:
                plain.append(s)
                continue
            if not isinstance(o, dict):
                continue
            for k in ("api_error", "error"):
                v = o.get(k)
                if isinstance(v, str) and v:
                    errbits.append(v)
                elif isinstance(v, dict) and isinstance(v.get("message"), str):
                    errbits.append(v["message"])
            if o.get("type") == "result" or "result" in o and isinstance(o.get("result"), str):
                result = o.get("result") if isinstance(o.get("result"), str) else result
                is_error = bool(o.get("is_error")) or is_error
                if o.get("is_error") and isinstance(o.get("result"), str):
                    errbits.append(o["result"])
            if o.get("is_api_error_message") or o.get("type") == "error":
                msg = o.get("message")
                if isinstance(msg, dict):
                    for c in msg.get("content") or []:
                        if isinstance(c, dict) and isinstance(c.get("text"), str):
                            errbits.append(c["text"])
                elif isinstance(msg, str):
                    errbits.append(msg)
        elif s:
            plain.append(s)
    try:
        rc = int(rc) if rc is not None else None
    except (TypeError, ValueError):
        rc = None
    hay = " ".join(errbits + plain[-20:]).lower()
    kind = None
    if rc == 0 and not is_error:
        kind = "ok"
    elif rc in (130, 137, 143) and not errbits:
        kind = "stopped"
    elif rc == 127:
        kind = "not_installed"
    else:
        for k, pat in PATTERNS:
            if re.search(pat, hay):
                kind = k
                break
        if kind is None:
            kind = "crash" if (rc not in (None, 0) or is_error) else "unknown"
    t, nxt = TEXT[kind]
    detail = ""
    if kind == "ok":
        detail = _short(result or "", 300)
    else:
        last = (errbits[-1] if errbits else "") or (result if is_error else "") or (plain[-1] if plain else "")
        detail = _short(last, 240)
    return {"kind": kind, "ok": kind == "ok", "text": t.format(agent=agent), "next": nxt.format(agent=agent),
            "detail": detail, "agent": agent}


if __name__ == "__main__":
    import sys
    print(json.dumps(classify(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None,
                              sys.argv[3] if len(sys.argv) > 3 else None), indent=1))
