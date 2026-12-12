#!/usr/bin/env bash
# lib/install/make_tarball.sh [--copy] [OUT_DIR] — package the toolkit as seedling.tar.gz (plus seedling.tar.gz.sha256), for
# people who do not use git: they download it, run `tar -xzf seedling.tar.gz && cd seedling && ./install.sh`.
#
# From a git checkout it packs the committed tree (`git archive HEAD`: nothing untracked, no .env, no local files).
# Without git, or with --copy (the working directory as it is, uncommitted changes included), it packs this
# directory, leaving out .git, .env files, caches, node_modules and other local files (the same list as .gitignore). The archive has one top directory, seedling/, and fixed file dates.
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
  mkdir "$tmp/$NAME"
  (cd "$KIT" && tar -cf - \
     --exclude=./.git --exclude='./.env' --exclude='./.env.*' --exclude='__pycache__' --exclude='*.pyc' \
     --exclude=./tmp --exclude='node_modules' --exclude=./integrations/browser/package-lock.json \
     --exclude='browser-check' --exclude='browser-capture' --exclude='./.organism' --exclude='./logs' .) \
    | (cd "$tmp/$NAME" && tar -xf -)
  [[ -f "$tmp/$NAME/env.example" ]] || { echo "env.example missing from the copy; refusing" >&2; exit 1; }
  (cd "$tmp" && tar --sort=name --mtime='2026-01-01 00:00:00Z' --owner=0 --group=0 --numeric-owner -cf - "$NAME") \
    | gzip -9n > "$tmp/out.tar.gz"
  how="copy of $KIT (no git)"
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
