#!/usr/bin/env python3
"""organism pipe — which agent CLI ("pipe") each member's sessions run on. One store: .organism/registry.json.

  organism pipe [show] [--json]          the default pipe and each member's choice (and what it resolves to)
  organism pipe default <pipe>           set the organism's default pipe
  organism pipe set <member-id> <pipe>   give one member its own pipe; <pipe> = default makes it follow the default
  organism pipe set --all default        every member (except pipe_locked ones) follows the default

Pipes: claude | codex | gemini | antigravity | open | open:<endpoint>. A member whose registry `pipe` is "default"
uses the organism's `default_pipe` (claude when unset). `organism water` resolves the same way (--pipe and
ORGANISM_PIPE_OVERRIDE still win for one run). The console's AI-provider settings call the functions below, so the
CLI and the console always agree. Owner only: refused inside a member session.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import reg  # noqa: E402
from reg import oc  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import organism_events as events  # noqa: E402


class PipeError(Exception):
    pass


def show(root: Path) -> dict:
    r = reg.load(root)
    return {"default": reg.default_pipe(r),
            "members": [{"id": m["id"], "choice": m.get("pipe") or reg.FOLLOW, "pipe": reg.effective_pipe(r, m),
                         "follows_default": (m.get("pipe") or reg.FOLLOW) == reg.FOLLOW,
                         "locked": bool(m.get("pipe_locked")), "status": m.get("status", "ACTIVE")}
                        for m in r.get("members", [])]}


def set_default(root: Path, pipe: str, actor: str = "owner", via: str = "cli") -> dict:
    pipe = (pipe or "").strip()
    if not reg.pipe_ok(pipe, allow_follow=False):
        raise PipeError(f"unknown pipe '{pipe}' (claude, codex, gemini, antigravity, open or open:<endpoint>)")
    with reg.locked(root):
        r = reg.load(root)
        old = reg.default_pipe(r)
        r["default_pipe"] = pipe
        reg.save(r, root)
    events.emit(root, "member_changed", setting="default_pipe", value=pipe, previous=old, by=actor, via=via)
    return {"ok": True, "default": pipe, "previous": old}


def set_member(root: Path, member: str, pipe: str, actor: str = "owner", via: str = "cli") -> dict:
    pipe = (pipe or "").strip()
    if not reg.pipe_ok(pipe):
        raise PipeError(f"unknown pipe '{pipe}' (default, claude, codex, gemini, antigravity, open or open:<endpoint>)")
    changed = []
    with reg.locked(root):
        r = reg.load(root)
        if member == "--all":
            if pipe != reg.FOLLOW:
                raise PipeError("--all only takes 'default' (give members their own pipe one at a time)")
            targets = [m for m in r["members"] if not m.get("pipe_locked")]
        else:
            m = reg.get(r, member)
            if m is None:
                raise PipeError(f"no member '{member}'")
            targets = [m]
        for m in targets:
            old = m.get("pipe") or reg.FOLLOW
            if old != pipe:
                m["pipe"] = pipe
                changed.append((m["id"], old))
        if changed:
            reg.save(r, root)
        eff = {m["id"]: reg.effective_pipe(r, m) for m in targets}
    for mid, old in changed:
        events.emit(root, "member_changed", member=mid, setting="pipe", value=pipe, previous=old, by=actor, via=via)
    return {"ok": True, "changed": [c[0] for c in changed], "pipe": pipe, "effective": eff}


def main(argv: list[str]) -> int:
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    root = oc.org_root()
    as_json = "--json" in argv
    argv = [a for a in argv if a != "--json"]
    cmd = argv[0] if argv else "show"
    try:
        if cmd == "show":
            s = show(root)
            if as_json:
                print(json.dumps(s, indent=2))
            else:
                print(f"default pipe: {s['default']}")
                for m in s["members"]:
                    how = "follows the default" if m["follows_default"] else "own choice"
                    print(f"  {m['id']:<24} {m['pipe']:<14} ({how}{', locked' if m['locked'] else ''})")
            return 0
        oc.refuse_in_member_session("organism pipe " + cmd)
        if cmd == "default" and len(argv) == 2:
            res = set_default(root, argv[1])
        elif cmd == "set" and len(argv) == 3:
            res = set_member(root, argv[1], argv[2])
        else:
            oc.die("usage: organism pipe [show] | default <pipe> | set <member-id>|--all <pipe|default>", 2)
            return 2
    except PipeError as e:
        oc.die(str(e))
        return 1
    print(json.dumps(res, indent=2) if as_json else
          (f"default pipe: {res['previous']} -> {res['default']}" if "default" in res else
           f"pipe {res['pipe']}: changed {', '.join(res['changed']) or 'nothing'}; runs on "
           + ", ".join(f"{k}={v}" for k, v in res["effective"].items())))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
