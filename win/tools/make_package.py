"""make_package.py — assemble the Windows test build's install folder (W9-lite; artifact `windows-test-build`).

  python win/tools/make_package.py --app <published app> --repo <checkout> --out <new folder> --label win-test.1
         [--fetch | --tools-from <dir with python/ git/ busybox/ opencode/>]

The folder is what a person gets in %LOCALAPPDATA%\\Programs\\Coherent Turtle (setup\\turtle_setup.py copies it there):

  CoherentTurtle.exe + the rest of `dotnet publish win/CoherentTurtle` (self-contained: .NET + Windows App SDK)
  kit\\                       the toolkit as the Mac app bundles it (mac/build/build_app.sh), exported from the commit:
                             only files git tracks, byte for byte (checked against git's own hashes), minus EXPORT_SKIP
  kit\\bin\\turtle-net.exe   the mesh's network helper (W7), built in the same job from core/mesh/turtle-net
                             (cargo build --locked --release) and passed with --turtle-net
  kit\\.tools\\python|git|busybox|opencode
                             the pinned programs, fetched by tests/windows/fetch_tools.py (each archive refused unless
                             its sha256/sha512 matches lib/install/tools.lock or opencode.lock); no engine and no model:
                             setup downloads those (checked against engines.lock / models.json)
  setup\\turtle_setup.py, setup\\Install Coherent Turtle.cmd, Uninstall Coherent Turtle.cmd, Make machine report.cmd,
  README-BETA.txt, TESTER_CHECKLIST.txt   from win/package and docs/windows
  PACKAGE.json               version, commit, and every file with its sha256 and the part it came from

win/tools/package_provenance.py then traces every file (the job fails on any untraced one). Standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

# What of the repository is NOT the toolkit (the same list as mac/build/build_app.sh's rsync, plus this app's own
# sources): the apps, the tests, CI files, build output and Python caches.
EXPORT_SKIP_PREFIX = ("mac/", "win/", "tests/", "integrations/browser/tests/", ".github/", "core/mesh/turtle-net/")
EXPORT_SKIP_PART = ("__pycache__", ".tools", ".engines", "browser-capture", "node_modules", ".git")
EXPORT_SKIP_SUFFIX = (".pyc",)

TOOLS = ("python", "git", "busybox", "opencode")      # kit/.tools/<name>: nothing else may be there
MACHINE_FILES = (".tools/git/etc/hosts",)                # copied from the build machine; never shipped
# files placed from the repository: package path -> source path
PLACED = {
    "setup/turtle_setup.py": "win/package/turtle_setup.py",
    "setup/Install Coherent Turtle.cmd": "win/package/Install Coherent Turtle.cmd",
    "Uninstall Coherent Turtle.cmd": "win/package/Uninstall Coherent Turtle.cmd",
    "Make machine report.cmd": "win/package/Make machine report.cmd",
    "README-BETA.txt": "win/package/README-BETA.txt",
    "TESTER_CHECKLIST.txt": "docs/windows/TESTER_CHECKLIST_win-test.4.md",
}
MANIFEST = "PACKAGE.json"
TURTLE_NET = "kit/bin/turtle-net.exe"                   # W7: core/mesh/net.py looks for it there
# Explorer's "Extract All" stops at 260 characters. A Downloads folder of a 20-letter user name, the zip's own folder
# and "Coherent Turtle\" take about 100: a path inside the package may use the rest.
MAX_REL_PATH = 160


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def git_blob_sha1(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def exported(path: str) -> bool:
    if path.startswith(EXPORT_SKIP_PREFIX) or path.endswith(EXPORT_SKIP_SUFFIX):
        return False
    return not any(part in EXPORT_SKIP_PART for part in path.split("/"))


def tracked(repo: Path) -> dict[str, tuple[str, str]]:
    """{path: (mode, blob sha1)} of every file git tracks at the checkout."""
    out = subprocess.run(["git", "-C", str(repo), "ls-files", "-s", "-z"], capture_output=True, check=True).stdout
    rows = {}
    for rec in out.decode("utf-8").split("\0"):
        if not rec:
            continue
        meta, path = rec.split("\t", 1)
        mode, blob, _stage = meta.split()
        rows[path] = (mode, blob)
    return rows


def head(repo: Path) -> str:
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=True).stdout.strip()


def app_version(repo: Path) -> str:
    t = (repo / "win" / "CoherentTurtle" / "CoherentTurtle.csproj").read_text(encoding="utf-8")
    m = re.search(r"<Version>([0-9]+\.[0-9]+\.[0-9]+)</Version>", t)
    if not m:
        raise SystemExit("no <Version> in win/CoherentTurtle/CoherentTurtle.csproj")
    return m.group(1)


def lock_pins(kit: Path) -> dict[str, str]:
    """{tool: the stamp fetch_tools.py writes after its check} from the kit's own lock files."""
    pins = {}
    names = {"python": "python", "git-bash": "git", "busybox": "busybox"}
    for raw in (kit / "lib/install/tools.lock").read_text(encoding="utf-8").splitlines():
        f = raw.split()
        if len(f) == 4 and f[1] == "windows-x64" and f[0] in names:
            pins[names[f[0]]] = f[2]
    lines = (kit / "lib/install/opencode.lock").read_text(encoding="utf-8").splitlines()
    row = next((ln.split() for ln in lines if ln.split()[:1] == ["windows-x64"]), None)
    if row:
        pins["opencode"] = row[1]
    pins["opencode-version"] = next((ln.split()[1] for ln in lines if ln.startswith("version ")), "")
    return pins


