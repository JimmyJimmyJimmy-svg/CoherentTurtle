#!/usr/bin/env python3
"""organism backup --dest DIR [--passphrase-file F] [--keep N]
organism restore <archive> --into DIR [--passphrase-file F]

backup   writes DIR/organism-<name>-<utc_stamp>.tar.gz (or .tar.gz.gpg) plus a .json sidecar {sha256, encrypted,
         includes_secrets, ...}. Left out always: logs/, .organism/run/, .git/. Without --passphrase-file the keys
         (.env, .organism/urgent_hmac.key) are LEFT OUT and the archive is plain; with it they are included and the
         archive is encrypted with `gpg --symmetric` (AES256; gpg must be installed). --keep N deletes this organism's
         older archives in DIR beyond the newest N (default: keep all). DIR is any directory you choose (an external
         disk, a mounted share); nothing is uploaded anywhere.
restore  checks the sidecar sha256 when present, decrypts if needed, refuses a non-empty target, refuses archive
         members with absolute paths, '..' or links leaving the target, extracts, then rewrites the hooks for the new
         location. Keys left out of a plain backup must be put back by hand (.env; `organism init` makes a new
         URGENT key only for new organisms: restore makes one if missing).
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import secrets
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(KIT / "lib"), str(KIT / "core" / "hooks")]
import organism_common as oc  # noqa: E402

EXCLUDE_DIRS = {"logs", ".git"}
SECRETS = {".env", ".organism/urgent_hmac.key", ".organism/mesh/identity.json", ".organism/mesh/links.json"}  # mesh: keys + link codes


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _include(rel: str, with_secrets: bool) -> bool:
    parts = rel.split("/")
    if parts[0] in EXCLUDE_DIRS or rel.startswith(".organism/run"):
        return False
    if not with_secrets and (rel in SECRETS or parts[-1].startswith(".env")):
        return False
    return True


def _gpg(args: list[str], pf: Path, data: bytes) -> bytes:
    shutil.which("gpg") or oc.die("gpg is needed for encrypted backups (install gnupg) or omit --passphrase-file")
    r = subprocess.run(["gpg", "--batch", "--yes", "--quiet", "--pinentry-mode", "loopback", "--passphrase-file",
                        str(pf), *args], input=data, capture_output=True)
    if r.returncode:
        oc.die(f"gpg failed: {r.stderr.decode(errors='replace').strip()[:300]}")
    return r.stdout


def backup(a) -> int:
    root = oc.org_root()
    name = (json.loads((root / ".organism" / "organism.json").read_text())).get("name", "organism")
    dest = Path(a.dest).expanduser().resolve()
    if root in (dest, *dest.parents):
        oc.die("--dest must be outside the organism")
    dest.mkdir(parents=True, exist_ok=True)
    pf = Path(a.passphrase_file).expanduser() if a.passphrase_file else None
    if pf and not pf.is_file():
        oc.die(f"passphrase file not found: {pf}")
    buf = io.BytesIO()
    n = 0
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for p in sorted(root.rglob("*")):
            rel = p.relative_to(root).as_posix()
            if not _include(rel, pf is not None) or (p.is_dir() and not p.is_symlink()):
                continue
            tf.add(p, arcname=rel, recursive=False)
            n += 1
    data = buf.getvalue()
    stem = f"organism-{name}-{oc.utc_stamp()}.tar.gz"
    if pf:
        data = _gpg(["--symmetric", "--cipher-algo", "AES256", "-o", "-"], pf, data)
        stem += ".gpg"
    out = dest / stem
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    side = {"archive": stem, "sha256": _sha(out), "organism": name, "created_at": oc.utc_now(), "files": n,
            "encrypted": pf is not None, "includes_secrets": pf is not None, "kit": str(KIT)}
    (dest / (stem + ".json")).write_text(json.dumps(side, indent=2) + "\n")
    if a.keep:
        mine = sorted(dest.glob(f"organism-{name}-*.tar.gz*"))
        mine = [m for m in mine if not m.name.endswith(".json")]
        for old in mine[:-a.keep]:
            old.unlink()
            Path(str(old) + ".json").unlink(missing_ok=True)
    print(f"backup: {out} ({n} files, {'encrypted, keys included' if pf else 'plain, keys left out'})")
    return 0


def _safe_members(tf: tarfile.TarFile, target: Path):
    for m in tf.getmembers():
        p = Path(m.name)
        if p.is_absolute() or ".." in p.parts:
            oc.die(f"refusing archive member {m.name!r}")
        if m.issym() or m.islnk():
            link = Path(m.linkname)
            dest = (target / p.parent / link).resolve() if m.issym() else (target / link).resolve()
            if link.is_absolute() or target.resolve() not in (dest, *dest.parents):
                oc.die(f"refusing link {m.name!r} -> {m.linkname!r} (leaves the target)")
        elif not (m.isfile() or m.isdir()):
            oc.die(f"refusing special archive member {m.name!r}")
        yield m


def restore(a) -> int:
    arc = Path(a.archive).expanduser().resolve()
    target = Path(a.into).expanduser().resolve()
    if not arc.is_file():
        oc.die(f"no archive at {arc}")
    if target.exists() and any(target.iterdir()):
        oc.die(f"{target} is not empty")
    side = Path(str(arc) + ".json")
    if side.is_file():
        want = json.loads(side.read_text()).get("sha256")
        if want and want != _sha(arc):
            oc.die("sha256 does not match the sidecar: the archive is damaged or was changed")
    data = arc.read_bytes()
    if arc.name.endswith(".gpg"):
        if not a.passphrase_file:
            oc.die("encrypted archive: pass --passphrase-file")
        data = _gpg(["--decrypt"], Path(a.passphrase_file).expanduser(), data)
    target.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        tf.extractall(target, members=list(_safe_members(tf, target)))
    if not (target / ".organism" / "organism.json").is_file():
        oc.die("the archive does not hold an organism (.organism/organism.json missing)")
    key = target / ".organism" / "urgent_hmac.key"
    if not key.exists():
        fd = os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(secrets.token_hex(32) + "\n")
    env = target / ".env"
    if env.exists():
        os.chmod(env, 0o600)
    for d in ("logs", ".organism/run"):
        (target / d).mkdir(parents=True, exist_ok=True)
    os.environ["ORGANISM_ROOT"] = str(target)
    import install as hooks_install
    hooks_install.install(target)
    print(f"restore: {target}")
    if not env.exists():
        print("restore: no .env in the archive (plain backup): copy your keys back into .env (mode 600)")
    print("next: cd into it and run `organism doctor`")
    return 0


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    cmd, rest = argv[0], argv[1:]
    if cmd == "backup":
        ap = argparse.ArgumentParser(prog="organism backup")
        ap.add_argument("--dest", required=True)
        ap.add_argument("--passphrase-file")
        ap.add_argument("--keep", type=int, default=0)
        return backup(ap.parse_args(rest))
    if cmd == "restore":
        ap = argparse.ArgumentParser(prog="organism restore")
        ap.add_argument("archive")
        ap.add_argument("--into", required=True)
        ap.add_argument("--passphrase-file")
        return restore(ap.parse_args(rest))
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
