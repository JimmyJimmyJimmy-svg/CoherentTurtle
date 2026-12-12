#!/usr/bin/env bash
# lib/install/make_tarball.sh [--copy] [OUT_DIR] — package the toolkit as seedling.tar.gz (plus seedling.tar.gz.sha256), for
# people who do not use git: they download it, run `tar -xzf seedling.tar.gz && cd seedling && ./install.sh`.
#
# From a git checkout it packs the committed tree (`git archive HEAD`: nothing untracked, no .env, no local files).
# Without git, or with --copy (the working directory as it is, uncommitted changes included), it packs this
# directory, leaving out what .gitignore lists, .git, caches, node_modules, logs and archives; it refuses to run if a
# file looks like a key or credential (.env, *.pem, *.key, .npmrc, service-account files, ...). The archive has one top directory, seedling/, and fixed file dates.
# OUT_DIR defaults to the current directory. Override the name with SEEDLING_TARBALL_NAME (default seedling).
set -euo pipefail
COPY=0; [[ "${1:-}" == --copy ]] && { COPY=1; shift; }
KIT="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)"
OUT="$(mkdir -p "${1:-.}" && cd "${1:-.}" && pwd)"
NAME="${SEEDLING_TARBALL_NAME:-seedling}"
DEST="$OUT/$NAME.tar.gz"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT

if ((!COPY)) && command -v git >/dev/null 2>&1 && git -C "$KIT" rev-parse --is-inside-work-tree >/dev/null 2>&1 \
   && [[ "$(git -C "$KIT" rev-parse --show-toplevel)" == "$KIT" ]]; then
  [[ -z "$(git -C "$KIT" status --porcelain)" ]] || echo "note: uncommitted changes are NOT in the archive (it packs HEAD)" >&2
  git -C "$KIT" archive --format=tar --prefix="$NAME/" HEAD | gzip -9n > "$tmp/out.tar.gz"
  how="git archive of $(git -C "$KIT" rev-parse --short HEAD)"
else
  # copy mode: what .gitignore leaves out is left out here too, and so are archives (an earlier seedling.tar.gz) and
  # the output directory; a file that looks like a key or credential stops the run instead of being packed
  python3 -I - "$KIT" "$tmp/$NAME" "$OUT" <<'PY2' || exit 1
import fnmatch, os, re, shutil, sys
kit, dest, out = (os.path.realpath(a) for a in sys.argv[1:4])
rules = []
for line in open(os.path.join(kit, ".gitignore"), encoding="utf-8", errors="replace").read().splitlines() \
        if os.path.exists(os.path.join(kit, ".gitignore")) else []:
    line = line.strip()
    if not line or line.startswith("#"):
        continue
    neg = line.startswith("!")
    line = line[1:] if neg else line
    rules.append((neg, line.endswith("/"), line.startswith("/") or "/" in line.strip("/"), line.strip("/")))
ALWAYS = {".git", ".organism", "logs", "node_modules", "__pycache__", ".claude"}
ARCHIVE = re.compile(r".*\.(gz|tgz|zip|7z|tar|bz2|xz|zst|rar)$", re.I)
KEYLIKE = re.compile(r"^(\.env(\..*)?|.*\.key|.*\.pem|id_(rsa|ed25519|ecdsa|dsa)(\.pub)?|.*\.p12|.*\.pfx|\.netrc|\.npmrc"
                     r"|\.pypirc|\.pgpass|\.git-credentials|.*credential.*|.*service[-_]?account.*|.*storage[-_]?state.*"
                     r"|.*secret.*|.*token.*\.json|.*cookie.*|.*\.kdbx)$", re.I)
KEY_OK = {"env.example", "organism_secrets.py"}   # toolkit code whose name only looks like a key file
def ignored(rel, is_dir):
    name, hit = rel.rsplit("/", 1)[-1], False
    for neg, dir_only, anchored, pat in rules:
        if dir_only and not is_dir:
            continue
        m = fnmatch.fnmatch(rel, pat) if anchored else fnmatch.fnmatch(name, pat)
        if m:
            hit = not neg
    return hit
bad = []
for root, dirs, files in os.walk(kit):
    rr = os.path.relpath(root, kit)
    rr = "" if rr == "." else rr + "/"
    dirs[:] = [d for d in dirs if d not in ALWAYS and not ignored(rr + d, True)
               and os.path.realpath(os.path.join(root, d)) not in (out, dest)]
    for f in files:
        rel = rr + f
        if ignored(rel, False) or ARCHIVE.match(f) or f.endswith(".sha256") and ARCHIVE.match(f[:-7]):
            continue
        if (KEYLIKE.match(f) or "/.aws/" in "/" + rel) and f not in KEY_OK:
            bad.append(rel)
            continue
        d = os.path.join(dest, rel)
        os.makedirs(os.path.dirname(d), exist_ok=True)
        shutil.copy2(os.path.join(kit, rel), d, follow_symlinks=False)
if bad:
    print("refusing: these look like keys or credentials and do not belong in the toolkit: " + ", ".join(sorted(bad)),
          file=sys.stderr)
    sys.exit(1)
PY2
  [[ -f "$tmp/$NAME/env.example" ]] || { echo "env.example missing from the copy; refusing" >&2; exit 1; }
  (cd "$tmp" && tar --sort=name --mtime='2026-01-01 00:00:00Z' --owner=0 --group=0 --numeric-owner -cf - "$NAME") \
    | gzip -9n > "$tmp/out.tar.gz"
  how="copy of $KIT$( ((COPY)) && printf ' (--copy)' || printf ' (not a git checkout of the toolkit, or no git)')"
fi
# the archive must hold the installer and the command, and nothing that looks like a key file
list="$(tar -tzf "$tmp/out.tar.gz")"
grep -qx "$NAME/install.sh" <<<"$list" && grep -qx "$NAME/bin/organism" <<<"$list" \
  || { echo "archive is missing install.sh or bin/organism; refusing" >&2; exit 1; }
if grep -E "(^|/)\.env(\..*)?$" <<<"$list" | grep -v '/env\.example$' | grep -q .; then
  echo "archive contains a .env file; refusing" >&2; exit 1
fi
mv "$tmp/out.tar.gz" "$DEST"
(cd "$OUT" && sha256sum "$NAME.tar.gz" > "$NAME.tar.gz.sha256")
echo "wrote $DEST ($(du -h "$DEST" | cut -f1), $(wc -l <<<"$list") entries; $how)"
echo "sha256: $(cut -d' ' -f1 "$DEST.sha256")"
echo "use: tar -xzf $NAME.tar.gz && cd $NAME && ./install.sh"