def stamp_problems(kit: Path) -> list[str]:
    """Each pinned program in kit/.tools carries the stamp of the archive fetch_tools.py checked, equal to the lock."""
    pins, bad = lock_pins(kit), []
    t = kit / ".tools"
    extra = sorted(p.name for p in t.iterdir() if p.name not in TOOLS) if t.is_dir() else []
    if extra:
        bad.append(f"unexpected in kit/.tools: {', '.join(extra)}")
    for tool, stamp in (("python", ".sha256"), ("git", ".sha256"), ("busybox", ".sha256"), ("opencode", ".sha512")):
        p = t / tool / stamp
        got = p.read_text(encoding="utf-8").strip() if p.is_file() else None
        if not pins.get(tool):
            bad.append(f"{tool}: no windows-x64 pin in the lock files")
        elif got != pins[tool]:
            bad.append(f"{tool}: stamp {got!r} is not the pinned {pins[tool]!r}")
    v = t / "opencode" / "VERSION"
    if not v.is_file() or v.read_text(encoding="utf-8").strip() != pins.get("opencode-version"):
        bad.append("opencode: VERSION is not the pinned version")
    return bad


def files_under(root: Path) -> list[str]:
    out = []
    for dp, dns, fns in os.walk(root):
        dns.sort()
        for fn in sorted(fns):
            p = Path(dp) / fn
            if p.is_symlink():
                raise SystemExit(f"refused: {p} is a link")
            out.append(p.relative_to(root).as_posix())
    return out


def part_of(rel: str) -> str:
    if rel == TURTLE_NET:
        return "built:turtle-net"
    if rel.startswith("kit/.tools/"):
        return "tool:" + rel.split("/")[2]
    if rel.startswith("kit/"):
        return "kit"
    if rel in PLACED:
        return "placed"
    return "app"


def fetch_tools(repo: Path, kit: Path) -> None:
    ft = repo / "tests" / "windows" / "fetch_tools.py"
    r = subprocess.run([sys.executable, "-B", str(ft), str(kit), "--bash"], capture_output=True, text=True)
    sys.stdout.write(r.stdout[-2000:]); sys.stderr.write(r.stderr[-4000:])
    if r.returncode != 0:
        raise SystemExit("fetch_tools.py --bash failed")
    py = r.stdout.strip().splitlines()[-1].strip()
    r = subprocess.run([py, "-B", str(ft), str(kit), "--opencode"], capture_output=True, text=True,
                       env=dict(os.environ, PYTHONUTF8="1"))
    sys.stdout.write(r.stdout[-2000:]); sys.stderr.write(r.stderr[-4000:])
    if r.returncode != 0:
        raise SystemExit("fetch_tools.py --opencode failed")
    # fetch_tools.py stamps each archive it checked; Python leaves caches behind when it imported from the kit
    for dp, dns, _fns in os.walk(kit):
        for d in list(dns):
            if d == "__pycache__" and not Path(dp, d).relative_to(kit).as_posix().startswith(".tools/"):
                shutil.rmtree(Path(dp, d))
                dns.remove(d)


