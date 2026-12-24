#!/bin/bash
# build_app.sh [OUT_DIR] — build the Mac app on a Mac with Xcode (GitHub's macOS runners): Swift app + helper, the
# toolkit with its pinned Python, jq, llama.cpp and OpenCode inside, ad-hoc signed. Prints the .app path last.
#   BUILD_NUMBER=N   bundle build number (CI: the run number)
#   SIGN_ID=-        codesign identity ("-" = ad-hoc; later "Developer ID Application: ..." with notarization)
#   FETCH_CACHE=DIR  where pinned downloads are kept between builds
set -euo pipefail
MAC="$(cd "$(dirname "$0")/.." && pwd)"
KIT="$(cd "$MAC/.." && pwd)"
# shellcheck source=../brand.env
source "$MAC/brand.env"
OUT="${1:-$MAC/.build/dist}"
BUILD_NUMBER="${BUILD_NUMBER:-1}"
SIGN_ID="${SIGN_ID:--}"
ARCH=arm64
MIN_MACOS="$(tr -d '[:space:]' < "$MAC/build/MIN_MACOS")"     # the one place the app's minimum macOS is set

echo "== Swift build ($ARCH, release)"
swift build -c release --arch "$ARCH" --package-path "$MAC"
BIN="$(swift build -c release --arch "$ARCH" --package-path "$MAC" --show-bin-path)"

APP="$OUT/$APP_NAME.app"
C="$APP/Contents"
rm -rf "$APP"
mkdir -p "$C/MacOS" "$C/Resources" "$C/Frameworks" "$C/Library/LaunchAgents"
cp "$BIN/CoherentTurtle" "$C/MacOS/$APP_EXEC"
cp "$BIN/turtle-agent" "$C/MacOS/turtle-agent"
SPK="$(find "$BIN" -maxdepth 2 -type d -name Sparkle.framework 2>/dev/null | head -1 || true)"
[[ -n "$SPK" ]] || SPK="$(find "$MAC/.build" -maxdepth 6 -type d -name Sparkle.framework -path '*macos*' 2>/dev/null | head -1 || true)"
[[ -n "$SPK" ]] || { echo "Sparkle.framework not found in the build" >&2; exit 1; }
ditto "$SPK" "$C/Frameworks/Sparkle.framework"

echo "== Info.plist and the login-item agents"
# written with plistlib: every value is data, nothing is parsed from a command line (the name has a space)
MIN_MACOS="$MIN_MACOS" APP_NAME="$APP_NAME" APP_EXEC="$APP_EXEC" BUNDLE_ID="$BUNDLE_ID" APP_VERSION="$APP_VERSION" BUILD_NUMBER="$BUILD_NUMBER" \
SPARKLE_FEED_URL="$SPARKLE_FEED_URL" SPARKLE_PUBLIC_KEY="$SPARKLE_PUBLIC_KEY" /usr/bin/python3 -I - "$C" <<'PY'
import os, plistlib, sys
C = sys.argv[1]; e = os.environ
info = {"CFBundleName": e["APP_NAME"], "CFBundleDisplayName": e["APP_NAME"], "CFBundleIdentifier": e["BUNDLE_ID"],
        "CFBundleExecutable": e["APP_EXEC"], "CFBundleIconFile": "AppIcon", "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": e["APP_VERSION"], "CFBundleVersion": e["BUILD_NUMBER"],
        "CFBundleInfoDictionaryVersion": "6.0", "LSMinimumSystemVersion": e["MIN_MACOS"], "LSUIElement": True,
        "NSHighResolutionCapable": True, "LSApplicationCategoryType": "public.app-category.productivity",
        "LSArchitecturePriority": ["arm64"]}
on = bool(e.get("SPARKLE_FEED_URL") and e.get("SPARKLE_PUBLIC_KEY"))
info["SUEnableAutomaticChecks"] = on          # the daily check is on from the start (no "check automatically?" ask)
if on:
    info["SUFeedURL"] = e["SPARKLE_FEED_URL"]; info["SUPublicEDKey"] = e["SPARKLE_PUBLIC_KEY"]
    info["SUScheduledCheckInterval"] = 86400  # once a day
    info["SUVerifyUpdateBeforeExtraction"] = True   # the download's EdDSA signature is checked before it is opened
with open(os.path.join(C, "Info.plist"), "wb") as f:
    plistlib.dump(info, f)
