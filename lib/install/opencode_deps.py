#!/usr/bin/env python3
"""OpenCode's plugin packages, pinned and shipped, so a first session downloads nothing.

Why: OpenCode installs `@opencode-ai/plugin` (and ~25 packages under it, one with a native module) into every config
folder it loads, the first time, from the npm registry. Measured on 1.19.6 (bench v5, 2026-12-22): ~120 MB, minutes
on a busy machine, versions resolved at that moment. OpenCode skips that install when the folder already has
node_modules and its package-lock.json names every dependency package.json asks for (Npm.install in 1.19.6). Turtle's
own plugins (lib/pipes/opencode/*.js) import only Node built-ins; the packages are there so OpenCode does not fetch
them.

  opencode_deps.py fetch --platform darwin-arm64 --dest <dir> [--cache DIR]
      Build time (mac/build/fetch_pinned.py) and install.sh: lay out <dir>/{package.json,package-lock.json,
      node_modules/} from lib/install/opencode_config/package-lock.json. Every package is downloaded from the npm
      registry and refused unless its sha512 matches the lock; only the packages for that platform; no install
      scripts, no .bin links. Writes <dir>/MANIFEST.sha256.
  opencode_deps.py seed --bin <opencode> [--cwd DIR | --config-dir DIR]
      Before an OpenCode session (core/water/water.sh): every folder OpenCode will load (its global config folder
      ${XDG_CONFIG_HOME:-~/.config}/opencode, existing .opencode folders from DIR up, ~/.opencode, OPENCODE_CONFIG_DIR)
      that has no node_modules gets the set shipped next to the binary (<dir of opencode>/config-seed), after its
      manifest is checked (a corruption check; the app's signature is what vouches for the files). A folder with its
      own packages, a package.json other than ours or a lock naming other packages is left alone (the person's own
      OpenCode set-up). Each folder is locked while seeded; a copy left by a stopped session is removed after 15 minutes.
      Prints one line saying what it did; exit 0 unless asked something malformed.
  opencode_deps.py manifest <dir>
      Rewrite <dir>/MANIFEST.sha256 (mac/build/build_app.sh, after code signing changed the native file; the app's
      signature covers the result).
"""
from __future__ import annotations

import argparse
import base64
import fcntl
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOCK_DIR = HERE / "opencode_config"
SEED = "config-seed"
REGISTRY = "https://registry.npmjs.org/"
# platform (lib/install/opencode.lock names) -> npm os/cpu
PLATFORMS = {"darwin-arm64": ("darwin", "arm64"), "darwin-x64": ("darwin", "x64"),
             "darwin-x64-baseline": ("darwin", "x64"), "linux-x64": ("linux", "x64"),
             "linux-x64-baseline": ("linux", "x64"), "linux-x64-musl": ("linux", "x64"),
             "linux-x64-baseline-musl": ("linux", "x64"), "linux-arm64": ("linux", "arm64"),
             "linux-arm64-musl": ("linux", "arm64"), "windows-x64": ("win32", "x64"),
             "windows-x64-baseline": ("win32", "x64")}


def _sri(p: Path) -> str:
    h = hashlib.sha512()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return "sha512-" + base64.b64encode(h.digest()).decode()


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _deps(pkg: dict) -> set[str]:
    out: set[str] = set()
    for k in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
        out |= set((pkg.get(k) or {}).keys())
    return out


def _matches(entry: dict, osn: str, cpu: str) -> bool:
    def ok(vals, want):
        if not vals:
            return True
        neg = [v[1:] for v in vals if v.startswith("!")]
        pos = [v for v in vals if not v.startswith("!")]
        return want not in neg and (not pos or want in pos)
    return ok(entry.get("os"), osn) and ok(entry.get("cpu"), cpu)


def manifest(root: Path) -> list[tuple[str, str]]:
    rows = []
    for p in sorted(root.rglob("*")):
        if p.is_symlink():
            raise SystemExit(f"opencode_deps: REFUSED: link in the package set ({p.relative_to(root)})")
        if p.is_file() and p.name != "MANIFEST.sha256":
            rows.append((p.relative_to(root).as_posix(), _sha256(p)))
    return rows