def make(app: Path, repo: Path, out: Path, label: str, fetch: bool, tools_from: Path | None,
         turtle_net: Path | None = None) -> dict:
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} is not empty")
    if not (app / "CoherentTurtle.exe").is_file():
        raise SystemExit(f"{app} has no CoherentTurtle.exe (dotnet publish first)")
    if not re.fullmatch(r"win-test\.[0-9]+", label):
        raise SystemExit("--label must look like win-test.N")
    out.mkdir(parents=True, exist_ok=True)
    # 1. the published app, as it is
    for rel in files_under(app):
        if rel == "kit" or rel.startswith(("kit/", "setup/")) or rel in PLACED or rel == MANIFEST:
            raise SystemExit(f"the published app has {rel}, which the package uses for itself")
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(app / rel, out / rel)
    # 2. the toolkit, exported from what git tracks, each file checked against git's hash
    kit = out / "kit"
    rows = tracked(repo)
    n = 0
    for path, (mode, blob) in sorted(rows.items()):
        if not exported(path):
            continue
        if mode not in ("100644", "100755"):
            raise SystemExit(f"refused: {path} is a git link or submodule (mode {mode}); the toolkit ships files only")
        data = (repo / path).read_bytes()
        if git_blob_sha1(data) != blob:
            raise SystemExit(f"refused: {path} differs from the commit (checkout changed); package from a clean checkout")
        dest = kit / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        n += 1
    # 3. the pinned programs
    if fetch:
        fetch_tools(repo, kit)
    elif tools_from:
        for t in TOOLS:
            if (tools_from / t).is_dir():
                shutil.copytree(tools_from / t, kit / ".tools" / t)
    # Git for Windows' first start copies the BUILD machine's hosts file into its etc/ (MSYS post-install; a copy, since
    # symlinks need rights): the runner's VM name and address shipped in win-test.1. Never ship it: MSYS resolves names
    # through Windows, and the tester's own hosts file stays where Windows keeps it.
    for rel in MACHINE_FILES:
        f = kit / rel
        if f.is_file() or f.is_symlink():
            f.unlink()
    bad = stamp_problems(kit)
    if bad:
        raise SystemExit("pinned programs: " + "; ".join(bad))
    # 3b. turtle-net (W7): the job's own release build of core/mesh/turtle-net at this commit
    if turtle_net:
        if not turtle_net.is_file() or turtle_net.name.lower() != "turtle-net.exe":
            raise SystemExit(f"--turtle-net {turtle_net}: not a turtle-net.exe")
        if (kit / "bin" / "turtle-net.exe").exists():
            raise SystemExit("the toolkit export already has bin/turtle-net.exe")
        shutil.copyfile(turtle_net, kit / "bin" / "turtle-net.exe")
    # 4. setup, read-me, checklist
    for rel, src in PLACED.items():
        if src not in rows:
            raise SystemExit(f"{src} is not tracked by git")
        data = (repo / src).read_bytes()
        if git_blob_sha1(data) != rows[src][1]:
            raise SystemExit(f"refused: {src} differs from the commit")
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        (out / rel).write_bytes(data)
    # 5. the manifest
    files = []
    longest = ""
    for rel in files_under(out):
        if rel == MANIFEST:
            continue
        p = out / rel
        files.append({"path": rel, "sha256": sha256(p), "size": p.stat().st_size, "part": part_of(rel)})
        if len(rel) > len(longest):
            longest = rel
    if len(longest) > MAX_REL_PATH:
        raise SystemExit(f"a path is too long for Windows' Extract All ({len(longest)} > {MAX_REL_PATH}): {longest}")
    man = {"package": "coherent-turtle-windows/1", "name": "Coherent Turtle", "platform": "windows-x64",
           "version": f"{app_version(repo)}-{label}", "label": label, "commit": head(repo),
           "made_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "files": files}
    (out / MANIFEST).write_text(json.dumps(man, indent=1) + "\n", encoding="utf-8")
    parts: dict[str, list[int]] = {}
    for f in files:
        parts.setdefault(f["part"], [0, 0])
        parts[f["part"]][0] += 1
        parts[f["part"]][1] += f["size"]
    man["summary"] = {k: {"files": v[0], "mb": round(v[1] / 1e6, 1)} for k, v in sorted(parts.items())}
    man["summary"]["longest_path"] = {"chars": len(longest), "path": longest}
    man["summary"]["kit_files_from_git"] = n
    return man


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--app", required=True, type=Path)
    ap.add_argument("--repo", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--label", required=True)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--fetch", action="store_true", help="fetch the pinned programs (Windows)")
    g.add_argument("--tools-from", type=Path, help="copy already fetched python/ git/ busybox/ opencode/ (tests)")
    ap.add_argument("--turtle-net", type=Path, help="the job's release build of core/mesh/turtle-net (turtle-net.exe)")
    a = ap.parse_args(argv)
    man = make(a.app.resolve(), a.repo.resolve(), a.out.resolve(), a.label, a.fetch, a.tools_from,
               a.turtle_net.resolve() if a.turtle_net else None)
    print(json.dumps({"version": man["version"], "commit": man["commit"], "files": len(man["files"]),
                      "summary": man["summary"]}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