for label, mode, keep in (("to.organism.turtle.app.loop", "run", True), ("to.organism.turtle.app.ensure", "ensure", False)):
    a = {"Label": label, "BundleProgram": "Contents/MacOS/turtle-agent", "ProgramArguments": ["turtle-agent", mode],
         "AssociatedBundleIdentifiers": [e["BUNDLE_ID"]], "ProcessType": "Standard"}
    if keep:                                  # the loop: restarted after a crash and at log-in
        a["RunAtLoad"] = a["KeepAlive"] = True
        a["ThrottleInterval"] = 10            # seconds between restarts
        a["ExitTimeOut"] = 150                # seconds launchd waits while a running task winds down
    else:                                     # the five-minute check
        a["RunAtLoad"] = False
        a["StartInterval"] = 300
    with open(os.path.join(C, "Library", "LaunchAgents", label + ".plist"), "wb") as f:
        plistlib.dump(a, f)
PY
printf 'APPL????' > "$C/PkgInfo"
plutil -lint "$C/Info.plist" "$C"/Library/LaunchAgents/*.plist
test "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleName' "$C/Info.plist")" = "$APP_NAME"

echo "== icon"
# 16, 32 and 64 px come from hand-simplified masters (AppIcon-16/32/64.png next to the 1024, drawn by
# build/make_icons.py); the larger sizes are scaled from the 1024. A missing master falls back to scaling.
ICONSET="$(mktemp -d)/AppIcon.iconset"; mkdir -p "$ICONSET"
icon_px() {   # icon_px PIXELS OUT
  local master="$MAC/${ICON_PNG%.png}-$1.png"
  if [[ -f "$master" ]]; then cp "$master" "$2"; else sips -z "$1" "$1" "$MAC/$ICON_PNG" --out "$2" >/dev/null; fi
}
for s in 16 32; do
  icon_px $s "$ICONSET/icon_${s}x${s}.png"
  icon_px $((s * 2)) "$ICONSET/icon_${s}x${s}@2x.png"
done
for s in 128 256 512; do
  sips -z $s $s "$MAC/$ICON_PNG" --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
  sips -z $((s * 2)) $((s * 2)) "$MAC/$ICON_PNG" --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$C/Resources/AppIcon.icns"
# the same pictures as an asset catalog (Assets.car + CFBundleIconName): what current macOS prefers for the app's
# icon in notifications, the Dock and Finder; the .icns stays for older systems. Needs actool (Xcode; on the runner).
if xcrun --find actool >/dev/null 2>&1; then
  XCA="$(mktemp -d)/Assets.xcassets"; mkdir -p "$XCA/AppIcon.appiconset"
  cp "$ICONSET"/*.png "$XCA/AppIcon.appiconset/"
  /usr/bin/python3 -I - "$XCA" <<'PY'
import json, os, sys
d = sys.argv[1]
images = []
for s in (16, 32, 128, 256, 512):
    for scale, suffix in ((1, ""), (2, "@2x")):
        images.append({"idiom": "mac", "size": "%dx%d" % (s, s), "scale": "%dx" % scale,
                       "filename": "icon_%dx%d%s.png" % (s, s, suffix)})
json.dump({"info": {"version": 1, "author": "xcode"}}, open(os.path.join(d, "Contents.json"), "w"))
json.dump({"images": images, "info": {"version": 1, "author": "xcode"}},
          open(os.path.join(d, "AppIcon.appiconset", "Contents.json"), "w"))
PY
  PARTIAL="$(mktemp -d)/partial.plist"
  if xcrun actool "$XCA" --compile "$C/Resources" --platform macosx --minimum-deployment-target "$MIN_MACOS" \
       --app-icon AppIcon --output-partial-info-plist "$PARTIAL" --errors --warnings && [[ -f "$C/Resources/Assets.car" ]]; then
    /usr/libexec/PlistBuddy -c "Add :CFBundleIconName string AppIcon" "$C/Info.plist"
    plutil -lint "$C/Info.plist"
  else   # the smoke step "the app icon is registered" reports it; the .icns icon still works
    echo "actool failed: the app gets the .icns icon only"; rm -f "$C/Resources/Assets.car"
  fi
else
  echo "no actool (Xcode) here: the app gets the .icns icon only (notifications may keep an older icon)"
fi
# the menu-bar pictures (36x36 templates, loaded by name; the app falls back to a system symbol without them)
MB="$MAC/${ICON_MENUBAR_DIR:-Resources/MenuBar}"
if ls "$MB"/*.png >/dev/null 2>&1; then
  mkdir -p "$C/Resources/MenuBar"
  cp "$MB"/*.png "$C/Resources/MenuBar/"
else
  echo "no menu-bar pictures in $MB: the app will use the system turtle symbol"
fi
# the turtle inside the windows (panel header, task list, the crawl while a task runs): <name>.png + <name>-2x.png,
# loaded by name from Resources/Turtle; the app falls back to the system symbol without them
if ls "$MAC/Resources/Turtle"/*.png >/dev/null 2>&1; then
  mkdir -p "$C/Resources/Turtle"
  cp "$MAC/Resources/Turtle"/*.png "$C/Resources/Turtle/"
else
  echo "no in-app turtle pictures in Resources/Turtle: the app will use the system turtle symbol"
fi

echo "== toolkit (+ pinned Python, jq, llama.cpp, OpenCode)"
T="$C/Resources/toolkit"
mkdir -p "$T"
# the toolkit as released, without this app's sources, the tests and CI files
rsync -a --delete --exclude /mac/ --exclude /tests/ --exclude /integrations/browser/tests/ --exclude /.github/ --exclude /.git/ --exclude '__pycache__/' \
  --exclude '*.pyc' --exclude /.tools/ --exclude /.engines/ --exclude /browser-capture/ --exclude 'browser-capture/' --exclude 'node_modules/' \
  --exclude /core/mesh/turtle-net/ "$KIT/" "$T/"
test ! -e "$T/mac" && test ! -e "$T/tests" && test ! -e "$T/.github"     # (macOS 15.4+ rsync is openrsync)

echo "== turtle-net (the mesh's network helper, Rust, from core/mesh/turtle-net with its Cargo.lock)"
# Built here from the pinned lock (--locked), without the relay feature; it lands in toolkit/bin, where net.py looks.
# TURTLE_NET_PREBUILT=<file> uses a binary built elsewhere (same source) instead.
if [[ -n "${TURTLE_NET_PREBUILT:-}" ]]; then
  install -m 755 "$TURTLE_NET_PREBUILT" "$T/bin/turtle-net"
else
  command -v cargo >/dev/null || { echo "cargo (Rust) is needed to build turtle-net"; exit 1; }
  TN_TARGET="${TURTLE_NET_TARGET:-$OUT/turtle-net-target}"
  MACOSX_DEPLOYMENT_TARGET="$MIN_MACOS" CARGO_TARGET_DIR="$TN_TARGET" \
    cargo build --release --locked --manifest-path "$KIT/core/mesh/turtle-net/Cargo.toml"
  install -m 755 "$TN_TARGET/release/turtle-net" "$T/bin/turtle-net"
fi
"$T/bin/turtle-net" version
/usr/bin/python3 -I "$MAC/build/fetch_pinned.py" "$T" --cache "${FETCH_CACHE:-$HOME/.cache/coherent-turtle-build}"
# the pinned Python carries no CA list of its own (its HTTPS failed certificate checks on macOS, mac-app 51639879043):
# the system's trusted roots as PEM, used through SSL_CERT_FILE by bin/organism (0.2 M4)
mkdir -p "$T/.tools/etc"
security find-certificate -a -p /System/Library/Keychains/SystemRootCertificates.keychain > "$T/.tools/etc/cacert.pem"
test -s "$T/.tools/etc/cacert.pem" && echo "CA roots for the pinned Python: $(grep -c 'BEGIN CERTIFICATE' "$T/.tools/etc/cacert.pem")"
find "$T" -name '__pycache__' -type d -prune -exec rm -rf {} +
# every program inside must run on the minimum macOS the app declares (jq 1.8.2 needs 14.0, llama.cpp 13.3)
/usr/bin/python3 -I "$MAC/build/check_min_macos.py" "$APP" --min "$MIN_MACOS"
xattr -cr "$APP" 2>/dev/null || true

echo "== sign ($([[ "$SIGN_ID" == - ]] && echo ad-hoc || echo "$SIGN_ID"))"
# every Mach-O file inside the toolkit (Python and its modules, jq, llama.cpp and its libraries, OpenCode), then
# Sparkle, the helper, the app. Ad-hoc now; a Developer ID identity later adds --options runtime --timestamp.
n=0
while IFS= read -r -d '' f; do
  if [[ "$(file -b "$f")" == *Mach-O* ]]; then codesign --force --sign "$SIGN_ID" "$f"; n=$((n + 1)); fi
done < <(find "$T" -type f \( -perm -u+x -o -name '*.dylib' -o -name '*.so' -o -name '*.node' \) -print0)
echo "signed $n Mach-O files in the toolkit"
# signing changed OpenCode's packaged native module: its manifest is rewritten (water.sh checks it before copying)
if [[ -d "$T/.tools/opencode/config-seed" ]]; then
  "$T/.tools/bin/python3" -B "$T/lib/install/opencode_deps.py" manifest "$T/.tools/opencode/config-seed"
fi
codesign --force --deep --sign "$SIGN_ID" "$C/Frameworks/Sparkle.framework"
codesign --force --sign "$SIGN_ID" --identifier "$BUNDLE_ID.agent" "$C/MacOS/turtle-agent"
codesign --force --sign "$SIGN_ID" "$APP"
codesign --verify --deep --strict --verbose=2 "$APP"
du -sh "$APP"
echo "$APP"
