#!/bin/bash
# publish_appcast.sh VERSION — after the tag vVERSION has published its GitHub Release: download the release's disk
# image, check it against the release's SHA256SUMS.txt, sign it with the update key kept on this machine, and add it
# to appcast.xml on the branch 'appcast' of this repository (a commit on a local branch; pushing is a separate step:
# git push origin appcast). Installed apps read the appcast at mac/brand.env's SPARKLE_FEED_URL.
#
#   SPARKLE_KEY_FILE   the private key (default ~/.config/coherent-turtle-release/sparkle_ed25519.key, mode 600;
#                      made once with: appcast.py keygen --key-file <it>). Never printed, never on a command line.
#   RELEASE_PY         a Python with 'cryptography' (default ~/.local/opt/coherent-turtle-release/venv/bin/python)
#   APPCAST_WORKTREE   where the 'appcast' branch is checked out (default <repo>/../appcast-worktree)
#   RELEASE_DOWNLOAD   a folder that already holds the release files (skips the download; for tests)
#   APPCAST_REMOTE     the git remote of the repository the feed URL names (default: the remote whose URL is that
#                      repository; none -> stop, so the feed is never pushed to another repository)
set -euo pipefail
V="${1:?usage: publish_appcast.sh VERSION (e.g. 0.1.1)}"
[[ "$V" =~ ^[0-9]+(\.[0-9]+){1,3}$ ]] || { echo "publish_appcast: '$V' is not a version like 0.1.1" >&2; exit 2; }
MAC="$(cd "$(dirname "$0")/.." && pwd)"
REPO_DIR="$(cd "$MAC/.." && pwd)"
# shellcheck source=../brand.env
source "$MAC/brand.env"
KEY="${SPARKLE_KEY_FILE:-$HOME/.config/coherent-turtle-release/sparkle_ed25519.key}"
PY="${RELEASE_PY:-$HOME/.local/opt/coherent-turtle-release/venv/bin/python}"
WT="${APPCAST_WORKTREE:-$REPO_DIR/../appcast-worktree}"
REMOTE="${APPCAST_REMOTE:-}"
[[ -f "$KEY" ]] || { echo "publish_appcast: no update key at $KEY" >&2; exit 1; }
[[ -n "$SPARKLE_PUBLIC_KEY" && -n "$SPARKLE_FEED_URL" ]] || { echo "publish_appcast: updates are off in mac/brand.env" >&2; exit 1; }
[[ "$APP_VERSION" == "$V" ]] || echo "publish_appcast: note: mac/brand.env says $APP_VERSION (this checkout), publishing $V"

# the release's own address: https://github.com/<owner>/<repo>, from the feed URL's .../<owner>/<repo>/raw/appcast/...
BASE="$(sed -E 's#^(https://github.com/[^/]+/[^/]+)/raw/.*#\1#' <<<"$SPARKLE_FEED_URL")"
[[ "$BASE" == https://github.com/* ]] || { echo "publish_appcast: cannot tell the repository from $SPARKLE_FEED_URL" >&2; exit 1; }
SLUG="${BASE#https://github.com/}"
if [[ -z "$REMOTE" ]]; then
  while read -r name url _; do
    u="${url%.git}"
    if [[ "$(tr '[:upper:]' '[:lower:]' <<<"$u")" == *"$(tr '[:upper:]' '[:lower:]' <<<"$SLUG")" ]]; then REMOTE="$name"; break; fi
  done < <(git -C "$REPO_DIR" remote -v)
  if [[ -z "$REMOTE" ]]; then
    echo "publish_appcast: no git remote here is $BASE (the repository installed apps read); add one, e.g." >&2
    echo "  git -C '$REPO_DIR' remote add updates <its push URL>   then run again with APPCAST_REMOTE=updates" >&2
    git -C "$REPO_DIR" remote -v >&2
    exit 1
  fi
fi
DMG="Coherent-Turtle-$V.dmg"
URL="$BASE/releases/download/v$V/$DMG"

DL="${RELEASE_DOWNLOAD:-}"
if [[ -z "$DL" ]]; then
  DL="$(mktemp -d)"; trap 'rm -rf "$DL"' EXIT
  for f in "$DMG" SHA256SUMS.txt release.json; do
    curl -fsSL --retry 3 -o "$DL/$f" "$BASE/releases/download/v$V/$f"
  done
fi
# the image is the one the release lists (CI's build), not something else under that name
want=""
while read -r sum name; do if [[ "${name#\*}" == "$DMG" ]]; then want="$sum"; fi; done < "$DL/SHA256SUMS.txt"
have="$(sha256sum "$DL/$DMG" | awk '{print $1}')"
[[ -n "$want" && "$want" == "$have" ]] || { echo "publish_appcast: $DMG sha256 $have does not match SHA256SUMS.txt ($want)" >&2; exit 1; }
BUILD="$("$PY" -I -c 'import json,sys; j=json.load(open(sys.argv[1])); assert j["version"]==sys.argv[2], j; print(int(j["build"]))' "$DL/release.json" "$V")"
MIN="$("$PY" -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("min_macos") or "14.0")' "$DL/release.json")"
NOTES="$MAC/release-notes/$V.md"
[[ -f "$NOTES" ]] || { echo "publish_appcast: no release notes at $NOTES" >&2; exit 1; }

# the 'appcast' branch: only appcast.xml and a README, no history of the app's code
cd "$REPO_DIR"
if [[ ! -d "$WT/.git" && ! -f "$WT/.git" ]]; then
  if git show-ref --quiet refs/heads/appcast; then
    git worktree add -q "$WT" appcast
  elif git ls-remote --exit-code --heads "$REMOTE" appcast >/dev/null 2>&1; then
    git fetch -q "$REMOTE" appcast:appcast && git worktree add -q "$WT" appcast
  else
    git worktree add -q --detach "$WT"
    (cd "$WT" && git checkout -q --orphan appcast && git rm -rq --cached . && find . -mindepth 1 -maxdepth 1 ! -name .git -exec rm -rf {} +)
    printf '%s\n' "# Coherent Turtle updates" "" \
      "appcast.xml lists the versions the Mac app offers in Check for Updates (Sparkle). Each download is signed;" \
      "the app checks the signature against the key built into it before it replaces anything." > "$WT/README.md"
  fi
fi
"$PY" -I "$MAC/release/appcast.py" update --appcast "$WT/appcast.xml" --key-file "$KEY" --file "$DL/$DMG" --url "$URL" \
  --version "$V" --build "$BUILD" --notes "$NOTES" --min-macos "$MIN" --expect-public-key "$SPARKLE_PUBLIC_KEY"
cd "$WT"
git add appcast.xml README.md 2>/dev/null || git add appcast.xml
git -c commit.gpgsign=false commit -q -m "appcast: Coherent Turtle $V (build $BUILD)"
git log --oneline -1
echo "publish_appcast: committed on branch 'appcast' in $WT."
echo "Publish it to $BASE (the repository installed apps read; remote '$REMOTE' = $(git -C "$REPO_DIR" remote get-url "$REMOTE")):"
echo "  git -C '$REPO_DIR' push $REMOTE appcast"
