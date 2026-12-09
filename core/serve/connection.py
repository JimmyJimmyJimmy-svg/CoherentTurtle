#!/usr/bin/env python3
"""connection.py: is the agent CLI that members (and the concierge) run on connected to an account?

The console asks before it waters, so an owner who has not connected Claude yet is told so instead of watching a
session fail in a second. Checked for the claude pipe (the default, and the concierge's): `claude auth status` with
the same environment a watering gets (ANTHROPIC_API_KEY from the organism's .env unless CLAUDE_USE_SUBSCRIPTION=1).
If that command is missing or says nothing usable, a key in the environment or .env counts as connected and the
answer is otherwise "unknown" (the console then waters and reports what happened). Other pipes are reported as
"unknown" unless their key is set. Values are never returned, only names and yes/no. Cached for 20 s.
"""
from __future__ import annotations

import getpass
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import concierge

_CACHE: dict = {}
TTL = 20.0
KEYS = {"codex": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY", "antigravity": "GEMINI_API_KEY"}


def _claude(root: Path) -> dict:
    b = os.environ.get("CLAUDE_BIN") or concierge._env_value(root, "CLAUDE_BIN") or "claude"
    path = shutil.which(b)
    if not path:
        return {"installed": False, "connected": False, "method": None,
                "reason": "the claude command is not installed for this user"}
    env = concierge._env(root)
    if os.environ.get("CLAUDE_USE_SUBSCRIPTION") != "1" and concierge._env_value(root, "CLAUDE_USE_SUBSCRIPTION") == "1":
        env.pop("ANTHROPIC_API_KEY", None)
    has_key = bool(env.get("ANTHROPIC_API_KEY") or env.get("CLAUDE_CODE_OAUTH_TOKEN")
                   or concierge._env_value(root, "CLAUDE_CODE_OAUTH_TOKEN"))
    if has_key:      # a key is what the session will use; a wrong key shows up as the session's outcome
        return {"installed": True, "connected": True, "method": "api key", "reason": None}
    try:
        r = subprocess.run([path, "auth", "status"], capture_output=True, text=True, timeout=15, env=env,
                           stdin=subprocess.DEVNULL, cwd=str(root))
        j = json.loads(r.stdout)
        if isinstance(j, dict) and isinstance(j.get("loggedIn"), bool):
            return {"installed": True, "connected": j["loggedIn"],
                    "method": str(j.get("authMethod") or "")[:40] or None,
                    "reason": None if j["loggedIn"] else "claude is installed but not signed in"}
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return {"installed": True, "connected": None, "method": None,
            "reason": "could not tell whether claude is signed in"}


def status(root: Path, refresh: bool = False) -> dict:
    now = time.time()
    hit = _CACHE.get(str(root))
    if hit and not refresh and now - hit[0] < TTL:
        return hit[1]
    import reg
    r = reg.load(root)
    pipes: dict = {}
    for m in r.get("members", []):
        if m.get("status", "ACTIVE") in ("DORMANT", "RETIRED"):
            continue
        base = str(m.get("pipe") or "claude").split(":", 1)[0]
        pipes.setdefault(base, []).append(m["id"])
    pipes.setdefault("claude", [])          # the concierge runs on claude
    agents = {}
    for base in pipes:
        if base == "claude":
            agents[base] = _claude(root)
        else:
            k = KEYS.get(base)
            has = bool(k and (os.environ.get(k) or concierge._env_value(root, k)))
            agents[base] = {"installed": None, "connected": True if has else None, "method": "api key" if has else None,
                            "reason": None if has else "not checked for this agent"}
        agents[base]["members"] = pipes[base]
    try:
        user = getpass.getuser()
    except Exception:
        user = None
    out = {"agents": agents, "user": user, "env_file": str(root / ".env"),
           "claude_ready": agents["claude"]["connected"] is not False, "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    _CACHE[str(root)] = (now, out)
    return out
