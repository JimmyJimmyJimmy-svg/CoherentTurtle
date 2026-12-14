#!/bin/bash
# make_dmg.sh APP OUT.dmg — the disk image a person downloads: the app, a link to Applications (drag to install)
# and "Read Me First" with the one-time "Open Anyway" steps (the app is not notarized yet). The window has a
# background picture (icon, arrow, Applications, one line of text) and fixed icon places, set by a Finder pass;
# if Finder cannot be driven (a headless build machine) the image is still made, just without the layout.
set -euo pipefail
APP="${1:?app}"; DMG="${2:?out.dmg}"
MAC="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=../brand.env
source "$MAC/brand.env"
WORK="$(mktemp -d)"
STAGE="$WORK/stage"; mkdir -p "$STAGE"
ditto "$APP" "$STAGE/$(basename "$APP")"
ln -s /Applications "$STAGE/Applications"
sed "s/@@APP_NAME@@/$APP_NAME/g" "$MAC/Resources/ReadMeFirst.html" > "$STAGE/Read Me First.html"

# the background picture: 1x + 2x in one TIFF when both exist (sharp on Retina), else the 1x PNG
mkdir -p "$STAGE/.background"
BG1="$MAC/Resources/DMGBackground.png"; BG2="${BG1%.png}-2x.png"   # (named -2x, not @2x: tiffutil combines them by size)
BG_NAME=""
if [[ -f "$BG1" && -f "$BG2" ]] && tiffutil -cathidpicheck "$BG1" "$BG2" -out "$STAGE/.background/background.tiff" >/dev/null 2>&1; then
  BG_NAME="background.tiff"
elif [[ -f "$BG1" ]]; then
  cp "$BG1" "$STAGE/.background/background.png"; BG_NAME="background.png"
else
  echo "no DMGBackground.png: the window gets no background picture"
fi

# a writable image first (room for Finder's window settings), laid out, then compressed
RW="$WORK/rw.dmg"
SIZE_MB=$(( $(du -sm "$STAGE" | cut -f1) + 40 ))
for i in 1 2 3; do      # hosted runners sometimes answer "Resource busy" once
  hdiutil create -volname "$APP_NAME" -srcfolder "$STAGE" -fs HFS+ -format UDRW -size "${SIZE_MB}m" -ov "$RW" && break
  [[ $i == 3 ]] && exit 1; sleep 10
done

detach() {   # detach DEVICE_OR_MOUNTPOINT, retrying while Finder or Spotlight still hold it
  local i
  for i in 1 2 3 4 5; do
    hdiutil detach "$1" >/dev/null 2>&1 && return 0
    sleep 3
  done
  hdiutil detach -force "$1" >/dev/null 2>&1
}

layout() {   # the Finder pass; returns non-zero on any failure (the caller carries on without the layout)
  local out dev vol pid i
  out="$(hdiutil attach -readwrite -noverify -noautoopen "$RW")" || return 1
  dev="$(printf '%s\n' "$out" | awk '/^\/dev\//{print $1; exit}')"
  vol="$(printf '%s\n' "$out" | sed -n 's|^.*[[:space:]]\(/Volumes/.*\)$|\1|p' | sed 's/[[:space:]]*$//' | head -1)"
  [[ -n "$dev" && -d "$vol" ]] || { [[ -n "$dev" ]] && detach "$dev"; return 1; }
  # Finder may wait forever for an automation permission on a machine nobody watches: give it two minutes
  osascript - "$(basename "$vol")" "$(basename "$APP")" "$BG_NAME" > "$WORK/finder.log" 2>&1 <<'APPLESCRIPT' &
on run argv
  set volName to item 1 of argv
  set appItem to item 2 of argv
  set bgName to item 3 of argv
  tell application "Finder"
    tell disk volName
      open
      set current view of container window to icon view
      set toolbar visible of container window to false
      set statusbar visible of container window to false
      set the bounds of container window to {200, 120, 800, 548}
      set opts to the icon view options of container window
      set arrangement of opts to not arranged
      set icon size of opts to 96
      set text size of opts to 13
      if bgName is not "" then set background picture of opts to file (".background:" & bgName)
      set position of item appItem of container window to {150, 180}
      set position of item "Applications" of container window to {450, 180}
      set position of item "Read Me First.html" of container window to {300, 320}
      close
      open
      update without registering applications
      delay 2
      close
    end tell
  end tell
end run
APPLESCRIPT
  pid=$!
  for i in $(seq 1 120); do
    kill -0 "$pid" 2>/dev/null || break
    sleep 1
  done
  if kill -0 "$pid" 2>/dev/null; then kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; detach "$dev"; return 1; fi
  if ! wait "$pid"; then detach "$dev"; return 1; fi
  for i in 1 2 3 4 5 6 7 8 9 10; do        # Finder writes its window settings a moment later
    [[ -f "$vol/.DS_Store" ]] && break
    sleep 1
  done
  [[ -f "$vol/.DS_Store" ]] || { detach "$dev"; return 1; }
  chmod -Rf go-w "$vol" 2>/dev/null || true
  sync; sleep 2
  detach "$dev"
}

if layout; then
  echo "window layout set (background, icon places)"
else
  echo "window layout skipped: Finder could not be driven here ($(tr '\n' ' ' 2>/dev/null < "$WORK/finder.log" | cut -c1-160))"
fi

rm -f "$DMG"
for i in 1 2 3; do
  hdiutil convert "$RW" -format UDZO -imagekey zlib-level=9 -ov -o "$DMG" && break
  [[ $i == 3 ]] && exit 1; sleep 10
done
rm -f "$RW"
# check what a person gets: mount it, the app is there and its signature holds
MNT="$(mktemp -d)"
hdiutil attach -nobrowse -readonly -mountpoint "$MNT" "$DMG" >/dev/null
trap 'hdiutil detach "$MNT" >/dev/null 2>&1 || true' EXIT
ls -la "$MNT"
codesign --verify --deep --strict "$MNT/$(basename "$APP")"
test -L "$MNT/Applications" && test -f "$MNT/Read Me First.html"
test -d "$MNT/.background"
shasum -a 256 "$DMG"
du -h "$DMG"
