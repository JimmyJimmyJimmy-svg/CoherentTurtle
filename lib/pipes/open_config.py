#!/usr/bin/env python3
"""open_config.py <endpoint-name|''> <model-override|''> <organism-root>
Prints three lines for lib/pipes/open.sh: key_env (or empty), the OpenCode config JSON, provider/model.
Endpoint registry: <organism-root>/.organism/open_endpoints.json if present, else the toolkit's open_endpoints.json.
Reads only the variables an endpoint names (from the environment, else the organism .env). Never prints key values."""
import json
import os
import re
import sys
from pathlib import Path

name, override, root = sys.argv[1], sys.argv[2], Path(sys.argv[3])
reg_path = root / ".organism" / "open_endpoints.json"
if not reg_path.is_file():
    reg_path = Path(__file__).resolve().parent / "open_endpoints.json"
reg = json.loads(reg_path.read_text())
name = name or os.environ.get("OPEN_PIPE_ENDPOINT") or reg["default"]
ep = reg["endpoints"].get(name)
if ep is None:
    sys.exit(f"[organism] error: unknown open-pipe endpoint '{name}' (registry: {reg_path})")
envf = {}
try:
    for line in (root / ".env").read_text().splitlines():
        m = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
        if m:
            envf[m[1]] = m[2].strip().strip("\"'")
except OSError:
    pass
get = lambda k: (os.environ.get(k) or envf.get(k, "")) if k else ""
base = ep.get("base_url") or get(ep.get("base_url_env"))
model = override or get(ep.get("model_env")) or ep.get("model", "")
if not base or not model:
    sys.exit(f"[organism] error: open-pipe endpoint '{name}' needs a base URL and a model "
             f"(set {ep.get('base_url_env') or 'base_url'} / {ep.get('model_env') or 'model'} in .env)")
# The turtle's live view (lib/live_tap.py): for a turn on a model server on this machine, the turtle may put a
# pass-through tap in front of it to show the answer as it is written. Only a local tap for a local server is taken.
# ORGANISM_OPEN_TAP = http://127.0.0.1:<tap port>; the endpoint's path (/v1) is kept.
_tap = os.environ.get("ORGANISM_OPEN_TAP") or ""
_LOC = re.compile(r"^http://(127\.0\.0\.1|localhost|\[::1\]):\d+")
if _tap and _LOC.match(_tap) and _LOC.match(base or "") and "@" not in base:
    base = _LOC.match(_tap).group(0) + base[_LOC.match(base).end():]
key_env = ep.get("key_env") or ""
if key_env and not get(key_env):
    sys.exit(f"[organism] error: open-pipe endpoint '{name}' needs {key_env} in .env")
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from open_limits import output_cap  # noqa: E402
import context_budget  # noqa: E402
import model_probe  # noqa: E402
# Windows: inside a task's jail the PC's loopback servers are reached through forwarded ports (model_probe.inside)
base = model_probe.inside(base)
# The session's context budget (owner 2026-12-14): the context the engine actually loaded (asked from the engine; the
# launch setting when it does not say) minus a buffer (ORGANISM_CONTEXT_BUFFER, default 10%). OpenCode is told that
# budget as the model's context, so prompt, reads, tool output and answers fit inside it in both run modes.
bud = context_budget.budget(root, "open:" + name)
out_cap = output_cap(ep, base, bud["budget"])   # a local model: as much as its budget allows (open_limits.py)
pid = "organism-" + re.sub(r"[^a-z0-9-]", "-", name.lower())
cfg = {"$schema": "https://opencode.ai/config.json", "autoupdate": False, "share": "disabled",
       "provider": {pid: {"npm": "@ai-sdk/openai-compatible", "name": f"organism {name}",
                          "options": {"baseURL": base, "apiKey": "{env:%s}" % key_env if key_env else "none"},
                          "models": {model: {"name": model, "limit": {"context": bud["budget"],
                                                                      "input": bud["budget"],
                                                                      "output": out_cap}}}}},
       "model": f"{pid}/{model}", "small_model": f"{pid}/{model}"}
# OpenCode 1.19.6 compacts at limit.input - compaction.reserved. The session runner ends the session between two steps
# at its end mark (at most 93% of the budget) and the next session continues from HANDOFF.md, so OpenCode's own
# compaction (at compact_at, 95%) is only a fallback, and a longer answer never moves it earlier.
cfg["compaction"] = {"reserved": max(1, bud["budget"] - bud["compact_at"])}
# A model server on this machine answers with headers only when it starts writing (llama-server; measured on the box
# 2026-12-28: no headers while the request waits or the prompt is read). OpenCode 1.19.6 drops a call without headers
# after 300 s (ProviderHeaderTimeoutError) and asks again from the start, so a prompt that takes more than 5 minutes to
# read (a slow or busy Mac, a big window) never got an answer. For a local server OpenCode waits; the turtle's own
# stall watch (no activity for stall_after_sec) still ends a turn whose engine died. Cloud endpoints keep the default.
if re.match(r"^http://(127\.0\.0\.1|localhost|\[::1\]):\d+(/|$)", base or "") and "@" not in base:
    cfg["provider"][pid]["options"]["headerTimeout"] = False
