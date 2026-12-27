"""locked_exec.py — the first program a task runs AS the tasks account (lib/win/winlocked.py Locked.spawn).

CreateProcessWithLogonW takes a command line of at most 1024 characters (measured: run 52122108116, a turn's
OpenCode command with its prompt -> ERROR_INVALID_PARAMETER). So the account starts this small program with a short
command line; it reads the real command from a file Turtle wrote in the turn's own folder, deletes the file, runs the
command with the same standard handles and environment, and ends with its exit code. Everything it starts stays in
the turn's kill-on-close job (a child inherits it). Windows only; stdlib only.

  locked_exec.py <args file>     the file: JSON {"argv": [...]}
"""
from __future__ import annotations

import json
import os
import subprocess
import sys


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: locked_exec.py <args file>", file=sys.stderr)
        return 2
    p = argv[0]
    try:
        with open(p, encoding="utf-8") as f:
            spec = json.load(f)
    finally:
        try:
            os.unlink(p)
        except OSError:
            pass
    cmd = spec.get("argv") if isinstance(spec, dict) else None
    if not isinstance(cmd, list) or not cmd or not all(isinstance(a, str) for a in cmd):
        print("locked_exec: no command", file=sys.stderr)
        return 2
    try:
        return subprocess.call(cmd)
    except OSError as e:
        print(f"locked_exec: {cmd[0]} did not start: {e}", file=sys.stderr)
        return 127


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
