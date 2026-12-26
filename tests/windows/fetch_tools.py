"""Fetch the toolkit's pinned Python for Windows (lib/install/tools.lock, platform windows-x64) into <kit>/.tools/python.

Refuses the file unless its sha256 matches the lock (same rule as install.sh on the Mac). Uses only the standard
library, so any Python can run it once to bootstrap; everything after runs on the pinned one.

  python tests/windows/fetch_tools.py <kit-dir>          -> prints the path of the pinned python.exe
  python tests/windows/fetch_tools.py <kit-dir> --bash   -> also Git for Windows' PortableGit into <kit>/.tools/git
                                                            (bin/organism.py runs bash scripts with its bash.exe)
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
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


def fetch_bash(kit: Path) -> Path:
    """PortableGit (a 7-Zip self-extracting archive) checked against the lock, then unpacked with its own extractor
    into <kit>/.tools/git without any prompt (-y -o<dir>). Returns bin/bash.exe."""
    sha, url = lock_line(kit, "git-bash", "windows-x64")
    dest = kit / ".tools" / "git"
    bash = dest / "bin" / "bash.exe"
    stamp = dest / ".sha256"
    if bash.exists() and stamp.exists() and stamp.read_text().strip() == sha:
        return bash
    with tempfile.TemporaryDirectory() as td:
        sfx = Path(td) / "PortableGit.7z.exe"
        with urllib.request.urlopen(url, timeout=300) as r, open(sfx, "wb") as out:
            shutil.copyfileobj(r, out)
        h = hashlib.sha256()
        with open(sfx, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        if h.hexdigest() != sha:
            raise SystemExit(f"refused: sha256 {h.hexdigest()} != {sha} for {url}")
        tmp = Path(td) / "git"
        subprocess.run([str(sfx), "-y", f"-o{tmp}"], check=True, timeout=900,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        if not (tmp / "bin" / "bash.exe").exists():
            raise SystemExit("PortableGit unpacked without bin/bash.exe")
        if dest.exists():
            shutil.rmtree(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(tmp), str(dest))
    stamp.write_text(sha + "\n")
    return bash


if __name__ == "__main__":
    kit = Path(sys.argv[1]).resolve()
    print(fetch(kit))
    if "--bash" in sys.argv[2:]:
        print(fetch_bash(kit), file=sys.stderr)
