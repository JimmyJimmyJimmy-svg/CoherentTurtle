#!/bin/bash
# update_test.sh APP REPORT_DIR — a real update through Sparkle on a Mac (GitHub's runner, after the launch check):
#   1. two copies of the freshly built app, the same in everything but these Info.plist values: a test EdDSA key
#      (made here; the release key never leaves the release machine), a local feed http://127.0.0.1:8765, and the
#      build number (B "installed", B+1 "offered"); each re-sealed with an ad-hoc signature, as the release is
#   2. the offered copy in a disk image made by make_dmg.sh, signed by mac/release/appcast.py (the release path)
#   3. the installed copy in /Applications, opened once so the loop runs as a background service; a stand-in for a
#      model engine runs from inside the app (its program is the app's Python, as llama-server is the app's)
#   4. opened again with --update-check-now --update-install-now: Sparkle checks, downloads, checks the signature,
#      the app stops what runs from it (organism turtle app-update hold), Sparkle replaces the app and relaunches it
#   5. checked: the new build is in /Applications and running, the hold is lifted, the loop runs from the new copy,
#      the stand-in engine is gone, the Turtle folder and the app's settings are as they were, no download mark,
#      the signature verifies
# What only the clicks add (not done here: a runner cannot click Sparkle's window): the window itself. Sparkle's
# window and the automatic path end in the same installer and the same app code (Updater.swift).
set -o pipefail      # (no -u: macOS's bash 3.2 and empty arrays)
APP="${1:?built app}"; OUT="${2:?report dir}"
MAC="$(cd "$(dirname "$0")/.." && pwd)"
source "$MAC/brand.env"
W="${RUNNER_TEMP:-/tmp}/update-test"; rm -rf "$W"; mkdir -p "$W/serve" "$OUT"
DEST="/Applications/$APP_NAME.app"
PB=/usr/libexec/PlistBuddy
REPORT="$OUT/update-test.json"
say() { echo "update-test: $*"; }    # (not log: that is /usr/bin/log below)
RESULTS=()
rec() {   # rec NAME true|false [DETAIL]
  local name="${1}" ok="${2}" detail; detail="$(printf '%s' "${3:-}" | tr '"\\\n' "'/ " | cut -c1-400)"
  RESULTS+=("{\"check\": \"${name}\", \"ok\": ${ok}, \"detail\": \"${detail}\"}"); say "${name}: ${ok} ${detail}"
}
finish() {
  local all=true; for r in "${RESULTS[@]}"; do [[ "$r" == *'"ok": false'* ]] && all=false; done
  { echo "{\"ok\": $all, \"checks\": ["; local i=0; for r in "${RESULTS[@]}"; do [[ $i -gt 0 ]] && echo ","; echo "  $r"; i=$((i+1)); done; echo "]}"; } > "$REPORT"
  mkdir -p "$OUT/update-test-logs"; cp "$W"/*.log "$OUT/update-test-logs/" 2>/dev/null
  [[ -n "${BID:-}" ]] && defaults read "$BID" > "$OUT/update-test-logs/sparkle-defaults.txt" 2>&1
  log show --last 15m --style compact --predicate 'process == "CoherentTurtle" OR process == "Autoupdate" OR process == "Updater" OR process == "turtle-agent" OR subsystem == "org.sparkle-project.Sparkle" OR subsystem == "com.apple.backgroundtaskmanagement"' > "$OUT/update-test-system-log.txt" 2>/dev/null || true
  [[ -n "${SERVER:-}" ]] && kill "$SERVER" 2>/dev/null     # (never 'kill 0': that is this whole process group)
  [[ -n "${ENGINE:-}" ]] && kill "$ENGINE" 2>/dev/null
  $all && exit 0
  exit 1
}
trap 'finish' EXIT

# FROM_APP (optional, cross-version test): the installed copy is that older app (e.g. the published 0.2.0) with its own
# build number, and the offered copy is APP with its own; without FROM_APP both come from APP (builds B and B+1)
SRC_OLD="${FROM_APP:-$APP}"
B="$($PB -c 'Print :CFBundleVersion' "$SRC_OLD/Contents/Info.plist")"; BID="$($PB -c 'Print :CFBundleIdentifier' "$APP/Contents/Info.plist")"
if [[ -n "${FROM_APP:-}" ]]; then
  NB="$($PB -c 'Print :CFBundleVersion' "$APP/Contents/Info.plist")"
  [[ "$($PB -c 'Print :CFBundleIdentifier' "$FROM_APP/Contents/Info.plist")" == "$BID" ]] || { rec "same bundle id" false; exit 1; }
  [[ "$NB" -gt "$B" ]] || { rec "offered build $NB above installed $B" false; exit 1; }
  rec "cross-version: installed $($PB -c 'Print :CFBundleShortVersionString' "$FROM_APP/Contents/Info.plist") build $B, offered $($PB -c 'Print :CFBundleShortVersionString' "$APP/Contents/Info.plist") build $NB" true
else
  NB=$((B + 1))
fi
python3 -m venv "$W/venv" && "$W/venv/bin/pip" install -q "cryptography==46.0.4" || { rec "python cryptography for the signer" false; exit 1; }
PY="$W/venv/bin/python"
PUB="$("$PY" -I "$MAC/release/appcast.py" keygen --key-file "$W/key/test.key")" || { rec "test key" false; exit 1; }

mk() {   # mk DEST_APP BUILD [SOURCE_APP]
  ditto "${3:-$APP}" "$1"
  $PB -c "Set :CFBundleVersion $2" "$1/Contents/Info.plist"
  $PB -c "Delete :SUFeedURL" "$1/Contents/Info.plist" 2>/dev/null; $PB -c "Add :SUFeedURL string http://127.0.0.1:8765/appcast.xml" "$1/Contents/Info.plist"
  $PB -c "Delete :SUPublicEDKey" "$1/Contents/Info.plist" 2>/dev/null; $PB -c "Add :SUPublicEDKey string $PUB" "$1/Contents/Info.plist"
  codesign --force --sign - "$1" && codesign --verify --deep --strict "$1"
}
mk "$W/installed/$APP_NAME.app" "$B" "$SRC_OLD" && rec "installed copy (build $B) made and sealed" true || { rec "installed copy" false; exit 1; }
mk "$W/offered/$APP_NAME.app" "$NB" && rec "offered copy (build $NB) made and sealed" true || { rec "offered copy" false; exit 1; }
/bin/bash "$MAC/build/make_dmg.sh" "$W/offered/$APP_NAME.app" "$W/serve/offered.dmg" > "$W/dmg.log" 2>&1 || { rec "offered disk image" false "$(tail -3 "$W/dmg.log")"; exit 1; }
"$PY" -I "$MAC/release/appcast.py" update --appcast "$W/serve/appcast.xml" --key-file "$W/key/test.key" \
  --file "$W/serve/offered.dmg" --url http://127.0.0.1:8765/offered.dmg --version "$APP_VERSION" --build "$NB" \
  --notes "$MAC/release-notes/$APP_VERSION.md" --min-macos "$(tr -d '[:space:]' < "$MAC/build/MIN_MACOS")" \
  --expect-public-key "$PUB" > "$W/appcast.log" 2>&1 && rec "appcast signed by the release tool" true "$(cat "$W/appcast.log")" \
  || { rec "appcast" false "$(cat "$W/appcast.log")"; exit 1; }

# the installed copy, its loop running as a background service (as on a person's Mac after setup)
pkill -x CoherentTurtle 2>/dev/null; sleep 2
rm -rf "$DEST" && ditto "$W/installed/$APP_NAME.app" "$DEST"
# Sparkle's "download and install automatically" (SUAutomaticallyUpdate) only counts while automatic checks are on
# (Sparkle 2.10.1 SPUUpdaterSettings: allowsAutomaticUpdates defaults to automaticallyChecksForUpdates); with checks
# off it shows its window instead, which nobody can click on a runner (CI run 49455178078). So checks stay on (as
# shipped), the last check is "now" so no scheduled check is due during the first open, and the feed is served only
# for the second open, which checks at once (--update-check-now) and installs at once (--update-install-now).
defaults write "$BID" SUEnableAutomaticChecks -bool YES
defaults write "$BID" SUAutomaticallyUpdate -bool YES
defaults write "$BID" SULastCheckTime -date "$(date -u '+%Y-%m-%d %H:%M:%S +0000')"
SUP="$HOME/Library/Application Support/$APP_NAME"
ORG="$(/usr/bin/python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("organismPath") or "")' "$SUP/app.json" 2>/dev/null)"
[[ -n "$ORG" && -f "$ORG/.organism/organism.json" ]] && rec "a Turtle folder from the launch check" true "$ORG" || { rec "a Turtle folder from the launch check" false "$ORG"; exit 1; }
# the launch check left the folder set up but turned the background off at its end (login item removed); a person's
# Mac after setup has it on. The app's own path turns it on: no background mode recorded + "start at login" = the
# first open enables it (AppModel.refreshBackgroundIfNeeded: login item first, the toolkit's agent if refused), and
# this build already seen (no after-update step on this open).
/usr/bin/python3 -c 'import json,sys; p=sys.argv[1]; j=json.load(open(p)); j["serviceMode"]=None; j["startAtLogin"]=True; j["lastAppBuild"]=sys.argv[2]; f=open(p,"w"); json.dump(j, f); f.close()' "$SUP/app.json" "$B"
"$DEST/Contents/MacOS/CoherentTurtle" > "$W/first-open.log" 2>&1 & FIRST=$!
T="$DEST/Contents/Resources/toolkit"
O=(env -i HOME="$HOME" PATH="$T/.tools/bin:$T/bin:/usr/bin:/bin:/usr/sbin:/sbin" ORGANISM_ROOT="$ORG" LANG=en_US.UTF-8)
loop_up() { "${O[@]}" "$T/bin/organism" turtle status --json 2>/dev/null | /usr/bin/python3 -c 'import json,sys; sys.exit(0 if json.load(sys.stdin).get("loop_running") else 1)'; }
for i in $(seq 90); do loop_up && break; sleep 2; done
MODE="$(/usr/bin/python3 -c 'import json,sys; j=json.load(open(sys.argv[1])); print(j.get("serviceMode"), "|", j.get("serviceDetail") or "")' "$SUP/app.json" 2>&1)"
loop_up && rec "before: the loop runs in the background" true "$MODE" || rec "before: the loop runs in the background" false "$MODE; $(tail -5 "$W/first-open.log")"
kill -TERM "$FIRST" 2>/dev/null; wait "$FIRST" 2>/dev/null; sleep 2
loop_up && rec "before: the loop keeps running with the app closed" true || rec "before: the loop keeps running with the app closed" false
"$T/.tools/bin/python3" -c 'import time; time.sleep(3600)' & ENGINE=$!         # a program from inside the app
# what an update must not touch: a file of the person's, the organism's identity and charter (the loop itself may
# write its dashboards and logs meanwhile)
printf 'mine, written before the update\n' > "$ORG/update-test-sentinel.md"
tree() { (cd "$ORG" && shasum -a 256 update-test-sentinel.md CLAUDE.md; /usr/bin/python3 -c 'import json; print(json.load(open(".organism/organism.json")).get("id"))'; ls | wc -l); }
ORG_BEFORE="$(tree)"
settings() { /usr/bin/python3 -c 'import json,sys; j=json.load(open(sys.argv[1])); [j.pop(k, None) for k in ("lastAppBuild", "seen", "filesSeen")]; print(json.dumps(j, sort_keys=True))' "$SUP/app.json"; }
SET_BEFORE="$(settings)"

# the update
(cd "$W/serve" && exec python3 -m http.server 8765 --bind 127.0.0.1) > "$W/server.log" 2>&1 & SERVER=$!
sleep 2
say "opening build $B with --update-check-now --update-install-now"
"$DEST/Contents/MacOS/CoherentTurtle" --update-check-now --update-install-now > "$W/update-open.log" 2>&1 &
OLD=$!
new_running() { [[ "$($PB -c 'Print :CFBundleVersion' "$DEST/Contents/Info.plist" 2>/dev/null)" == "$NB" ]] && pgrep -x CoherentTurtle >/dev/null; }
for i in $(seq 150); do new_running && break; sleep 2; done
new_running && rec "Sparkle installed build $NB and the app relaunched" true "$(pgrep -lx CoherentTurtle | tr '\n' ' ')" \
  || rec "Sparkle installed build $NB and the app relaunched" false "installed build $($PB -c 'Print :CFBundleVersion' "$DEST/Contents/Info.plist" 2>/dev/null); $(tail -5 "$W/update-open.log")"
kill -0 "$OLD" 2>/dev/null && rec "the old app process ended" false || rec "the old app process ended" true
grep -h "Coherent Turtle update: hold" "$W/update-open.log" | tail -1 > "$W/hold.txt"
[[ -s "$W/hold.txt" ]] && rec "the old app stopped what runs from it before the swap" "$(grep -q 'hold exit 0 ok true' "$W/hold.txt" && echo true || echo false)" "$(cut -c1-300 "$W/hold.txt")" \
  || rec "the old app stopped what runs from it before the swap" false "no hold line in the app's output"
kill -0 "$ENGINE" 2>/dev/null && rec "the program from inside the old app (engine stand-in) is gone" false || rec "the program from inside the old app (engine stand-in) is gone" true
T="$DEST/Contents/Resources/toolkit"
for i in $(seq 60); do loop_up && break; sleep 2; done
loop_up && rec "after: the loop runs again" true || rec "after: the loop runs again" false "$("${O[@]}" "$T/bin/organism" turtle status 2>&1 | tail -3)"
H="$("${O[@]}" "$T/bin/organism" turtle app-update status --json 2>&1)"
grep -q '"held": false' <<<"$H" && rec "after: the hold is lifted by the new version" true || rec "after: the hold is lifted by the new version" false "$H"
[[ "$(tree)" == "$ORG_BEFORE" ]] && rec "after: the Turtle folder is unchanged" true || rec "after: the Turtle folder is unchanged" false
[[ "$(settings)" == "$SET_BEFORE" ]] && rec "after: the app's settings are unchanged" true || rec "after: the app's settings are unchanged" false "$(settings)"
xattr -p com.apple.quarantine "$DEST" >/dev/null 2>&1 && rec "after: no download mark on the new app (no Open Anyway again)" false "$(xattr -p com.apple.quarantine "$DEST")" \
  || rec "after: no download mark on the new app (no Open Anyway again)" true
codesign --verify --deep --strict "$DEST" 2>"$W/cs.txt" && rec "after: the new app's signature verifies" true || rec "after: the new app's signature verifies" false "$(cat "$W/cs.txt")"
pkill -x CoherentTurtle 2>/dev/null || true
