#!/usr/bin/env python3
"""organism patch — structural changes to paths the sender does not own (patches/<from>-to-<to>/<utc_stamp>_<desc>/).

  organism patch create --from A --to B --desc short-slug --target-base REL [--gate "cmd" ...]
                        --anti-binder "..." --why-rejected "..." --resurrection "..."
      makes the bundle directory with manifest.json, new_files/ and verification_evidence/; add *.patch files
      (git format-patch / git diff output) and list them in manifest.payload.patch_files.
  organism patch list [--all]
  organism patch apply <bundle-dir> [--dry-run]

Bundle: manifest.json {id, source, target, status, created_at, citations, anti_binder, payload: {target_base,
patch_files[], verification_gates[]}}, *.patch, new_files/<path under target_base>, verification_evidence/.
Apply (only PENDING or REVIEWED bundles): `git apply --check` every patch, refuse if a new file already exists, apply,
copy new files, run each gate (shell, cwd = target_base, 300 s limit, run as the source member: owner-only
commands refuse inside a plain gate; this is not a sandbox: gates are the source member's code and run with your
permissions, so read them before applying). Bundles may not touch .organism/, .claude/, .git/, .env* or URGENT
signals. The console cannot apply bundles; apply them here, from your own shell. Any failure rolls back and the bundle moves to
patches/rejected/; success moves it to patches/applied/. Either way the source gets an outcome wall.
Lifecycle: PENDING -> REVIEWED -> APPLIED | REJECTED.
"""
from __future__ import annotations

import argparse
import fcntl
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pil  # noqa: E402
from pil import oc  # noqa: E402
import wall  # noqa: E402


def bundles(root: Path, include_done: bool = False):
    for m in sorted((root / "patches").glob("*-to-*/*/manifest.json")):
        yield m.parent, pil.read_json(m) or {}
    if include_done:
        for sub in ("applied", "rejected"):
            for m in sorted((root / "patches" / sub).glob("*/manifest.json")):
                yield m.parent, pil.read_json(m) or {}


def _git_apply(base: Path, patch: Path, *flags: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "apply", *flags, str(patch)], cwd=base, capture_output=True, text=True)


def _outcome_wall(root: Path, man: dict, outcome: str, detail: str, where: str) -> None:
    src, dst = man.get("target"), man.get("source")
    if not src or not dst or src == dst:
        return
    try:
        import re as _re
        import organism_secrets as _s
        detail = _s.redact(root, _re.sub(r"sdl_[a-z]_[A-Za-z0-9_-]{20,}", "[redacted token]", detail))
        wall.write_wall(root, src, dst, f"PATCH_{outcome}", {"bundle": man.get("id"), "detail": detail[-2000:],
                                                             "bundle_now_at": where},
                        ["CS-17: patch lifecycle outcome", "F-CT-12: gates run on the applied tree"],
                        {"statement": "apply the change by hand outside the bundle",
                         "why_rejected": "a bundle is reviewable, checked and reversible",
                         "resurrection_condition": "the bundle format cannot express the change"}, status="COMPLETED")
    except SystemExit:
        pass


CONTROL_DIRS = {".organism", ".claude", ".git"}


def _control_path(root: Path, path: Path) -> str | None:
    """Why a path is off-limits to bundles (organism control files and secrets), or None."""
    try:
        rel = path.resolve().relative_to(root.resolve())
    except ValueError:
        return "outside the organism"
    parts = rel.parts
    if any(p in CONTROL_DIRS for p in parts):
        return "organism control files (.organism/, .claude/, .git/)"
    if parts and parts[-1].startswith(".env"):
        return "secrets (.env)"
    if parts and parts[0] == "walls" and parts[-1].startswith("URGENT_"):
        return "URGENT signals"
    return None


def _patch_paths(base: Path, patch: Path) -> tuple[list[str], bool]:
    """Every path a patch names (sources and destinations of renames/copies included), and whether it creates a
    symlink (mode 120000). Read from the patch text itself, not from git's summary."""
    import re
    out, link = [], False
    try:
        text = patch.read_text(errors="replace")
    except OSError:
        return out, link
    for line in text.splitlines():
        m = re.match(r"^diff --git a/(.+) b/(.+)$", line)
        if m:
            out += [m.group(1), m.group(2)]
            continue
        m = re.match(r"^(?:rename|copy) (?:from|to) (.+)$", line) or re.match(r"^(?:---|\+\+\+) [ab]/(.+)$", line)
        if m:
            out.append(m.group(1).strip())
        if re.match(r"^(?:new file mode|new mode|old mode|deleted file mode) 120000", line):
            link = True
    return sorted(set(p.strip('"') for p in out if p.strip() != "/dev/null")), link


