"""make_test_zip.py — the Windows tester zip from a green CI build (W9-lite). Nothing is published: it only reads
GitHub (one read-only token) and writes two files into a folder on this machine.

  GITHUB_TOKEN=<read-only token> python3 -I win/tools/make_test_zip.py --repo OWNER/NAME --run <windows run id> --out DIR
  GITHUB_TOKEN=... python3 -I win/tools/make_test_zip.py --repo OWNER/NAME --commit <sha> --out DIR   (newest green run)
  python3 -I win/tools/make_test_zip.py --unchecked --artifact-zip <downloaded windows-test-build.zip> --out DIR
  python win/tools/make_test_zip.py --unchecked --package-dir <install folder> --out DIR    (CI: unzip+install test)

A tester zip comes only from a GREEN run (review M6): a completed `windows` run of a push to branch win-025 (win-022 before 0.2.5) whose
`app` job (build, UI check, provenance gate, install test) AND `baseline` job succeeded for that same commit, with the
baseline's "Windows gates" step (every tests/windows/test_*.py) and "W3 confine attack (gate)" step green. The artifact
`windows-test-build` of that run is downloaded and unpacked into a new empty folder (nothing in it is run); every file
is checked against its PACKAGE.json (exact file list + sha256, the run's commit). --artifact-zip and --package-dir
check no run, so they need --unchecked, and their zip is named ...-UNCHECKED.zip (never for testers). Writes into DIR:

  CoherentTurtle-<version>-x64.zip   Install Coherent Turtle.cmd, README-BETA.txt, TESTER_CHECKLIST.txt at the top,
                                     the install folder as "Coherent Turtle/" (version from PACKAGE.json, e.g.
                                     0.2.1-win-test.1)
  CoherentTurtle-<version>-x64.zip.sha256    "<sha256>  <zip name>"

Existing files are never overwritten. Standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

ARTIFACT = "windows-test-build"
WORKFLOW = "windows"
BRANCH = "win-025"                       # the Windows work branch (windows.yml: on push)
JOBS = ("app", "baseline")              # both must be green for the run's commit
GATE_STEPS = {"baseline": ("Windows gates", "W3 confine attack (gate)")}    # step names start with these; must pass
UNCHECKED = "-UNCHECKED"
TOP = "Coherent Turtle"
# zip root -> the file of the install folder it is a copy of
AT_TOP = {"Install Coherent Turtle.cmd": "setup/Install Coherent Turtle.cmd",
          "README-BETA.txt": "README-BETA.txt",
          "TESTER_CHECKLIST.txt": "TESTER_CHECKLIST.txt"}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class GitHub:
    def __init__(self, repo: str, token: str):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
            raise SystemExit("--repo must be OWNER/NAME")
        self.base = f"https://api.github.com/repos/{repo}"
        self.token = token

    def _req(self, url: str, accept: str = "application/vnd.github+json"):
        return urllib.request.Request(url, headers={"Authorization": f"Bearer {self.token}", "Accept": accept,
                                                    "X-GitHub-Api-Version": "2022-11-28"})

    def get(self, path: str) -> dict:
        with urllib.request.urlopen(self._req(self.base + path), timeout=60) as r:
            return json.loads(r.read())

    def download(self, url: str, dest: Path) -> None:
        """GitHub answers an artifact download with a redirect to short-lived storage: follow it WITHOUT the token."""
        try:
            urllib.request.build_opener(_NoRedirect).open(self._req(url), timeout=60)
            raise SystemExit("expected a redirect to the artifact's storage")
        except urllib.error.HTTPError as e:
            if e.code not in (301, 302, 303, 307, 308):
                raise
            loc = e.headers["Location"]
        with urllib.request.urlopen(loc, timeout=600) as r, open(dest, "wb") as out:
            shutil.copyfileobj(r, out, 1 << 20)


def run_problems(run: dict, jobs: list[dict]) -> list[str]:
    """Why this run may not give a tester zip (empty: it may). Pure: run and jobs as GitHub's REST API returns them."""
    bad = []
    if run.get("name") != WORKFLOW:
        bad.append(f"it is a {run.get('name')!r} run, not {WORKFLOW}")
    if run.get("event") != "push":
        bad.append(f"it was started by {run.get('event')!r}, not by a push")
    if run.get("head_branch") != BRANCH:
        bad.append(f"it ran on branch {run.get('head_branch')!r}, not {BRANCH}")
    if run.get("status") != "completed":
        bad.append(f"it has not finished (status {run.get('status')!r})")
    sha = run.get("head_sha")
    for name in JOBS:
        js = [j for j in jobs if j.get("name") == name]
        if len(js) != 1:
            bad.append(f"it has {len(js)} {name!r} jobs (expected 1)")
            continue
        j = js[0]
        if j.get("conclusion") != "success":
            bad.append(f"its {name} job did not succeed ({j.get('conclusion')})")
        if j.get("head_sha") != sha:
            bad.append(f"its {name} job built {j.get('head_sha')}, not the run's commit {sha}")
        steps = j.get("steps") or []
        for want in GATE_STEPS.get(name, ()):
            st = [x for x in steps if str(x.get("name", "")).startswith(want)]
            if len(st) != 1 or st[0].get("conclusion") != "success":
                bad.append(f"its {name} job's step {want!r} did not pass "
                           f"({st[0].get('conclusion') if len(st) == 1 else f'{len(st)} such steps'})")
    return bad


