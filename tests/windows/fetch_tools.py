"""Fetch the toolkit's pinned Python for Windows (lib/install/tools.lock, platform windows-x64) into <kit>/.tools/python.

Refuses the file unless its sha256 matches the lock (same rule as install.sh on the Mac). Uses only the standard
library, so any Python can run it once to bootstrap; everything after runs on the pinned one.

  python tests/windows/fetch_tools.py <kit-dir>      -> prints the path of the pinned python.exe
"""
from __future__ import annotations

import hashlib
import shutil
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path


def lock_line(kit: Path, tool: str, plat: str) -> tuple[str, str]:
    for raw in (kit / "lib/install/tools.lock").read_text(encoding="utf-8").splitlines():
        f = raw.split()
        if len(f) == 4 and f[0] == tool and f[1] == plat:
            return f[2], f[3]
    raise SystemExit(f"{tool} {plat} is not in lib/install/tools.lock")


def fetch(kit: Path) -> Path:
    sha, url = lock_line(kit, "python", "windows-x64")
    dest = kit / ".tools" / "python"
    exe = dest / "python.exe"
    stamp = dest / ".sha256"
    if exe.exists() and stamp.exists() and stamp.read_text().strip() == sha:
        write_pth(dest)
        return exe
    with tempfile.TemporaryDirectory() as td:
        arc = Path(td) / "python.tar.gz"
        with urllib.request.urlopen(url, timeout=120) as r, open(arc, "wb") as out:
            shutil.copyfileobj(r, out)
        got = hashlib.sha256(arc.read_bytes()).hexdigest()
        if got != sha:
            raise SystemExit(f"refused: sha256 {got} != {sha} for {url}")
        ex = Path(td) / "x"
        with tarfile.open(arc) as t:
            t.extractall(ex, filter="data")
        if dest.exists():
            shutil.rmtree(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(ex / "python"), str(dest))
    stamp.write_text(sha + "\n")
    write_pth(dest)
    return exe


PTH = ("import os, sys; p = os.path.join(os.path.dirname(os.path.dirname(sys.base_prefix)), 'lib', 'win'); "
       "os.path.isdir(p) and (p in sys.path or sys.path.append(p) or True) and __import__('seedling_win')\n")


def write_pth(dest: Path) -> None:
    """lib/win (Windows stand-ins: fcntl, and seedling_win for os.O_NOFOLLOW) on the pinned Python's path only, found relative to <kit>/.tools/python (sys.base_prefix);
    appended, so nothing Python ships is ever shadowed."""
    sp = dest / "Lib" / "site-packages"
    sp.mkdir(parents=True, exist_ok=True)
    (sp / "seedling-win.pth").write_text(PTH, encoding="utf-8")


if __name__ == "__main__":
    print(fetch(Path(sys.argv[1]).resolve()))
