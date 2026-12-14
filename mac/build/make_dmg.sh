#!/bin/bash
# make_dmg.sh APP OUT.dmg — the disk image a person downloads: the app, a link to Applications (drag to install)
# and "Read Me First" with the one-time "Open Anyway" steps (the app is not notarized yet).
set -euo pipefail
APP="${1:?app}"; DMG="${2:?out.dmg}"
MAC="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=../brand.env
source "$MAC/brand.env"
STAGE="$(mktemp -d)/stage"; mkdir -p "$STAGE"
ditto "$APP" "$STAGE/$(basename "$APP")"
ln -s /Applications "$STAGE/Applications"
sed "s/@@APP_NAME@@/$APP_NAME/g" "$MAC/Resources/ReadMeFirst.html" > "$STAGE/Read Me First.html"
rm -f "$DMG"
for i in 1 2 3; do      # hosted runners sometimes answer "Resource busy" once
  hdiutil create -volname "$APP_NAME" -srcfolder "$STAGE" -fs HFS+ -format UDZO -imagekey zlib-level=9 -ov "$DMG" && break
  [[ $i == 3 ]] && exit 1; sleep 10
done
# check what a person gets: mount it, the app is there and its signature holds
MNT="$(mktemp -d)"
hdiutil attach -nobrowse -readonly -mountpoint "$MNT" "$DMG" >/dev/null
trap 'hdiutil detach "$MNT" >/dev/null 2>&1 || true' EXIT
ls -la "$MNT"
codesign --verify --deep --strict "$MNT/$(basename "$APP")"
test -L "$MNT/Applications" && test -f "$MNT/Read Me First.html"
shasum -a 256 "$DMG"
du -h "$DMG"