def jobs_of(gh: GitHub, run: dict) -> list[dict]:
    return gh.get(f"/actions/runs/{int(run['id'])}/jobs?filter=latest&per_page=100")["jobs"]


def find_run(gh: GitHub, run: str | None, commit: str | None) -> dict:
    if run:
        r = gh.get(f"/actions/runs/{int(run)}")
        bad = run_problems(r, jobs_of(gh, r))
        if bad:
            raise SystemExit(f"run {r.get('id')} is not a green {BRANCH} build, no test zip from it: " + "; ".join(bad))
        return r
    if not re.fullmatch(r"[0-9a-f]{7,40}", commit or ""):
        raise SystemExit("--commit must be a commit sha")
    q = f"/actions/runs?branch={BRANCH}&event=push&status=completed&per_page=100"
    runs = gh.get(q + (f"&head_sha={commit}" if len(commit) == 40 else ""))["workflow_runs"]
    runs = [r for r in runs if r.get("name") == WORKFLOW and r.get("head_sha", "").startswith(commit)]
    if not runs:
        raise SystemExit(f"no finished {WORKFLOW} run of a push to {BRANCH} for commit {commit}")
    why = []
    for r in sorted(runs, key=lambda r: r["created_at"], reverse=True):      # the newest green one
        bad = run_problems(r, jobs_of(gh, r))
        if not bad:
            return r
        why.append(f"run {r['id']}: " + "; ".join(bad))
    raise SystemExit(f"no green {WORKFLOW} run for commit {commit}: " + " | ".join(why))


def fetch_artifact(gh: GitHub, run: dict, dest: Path) -> None:
    bad = run_problems(run, jobs_of(gh, run))         # again, right before the download
    if bad:
        raise SystemExit(f"run {run['id']}: no test zip from it: " + "; ".join(bad))
    arts = gh.get(f"/actions/runs/{run['id']}/artifacts?per_page=100")["artifacts"]
    a = next((x for x in arts if x["name"] == ARTIFACT), None)
    if not a:
        raise SystemExit(f"run {run['id']} has no {ARTIFACT} artifact")
    if a.get("expired"):
        raise SystemExit(f"run {run['id']}: the {ARTIFACT} artifact has expired")
    wr = a.get("workflow_run") or {}
    if wr.get("head_sha") not in (None, run["head_sha"]):
        raise SystemExit(f"run {run['id']}: the {ARTIFACT} artifact is from commit {wr.get('head_sha')}")
    print(f"downloading {ARTIFACT} of run {run['id']} ({a['size_in_bytes'] / 1e6:.0f} MB, commit {run['head_sha'][:12]})")
    gh.download(a["archive_download_url"], dest)


def safe_extract(zpath: Path, dest: Path) -> None:
    """Unpack into an empty folder; refuse absolute names, '..', drive letters, links and duplicates."""
    dest.mkdir(parents=True)
    seen = set()
    with zipfile.ZipFile(zpath) as z:
        for info in z.infolist():
            name = info.filename
            pp = PurePosixPath(name)
            if name.startswith(("/", "\\")) or ".." in pp.parts or ":" in name or "\\" in name:
                raise SystemExit(f"refused: unsafe name in the artifact: {name!r}")
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise SystemExit(f"refused: link in the artifact: {name!r}")
            key = name.lower()
            if key in seen:
                raise SystemExit(f"refused: two entries named {name!r}")
            seen.add(key)
            if info.is_dir():
                continue
            out = dest / Path(*pp.parts)
            out.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, open(out, "wb") as f:
                shutil.copyfileobj(src, f, 1 << 20)


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify(pkg: Path, commit: str | None) -> dict:
    man = json.loads((pkg / "PACKAGE.json").read_text(encoding="utf-8"))
    if man.get("package") != "coherent-turtle-windows/1" or man.get("platform") != "windows-x64":
        raise SystemExit("not a Coherent Turtle Windows package")
    ver = str(man.get("version", ""))
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+-win-test\.[0-9]+", ver):
        raise SystemExit(f"unexpected version {ver!r}: only test builds are zipped here")
    if commit and man.get("commit") != commit:
        raise SystemExit(f"PACKAGE.json is from commit {man.get('commit')}, the run built {commit}")
    listed = {f["path"]: f["sha256"] for f in man["files"]}
    have = {p.relative_to(pkg).as_posix() for p in pkg.rglob("*") if p.is_file()} - {"PACKAGE.json"}
    if have != set(listed):
        extra, missing = sorted(have - set(listed)), sorted(set(listed) - have)
        raise SystemExit(f"files differ from PACKAGE.json: extra {extra[:5]}, missing {missing[:5]}")
    for rel, h in listed.items():
        if sha256(pkg / rel) != h:
            raise SystemExit(f"{rel}: sha256 differs from PACKAGE.json")
    for top, rel in AT_TOP.items():
        if rel not in listed:
            raise SystemExit(f"the package has no {rel}")
    return man


