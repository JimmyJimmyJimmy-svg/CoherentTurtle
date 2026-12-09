#!/usr/bin/env python3
"""connection.py: is each AI provider (pipe) the members run on ready to work? The console asks before it waters.

A thin view over providers.status(): for every pipe, installed / connected (= ready: True, False, or None when it
cannot be told without a test) / method / plain reason / the members that run on it. `claude_ready` stays for the
concierge, which always runs on Claude. Values are never returned, only names and yes/no. Cached for 20 s.
"""
from __future__ import annotations

import getpass
from pathlib import Path

import providers


def status(root: Path, refresh: bool = False) -> dict:
    st = providers.status(root, refresh)
    agents = {}
    for p in st["providers"]:
        agents[p["id"]] = {"installed": p["installed"], "connected": p["ready"], "method": p["uses"],
                           "reason": p["reason"], "members": p["swarms"], "label": p["label"]}
    try:
        user = getpass.getuser()
    except Exception:
        user = None
    return {"agents": agents, "user": user, "env_file": st["env_file"], "default": st["default"],
            "claude_ready": agents["claude"]["connected"] is not False, "checked_at": st["checked_at"]}
