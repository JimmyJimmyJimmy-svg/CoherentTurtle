"""How to start the toolkit's `organism` command from Python, on every OS.

POSIX: bin/organism itself (a bash script), exactly what call sites used before. Windows cannot start an extensionless
script (CreateProcess: "not a valid Win32 application", measured on windows-latest run 51917869700), so there the
command is the toolkit's pinned Python running bin/organism.py, which reads its command table from bin/organism (one
source: the two cannot drift).

  organism(kit)      -> argv list to put before the command's own arguments
  organism_str(kit)  -> one string for places that store a command line (shell-quoted on POSIX, cmd-quoted on Windows)
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]


def python(kit: Path | str | None = None) -> str:
    """The toolkit's own Python on Windows (.tools/python, which loads lib/win at start), else this interpreter."""
    k = Path(kit) if kit else KIT
    p = k / ".tools" / "python" / "python.exe"
    return str(p) if p.exists() else sys.executable


def organism(kit: Path | str | None = None) -> list[str]:
    k = Path(kit) if kit else KIT
    if os.name == "nt":       # -X utf8: files, pipes and child output in UTF-8, not the PC's code page (cp1252)
        return [python(k), "-X", "utf8", "-B", str(k / "bin" / "organism.py")]
    return [str(k / "bin" / "organism")]


def organism_str(kit: Path | str | None = None) -> str:
    argv = organism(kit)
    if os.name == "nt":
        return subprocess.list2cmdline(argv)
    import shlex
    return " ".join(shlex.quote(a) for a in argv)