def write_zip(pkg: Path, man: dict, out_dir: Path, unchecked: bool = False) -> tuple[Path, str]:
    name = f"CoherentTurtle-{man['version']}-x64{UNCHECKED if unchecked else ''}.zip"
    zp, sp = out_dir / name, out_dir / (name + ".sha256")
    for p in (zp, sp):
        if p.exists():
            raise SystemExit(f"{p} exists already; not overwritten")
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = tuple(int(x) for x in re.findall(r"[0-9]+", man.get("made_at", "2026-01-01T00:00:00Z"))[:6])
    tmp = out_dir / (name + ".part")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        def add(arc: str, src: Path) -> None:
            zi = zipfile.ZipInfo(arc, date_time=stamp)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            with open(src, "rb") as f, z.open(zi, "w", force_zip64=True) as w:
                shutil.copyfileobj(f, w, 1 << 20)
        for top, rel in AT_TOP.items():
            add(top, pkg / rel)
        add(f"{TOP}/PACKAGE.json", pkg / "PACKAGE.json")
        for f in sorted(man["files"], key=lambda f: f["path"]):
            add(f"{TOP}/{f['path']}", pkg / f["path"])
    with zipfile.ZipFile(tmp) as z:                      # read back: every entry's CRC
        badf = z.testzip()
        if badf:
            raise SystemExit(f"zip check failed at {badf}")
    os.replace(tmp, zp)
    h = sha256(zp)
    sp.write_text(f"{h}  {name}\n", encoding="utf-8")
    return zp, h


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY"))
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--run")
    g.add_argument("--commit")
    g.add_argument("--artifact-zip", type=Path)
    g.add_argument("--package-dir", type=Path)
    ap.add_argument("--unchecked", action="store_true",
                    help="required with --artifact-zip / --package-dir (no run is checked); the zip is named -UNCHECKED")
    a = ap.parse_args(argv)
    local = bool(a.artifact_zip or a.package_dir)
    if local != a.unchecked:
        raise SystemExit("--artifact-zip and --package-dir check no CI run: they need --unchecked (and make an "
                         "-UNCHECKED zip, never for testers)" if local else
                         "--unchecked is only for --artifact-zip / --package-dir")
    with tempfile.TemporaryDirectory(prefix="turtle-test-zip-") as td:
        td = Path(td)
        commit = None
        if a.package_dir:
            man = verify(a.package_dir.resolve(), None)
            zp, h = write_zip(a.package_dir.resolve(), man, a.out.expanduser().resolve(), unchecked=True)
            print(json.dumps({"zip": str(zp), "sha256": h, "bytes": zp.stat().st_size, "version": man["version"],
                              "unchecked": True}))
            return 0
        if a.artifact_zip:
            art = a.artifact_zip
        else:
            tok = os.environ.get("GITHUB_TOKEN", "").strip()
            if not tok or not a.repo:
                raise SystemExit("needs GITHUB_TOKEN (read-only) and --repo OWNER/NAME (or GITHUB_REPOSITORY)")
            gh = GitHub(a.repo, tok)
            run = find_run(gh, a.run, a.commit)
            commit = run["head_sha"]
            art = td / "artifact.zip"
            fetch_artifact(gh, run, art)
        pkg = td / "pkg"
        safe_extract(art, pkg)
        man = verify(pkg, commit)
        zp, h = write_zip(pkg, man, a.out.expanduser().resolve(), unchecked=local)
        print(json.dumps({"zip": str(zp), "sha256": h, "bytes": zp.stat().st_size, "version": man["version"],
                          "commit": man["commit"], "files": len(man["files"]), "unchecked": local,
                          **({} if local else {"run": run["id"]})}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
