"""package_provenance.py — the provenance gate of the Windows test build: every file traced, or the job fails.

  python win/tools/package_provenance.py <package> --repo <checkout> --publish <published app>
         [--nuget <global-packages folder>] [--dotnet-root <SDK folder>] [--report <out.json>]

Reads win/package/provenance.json (the release's provenance.yaml shape + a `check` per entry; see its "checks") and
proves each file's bytes as its entry says (NuGet files also inside the archives a package carries and the build
unpacks: NESTED). Exit 1 with one line per problem; the report lists, per file, the entry
and what it was proven against (git blob, NuGet package id/version/contentHash, lock pin). Standard library only.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import make_package as mp  # noqa: E402


def load_spec(repo: Path) -> list[dict]:
    spec = json.loads((repo / "win" / "package" / "provenance.json").read_text(encoding="utf-8"))
    return spec.get("entries", [])


def spec_problems(entries: list[dict]) -> list[str]:
    bad = []
    for i, e in enumerate(entries):
        for k in ("path", "authority", "source", "why", "check"):
            if not str(e.get(k, "")).strip():
                bad.append(f"entry {i} ({e.get('path')}): missing {k}")
        if e.get("authority") not in ("owner", "canon", "function"):
            bad.append(f"entry {i} ({e.get('path')}): authority must be owner|canon|function")
        p = str(e.get("path", ""))
        if "/" not in p and any(c in p for c in "*?[") and e.get("check") != "nuget":
            bad.append(f"entry {i} ({p}): wildcard at the root is allowed only for check nuget; list root files one by one")
        if e.get("check") in ("git-copy", "make_ico") and not e.get("from"):
            bad.append(f"entry {i} ({p}): check {e.get('check')} needs `from`")
    return bad


def matches(rel: str, pat: str) -> bool:
    return rel == pat or fnmatch.fnmatchcase(rel, pat) or (pat.endswith("/**") and rel.startswith(pat[:-2]))


# Archives inside a restored NuGet package whose files the build copies out (by package id, then the archive's path in
# the package, case-insensitive fnmatch). The Windows App SDK 1.8 self-contained build unzips the framework MSIX of
# Microsoft.WindowsAppSDK.Runtime (which sets MicrosoftWindowsAppSDKPackageDir) and copies its *.dll, *.winmd, *.png,
# *.mui, *.xbf ... next to the app: Microsoft.WindowsAppSDK.Base, build/Microsoft.WindowsAppSDK.SelfContained.targets,
# targets ExtractMicrosoftWindowsAppSDKMsixFiles (Unzip of tools\Msix\win10-$(NativePlatform)\
# Microsoft.WindowsAppRuntime.?.?.Msix) and AddMicrosoftWindowsAppSDKPayloadFilesFromMsix. Run 52037756187: 9 such
# files (Microsoft.UI.winmd, Microsoft.Internal.FrameworkUdk.dll, WindowsAppRuntime.png, ...) exist only there.
# Only these archives are opened (read, never unpacked); the app is built for x64 only (windows.yml -r win-x64).
NESTED = (
    ("microsoft.windowsappsdk.runtime", "tools/msix/win10-x64/microsoft.windowsappruntime.?.?.msix"),
    ("microsoft.windowsappsdk.runtime", "tools/msix/win10-x64/microsoft.windowsappruntime.?.?-*.msix"),
)


def nested(pkg_id: str, rel: str) -> bool:
    r = rel.lower()
    return any(pkg_id.lower() == i and fnmatch.fnmatchcase(r, pat) for i, pat in NESTED)


class Upstream:
    """Files of the NuGet packages restored for this build (and of the archives NESTED in them that the build unpacks)
    and of the SDK's packs, found by name + size first, then by sha256 (only candidates are hashed). A file equal to
    several sources keeps them all: the first is the one the build copies (a NESTED archive's member before the same
    bytes elsewhere), the rest are listed as `also_equal_to`."""

    def __init__(self, nuget: Path | None, dotnet: Path | None, want: dict[tuple[str, int], set[str]]):
        self.found: dict[str, list[dict]] = {}
        roots = []
        if nuget and nuget.is_dir():
            for idd in nuget.iterdir():
                if not idd.is_dir():
                    continue
                for ver in idd.iterdir():
                    meta = ver / ".nupkg.metadata"
                    if meta.is_file():
                        try:
                            ch = json.loads(meta.read_text(encoding="utf-8")).get("contentHash")
                        except ValueError:
                            ch = None
                        roots.append((ver, {"kind": "nuget", "id": idd.name, "version": ver.name,
                                            "contentHash": ch}))
        if dotnet and (dotnet / "packs").is_dir():
            for idd in (dotnet / "packs").iterdir():
                if idd.is_dir():
                    for ver in idd.iterdir():
                        if ver.is_dir():
                            roots.append((ver, {"kind": "sdk-pack", "id": idd.name, "version": ver.name}))
        for root, origin in roots:
            for dp, _dns, fns in os.walk(root):
                for fn in fns:
                    p = Path(dp) / fn
                    rel = p.relative_to(root).as_posix()
                    if origin["kind"] == "nuget" and nested(origin["id"], rel):
                        self._archive(p, dict(origin, kind="nuget-archive", archive=rel), want)
                        continue
                    try:
                        size = p.stat().st_size
                    except OSError:
                        continue
                    if (fn.lower(), size) not in want:
                        continue
                    h = mp.sha256(p)
                    if h in want[(fn.lower(), size)]:
                        self.found.setdefault(h, []).append(dict(origin, file=rel))

    def _archive(self, p: Path, origin: dict, want: dict[tuple[str, int], set[str]]) -> None:
        import hashlib
        import urllib.parse
        import zipfile
        try:
            z = zipfile.ZipFile(p)
        except (OSError, zipfile.BadZipFile) as e:
            raise SystemExit(f"{origin['id']}/{origin['version']}/{origin['archive']}: not a readable archive ({e})")
        with z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                name = urllib.parse.unquote(info.filename.rsplit("/", 1)[-1])     # OPC part names are %-encoded
                key = (name.lower(), info.file_size)
                if key not in want:
                    continue
                h = hashlib.sha256()
                with z.open(info) as f:
                    for chunk in iter(lambda: f.read(1 << 20), b""):
                        h.update(chunk)
                d = h.hexdigest()
                if d in want[key]:
                    self.found.setdefault(d, []).insert(0, dict(origin, file=urllib.parse.unquote(info.filename)))

    def origin(self, sha: str) -> dict | None:
        o = self.found.get(sha)
        if not o:
            return None
        r = dict(o[0])
        if len(o) > 1:
            r["also_equal_to"] = [f"{x['id']}/{x['version']}/" + (f"{x['archive']}!" if x.get("archive") else "")
                                  + x["file"] for x in o[1:]]
        return r


def tool_problems(pkg: Path, man_files: dict[str, dict]) -> list[str]:
    """Beyond the stamps: what fetch_tools.py made itself is what it says it is."""
    bad = []
    kit = pkg / "kit"
    t = kit / ".tools"
    for x in mp.stamp_problems(kit):
        bad.append("pinned programs: " + x)

    def same(a: str, b: str) -> bool:
        fa, fb = man_files.get(a), man_files.get(b)
        return bool(fa and fb and fa["sha256"] == fb["sha256"])
    if "kit/.tools/python/python3.exe" in man_files and not same("kit/.tools/python/python3.exe",
                                                                 "kit/.tools/python/python.exe"):
        bad.append("kit/.tools/python/python3.exe is not a copy of python.exe")
    pth = t / "python" / "Lib" / "site-packages" / "seedling-win.pth"
    ft = _fetch_tools()
    if ft is not None and pth.is_file() and pth.read_text(encoding="utf-8") != ft.PTH:
        bad.append("kit/.tools/python/Lib/site-packages/seedling-win.pth is not fetch_tools.py's")
    bb = "kit/.tools/busybox/"
    for rel in man_files:
        if rel.startswith(bb) and rel.endswith(".exe") and rel not in (bb + "busybox.exe", bb + "sh.exe"):
            if not (same(rel, bb + "busybox.exe") or (rel == bb + "bash.exe" and same(rel, bb + "sh.exe"))):
                bad.append(f"{rel} is not one of busybox's own programs (busybox.exe / sh.exe)")
    seed = t / "opencode" / "config-seed"
    if seed.is_dir():
        mf = seed / "MANIFEST.sha256"
        listed = {}
        for ln in (mf.read_text(encoding="utf-8").splitlines() if mf.is_file() else []):
            if ln.strip():
                h, p = ln.split(None, 1)
                listed[p.strip()] = h
        have = {p for p in mp.files_under(seed) if p != "MANIFEST.sha256"}
        if not mf.is_file():
            bad.append("OpenCode's config-seed has no MANIFEST.sha256")
        for p in sorted(have ^ set(listed)):
            bad.append(f"kit/.tools/opencode/config-seed/{p}: {'not in' if p in have else 'missing, listed in'} MANIFEST.sha256")
        for p in sorted(have & set(listed)):
            if mp.sha256(seed / p) != listed[p]:
                bad.append(f"kit/.tools/opencode/config-seed/{p}: differs from MANIFEST.sha256")
    return bad


_FT = None


def _fetch_tools():
    global _FT
    if _FT is None:
        p = REPO / "tests" / "windows" / "fetch_tools.py"
        if p.is_file():
            s = importlib.util.spec_from_file_location("fetch_tools_for_gate", p)
            _FT = importlib.util.module_from_spec(s)
            s.loader.exec_module(_FT)
    return _FT


REPO = Path(".")


def check(pkg: Path, repo: Path, publish: Path, nuget: Path | None, dotnet: Path | None,
          turtle_net: Path | None = None) -> tuple[list[str], dict]:
    global REPO
    REPO = repo
    entries = load_spec(repo)
    bad = spec_problems(entries)
    report: dict[str, dict] = {}

    man_p = pkg / mp.MANIFEST
    try:
        man = json.loads(man_p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return bad + [f"no readable {mp.MANIFEST}: {e}"], report
    man_files = {f["path"]: f for f in man.get("files", [])}
    files = mp.files_under(pkg)
    present = set(files) - {mp.MANIFEST}
    for rel in sorted(present ^ set(man_files)):
        bad.append(f"{rel}: {'not listed in' if rel in present else 'listed in but missing from'} {mp.MANIFEST}")
    sha = {rel: mp.sha256(pkg / rel) for rel in present}
    for rel in sorted(present & set(man_files)):
        if sha[rel] != man_files[rel]["sha256"]:
            bad.append(f"{rel}: sha256 differs from {mp.MANIFEST} (changed after packaging)")
    rows = mp.tracked(repo)
    commit = mp.head(repo)
    if man.get("commit") != commit:
        bad.append(f"{mp.MANIFEST} is from commit {man.get('commit')}, the checkout is {commit}")

    pub = set(mp.files_under(publish)) if publish.is_dir() else set()
    app_files = {r for r in present if mp.part_of(r) == "app"}
    for rel in sorted(pub ^ app_files):
        bad.append(f"{rel}: {'published but not in the package' if rel in pub else 'in the package but not published'}")

    def git_ok(rel: str, src: str) -> str | None:
        if src not in rows:
            return f"{src} is not tracked at {commit[:12]}"
        mode, blob = rows[src]
        if mode not in ("100644", "100755"):
            return f"{src} is not a plain file in git (mode {mode})"
        if mp.git_blob_sha1((pkg / rel).read_bytes()) != blob:
            return f"bytes differ from {src} at {commit[:12]}"
        return None

    def pub_ok(rel: str) -> str | None:
        if rel not in pub:
            return "not in the published app"
        if mp.sha256(publish / rel) != sha.get(rel):
            return "differs from the published app"
        return None

    first: dict[str, int] = {}
    used = [0] * len(entries)
    for rel in sorted(present | ({mp.MANIFEST} if man_p.is_file() else set())):
        hit = None
        for i, e in enumerate(entries):
            if matches(rel, str(e.get("path", ""))):
                used[i] += 1
                if hit is None:
                    hit = i
        if hit is None:
            bad.append(f"UNTRACED {rel}: no provenance entry; add one with a real reason or remove the file")
        else:
            first[rel] = hit

    want: dict[tuple[str, int], set[str]] = {}
    for rel, i in first.items():
        if entries[i].get("check") == "nuget" and rel in sha:
            want.setdefault((Path(rel).name.lower(), (pkg / rel).stat().st_size), set()).add(sha[rel])
    up = Upstream(nuget, dotnet, want) if want else None

    tools_checked = False
    for rel, i in sorted(first.items()):
        e = entries[i]
        c = str(e["check"])
        why = None
        origin: dict = {}
        if c.startswith("tool:"):
            name = c.split(":", 1)[1]
            if not rel.startswith(f"kit/.tools/{name}/") or man_files.get(rel, {}).get("part") != f"tool:{name}":
                why = f"not recorded as fetched by fetch_tools.py into kit/.tools/{name}"
            if not tools_checked:
                bad.extend(tool_problems(pkg, man_files))
                tools_checked = True
            origin = {"pin": mp.lock_pins(pkg / "kit").get(name)}
        elif c == "git":
            src = rel[len("kit/"):]
            why = git_ok(rel, src) if mp.exported(src) else f"{src} is not part of the toolkit export"
            origin = {"git": src}
        elif c == "placed":
            src = mp.PLACED.get(rel)
            why = git_ok(rel, src) if src else "not one of make_package.py PLACED"
            origin = {"git": src}
        elif c == "git-copy":
            src = str(e["from"]).replace("{name}", Path(rel).name)
            why = git_ok(rel, src) or pub_ok(rel)
            origin = {"git": src}
        elif c == "make_ico":
            spec = importlib.util.spec_from_file_location("make_ico_for_gate", repo / "win" / "tools" / "make_ico.py")
            mi = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mi)
            srcs = list(e["from"])
            why = next((g for g in (git_ok_path(rows, repo, s) for s in srcs) if g), None)
            if not why:
                with tempfile.TemporaryDirectory() as td:
                    out = Path(td) / "x.ico"
                    mi.main(str(out), [str(repo / s) for s in srcs])
                    if out.read_bytes() != (pkg / rel).read_bytes():
                        why = "differs from make_ico.py's output for " + ", ".join(srcs)
            why = why or pub_ok(rel)
            origin = {"made_from": srcs}
        elif c == "build":
            why = pub_ok(rel)
            origin = {"build": f"dotnet publish win/CoherentTurtle at {commit[:12]}"}
        elif c == "nuget":
            why = pub_ok(rel)
            o = up.origin(sha.get(rel, "")) if up else None
            if not why and not o:
                why = ("not byte-equal to any file of the restored NuGet packages, the archives NESTED in them, or the SDK packs (a build output? list it by name with check build)")
            origin = o or {}
        elif c == "cargo":
            # W7: byte-equal to this job's `cargo build --locked --release` of core/mesh/turtle-net at this commit
            if rel != mp.TURTLE_NET or man_files.get(rel, {}).get("part") != "built:turtle-net":
                why = "only kit/bin/turtle-net.exe, recorded as built:turtle-net, is a cargo build"
            elif not turtle_net or not turtle_net.is_file():
                why = "no --turtle-net build to compare with"
            elif mp.sha256(turtle_net) != sha.get(rel):
                why = "differs from this job's cargo build of core/mesh/turtle-net"
            else:
                why = git_ok_path(rows, repo, "core/mesh/turtle-net/Cargo.lock")
            origin = {"build": f"cargo build --locked --release core/mesh/turtle-net at {commit[:12]}"}
        elif c == "manifest":
            why = None if rel == mp.MANIFEST else "only PACKAGE.json is the manifest"
        else:
            why = f"unknown check {c}"
        if why:
            bad.append(f"{rel}: {why} (entry {e['path']}, check {c})")
        report[rel] = {"entry": e["path"], "check": c, "sha256": sha.get(rel), **origin}
    if mp.TURTLE_NET not in present:                   # W7: a package without the mesh's helper cannot mesh
        bad.append(f"{mp.TURTLE_NET}: missing (make_package.py --turtle-net)")
    for i, e in enumerate(entries):
        if not used[i]:
            bad.append(f"STALE entry {e.get('path')}: matches no file")
    return bad, report


def git_ok_path(rows: dict, repo: Path, src: str) -> str | None:
    if src not in rows:
        return f"{src} is not tracked"
    if mp.git_blob_sha1((repo / src).read_bytes()) != rows[src][1]:
        return f"{src} differs from the commit"
    return None


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("package", type=Path)
    ap.add_argument("--repo", required=True, type=Path)
    ap.add_argument("--publish", required=True, type=Path)
    ap.add_argument("--nuget", type=Path)
    ap.add_argument("--dotnet-root", type=Path)
    ap.add_argument("--report", type=Path)
    ap.add_argument("--turtle-net", type=Path, help="the job's release build of turtle-net.exe (W7)")
    a = ap.parse_args(argv)
    bad, report = check(a.package.resolve(), a.repo.resolve(), a.publish.resolve(), a.nuget, a.dotnet_root,
                        a.turtle_net.resolve() if a.turtle_net else None)
    kinds: dict[str, int] = {}
    for r in report.values():
        kinds[r["check"]] = kinds.get(r["check"], 0) + 1
    if a.report:
        a.report.parent.mkdir(parents=True, exist_ok=True)
        a.report.write_text(json.dumps({"problems": bad, "files": report}, indent=1) + "\n", encoding="utf-8")
    print(f"package_provenance: {len(report)} files traced ({', '.join(f'{k} {v}' for k, v in sorted(kinds.items()))}); "
          f"{len(bad)} problem(s)")
    for b in bad[:400]:
        print("  " + b)
    if len(bad) > 400:
        print(f"  ... and {len(bad) - 400} more (see the report)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
