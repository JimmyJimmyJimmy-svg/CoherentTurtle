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
key_env = ep.get("key_env") or ""
if key_env and not get(key_env):
    sys.exit(f"[organism] error: open-pipe endpoint '{name}' needs {key_env} in .env")
pid = "organism-" + re.sub(r"[^a-z0-9-]", "-", name.lower())
cfg = {"$schema": "https://opencode.ai/config.json", "autoupdate": False, "share": "disabled",
       "provider": {pid: {"npm": "@ai-sdk/openai-compatible", "name": f"organism {name}",
                          "options": {"baseURL": base, "apiKey": "{env:%s}" % key_env if key_env else "none"},
                          "models": {model: {"name": model, "limit": {"context": ep.get("context", 32768),
                                                                      "output": ep.get("output", 8192)}}}}},
       "model": f"{pid}/{model}", "small_model": f"{pid}/{model}"}
# Small local models: every tool definition costs prompt tokens (and minutes of prefill on a CPU). Members need read,
# write, edit, bash, grep and glob; the rest is off (`question` would wait for a person who is not there).
cfg["tools"] = {t: False for t in ("todowrite", "todoread", "webfetch", "websearch", "codesearch", "task", "skill",
                                   "question", "batch", "patch", "list", "multiedit")}
if ep.get("context", 0) >= 65536 and (root / "CLAUDE.md").is_file():
    cfg["instructions"] = [str(root / "CLAUDE.md")]   # room for the root charter next to the member's AGENTS.md
print(key_env)
print(json.dumps(cfg, separators=(",", ":")))
print(f"{pid}/{model}")