# URGENT signals reach OpenCode sessions through a plugin that runs the same hook as the Claude pipe (both modes).
# as_uri(): a toolkit path with a space ("Coherent Turtle.app") must be percent-encoded; a raw "file:///a b/x.js"
# made OpenCode 1.19.6 hang before its first request (found by the 0.1.7 A1 review, 2026-12-21).
cfg["plugin"] = [(Path(__file__).resolve().parent / "opencode" / "urgent.js").as_uri()]
# A small window (32K or less, the prompt's small_context rule): OpenCode's own start does not fit next to the work
# (measured 8,388 tokens on an 8K model before any work, 2026-12-21), so lean.js replaces its generic system prompt,
# the inlined charter (a pointer instead) and the long tool descriptions. Keyed on the model's window, both run modes.
if context_budget.lean_start(bud):
    cfg["plugin"].append((Path(__file__).resolve().parent / "opencode" / "lean.js").as_uri())
# Small local models: every tool definition costs prompt tokens (and minutes of prefill on a CPU). Members need read,
# write, edit, bash, grep and glob; the rest is off (`question` would wait for a person who is not there).
# Never list patch or multiedit here: OpenCode 1.19.6 maps them to the same "edit" permission as edit and write, so
# switching them off removed edit and write from every session (found 2026-12-21; models wrote files through bash).
cfg["tools"] = {t: False for t in ("todowrite", "todoread", "webfetch", "websearch", "codesearch", "task", "skill",
                                   "question", "batch", "list")}
# Web search and web pages are on unless the owner switched them off (ORGANISM_WEB_SEARCH/FETCH=0: the turtle passes
# Settings > What Turtle can do); the same default whether the turtle or the organism runs the session (audit, owner
# 2026-12-14). websearch is OpenCode's own tool on Exa's hosted search (no key; OPENCODE_ENABLE_EXA set by open.sh).
if (get("ORGANISM_WEB_SEARCH") or "1") != "0":     # on unless switched off (environment, else .env): both run modes
    cfg["tools"]["websearch"] = True
if (get("ORGANISM_WEB_FETCH") or "1") != "0":
    cfg["tools"]["webfetch"] = True
# Folders: when the turtle says which folders a turn may use, OpenCode's file tools refuse every other folder outside
# the working folder (permission external_directory; the model is told plainly). Verified with OpenCode 1.19.6.
try:              # a JSON list (folder names may contain ':'); a plain ':'-separated list is read too
    allowed = json.loads(os.environ.get("ORGANISM_ALLOWED_DIRS") or "[]")
    allowed = [d for d in allowed if isinstance(d, str) and d.startswith("/")]
except ValueError:
    allowed = [d for d in os.environ.get("ORGANISM_ALLOWED_DIRS", "").split(os.pathsep) if d.startswith("/")]
allowed += [os.path.realpath(d) for d in allowed if os.path.realpath(d) not in allowed]   # both forms (/tmp, /private/tmp)
if allowed:
    kit = str(Path(__file__).resolve().parents[2])
    ext = {"*": "deny"}
    for d in allowed + [kit]:
        d = d.rstrip("/") or "/"
        ext[d] = "allow"
        ext[d + "/*"] = "allow"
    cfg["permission"] = {"external_directory": ext}
# 0.1.7 A2: while a planner's parts are open, its own session may not write their files (lib/plan_gate.py; the
# member comes from water.sh). Same rule in both run modes; writes by other means are found when the session ends.
try:
    import plan_gate
    _pm = os.environ.get("ORGANISM_PLAN_MEMBER") or ""
    _deny = plan_gate.opencode_deny(root, _pm) if _pm else {}
except Exception:          # noqa: BLE001  never lose a session over the plan gate
    _deny = {}
if _deny:
    cfg.setdefault("permission", {})["edit"] = {"*": "allow", **_deny}
if bud["budget"] >= 58000 and (root / "CLAUDE.md").is_file():      # 64k model (minus the buffer) or more
    cfg["instructions"] = [str(root / "CLAUDE.md")]   # room for the root charter next to the member's AGENTS.md
print(key_env)
print(json.dumps(cfg, separators=(",", ":")))
print(f"{pid}/{model}")