def apply(root: Path, bdir: Path, dry_run: bool = False) -> int:
    mpath = bdir / "manifest.json"
    man = pil.read_json(mpath)
    if not isinstance(man, dict):
        oc.die(f"no readable manifest.json in {bdir}")
    if man.get("status") not in ("PENDING", "REVIEWED"):
        oc.die(f"status is {man.get('status')!r}: only PENDING or REVIEWED bundles can be applied")
    pay = man.get("payload", {})
    base = (root / pay.get("target_base", ".")).resolve()
    if root.resolve() not in (base, *base.parents):
        oc.die("target_base must lie inside the organism")
    if not base.is_dir():
        oc.die(f"target_base {base} does not exist")
    patches = [bdir / p for p in pay.get("patch_files", [])]
    news = [p for p in (bdir / "new_files").rglob("*") if p.is_file()] if (bdir / "new_files").is_dir() else []
    if patches and shutil.which("git") is None:
        oc.die("this bundle has .patch files, and applying them needs git, which is not installed "
               "(bundles with only new_files/ apply without git); the bundle is left as it was")
    lock = root / ".organism" / "run" / "patch.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        log = []
        for p in patches:
            r = _git_apply(base, p, "--check")
            log.append(f"check {p.name}: rc={r.returncode} {r.stderr.strip()}")
            if r.returncode:
                return _reject(root, bdir, man, "git apply --check failed", log, dry_run)
            paths, link = _patch_paths(base, p)
            if link:
                return _reject(root, bdir, man, f"bundle creates or changes a symlink ({p.name})", log, dry_run)
            for rel in paths:
                why = _control_path(root, base / rel)
                if why:
                    return _reject(root, bdir, man, f"bundle changes {why}: {rel}", log, dry_run)
        for n in news:
            dest = base / n.relative_to(bdir / "new_files")
            why = _control_path(root, dest) or ("a symlink" if n.is_symlink() else None)
            if why:
                return _reject(root, bdir, man, f"bundle writes {why}: {n.relative_to(bdir / 'new_files')}", log, dry_run)
            if dest.exists():
                return _reject(root, bdir, man, f"new file already exists: {dest.relative_to(root)}", log, dry_run)
        if dry_run:
            print("\n".join(log + [f"new file: {n.relative_to(bdir / 'new_files')}" for n in news]))
            print("patch: DRY-RUN OK (nothing changed)")
            return 0
        applied, copied = [], []
        for p in patches:
            r = _git_apply(base, p)
            log.append(f"apply {p.name}: rc={r.returncode} {r.stderr.strip()}")
            if r.returncode:
                _rollback(base, applied, copied)
                return _reject(root, bdir, man, "git apply failed", log, False)
            applied.append(p)
        for n in news:
            dest = base / n.relative_to(bdir / "new_files")
            why = _control_path(root, dest.parent) or _control_path(root, dest)   # re-check after the patches ran
            if why or n.is_symlink():
                _rollback(base, applied, copied)
                return _reject(root, bdir, man, f"bundle writes {why or 'a symlink'}: {dest.relative_to(base)}", log, False)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(n, dest)
            copied.append(dest)
        for g in pay.get("verification_gates", []):
            cmd = g.get("cmd") if isinstance(g, dict) else g
            try:
                # gates are the SOURCE member's commands: run them as that member, so owner-only commands refuse
                # even when the owner applies the bundle (F-CT-6)
                src = str(man.get("source") or "unknown")
                genv = dict(os.environ, ORGANISM_MEMBER=src, WATERING_DOMAIN=src, ORGANISM_VIA="patch-gate")
                r = subprocess.run(cmd, shell=True, cwd=base, capture_output=True, text=True, timeout=300, env=genv)
                rc, out = r.returncode, (r.stdout + r.stderr).strip()[-1000:]
            except subprocess.TimeoutExpired:
                rc, out = 124, "timeout"
            log.append(f"gate {cmd!r}: rc={rc} {out}")
            if rc:
                _rollback(base, applied, copied)
                return _reject(root, bdir, man, f"gate failed: {cmd}", log, False)
        return _finish(root, bdir, man, "APPLIED", "applied", log)


