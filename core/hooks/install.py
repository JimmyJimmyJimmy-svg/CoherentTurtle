#!/usr/bin/env python3
"""organism hooks install [--check]

Writes the toolkit's PreToolUse hooks into .claude/settings.json of the organism root AND of every member directory
(a session started in a member directory reads that directory's project settings). Project level only: never
~/.claude. Other settings and other hooks in those files are kept; only entries pointing at this toolkit's
core/hooks/ are replaced. --check exits 1 if any member directory lacks the current hooks.

Hooks: urgency_hook.sh (every tool call: delivers signed URGENT signals) and refocus_hook.sh (Bash|Write|Edit:
rule-citation banner; denies a new wall without anti_binder).
"""
from __future__ import annotations

import json
import shlex
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(KIT / "lib"), str(KIT / "core" / "registry")]
import organism_common as oc  # noqa: E402

MARK = str(KIT / "core" / "hooks") + "/"


def wanted(root: Path) -> list[dict]:
    # the resolved path: the same organism reached through a symlink (macOS /var -> /private/var, a linked home
    # folder) must give the same hooks, or doctor reports them stale (GitHub macOS runners, D9)
    env = "ORGANISM_ROOT=" + shlex.quote(str(Path(root).resolve()))
    cmd = lambda h: f"{env} bash {shlex.quote(MARK + h)}"
    return [
        {"matcher": "*", "hooks": [{"type": "command", "command": cmd("urgency_hook.sh")}]},
        {"matcher": "Bash|Write|Edit", "hooks": [{"type": "command", "command": cmd("refocus_hook.sh")}]},
    ]


def _ours(entry: dict) -> bool:
    return any("/core/hooks/urgency_hook.sh" in h.get("command", "") or "/core/hooks/refocus_hook.sh" in h.get("command", "")
               for h in entry.get("hooks", []))


def merged(settings: dict, root: Path) -> dict:
    s = json.loads(json.dumps(settings))
    pre = [e for e in s.setdefault("hooks", {}).get("PreToolUse", []) if not _ours(e)]
    s["hooks"]["PreToolUse"] = wanted(root) + pre
    return s


def _merged_as_written(settings: dict, root: Path) -> dict:
    """Hooks written before paths were resolved carry the organism path as it was given: still current."""
    s = json.loads(json.dumps(settings))
    env = "ORGANISM_ROOT=" + shlex.quote(str(root))
    cmd = lambda h: f"{env} bash {shlex.quote(MARK + h)}"
    pre = [e for e in s.setdefault("hooks", {}).get("PreToolUse", []) if not _ours(e)]
    s["hooks"]["PreToolUse"] = [
        {"matcher": "*", "hooks": [{"type": "command", "command": cmd("urgency_hook.sh")}]},
        {"matcher": "Bash|Write|Edit", "hooks": [{"type": "command", "command": cmd("refocus_hook.sh")}]}] + pre
    return s


def member_dirs(root: Path) -> list[Path]:
    try:
        reg = json.loads((root / ".organism" / "registry.json").read_text())
    except (OSError, ValueError):
        return [root]
    out = []
    for m in reg.get("members", []):
        d = (root / m.get("dir", ".")).resolve()
        if d not in out:
            out.append(d)
    return out or [root]


def install(root: Path, dirs: list[Path] | None = None) -> list[Path]:
    changed = []
    for d in dirs or member_dirs(root):
        p = d / ".claude" / "settings.json"
        try:
            cur = json.loads(p.read_text()) if p.exists() else {}
        except ValueError:
            oc.die(f"{p} does not parse; fix it by hand, then rerun")
        new = merged(cur, root)
        if new != cur:
            oc.atomic_write(p, json.dumps(new, indent=2) + "\n")
            changed.append(p)
    return changed


def check(root: Path) -> list[str]:
    bad = []
    for d in member_dirs(root):
        p = d / ".claude" / "settings.json"
        try:
            cur = json.loads(p.read_text())
        except (OSError, ValueError):
            bad.append(f"{p}: missing or unreadable")
            continue
        if merged(cur, root) != cur and _merged_as_written(cur, root) != cur:
            bad.append(f"{p}: hooks missing or stale")
    return bad


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    root = oc.org_root()
    if argv[0] == "install":
        if "--check" in argv:
            bad = check(root)
            for b in bad:
                print(f"hooks: {b}")
            print("hooks: OK" if not bad else "hooks: STALE (run: organism hooks install)")
            return 1 if bad else 0
        for p in install(root):
            print(f"hooks: wrote {p.relative_to(root) if root in p.parents else p}")   # python 3.8: Path has no relative-to test
        print("hooks: installed")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