def fetch(platform: str, dest: Path, cache: Path, lock_dir: Path = LOCK_DIR, oc_lock: Path | None = None) -> int:
    if platform not in PLATFORMS:
        raise SystemExit(f"opencode_deps: unknown platform {platform}")
    osn, cpu = PLATFORMS[platform]
    lock = json.loads((lock_dir / "package-lock.json").read_text())
    pkg = json.loads((lock_dir / "package.json").read_text())
    oc_ver = next((ln.split()[1] for ln in (oc_lock or HERE / "opencode.lock").read_text().splitlines()
                   if ln.startswith("version ")), None)
    want = (pkg.get("dependencies") or {}).get("@opencode-ai/plugin")
    if want != oc_ver:     # the plugin package goes with the OpenCode version; a bump must re-pin both
        raise SystemExit(f"opencode_deps: REFUSED: package.json pins @opencode-ai/plugin {want}, "
                         f"opencode.lock is {oc_ver}; re-pin lib/install/opencode_config")
    if _deps(pkg) - set(((lock.get("packages") or {}).get("") or {}).get("dependencies") or {}):
        raise SystemExit("opencode_deps: REFUSED: package.json and package-lock.json disagree")
    sys.path.insert(0, str(HERE.parent.parent / "core" / "model"))
    import model    # the toolkit's own safe unpack (no '..', no links out, no devices)
    cache.mkdir(parents=True, exist_ok=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".oc-deps-", dir=dest.parent))
    try:
        n = 0
        for path, e in sorted((lock.get("packages") or {}).items()):
            if not path:
                continue
            if not path.startswith("node_modules/") or ".." in Path(path).parts:
                raise SystemExit(f"opencode_deps: REFUSED: odd lock path {path}")
            if not _matches(e, osn, cpu):
                if e.get("optional"):
                    continue
                raise SystemExit(f"opencode_deps: {path} has no build for {platform}")
            url, sri = e.get("resolved", ""), e.get("integrity", "")
            if not url.startswith(REGISTRY) or not sri.startswith("sha512-"):
                raise SystemExit(f"opencode_deps: REFUSED: {path} is not a pinned registry package")
            tgz = cache / (hashlib.sha256(url.encode()).hexdigest()[:16] + "-" + url.rsplit("/", 1)[-1])
            if not (tgz.is_file() and _sri(tgz) == sri):
                part = tgz.with_name(tgz.name + ".part")
                with urllib.request.urlopen(url, timeout=120) as r, open(part, "wb") as f:
                    shutil.copyfileobj(r, f)
                if _sri(part) != sri:
                    part.unlink()
                    raise SystemExit(f"opencode_deps: REFUSED: {path} does not match its pinned sha512")
                os.replace(part, tgz)
            into = work / path
            into.mkdir(parents=True, exist_ok=True)
            model._untar(tgz, into, strip=1)
            n += 1
        for name in ("package.json", "package-lock.json"):
            shutil.copyfile(lock_dir / name, work / name)
        for p in work.rglob("*"):         # modes as npm leaves them under a 022 umask (some tarballs carry 0666)
            if p.is_dir():
                os.chmod(p, 0o755)
            elif p.is_file():
                os.chmod(p, 0o755 if os.stat(p).st_mode & 0o100 else 0o644)
        rows = manifest(work)
        (work / "MANIFEST.sha256").write_text("".join(f"{h}  {p}\n" for p, h in rows))
        if dest.exists():
            shutil.rmtree(dest)
        os.replace(work, dest)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(f"opencode_deps: {n} packages for {platform} (sha512 ok) -> {dest}")
    return 0


def _bin_path(b: str) -> Path | None:
    """The real OpenCode binary. A bare name is looked up on PATH skipping Turtle's command shims (core/turtle/shims),
    which stand in for the agent CLIs inside a turn and are not where the packages live."""
    if "/" in b:
        return Path(b).resolve()
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if not d or Path(d).resolve().as_posix().endswith("core/turtle/shims"):
            continue
        c = Path(d) / b
        if c.is_file() and os.access(c, os.X_OK):
            return c.resolve()
    return None


def config_dirs(cwd: Path | None) -> list[Path]:
    """The folders OpenCode 1.19.6 loads and installs into (ConfigPaths.directories): its global config folder (made
    if missing), every existing .opencode from cwd up (OpenCode stops at the git worktree; going further only adds
    folders that exist), an existing ~/.opencode, and OPENCODE_CONFIG_DIR if it exists."""
    xdg = os.environ.get("XDG_CONFIG_HOME") or ""
    out = [(Path(xdg) if os.path.isabs(xdg) else Path.home() / ".config") / "opencode"]
    if cwd and not os.environ.get("OPENCODE_DISABLE_PROJECT_CONFIG"):
        d = cwd.resolve()
        while True:
            if (d / ".opencode").is_dir():
                out.append(d / ".opencode")
            if (d / ".git").exists() or d == d.parent or d == Path.home():
                break
            d = d.parent
    if (Path.home() / ".opencode").is_dir():
        out.append(Path.home() / ".opencode")
    cd = os.environ.get("OPENCODE_CONFIG_DIR") or ""
    if os.path.isabs(cd) and Path(cd).is_dir():
        out.append(Path(cd))
    seen, uniq = set(), []
    for d in out:
        k = os.path.abspath(d)
        if k not in seen:
            seen.add(k)
            uniq.append(d)
    return uniq


