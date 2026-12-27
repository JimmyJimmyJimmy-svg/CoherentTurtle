"""locked_exec.py — the first program a task runs AS the tasks account (lib/win/winlocked.py Locked.spawn).

CreateProcessWithLogonW takes a command line of at most 1024 characters (measured: run 52122108116, a turn's
OpenCode command with its prompt -> ERROR_INVALID_PARAMETER). So the account starts this small program with a short
command line; it reads the real command from a file Turtle wrote in the turn's own folder, deletes the file, runs the
command with the same standard handles and environment, and ends with its exit code. Everything it starts stays in
the turn's kill-on-close job (a child inherits it). Windows only; stdlib only.

  locked_exec.py <args file> <sha256>     the file: JSON {"argv": [...]}; run only if its sha256 matches (a file
                                          swapped in the folder before it is read is refused)
"""
from __future__ import annotations

import json
import os
import subprocess
import sys


def _exit(code: int) -> None:
    """End with the child's exact exit code (Windows crash codes such as 0xC0000005 do not survive sys.exit)."""
    import ctypes
    ctypes.windll.kernel32.ExitProcess(ctypes.c_uint(code & 0xFFFFFFFF))


def main(argv: list[str]) -> int:
    import hashlib
    if len(argv) != 2:
        print("usage: locked_exec.py <args file> <sha256>", file=sys.stderr)
        return 2
    p, want = argv
    try:
        with open(p, "rb") as f:
            data = f.read(4_000_000)
    finally:
        try:
            os.unlink(p)
        except OSError:
            pass
    if hashlib.sha256(data).hexdigest() != want.lower():
        print("locked_exec: the command file changed after Turtle wrote it; nothing was run", file=sys.stderr)
        return 2
    try:
        spec = json.loads(data.decode("utf-8"))
    except ValueError:
        spec = None
    cmd = spec.get("argv") if isinstance(spec, dict) else None
    if not isinstance(cmd, list) or not cmd or not all(isinstance(a, str) for a in cmd):
        print("locked_exec: no command", file=sys.stderr)
        return 2
    try:
        rc = subprocess.call(cmd)
    except OSError as e:
        print(f"locked_exec: {cmd[0]} did not start: {e}", file=sys.stderr)
        return 127
    sys.stdout.flush()
    sys.stderr.flush()
    _exit(rc)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
