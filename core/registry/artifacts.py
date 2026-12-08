#!/usr/bin/env python3
"""organism artifact list|read — the files a member produced, and nothing else.

  organism artifact list <member-id> [--json]
  organism artifact read <member-id> <path> [--json]      path relative to the organism (as `list` prints it)

A member's artifacts are the files under its outputs/ directory plus the files matched by its `owns` globs, minus:
  - another member's directory (a child's files are the child's artifacts, not the parent's);
  - .env and .env.*, *.key, *.pem, id_* keys, credential/secret/token/storage-state/service-account files, .netrc
    and similar, archives and databases (their content cannot be checked), any file whose path is a value in .env,
    any file whose content looks like credentials (private keys, client secrets, tokens, passwords, browser sign-in
    state with cookies), .git/, .organism/, .claude/, logs/;
  - the channels (walls/, patches/, surprises/, archive/), which have their own commands;
  - anything whose real path (after symlinks) leaves those bounds.
`read` also refuses a file that contains a value from .env or the URGENT signing key, and caps text at 200 KB
(binary files come back base64-encoded with --json, up to the same cap).
"""
from __future__ import annotations

import base64
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(KIT / "lib"), str(HERE)]
import organism_common as oc  # noqa: E402
import organism_secrets as secrets_  # noqa: E402
import reg  # noqa: E402

MAX_BYTES = 200_000
MAX_LIST = 2000
NEVER_DIRS = {".git", ".organism", ".claude", "logs", "node_modules", "__pycache__"}
CHANNEL_DIRS = {"walls", "patches", "surprises", "archive"}
NEVER_FILE = re.compile(r"^(\.env(\..*)?|.*\.key|.*\.pem|id_(rsa|ed25519|ecdsa|dsa)(\.pub)?|.*\.p12|.*\.pfx"
                        r"|\.netrc|\.npmrc|\.pypirc|\.pgpass|\.git-credentials|.*credential.*|.*service[-_]?account.*"
                        r"|.*storage[-_]?state.*|.*secret.*|.*token.*\.json"
                        r"|.*\.(gz|tgz|zip|7z|tar|bz2|xz|zst|rar|gpg|age|kdbx|sqlite|db))$", re.I)


class ArtifactError(Exception):
    pass