def _rollback(base: Path, applied: list, copied: list) -> None:
    for c in copied:
        c.unlink(missing_ok=True)
    for p in reversed(applied):
        _git_apply(base, p, "-R")


def _finish(root: Path, bdir: Path, man: dict, status: str, sub: str, log: list) -> int:
    now = oc.utc_now()
    man["status"] = status
    man.setdefault("history", []).append({"status": status, "at": now})
    import re as _re
    import organism_secrets as _s
    man["apply_log"] = [_s.redact(root, _re.sub(r"sdl_[a-z]_[A-Za-z0-9_-]{20,}", "[redacted token]", x)) for x in log]
    log = man["apply_log"]
    pil.write_json(bdir / "manifest.json", man)
    dest = pil.unique_path(root / "patches" / sub, bdir.name, "")
    shutil.move(str(bdir), dest)
    _outcome_wall(root, man, status, "\n".join(log), str(dest.relative_to(root)))
    pil.events.emit(root, "patch_applied" if status == "APPLIED" else "patch_rejected",
                    path=str(dest.relative_to(root)), source=man.get("source"), target=man.get("target"))
    print("\n".join(log))
    print(f"patch: {status} -> {dest.relative_to(root)}")
    return 0 if status == "APPLIED" else 1


def _reject(root: Path, bdir: Path, man: dict, why: str, log: list, dry_run: bool) -> int:
    log.append(f"REJECTED: {why}")
    if dry_run:
        print("\n".join(log))
        print("patch: DRY-RUN would reject (nothing changed)")
        return 1
    return _finish(root, bdir, man, "REJECTED", "rejected", log)


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    root = oc.org_root()
    cmd, rest = argv[0], argv[1:]
    if cmd == "create":
        ap = argparse.ArgumentParser(prog="organism patch create")
        ap.add_argument("--from", dest="src", required=True)
        ap.add_argument("--to", dest="dst", required=True)
        ap.add_argument("--desc", required=True)
        ap.add_argument("--target-base", required=True)
        ap.add_argument("--gate", action="append", default=[])
        ap.add_argument("--cite", action="append", default=[])
        ap.add_argument("--anti-binder", required=True)
        ap.add_argument("--why-rejected", required=True)
        ap.add_argument("--resurrection", required=True)
        a = ap.parse_args(rest)
        eps = pil.endpoints(root)
        for e in (a.src, a.dst):
            if e not in eps:
                oc.die(f"unknown endpoint '{e}'")
        if not pil.DESC_RX.match(a.desc):
            oc.die("--desc must be a short lowercase slug")
        d = pil.unique_path(root / "patches" / f"{a.src}-to-{a.dst}", f"{oc.utc_stamp()}_{a.desc}", "")
        (d / "new_files").mkdir(parents=True)
        (d / "verification_evidence").mkdir()
        pil.write_json(d / "manifest.json", {
            "id": f"{a.src}-to-{a.dst}_{d.name}", "source": a.src, "target": a.dst, "status": "PENDING",
            "created_at": oc.utc_now(), "citations": a.cite or ["CS-17: structural change across an ownership boundary"],
            "anti_binder": {"statement": a.anti_binder, "why_rejected": a.why_rejected,
                            "resurrection_condition": a.resurrection},
            "payload": {"target_base": a.target_base, "patch_files": [], "verification_gates": a.gate}})
        print(d.relative_to(root))
        return 0
    if cmd == "list":
        for d, m in bundles(root, "--all" in rest):
            print(f"{m.get('status', '?'):<9} {d.relative_to(root)}")
        return 0
    if cmd == "apply":
        ap = argparse.ArgumentParser(prog="organism patch apply")
        ap.add_argument("bundle")
        ap.add_argument("--dry-run", action="store_true")
        a = ap.parse_args(rest)
        b = Path(a.bundle)
        b = (b if b.exists() else root / b).resolve()
        return apply(root, b, a.dry_run)
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