def _check_seed(src: Path) -> bool:
    want = {}
    for ln in (src / "MANIFEST.sha256").read_text().splitlines():
        h, _, p = ln.partition("  ")
        want[p] = h
    try:
        return dict(manifest(src)) == want
    except SystemExit:
        return False


def _seed_one(src: Path, config_dir: Path, checked: list) -> str:
    nm = config_dir / "node_modules"
    if nm.exists() or nm.is_symlink():
        return "present"      # OpenCode's own check decides from here; never touch an existing set
    ours = json.loads((src / "package.json").read_text())
    pj, lk = config_dir / "package.json", config_dir / "package-lock.json"
    if pj.is_symlink() or lk.is_symlink():
        return "own"
    try:
        if pj.exists() and json.loads(pj.read_text()) != ours:
            return "own"      # the person's own set-up: OpenCode installs that itself
        if lk.exists():
            root = (json.loads(lk.read_text()).get("packages") or {}).get("") or {}
            if not _deps(root) <= _deps(ours):
                return "own"
    except (OSError, ValueError, AttributeError):
        return "own"
    if not checked:
        if not _check_seed(src):
            return "bad-seed"
        checked.append(True)
    tmp = Path(tempfile.mkdtemp(prefix=".node_modules.seed-", dir=config_dir))
    try:
        shutil.copytree(src / "node_modules", tmp / "node_modules")
        if nm.exists() or nm.is_symlink():
            return "present"
        # the lock first, node_modules last: OpenCode never sees node_modules without the lock naming its packages
        if not pj.exists():
            shutil.copyfile(src / "package.json", tmp / "package.json")
            os.replace(tmp / "package.json", pj)
        shutil.copyfile(src / "package-lock.json", tmp / "package-lock.json")
        os.replace(tmp / "package-lock.json", lk)
        os.rename(tmp / "node_modules", nm)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return "seeded"


def seed(bin_: str, config_dir: Path | None = None, cwd: Path | None = None) -> str:
    """Seed every folder OpenCode will load (or only config_dir). Returns one word per folder, joined by ', ':
    seeded | present | own | no-seed | bad-seed | failed:<why>."""
    b = _bin_path(bin_)
    src = b.parent / SEED if b else None
    if not src or not (src / "node_modules").is_dir() or not (src / "MANIFEST.sha256").is_file():
        return "no-seed"
    dirs = [config_dir] if config_dir else config_dirs(cwd)
    checked: list = []
    out = []
    for d in dirs:
        try:
            if d == dirs[0]:
                d.mkdir(mode=0o700, parents=True, exist_ok=True)
            if os.name == "nt":                   # Windows cannot lock a folder: a lock file named from it, in temp
                lk_name = hashlib.sha256(str(d.resolve()).lower().encode()).hexdigest()[:16]
                fd = os.open(Path(tempfile.gettempdir()) / f"opencode-seed-{lk_name}.lock", os.O_RDWR | os.O_CREAT,
                             0o600)
            else:
                fd = os.open(d, os.O_RDONLY)      # the lock is on the folder itself: no lock file in a project's
            try:                                  # .opencode for git to pick up (check round test.2)
                fcntl.flock(fd, fcntl.LOCK_EX)
                for old in d.glob(".node_modules.seed-*"):      # left by a session stopped mid-copy
                    try:
                        if time.time() - old.stat().st_mtime > 900:
                            shutil.rmtree(old, ignore_errors=True)
                    except OSError:
                        pass
                r = _seed_one(src, d, checked)
            finally:
                os.close(fd)
        except OSError as e:
            r = f"failed:{e.__class__.__name__}"
        out.append(r)
        if r == "bad-seed":
            break
    return ", ".join(out)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="opencode_deps.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--platform", required=True)
    f.add_argument("--dest", required=True)
    f.add_argument("--cache", default=str(Path.home() / ".cache" / "coherent-turtle-build" / "npm"))
    f.add_argument("--opencode-lock")
    s = sub.add_parser("seed")
    s.add_argument("--bin", required=True)
    s.add_argument("--config-dir")
    s.add_argument("--cwd")
    m = sub.add_parser("manifest")
    m.add_argument("dir")
    a = ap.parse_args(argv)
    if a.cmd == "manifest":
        d = Path(a.dir)
        if not (d / "node_modules").is_dir():
            raise SystemExit(f"opencode_deps: {d} has no node_modules")
        (d / "MANIFEST.sha256").write_text("".join(f"{h}  {p}\n" for p, h in manifest(d)))
        return 0
    if a.cmd == "fetch":
        return fetch(a.platform, Path(a.dest).resolve(), Path(a.cache),
                     oc_lock=Path(a.opencode_lock) if a.opencode_lock else None)
    r = seed(a.bin, Path(a.config_dir) if a.config_dir else None, Path(a.cwd) if a.cwd else None)
    print(f"opencode packages: {r}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
