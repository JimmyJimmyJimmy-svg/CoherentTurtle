#!/usr/bin/env python3
"""The owner can name their turtle (owner 2026-12: "Users should be able to name their turtle"): `organism turtle set
name "..."` stores it with the turtle's other owner settings, `app-state` and `status` carry it, a member session
cannot rename it, names that cannot be shown on one line are refused, and an unset name reads as "Turtle".

Hermetic: a temp organism and temp state dirs; no loop, no AI session, no model.
  python3 tests/runtime/test_turtle_name.py
"""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
W = Path(tempfile.mkdtemp(prefix="test-turtle-name-")).resolve()
FAILS: list[str] = []
N = 0


def check(name: str, cond: bool, detail="") -> None:
    global N
    N += 1
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f"\n       {str(detail)[:700]}"))
    if not cond:
        FAILS.append(name)


def main() -> int:
    env = {k: v for k, v in os.environ.items()
           if k not in ("ORGANISM_ROOT", "WATERING_DOMAIN", "ORGANISM_MEMBER", "ORGANISM_TURN")}
    env.update({"HOME": str(W / "home"), "SEEDLING_DATA_HOME": str(W / "data"), "XDG_STATE_HOME": str(W / "state"),
                "ORGANISM_MACHINE_DIR": str(W / "state" / "m")})
    (W / "home").mkdir()
    root = W / "org"
    r = subprocess.run([*organism_cmd.organism(KIT), "init", str(root)], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    env["ORGANISM_ROOT"] = str(root)

    def org(*args, extra=None):
        return subprocess.run([*organism_cmd.organism(KIT), *args], env={**env, **(extra or {})}, cwd=str(root),
                              capture_output=True, text=True, timeout=120)

    def app_name():
        r = org("turtle", "app-state")
        try:
            return json.loads(r.stdout).get("turtle_name")
        except ValueError:
            return f"(not JSON: {r.stdout[-200:]} {r.stderr[-200:]})"

    # default: never set
    check("default: app-state says Turtle", app_name() == "Turtle", app_name())

    # the owner names it; app-state, status and the settings list carry it
    r = org("turtle", "set", "name", "  Shelly   the  Brave ")
    check("set: the owner can name it", r.returncode == 0, r.stdout + r.stderr)
    check("set: spaces trimmed and runs of space made one", app_name() == "Shelly the Brave", app_name())
    r = org("turtle", "status")
    check("status: the first line uses the name", r.stdout.startswith("Shelly the Brave: mode "), r.stdout[:300])
    r = org("turtle", "set")
    check("set (no args): the name is listed with the other settings", "name = Shelly the Brave" in r.stdout, r.stdout)

    # a member session cannot rename it
    r = org("turtle", "set", "name", "Mallory", extra={"ORGANISM_TURN": "t-test"})
    check("member: refused", r.returncode != 0 and "owner" in (r.stderr + r.stdout), r.stdout + r.stderr)
    check("member: the name is unchanged", app_name() == "Shelly the Brave", app_name())

    # names that cannot be one: refused, the old name stays
    bad = {"empty": "   ", "too long": "x" * 25, "newline": "Shel\nly", "tab": "Shel\tly", "escape": "Sh\x1b[31mly",
           "direction override": "Shel‮ly"}
    for what, v in bad.items():
        r = org("turtle", "set", "name", v)
        check(f"bad name ({what}): refused", r.returncode != 0 and "name:" in r.stderr, (r.returncode, r.stderr))
    check("bad names: the name is unchanged", app_name() == "Shelly the Brave", app_name())

    # limits: 24 visible characters is fine; accents and emoji count as what you see
    r = org("turtle", "set", "name", "y" * 24)
    check("24 characters: accepted", r.returncode == 0 and app_name() == "y" * 24, (r.stderr, app_name()))
    r = org("turtle", "set", "name", "Zoé \U0001F422")
    check("accents and emoji: accepted as typed", r.returncode == 0 and app_name() == "Zoé \U0001F422",
          (r.stderr, app_name()))

    # the loop's own sentences use it
    sys.path.insert(0, str(KIT / "core" / "turtle"))
    os.environ.update({k: env[k] for k in ("HOME", "SEEDLING_DATA_HOME", "XDG_STATE_HOME", "ORGANISM_MACHINE_DIR")})
    import turtle as T
    org("turtle", "set", "name", "Shelly")
    w = T.ended_why(root, {}, "not_started", None, None, 0)
    check("reasons: a task that never started names the turtle", (w.get("reason") or "").startswith("Shelly stopped"), w)

    # a hand-edited setting that is not a name reads as Turtle (the app never shows a broken name)
    p = T.sdir(root) / "control.json"
    c = json.loads(p.read_text())
    c["settings"]["name"] = "bad\nname"
    p.write_text(json.dumps(c))
    check("hand-edited bad name: read as Turtle", app_name() == "Turtle", app_name())

    # none: back to the default
    org("turtle", "set", "name", "Shelly")
    r = org("turtle", "set", "name", "none")
    check("none: back to Turtle", r.returncode == 0 and app_name() == "Turtle", (r.stderr, app_name()))

    print(f"\n{N - len(FAILS)}/{N} checks passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
