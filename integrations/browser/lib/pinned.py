#!/usr/bin/env python3
"""pinned.py — install the browser checks without Node.js, npm or Homebrew: every file pinned and sha256-checked.

  organism browser setup [--pinned]     (always this path on a Mac; on Linux when Node.js is missing, or with --pinned)
  python3 integrations/browser/lib/pinned.py setup | status [--json]

Downloads, from lib/install/browser.lock, into <data folder>/browser (default ~/.local/share/seedling/browser):
  node-<ver>/bin/node                        Node.js from nodejs.org (only the node binary and its LICENSE are kept)
  playwright-core-<ver>/node_modules/playwright-core
                                             the npm registry tarball of the version integrations/browser/package.json pins
  ms-playwright/chromium_headless_shell-<rev>/chrome-headless-shell-<platform>/
                                             Chrome Headless Shell, unpacked in the layout Playwright looks for
                                             (PLAYWRIGHT_BROWSERS_PATH), so Playwright's own downloader is never run
The `browser` wrapper finds these by itself. Nothing is written into the toolkit (inside the Mac app it is read-only).
Stdlib only; downloads, resume and sha256 checks are core/model/model.py's (download, _untar, plat, data_home, lock).
Environment: SEEDLING_DATA_HOME, SEEDLING_BROWSER_LOCK (another lock file), SEEDLING_ENGINE_PLATFORM (tests).
Exit: 0 ok, 1 failed (nothing half-installed is left in place; an interrupted download resumes on the next run),
2 usage.
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True
KIT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(KIT / "core" / "model"))
import model as M  # noqa: E402  (download, _untar, plat, data_home, lock: one implementation of pinned downloads)

# The folder inside each Chrome Headless Shell zip = the folder Playwright 1.59 expects (registry EXECUTABLE_PATHS).
SHELL_DIR = {"darwin-arm64": "chrome-headless-shell-mac-arm64", "darwin-x64": "chrome-headless-shell-mac-x64",
             "linux-x64": "chrome-headless-shell-linux64"}
SHELL_EXE = "chrome-headless-shell"


def lock_file() -> Path:
    return Path(os.environ.get("SEEDLING_BROWSER_LOCK") or KIT / "lib" / "install" / "browser.lock")


def home() -> Path:
    return M.data_home() / "browser"


def places(vers: dict) -> dict:
    h = home()
    return {"node": h / f"node-{vers['node']}",
            "playwright-core": h / f"playwright-core-{vers['playwright-core']}",
            "browsers": h / "ms-playwright",
            "chromium": h / "ms-playwright" / f"chromium_headless_shell-{vers['chromium-headless-shell']}"}


def installed(vers: dict, pl: str) -> dict:
    p = places(vers)
    return {"node": (p["node"] / ".complete").is_file() and os.access(p["node"] / "bin" / "node", os.X_OK),
            "playwright-core": (p["playwright-core"] / ".complete").is_file(),
            "chromium": (p["chromium"] / "INSTALLATION_COMPLETE").is_file()
            and os.access(p["chromium"] / SHELL_DIR.get(pl, "?") / SHELL_EXE, os.X_OK)}


def _safe_name(name: str) -> bool:
    parts = Path(name).parts
    return bool(parts) and not name.startswith(("/", "\\")) and ".." not in parts and "\\" not in name


def unzip(zf_path: Path, into: Path) -> None:
    """Unpack a zip below `into`: plain files and folders only (no links, no absolute or '..' names); the execute bit
    is kept from the zip's Unix mode (Python's zipfile drops it)."""
    with zipfile.ZipFile(zf_path) as z:
        infos = z.infolist()
        for i in infos:
            mode = i.external_attr >> 16
            if not _safe_name(i.filename) or (mode and not (stat.S_ISREG(mode) or stat.S_ISDIR(mode) or i.is_dir())):
                raise SystemExit(f"REFUSED: the archive holds an unsafe entry ({i.filename}); nothing installed")
        for i in infos:
            dest = into / i.filename
            if i.is_dir():
                dest.mkdir(parents=True, exist_ok=True)
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            with z.open(i) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out, 1 << 20)
            os.chmod(dest, 0o755 if (i.external_attr >> 16) & 0o111 else 0o644)


def untar_node(tgz: Path, into: Path) -> None:
    """Take only <top>/bin/node and <top>/LICENSE from a nodejs.org tarball (npm and its links are not needed)."""
    with tarfile.open(tgz) as t:
        tops = {m.name.split("/", 1)[0] for m in t.getmembers()}
        if len(tops) != 1:
            raise SystemExit("REFUSED: the Node.js archive is not one folder; nothing installed")
        top = tops.pop()
        for rel, mode in (("bin/node", 0o755), ("LICENSE", 0o644)):
            try:
                m = t.getmember(f"{top}/{rel}")
            except KeyError:
                raise SystemExit(f"the Node.js archive has no {rel}; nothing installed") from None
            if not m.isreg():
                raise SystemExit(f"REFUSED: {rel} in the Node.js archive is not a plain file; nothing installed")
            dest = into / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            with t.extractfile(m) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out, 1 << 20)
            os.chmod(dest, mode)


def _row(rows: dict, tool: str, pl: str) -> tuple[str, str]:
    r = rows.get((tool, pl)) or rows.get((tool, "any"))
    if not r:
        raise SystemExit(f"browser setup: no pinned {tool} for {pl} in {lock_file()} "
                         f"(pinned: {', '.join(sorted(p for t, p in rows if t == tool))})")
    return r


def _put(stage: Path, dest: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    os.replace(stage, dest)
    if sys.platform == "darwin":   # files fetched here carry no download mark; clear any a copied folder brought
        subprocess.run(["xattr", "-dr", "com.apple.quarantine", str(dest)], capture_output=True)


def setup() -> int:
    vers, rows = M.lock(str(lock_file()))     # (an absolute path: model.lock reads that file)
    pl = M.plat()
    if pl not in SHELL_DIR:
        raise SystemExit(f"browser setup: no pinned browser build for {pl} (pinned: {', '.join(SHELL_DIR)}). "
                         "Install Node.js 18+ and run: organism browser setup --npm")
    home().mkdir(parents=True, exist_ok=True)
    import fcntl
    lk = open(home() / ".setup.lock", "a")
    fcntl.flock(lk, fcntl.LOCK_EX)          # one setup at a time (review D-m1); a second waits, then finds it done
    for old in home().glob(".setup-*"):     # staging left by a killed run (D-m2)
        shutil.rmtree(old, ignore_errors=True)
    p, have = places(vers), installed(vers, pl)
    tmp = Path(tempfile.mkdtemp(prefix=".setup-", dir=home()))
    dl = home() / ".downloads"          # kept between runs, so an interrupted download resumes (model.download's .part)
    dl.mkdir(exist_ok=True)

    def fetch(url: str, sha: str, quiet: bool = False) -> Path:
        f = dl / url.rsplit("/", 1)[-1]
        M.download(url, f, sha, quiet=quiet)
        return f
    try:
        if have["node"]:
            print(f"browser setup: Node.js {vers['node']} already installed")
        else:
            sha, url = _row(rows, "node", pl)
            print(f"browser setup: Node.js {vers['node']} ({pl}, ~55 MB download, keeps the node binary only; sha256 checked)")
            f = fetch(url, sha)
            stage = tmp / "node"
            untar_node(f, stage)
            (stage / ".complete").write_text(f"node {vers['node']} {pl} {sha}\n")
            _put(stage, p["node"])
        if have["playwright-core"]:
            print(f"browser setup: playwright-core {vers['playwright-core']} already installed")
        else:
            sha, url = _row(rows, "playwright-core", pl)
            print(f"browser setup: playwright-core {vers['playwright-core']} (~2.5 MB; sha256 checked)")
            f = fetch(url, sha, quiet=True)
            stage = tmp / "pw"
            pkg = stage / "node_modules" / "playwright-core"
            pkg.mkdir(parents=True)
            M._untar(f, pkg)
            got = json.loads((pkg / "package.json").read_text()).get("version")
            if got != vers["playwright-core"]:
                raise SystemExit(f"the playwright-core download is version {got}, not {vers['playwright-core']}; "
                                 "nothing installed")
            want = {b["name"]: b["revision"] for b in json.loads((pkg / "browsers.json").read_text())["browsers"]}
            if want.get("chromium-headless-shell") != vers["chromium-headless-shell"]:
                raise SystemExit(f"playwright-core {got} expects Chrome Headless Shell revision "
                                 f"{want.get('chromium-headless-shell')}, the lock pins {vers['chromium-headless-shell']}; "
                                 "update lib/install/browser.lock; nothing installed")
            (stage / ".complete").write_text(f"playwright-core {got} {sha}\n")
            _put(stage, p["playwright-core"])
        if have["chromium"]:
            print(f"browser setup: Chrome Headless Shell {vers.get('chrome-for-testing', '')} already installed")
        else:
            sha, url = _row(rows, "chromium-headless-shell", pl)
            print(f"browser setup: Chrome Headless Shell {vers.get('chrome-for-testing', '')} "
                  f"(revision {vers['chromium-headless-shell']}, {pl}, ~100 MB; sha256 checked)")
            f = fetch(url, sha)
            stage = tmp / "shell"
            stage.mkdir()
            unzip(f, stage)
            exe = stage / SHELL_DIR[pl] / SHELL_EXE
            if not (exe.is_file() and os.access(exe, os.X_OK)):
                raise SystemExit(f"the browser download has no {SHELL_DIR[pl]}/{SHELL_EXE}; nothing installed")
            (stage / "INSTALLATION_COMPLETE").write_text("")       # Playwright's own marker for a finished install
            _put(stage, p["chromium"])
        shutil.rmtree(dl, ignore_errors=True)       # everything installed: the archives are not needed any more
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"browser setup: done ({home()}). Next: organism browser doctor")
    return 0


def status(as_json: bool) -> int:
    vers, _ = M.lock(str(lock_file()))
    pl = M.plat()
    have = installed(vers, pl)
    p = places(vers)
    out = {"platform": pl, "home": str(home()), "versions": vers, "installed": have,
           "node": str(p["node"] / "bin" / "node"),
           "playwright_core": str(p["playwright-core"] / "node_modules" / "playwright-core"),
           "browsers_path": str(p["browsers"])}
    if as_json:
        print(json.dumps(out, indent=1))
    else:
        for k, v in have.items():
            print(f"{'ok  ' if v else 'no  '} {k} {vers.get(k if k != 'chromium' else 'chrome-for-testing', '')}")
        print(f"info {home()}")
    return 0 if all(have.values()) else 1


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0 if argv else 2
    cmd, rest = argv[0], argv[1:]
    rest = [a for a in rest if a != "--pinned"]
    if cmd == "setup" and not rest:
        return setup()
    if cmd == "status" and rest in ([], ["--json"]):
        return status(bool(rest))
    print(f"pinned.py: usage: setup | status [--json]  (got: {' '.join(argv)})", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