def glob_rx(g: str) -> re.Pattern:
    out, i = "", 0
    g = g.strip("/")
    while i < len(g):
        if g[i:i + 3] == "**/":
            out += "(?:.*/)?"
            i += 3
        elif g[i:i + 2] == "**":
            out += ".*"
            i += 2
        elif g[i] == "*":
            out += "[^/]*"
            i += 1
        elif g[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(g[i])
            i += 1
    return re.compile(f"^{out}$")


def _bounds(root: Path, m: dict, r: dict):
    """(member dir, dirs of members that are not this member or its ancestors, compiled owns globs)."""
    mdir = reg.member_dir(root, m)
    others = []
    for o in r.get("members", []):
        od = reg.member_dir(root, o)
        if o["id"] != m["id"] and od != mdir and od not in mdir.parents:
            others.append(od)
    return mdir, others, [glob_rx(g) for g in m.get("owns", [])]


def _allowed(root: Path, rel: str, mdir: Path, others: list, rxs: list) -> bool:
    parts = rel.split("/")
    if any(p in NEVER_DIRS for p in parts[:-1]) or parts[0] in CHANNEL_DIRS or NEVER_FILE.match(parts[-1]):
        return False
    full = (root / rel).resolve()
    if _named_in_env(root, full) or (full.is_file() and looks_like_credentials(full)):
        return False
    rroot = root.resolve()
    if full != rroot and rroot not in full.parents:
        return False
    real_rel = os.path.relpath(full, rroot).replace(os.sep, "/")
    if real_rel != rel and not _allowed_plain(real_rel):
        return False
    if any(od == full or od in full.parents for od in others):
        return False
    outdir = mdir / "outputs"
    if outdir == full.parent or outdir in full.parents:
        return True
    return any(rx.match(real_rel) for rx in rxs)


CRED_CONTENT = re.compile(rb'"(private_key|client_secret|refresh_token|access_token|password|cookies)"\s*:'
                          rb'|-----BEGIN [A-Z ]*PRIVATE KEY-----|"origins"\s*:\s*\[\s*\{\s*"origin"', re.I)


def looks_like_credentials(full: Path) -> bool:
    """Content check (first 256 KB): private keys, OAuth/service-account secrets, browser sign-in state."""
    try:
        with open(full, "rb") as fh:
            head = fh.read(262144)
    except OSError:
        return False
    return bool(CRED_CONTENT.search(head))


def _named_in_env(root: Path, full: Path) -> bool:
    """A file whose path is a value in .env (e.g. a service-account JSON an integration reads) is never an artifact."""
    for v in secrets_.env_paths(root):
        try:
            if Path(v).expanduser().resolve() == full or (root / v).resolve() == full:
                return True
        except (OSError, RuntimeError, ValueError):
            continue
    return False


def _allowed_plain(rel: str) -> bool:
    parts = rel.split("/")
    return not (any(p in NEVER_DIRS for p in parts[:-1]) or parts[0] in CHANNEL_DIRS or NEVER_FILE.match(parts[-1]))


def list_artifacts(root: Path, member: str) -> list[dict]:
    r = reg.load(root)
    m = reg.get(r, member)
    if m is None:
        raise ArtifactError(f"no member '{member}'")
    mdir, others, rxs = _bounds(root, m, r)
    rroot = root.resolve()
    out = []
    start_dirs = [mdir]
    for g in m.get("owns", []):
        pre = []
        for part in g.strip("/").split("/"):
            if any(c in part for c in "*?["):
                break
            pre.append(part)
        d = (rroot / "/".join(pre)).resolve() if pre else rroot
        if d.is_dir() and d not in start_dirs:
            start_dirs.append(d)
    seen = set()
    for sd in start_dirs:
        for dp, dns, fns in os.walk(sd, followlinks=False):
            dpp = Path(dp)
            dns[:] = sorted(d for d in dns if d not in NEVER_DIRS
                            and not (dpp == rroot and d in CHANNEL_DIRS)
                            and (dpp / d).resolve() not in others)
            for fn in sorted(fns):
                f = dpp / fn
                rel = os.path.relpath(f, rroot).replace(os.sep, "/")
                if rel in seen or not _allowed(root, rel, mdir, others, rxs):
                    continue
                seen.add(rel)
                try:
                    st = f.stat()
                except OSError:
                    continue
                out.append({"path": rel, "size": st.st_size,
                            "modified_at": oc.datetime.fromtimestamp(st.st_mtime, oc.timezone.utc)
                            .strftime("%Y-%m-%dT%H:%M:%SZ")})
                if len(out) >= MAX_LIST:
                    return out
    return out


def read_artifact(root: Path, member: str, rel: str) -> dict:
    r = reg.load(root)
    m = reg.get(r, member)
    if m is None:
        raise ArtifactError(f"no member '{member}'")
    rel = rel.strip()
    if rel.startswith("./"):
        rel = rel[2:]
    if not rel or rel.startswith("/") or ".." in rel.split("/") or "\\" in rel or "\x00" in rel:
        raise ArtifactError("path must be relative to the organism, without '..'")
    mdir, others, rxs = _bounds(root, m, r)
    if not _allowed(root, rel, mdir, others, rxs):
        raise ArtifactError(f"{rel} is not one of {member}'s artifacts")
    f = (root / rel).resolve()
    if not f.is_file():
        raise ArtifactError(f"{rel} not found")
    size = f.stat().st_size
    with open(f, "rb") as fh:
        data = fh.read(MAX_BYTES + 1)
    truncated = len(data) > MAX_BYTES
    data = data[:MAX_BYTES]
    try:
        text = data.decode("utf-8")
        binary = False
    except UnicodeDecodeError:
        text = data.decode("latin-1")
        binary = True
    if secrets_.contains_secret(root, text) or secrets_.contains_secret(root, data.decode("utf-8", "replace")):
        raise ArtifactError(f"{rel} can't be shown: it contains a value from .env or a signing key")
    out = {"path": rel, "size": size, "truncated": truncated, "binary": binary}
    if binary:
        out["base64"] = base64.b64encode(data).decode()
    else:
        out["text"] = text
    return out


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    root = oc.org_root()
    js = "--json" in argv
    args = [a for a in argv if a != "--json"]
    try:
        if args[0] == "list" and len(args) == 2:
            rows = list_artifacts(root, args[1])
            if js:
                print(json.dumps(rows, indent=2))
            else:
                for x in rows:
                    print(f"{x['size']:>9}  {x['modified_at']}  {x['path']}")
                print(f"artifacts: {len(rows)}")
            return 0
        if args[0] == "read" and len(args) == 3:
            a = read_artifact(root, args[1], args[2])
            if js:
                print(json.dumps(a, indent=2))
            elif a["binary"]:
                oc.die(f"{a['path']} is binary; use --json for base64")
            else:
                sys.stdout.write(a["text"])
                if a["truncated"]:
                    print(f"\n[truncated at {MAX_BYTES} bytes of {a['size']}]", file=sys.stderr)
            return 0
    except ArtifactError as e:
        oc.die(str(e))
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
