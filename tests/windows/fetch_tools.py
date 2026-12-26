"""Fetch the toolkit's pinned Python for Windows (lib/install/tools.lock, platform windows-x64) into <kit>/.tools/python.

Refuses the file unless its sha256 matches the lock (same rule as install.sh on the Mac). Uses only the standard
library, so any Python can run it once to bootstrap; everything after runs on the pinned one.

  python tests/windows/fetch_tools.py <kit-dir>          -> prints the path of the pinned python.exe
  python tests/windows/fetch_tools.py <kit-dir> --bash   -> also Git for Windows' PortableGit into <kit>/.tools/git
                                                            (bin/organism.py runs bash scripts with its bash.exe),
                                                            and busybox-w32 into <kit>/.tools/busybox (the shell an
                                                            agent uses inside a task's jail)
  <pinned python> tests/windows/fetch_tools.py <kit-dir> --opencode
                                                         -> OpenCode (lib/install/opencode.lock windows-x64, sha512 =
                                                            npm integrity) into <kit>/.tools/opencode/opencode.exe, the
                                                            Mac app's layout, with its pinned plugin packages in
                                                            config-seed/ (lib/install/opencode_deps.py; needs the pinned
                                                            Python: it loads lib/win)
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
    if not (dest / "python3.exe").exists():          # the toolkit's bash scripts call python3 (bin/organism.py)
        os.link(exe, dest / "python3.exe")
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


def fetch_busybox(kit: Path) -> Path:
    """busybox-w32 (the shell and tools an agent uses inside a task's jail): w64devkit's self-extracting archive,
    refused unless its sha256 matches tools.lock, unpacked without prompts; only bin/sh.exe and bin/busybox.exe are
    kept, in <kit>/.tools/busybox/, with bash.exe = sh.exe (OpenCode's OPENCODE_GIT_BASH_PATH) and one hard link of
    busybox.exe per tool it has (cat.exe, ls.exe, ...: busybox picks the tool by its file name). Returns bash.exe."""
    sha, url = lock_line(kit, "busybox", "windows-x64")
    dest = kit / ".tools" / "busybox"
    bash = dest / "bash.exe"
    stamp = dest / ".sha256"
    if bash.exists() and stamp.exists() and stamp.read_text().strip() == sha:
        return bash
    with tempfile.TemporaryDirectory() as td:
        sfx = Path(td) / "w64devkit.7z.exe"
        with urllib.request.urlopen(url, timeout=300) as r, open(sfx, "wb") as out:
            shutil.copyfileobj(r, out)
        h = hashlib.sha256()
        with open(sfx, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        if h.hexdigest() != sha:
            raise SystemExit(f"refused: sha256 {h.hexdigest()} != {sha} for {url}")
        x = Path(td) / "x"
        subprocess.run([str(sfx), "-y", f"-o{x}"], check=True, timeout=900, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        b = x / "w64devkit" / "bin"
        if not (b / "busybox.exe").is_file() or not (b / "sh.exe").is_file():
            raise SystemExit("w64devkit unpacked without bin/busybox.exe and bin/sh.exe")
        tmp = Path(td) / "busybox"
        tmp.mkdir()
        shutil.copyfile(b / "busybox.exe", tmp / "busybox.exe")
        shutil.copyfile(b / "sh.exe", tmp / "sh.exe")
        os.link(tmp / "sh.exe", tmp / "bash.exe")
        names = subprocess.run([str(tmp / "busybox.exe"), "--list"], capture_output=True, text=True, timeout=60,
                               stdin=subprocess.DEVNULL).stdout.split()
        for n in names:
            if n and n.replace("_", "").replace("-", "").isalnum() and not (tmp / f"{n}.exe").exists():
                os.link(tmp / "busybox.exe", tmp / f"{n}.exe")
        if dest.exists():
            shutil.rmtree(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(tmp), str(dest))
    stamp.write_text(sha + "\n")
    return bash


def fetch_opencode(kit: Path, plat: str = "windows-x64") -> Path:
    """OpenCode's npm package for Windows, refused unless its sha512 matches opencode.lock; only bin/opencode.exe is
    taken from it. Then its plugin packages (each sha512-checked) so a first session downloads nothing."""
    import base64
    lines = (kit / "lib/install/opencode.lock").read_text(encoding="utf-8").splitlines()
    ver = next(ln.split()[1] for ln in lines if ln.startswith("version "))
    row = next((ln.split() for ln in lines if ln.split()[:1] == [plat]), None)
    if not row:
        raise SystemExit(f"{plat} is not in lib/install/opencode.lock")
    sri, url = row[1], row[2]
    od = kit / ".tools" / "opencode"
    exe = od / "opencode.exe"
    stamp = od / ".sha512"
    if not (exe.exists() and stamp.exists() and stamp.read_text().strip() == sri):
        with tempfile.TemporaryDirectory() as td:
            tgz = Path(td) / "oc.tgz"
            with urllib.request.urlopen(url, timeout=300) as r, open(tgz, "wb") as out:
                shutil.copyfileobj(r, out)
            h = hashlib.sha512()
            with open(tgz, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            got = "sha512-" + base64.b64encode(h.digest()).decode()
            if got != sri:
                raise SystemExit(f"refused: {got} != {sri} for {url}")
            with tarfile.open(tgz) as t:
                m = t.getmember("package/bin/opencode.exe")
                if not m.isfile():
                    raise SystemExit("the OpenCode package has no bin/opencode.exe file")
                t.extract(m, td, filter="data")
            if od.exists():
                shutil.rmtree(od)
            od.mkdir(parents=True)
            shutil.move(str(Path(td) / "package" / "bin" / "opencode.exe"), str(exe))
        (od / "VERSION").write_text(ver + "\n")
        stamp.write_text(sri + "\n")
    seed = od / "config-seed"
    if not (seed / "MANIFEST.sha256").is_file():
        sys.path.insert(0, str(kit / "lib" / "install"))
        import opencode_deps
        with tempfile.TemporaryDirectory() as cache:
            opencode_deps.fetch(plat, seed, Path(cache), kit / "lib" / "install" / "opencode_config")
    return exe


if __name__ == "__main__":
    kit = Path(sys.argv[1]).resolve()
    if "--opencode" in sys.argv[2:]:
        print(fetch_opencode(kit))
        sys.exit(0)
    print(fetch(kit))
    if "--bash" in sys.argv[2:]:
        print(fetch_bash(kit), file=sys.stderr)
        print(fetch_busybox(kit), file=sys.stderr)
