#!/usr/bin/env bash
# tests/install/test_mac.sh — the macOS path, without network or root. On Linux it stands in for a Mac: uname says
# Darwin, sw_vers says 14.5, no flock/setsid/python3/jq/git on PATH (a Mac without developer tools), launchctl is a
# recorder, the process facts come from the darwin backend fed by /proc (ORGANISM_PROC_BACKEND=darwin-emu). On a real
# Mac it is written to run the same steps against the real system (real uname, real darwin backend, launchctl still a
# recorder): .github/workflows/macos.yml and tests/mac/owner_check.sh run it there.
# Covers: install.sh --no-git end to end (tools fetched into .tools/ and checked by sha256, OpenCode darwin build,
# zsh rc, model server, organism, doctor), refusals (bad checksum, macOS < 14), moving a toolkit out of Downloads,
# a stub turtle turn with no flock/setsid, the launchd agents (plists, load/unload, ensure via kickstart, refusal in
# Documents), the owner's first real run replayed (keyed model server, agent installed early, one re-run), and the
# process backend's self-test and record parsers; run-1 follow-ups D1-D8 (doctor reads .env *_BIN, keyed probe with
# the organism's key, which Python, dashboards refreshed by the launchd check, commands from outside the organism,
# macOS memory pressure, download mark cleared, a fast-exiting parent's child still followed).
# MAC_TEST_BASH=/path/to/bash-3.2 runs every toolkit script with that bash (macOS ships bash 3.2 as /bin/bash).
# test-timeout: 600
set -uo pipefail
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# the resolved path: GitHub's Mac runners have TMPDIR=/var/folders/.../T/ (a trailing slash, and /var is a symlink to
# /private/var); the toolkit resolves its own path, so string checks below compare resolved paths (D9). Homes reached
# through a symlink are tested on purpose further down.
T="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/seedling-mac-test.XXXXXX")" && pwd -P)"
trap 'for p in $(cat "$T/pids" 2>/dev/null); do kill "$p" 2>/dev/null; done; rm -rf "$T"' EXIT
P=0; F=0
pass() { P=$((P+1)); printf '  ok   %s\n' "$*"; }
failt() { F=$((F+1)); printf '  FAIL %s\n' "$*"; }
has() { grep -qF -- "$2" <<<"$1"; }
ck() { if has "$1" "$2"; then pass "$3"; else failt "$3"; printf '%s\n' "$1" | tail -15 | sed 's/^/      | /'; fi; }
ck_not() { if has "$1" "$2"; then failt "$3"; printf '%s\n' "$1" | grep -F -- "$2" | head -3 | sed 's/^/      | /'; else pass "$3"; fi; }
HOSTPY="$(command -v python3)"; HOSTJQ="$(command -v jq)"
REAL_MAC=0; [[ "$(uname -s)" == Darwin ]] && REAL_MAC=1
EMU=""; ((REAL_MAC)) || EMU=darwin-emu
freeport() { "$HOSTPY" -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])'; }
server() {
  local port; port="$(freeport)"
  "$HOSTPY" -B "$SRC/tests/install/fake_openai_server.py" "$port" "$1" "${2:-plain}" >/dev/null 2>&1 &
  echo $! >> "$T/pids"
  for _ in $(seq 50); do curl -s "http://127.0.0.1:$port/v1/models" >/dev/null 2>&1 && break; sleep 0.1; done
  printf '%s' "$port"
}
sha() { "$HOSTPY" -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$1"; }

# --- the toolkit, copied (the installer writes .tools/ into it)
copy_kit() { mkdir -p "$1"; (cd "$SRC" && tar --exclude=.git --exclude=__pycache__ --exclude=.tools -cf - .) | (cd "$1" && tar -xf -); }
copy_kit "$T/kit"; KIT="$T/kit"

# --- PATH of a Mac without developer tools: no flock, setsid, python3, jq, git
TB="$T/bin"; mkdir -p "$TB"
for c in sh env curl tar gzip awk sed grep cat cmp mktemp dirname basename readlink mv cp rm mkdir chmod ln ls head tail \
         tr cut sort uniq seq sleep date stat install touch wc find id tee xargs printf kill ps hostname nohup df du \
         sha256sum shasum openssl lsof netstat vm_stat sysctl codesign xcode-select; do
  p="$(command -v "$c" 2>/dev/null)" && [[ "$p" == /* ]] && ln -sf "$p" "$TB/$c"
done
ln -sf "${MAC_TEST_BASH:-$(command -v bash)}" "$TB/bash"
if ((!REAL_MAC)); then
  printf '#!/bin/sh\ncase "$1" in -s) echo Darwin ;; -m) echo arm64 ;; *) echo Darwin ;; esac\n' > "$TB/uname"
  printf '#!/bin/sh\necho 14.5\n' > "$TB/sw_vers"
  chmod +x "$TB/uname" "$TB/sw_vers"
else
  ln -sf "$(command -v uname)" "$TB/uname"; ln -sf "$(command -v sw_vers)" "$TB/sw_vers"
fi
cat > "$TB/launchctl" <<EOF
#!/bin/sh
echo "launchctl \$*" >> "$T/launchctl.log"
exit 0
EOF
chmod +x "$TB/launchctl"
cat > "$TB/xattr" <<EOF
#!/bin/sh
echo "xattr \$*" >> "$T/xattr.log"
case "\$1" in -p) [ -f "$T/quarantine.on" ] ;; -dr|-drs) rm -f "$T/quarantine.on" ;; *) exit 0 ;; esac
EOF
chmod +x "$TB/xattr"
"$TB/bash" -c 'echo "toolkit scripts run with bash $BASH_VERSION"'

# --- what the installer downloads, as local files with their own lock (stand-ins quote the host path: in mac-app's
# step 16 it is inside "Coherent Turtle.app"; unquoted, the stand-in Python failed and 47 checks with it, runs 50008465000/50155834914)
mkdir -p "$T/pydist/python/bin"
printf '#!/bin/sh\nexec "%s" "$@"\n' "$HOSTPY" > "$T/pydist/python/bin/python3"; chmod +x "$T/pydist/python/bin/python3"
tar -czf "$T/py.tgz" -C "$T/pydist" python
printf '#!/bin/sh\nexec "%s" "$@"\n' "$HOSTJQ" > "$T/jq.bin"; chmod +x "$T/jq.bin"
{ echo "version python 3.12.16+test"; echo "version jq 1.8.2"
  echo "python test-plat $(sha "$T/py.tgz") file://$T/py.tgz"; echo "jq test-plat $(sha "$T/jq.bin") file://$T/jq.bin"; } > "$T/tools.lock"
sed "s/^python test-plat [0-9a-f]*/python test-plat $(printf '0%.0s' $(seq 64))/" "$T/tools.lock" > "$T/tools-bad.lock"
mkdir -p "$T/ocpkg/package/bin"; printf '#!/bin/sh\necho 1.19.6\n' > "$T/ocpkg/package/bin/opencode"; chmod +x "$T/ocpkg/package/bin/opencode"
tar -czf "$T/oc.tgz" -C "$T/ocpkg" package
SRI="sha512-$("$HOSTPY" -c 'import base64,hashlib,sys; print(base64.b64encode(hashlib.sha512(open(sys.argv[1],"rb").read()).digest()).decode())' "$T/oc.tgz")"
{ echo "version 1.19.6"; for p in darwin-arm64 darwin-x64 darwin-x64-baseline; do echo "$p $SRI file://$T/oc.tgz"; done; } > "$T/oc.lock"

inst() {  # inst HOME KIT args...   (clean environment like a new Terminal window, zsh, no terminal to ask on)
  local h="$1" k="$2"; shift 2; mkdir -p "$h"
  env -i HOME="$h" SHELL=/bin/zsh PATH="$TB" LANG=C.UTF-8 TMPDIR="$T" SEEDLING_OPENCODE_LOCK="$T/oc.lock" \
    SEEDLING_TOOLS_LOCK="${TLOCK:-$T/tools.lock}" SEEDLING_TOOLS_PLATFORM=test-plat SEEDLING_IGNORE_SYSTEM_PYTHON="${IGNPY-1}" \
    SEEDLING_IGNORE_SYSTEM_JQ=1 ${EMU:+ORGANISM_PROC_BACKEND=$EMU} INSTALL_TOOLCHECK_TIMEOUT=20 \
    "$TB/bash" "$k/install.sh" "$@" </dev/null 2>&1
}

echo "dry run on a Mac: the plan, nothing written"
out="$(inst "$T/hd" "$KIT" --dry-run --no-git --no-org --no-model)"
if ((REAL_MAC)); then ck "$out" "system: macOS $(sw_vers -productVersion)" "macOS recognised"
else ck "$out" "system: macOS 14.5" "macOS recognised"; fi
ck_not "$out" "Cannot continue" "dry run: no 'cannot continue' for a tool the real run would download"
ck "$out" "nothing from Apple's developer tools or Homebrew is needed" "no developer tools needed"
ck "$out" "would download file://$T/py.tgz" "Python download planned"
ck "$out" "would download file://$T/jq.bin" "jq download planned"
[[ ! -e "$KIT/.tools" && -z "$(ls -A "$T/hd")" ]] && pass "dry run wrote nothing" || failt "dry run wrote something"

echo "install --no-git on a Mac without developer tools"
PORT="$(server tools-ok llama.cpp)"
out="$(inst "$T/h1" "$KIT" --yes --no-git --org "$T/h1/my-org" --name mac --binder "Check the Mac path." \
       --endpoint "http://127.0.0.1:$PORT")"; rc=$?
[[ $rc == 0 ]] && pass "installer exit 0" || { failt "installer exit $rc"; printf '%s\n' "$out" | tail -30 | sed 's/^/      | /'; }
ck "$out" "sha256 matches the pinned value" "downloads checked by sha256"
[[ -x "$KIT/.tools/python/bin/python3" && -L "$KIT/.tools/bin/python3" ]] && pass "Python unpacked into the toolkit (.tools/python)" || failt "no .tools python"
[[ -x "$KIT/.tools/bin/jq" ]] && pass "jq in .tools/bin" || failt "no .tools jq"
OCB="$(ls -d "$T"/h1/.local/share/seedling/opencode/1.19.6/darwin-*/opencode 2>/dev/null | head -1)"
if ((REAL_MAC)) && [[ "$(uname -m)" != arm64 ]]; then OCW=darwin-x64; else OCW=darwin-arm64; fi
[[ -x "$OCB" && "$OCB" == */$OCW*/opencode ]] && pass "OpenCode: the $OCW build" || failt "OpenCode darwin build missing (found: ${OCB:-none})"
grep -qF "$KIT/bin" "$T/h1/.zshrc" 2>/dev/null && pass "PATH block in ~/.zshrc (macOS default shell)" || failt "no .zshrc block"
ck "$out" "not needed on macOS: flock, setsid" "flock/setsid explained as not needed"
ck "$out" "git: not installed (your choice" "git stays optional"
ck_not "$out" "FAIL" "doctor: no FAIL"
[[ "$("$HOSTPY" -c 'import json,sys; print(json.load(open(sys.argv[1])).get("run_mode"))' "$T/h1/my-org/.organism/organism.json" 2>/dev/null)" == turtle ]] \
  && pass "organism in turtle mode" || failt "organism not in turtle mode"
grep -q "127.0.0.1:$PORT/v1" "$T/h1/my-org/.organism/open_endpoints.json" 2>/dev/null && pass "model server written" || failt "endpoint not written"
[[ ! -e "$T/h1/my-org/.git" ]] && pass "no .git in the organism" || failt ".git created"

echo "running it again downloads nothing"
out="$(inst "$T/h1" "$KIT" --yes --no-git --no-org --no-model)"
ck_not "$out" "will download" "nothing downloaded on the second run"
ck "$out" "jq: in the toolkit" "jq recognised"

echo "a toolkit downloaded with a browser: the download mark is cleared on the toolkit folder only (D7)"
touch "$T/quarantine.on"; : > "$T/xattr.log"
out="$(inst "$T/h1" "$KIT" --yes --no-git --no-org --no-model)"
ck "$out" "cleared the download mark (com.apple.quarantine) on the toolkit folder $KIT (only there)" "mark cleared, and said so"
ck "$(cat "$T/xattr.log")" "xattr -drs com.apple.quarantine $KIT" "xattr run on the toolkit folder (never following links)"
[[ "$(grep -c -- '-dr' "$T/xattr.log")" == 1 ]] && pass "nothing else cleared" || failt "xattr -dr ran $(grep -c -- '-dr' "$T/xattr.log") times"
out="$(inst "$T/h1" "$KIT" --yes --no-git --no-org --no-model)"
ck_not "$out" "download mark" "no mark: nothing said, nothing run"

echo "--pinned-python: a Python the toolkit linked is replaced by the pinned one only when asked (D3)"
copy_kit "$T/kit-own"; mkdir -p "$T/kit-own/.tools/bin"; ln -s "$HOSTPY" "$T/kit-own/.tools/bin/python3"
out="$(IGNPY= inst "$T/hp" "$T/kit-own" --yes --no-git --no-org --no-model)"
ck "$out" "yours, linked; --pinned-python switches to the toolkit's own" "the linked Python is named as the owner's"
ck_not "$out" "will download Python" "without --pinned-python the linked Python is kept"
out="$(IGNPY= inst "$T/hp" "$T/kit-own" --yes --no-git --no-org --no-model --pinned-python)"
ck "$out" "--pinned-python: the toolkit's own Python instead of the one it linked" "--pinned-python says what it does"
[[ "$(readlink "$T/kit-own/.tools/bin/python3")" == ../python/bin/python3 ]] && pass "now linked to the pinned Python" || failt "link: $(readlink "$T/kit-own/.tools/bin/python3")"
mkdir -p "$T/pk/.tools/bin" "$T/pk/lib/install"; cp "$KIT/lib/install/tools.lock" "$T/pk/lib/install/"
ln -s "$(dirname "$(dirname "$("$HOSTPY" -c 'import os,sys; print(os.path.realpath(sys.executable))')")")" "$T/pk/.tools/python"
ck "$("$HOSTPY" -B "$KIT/lib/install/local_model.py" pyinfo "$T/pk")" "(the toolkit's pinned Python, 3.12.16" "pyinfo: the pinned one named as such"
rm "$T/pk/.tools/python"; ln -s "$HOSTPY" "$T/pk/.tools/bin/python3"
ck "$("$HOSTPY" -B "$KIT/lib/install/local_model.py" pyinfo "$T/pk")" "your own Python" "pyinfo: an installed Python named as not the pinned one"

echo "a home folder reached through a symlink (GitHub's runners: /var -> /private/var; D9)"
mkdir -p "$T/real-home/Downloads"; ln -s "$T/real-home" "$T/link-home"
copy_kit "$T/real-home/Downloads/seedling"
out="$(inst "$T/link-home" "$T/link-home/Downloads/seedling" --yes --no-git --no-org --no-model)"
ck "$out" "macOS does not let background services read that folder" "kit in Downloads under a linked home: recognised"
[[ -f "$T/real-home/seedling/install.sh" && ! -e "$T/real-home/Downloads/seedling" ]] && pass "moved out of Downloads" || failt "not moved (linked home)"
(cd "$T/link-home" && env -i HOME="$T/link-home" PATH="$KIT/bin:$TB" LANG=C.UTF-8 organism init "$T/link-home/lorg" >/dev/null 2>&1)
d="$(cd "$T/real-home/lorg" && env -i HOME="$T/link-home" PATH="$KIT/bin:$TB" LANG=C.UTF-8 ${EMU:+ORGANISM_PROC_BACKEND=$EMU} organism doctor 2>&1)"
ck "$d" "hooks installed" "organism made through a linked path: doctor from the resolved path finds its hooks current"

echo "a download that does not match its pinned sha256 is refused"
copy_kit "$T/kit-bad"
out="$(TLOCK="$T/tools-bad.lock" inst "$T/hb" "$T/kit-bad" --yes --no-git --no-org --no-model)"; rc=$?
ck "$out" "REFUSED" "mismatch refused"
[[ ! -e "$T/kit-bad/.tools/python" ]] && pass "nothing unpacked" || failt "unpacked despite mismatch"
[[ $rc != 0 ]] && pass "installer fails without Python" || failt "rc 0 without Python"

echo "a toolkit unpacked in Downloads is moved out (background services cannot read Downloads)"
copy_kit "$T/h2/Downloads/seedling"
out="$(inst "$T/h2" "$T/h2/Downloads/seedling" --yes --no-git --no-org --no-model)"
ck "$out" "macOS does not let background services read that folder" "reason given"
[[ -f "$T/h2/seedling/install.sh" && ! -e "$T/h2/Downloads/seedling" ]] && pass "moved to ~/seedling" || failt "not moved"
ck "$out" "toolkit at $T/h2/seedling" "continued from ~/seedling"

echo "a newer toolkit downloaded later replaces the earlier one in ~/seedling (owner's upgrade, 2026-12-13)"
copy_kit "$T/h2/Downloads/seedling"; echo newer > "$T/h2/Downloads/seedling/NEWER_MARK"
tools_before="$(ls "$T/h2/seedling/.tools" 2>/dev/null)"
out="$(inst "$T/h2" "$T/h2/Downloads/seedling" --yes --no-git --no-org --no-model)"
ck "$out" "holds an earlier copy of the toolkit" "earlier toolkit recognised"
prev="$(ls -d "$T/h2/seedling.previous-"* 2>/dev/null | head -1)"
[[ -f "$T/h2/seedling/NEWER_MARK" && -n "$prev" && -f "$prev/install.sh" && ! -e "$T/h2/Downloads/seedling" ]] \
  && pass "newer toolkit in ~/seedling, earlier kept aside" || failt "not replaced: $(ls "$T/h2")"
[[ -n "$tools_before" && -x "$T/h2/seedling/.tools/bin/jq" ]] && ck_not "$out" "will download Python" "pinned Python and jq kept, not downloaded again" \
  || failt "no .tools after replace"
ck_not "$out" "background service cannot use it there" "no 'cannot use it there' note after the replace"
mkdir -p "$T/h2/seedling/my-org/.organism"; echo '{}' > "$T/h2/seedling/my-org/.organism/organism.json"
copy_kit "$T/h2/Downloads/seedling"
out="$(inst "$T/h2" "$T/h2/Downloads/seedling" --yes --no-git --no-org --no-model)"
ck "$out" "with an organism inside it ($T/h2/seedling/my-org)" "an organism inside the old toolkit: not replaced, says which"
[[ -f "$T/h2/seedling/my-org/.organism/organism.json" && -d "$T/h2/Downloads/seedling" ]] && pass "organism and toolkit left in place" \
  || failt "moved: $(ls "$T/h2")"
rm -rf "$T/h2/seedling/my-org" "$T/h2/Downloads/seedling"
mkdir -p "$T/h4/Downloads"; copy_kit "$T/h4/real-kit"; ln -s "$T/h4/real-kit" "$T/h4/seedling"; copy_kit "$T/h4/Downloads/seedling"
out="$(inst "$T/h4" "$T/h4/Downloads/seedling" --yes --no-git --no-org --no-model)"
[[ -L "$T/h4/seedling" && -d "$T/h4/Downloads/seedling" ]] && pass "a symlinked ~/seedling is never replaced" || failt "symlink replaced"
mkdir -p "$T/h3/seedling" "$T/h3/Downloads"; echo mine > "$T/h3/seedling/notes.txt"; copy_kit "$T/h3/Downloads/seedling"
out="$(inst "$T/h3" "$T/h3/Downloads/seedling" --yes --no-git --no-org --no-model)"
ck "$out" "already exists and is not a copy of this toolkit" "a ~/seedling that is not a toolkit is left alone"
[[ -f "$T/h3/seedling/notes.txt" && -d "$T/h3/Downloads/seedling" ]] && pass "nothing moved" || failt "moved over a user folder"

echo "a stub turtle turn: no flock, no setsid, darwin process backend"
S="$KIT/tests/runtime/stub_bin"; ORG="$T/h1/my-org"
turn_env=(env -i HOME="$T/h1" PATH="$S:$KIT/bin:$TB" LANG=C.UTF-8 TMPDIR="$T" ORGANISM_ROOT="$ORG" OPENCODE_BIN="$S/opencode"
  ORGANISM_TURTLE_HARNESS_NAMES==stub_agent ORGANISM_TURTLE_TEST=1 ORGANISM_MIN_FREE_MB=1 ORGANISM_MACHINE_DIR="$T/h1/machine"
  ${EMU:+ORGANISM_PROC_BACKEND=$EMU})
(cd "$ORG" && "${turn_env[@]}" organism turtle set idle_max_sec 1 >/dev/null && "${turn_env[@]}" organism turtle urgent "Write hello." >/dev/null)
run_for() {  # run_for SECONDS cmd...: like timeout(1), which macOS does not have
  local s="$1"; shift; "$@" & local pid=$!
  ( sleep "$s"; kill -TERM "$pid" 2>/dev/null ) & local k=$!
  wait "$pid"; local rc=$?; kill "$k" 2>/dev/null; wait "$k" 2>/dev/null; return $rc
}
(cd "$ORG" && run_for 60 "${turn_env[@]}" organism turtle run > "$T/loop.log" 2>&1)
if grep -q '"outcome": *"ok"' "$ORG/logs/turns.jsonl" 2>/dev/null; then pass "turn ok"
else failt "no ok turn"; tail -20 "$T/loop.log" | sed 's/^/      | /'; tail -3 "$ORG/logs/turns.jsonl" 2>/dev/null | cut -c1-400 | sed 's/^/      | /'; fi
grep -q '"i1_violations": *\[\]' "$ORG/logs/turns.jsonl" 2>/dev/null && pass "no extra AI session" || failt "i1 violations recorded"
st="$(cd "$ORG" && "${turn_env[@]}" organism turtle status 2>&1)"
ck "$st" "mode turtle" "turtle status works"

echo "launchd agents"
sv=(env -i HOME="$T/h1" PATH="$KIT/bin:$TB" LANG=C.UTF-8 ORGANISM_ROOT="$ORG" ORGANISM_SERVICE_PLATFORM=darwin ${EMU:+ORGANISM_PROC_BACKEND=$EMU})
out="$(cd "$ORG" && "${sv[@]}" organism turtle install 2>&1)"; rc=$?
id="$("$HOSTPY" -c 'import json,sys; print(json.load(open(sys.argv[1]))["id"])' "$ORG/.organism/organism.json")"
LA="$T/h1/Library/LaunchAgents"; MP="$LA/to.organism.turtle.$id.plist"; EP="$LA/to.organism.turtle.$id.ensure.plist"
[[ $rc == 0 ]] && pass "install exit 0" || { failt "install rc $rc"; printf '%s\n' "$out" | sed 's/^/      | /'; }
chk="$("$HOSTPY" - "$MP" "$EP" "$KIT" "$ORG" <<'PY'
import plistlib, sys
m, e, kit, org = sys.argv[1:5]
a, b = plistlib.load(open(m, "rb")), plistlib.load(open(e, "rb"))
ok = (a["ProgramArguments"] == [kit + "/bin/organism", "turtle", "run"] and a["KeepAlive"] is True and a["RunAtLoad"] is True
      and a["EnvironmentVariables"]["PATH"].startswith(kit + "/.tools/bin:") and a["EnvironmentVariables"]["ORGANISM_ROOT"] == org
      and a["WorkingDirectory"] == org and b["ProgramArguments"][1:] == ["turtle", "ensure"] and b["StartInterval"] == 300
      and "KeepAlive" not in b)
print("PLIST_OK" if ok else f"PLIST_BAD {a} {b}")
PY
)"
ck "$chk" "PLIST_OK" "both plists valid: loop (KeepAlive, RunAtLoad, toolkit tools first on PATH) and ensure (every 300 s)"
ck "$(cat "$T/launchctl.log" 2>/dev/null)" "launchctl bootstrap gui/$(id -u) $MP" "loaded with launchctl bootstrap"
out="$(cd "$ORG" && "${sv[@]}" organism turtle ensure 2>&1)"
ck "$out" "the service runs the loop" "ensure asks launchd (kickstart), never a second unmanaged loop"
ck "$(cat "$T/launchctl.log")" "launchctl kickstart gui/$(id -u)/to.organism.turtle.$id" "kickstart sent"
out="$(cd "$ORG" && "${sv[@]}" organism turtle uninstall 2>&1)"
[[ ! -e "$MP" && ! -e "$EP" ]] && pass "uninstall removes both agents" || failt "plists left"
ck "$(cat "$T/launchctl.log")" "launchctl bootout gui/$(id -u)/to.organism.turtle.$id.ensure" "agents booted out"
mkdir -p "$T/h1/Documents"; cp -a "$ORG" "$T/h1/Documents/org"
out="$(cd "$T/h1/Documents/org" && env -i HOME="$T/h1" PATH="$KIT/bin:$TB" LANG=C.UTF-8 ORGANISM_ROOT="$T/h1/Documents/org" \
       ORGANISM_SERVICE_PLATFORM=darwin ${EMU:+ORGANISM_PROC_BACKEND=$EMU} organism turtle install 2>&1)"; rc=$?
ck "$out" "is in your Documents folder" "organism in Documents: refused with the reason"
[[ $rc != 0 && ! -e "$LA/to.organism.turtle.$id.plist" ]] && pass "no agent written for it" || failt "agent written in Documents case"

echo "the owner's first real Mac run, replayed: a keyed model server (Unsloth on 8888), service installed early"
KEY='sk-unsloth_T3st#a$b=c/d'
KPORT="$(freeport)"
FAKE_MODEL_KEY="$KEY" "$HOSTPY" -B "$SRC/tests/install/fake_openai_server.py" "$KPORT" keyed plain >/dev/null 2>&1 &
echo $! >> "$T/pids"; disown $!   # the EXIT trap kills it: no 'Terminated' job notice after the summary line
for _ in $(seq 50); do curl -s "http://127.0.0.1:$KPORT/v1/models" >/dev/null 2>&1 && break; sleep 0.1; done
KURL="http://127.0.0.1:$KPORT/v1"; KO="$T/hk/my-org"
out="$(inst "$T/hk" "$KIT" --yes --no-git --org "$KO" --name mine --binder "Owner replay." --endpoint "$KURL")"
ck "$out" "wants an access key (the server was started with one)" "keyed server: asks for its key instead of a dead end"
ck "$out" "not offered: the organism is not in turtle mode" "service not offered for a normal-mode organism"
# what the owner has now: the launchd agent installed for the normal-mode organism
kv=(env -i HOME="$T/hk" PATH="$KIT/bin:$TB" LANG=C.UTF-8 ORGANISM_ROOT="$KO" ORGANISM_SERVICE_PLATFORM=darwin ${EMU:+ORGANISM_PROC_BACKEND=$EMU})
(cd "$KO" && "${kv[@]}" organism turtle install >/dev/null 2>&1)
kid="$("$HOSTPY" -c 'import json,sys; print(json.load(open(sys.argv[1]))["id"])' "$KO/.organism/organism.json")"
[[ -f "$T/hk/Library/LaunchAgents/to.organism.turtle.$kid.plist" ]] && pass "owner state: agent installed, organism in normal mode" || failt "no agent"
[[ -s "$KO/logs/host_watchdog.jsonl" ]] && pass "installing the launchd agents runs the host watchdog once" || failt "no watchdog run at install"
out="$(inst "$T/hk" "$KIT" --yes --no-git --org "$KO" --name mine --endpoint "$KURL")"
ck "$out" "installed (to.organism.turtle.$kid), but the organism is not in turtle mode" "re-run without a key: the waiting service is explained"
inst_k() {  # as inst, with the key exported as MODEL_KEY (the unattended way: --api-key-env MODEL_KEY)
  local h="$1" k="$2"; shift 2
  env -i HOME="$h" SHELL=/bin/zsh PATH="$TB" LANG=C.UTF-8 TMPDIR="$T" SEEDLING_OPENCODE_LOCK="$T/oc.lock" MODEL_KEY="$KEY" \
    SEEDLING_TOOLS_LOCK="$T/tools.lock" SEEDLING_TOOLS_PLATFORM=test-plat SEEDLING_IGNORE_SYSTEM_PYTHON=1 \
    SEEDLING_IGNORE_SYSTEM_JQ=1 ${EMU:+ORGANISM_PROC_BACKEND=$EMU} INSTALL_TOOLCHECK_TIMEOUT=20 \
    "$TB/bash" "$k/install.sh" "$@" </dev/null 2>&1
}
out="$(inst_k "$T/hk" "$KIT" --yes --no-git --org "$KO" --endpoint "$KURL" --api-key-env MODEL_KEY)"
ck "$out" "key stored in $KO/.env as MODEL_KEY (mode 600)" "re-run with the key: stored"
ck "$out" "turtle: on" "re-run: turtle mode on the keyed server"
ck "$out" "the turtle service is installed and loaded (to.organism.turtle.$kid, launchd)" "re-run: the same agent kept, no second one"
ck_not "$out" "$KEY" "the key is never printed"
[[ "$("$HOSTPY" -c 'import json,sys; print(json.load(open(sys.argv[1]))["id"])' "$KO/.organism/organism.json")" == "$kid" ]] \
  && pass "organism id unchanged by turtle mode (agent label still matches)" || failt "organism id changed"
[[ "$(ls "$T/hk/Library/LaunchAgents" | grep -c '\.plist$')" == 2 ]] && pass "still exactly two agents (loop + ensure)" || failt "agents: $(ls "$T/hk/Library/LaunchAgents")"
ck "$out" "source $T/hk/.zshrc" "PATH: 'source ~/.zshrc' is the first next step"
(cd "$KO" && "${kv[@]}" organism turtle ensure >/dev/null 2>&1)
[[ -s "$KO/logs/host_watchdog.jsonl" ]] && pass "the launchd ensure check runs the host watchdog (no cron on a Mac)" || failt "no watchdog run from ensure"
d="$(cd "$KO" && env -i HOME="$T/hk" PATH="$KIT/bin:$TB" LANG=C.UTF-8 ORGANISM_ROOT="$KO" ${EMU:+ORGANISM_PROC_BACKEND=$EMU} organism doctor 2>&1)"
ck "$d" "host watchdog alive" "doctor: watchdog alive on a Mac"
ck_not "$d" "organism cron install" "doctor never tells a Mac owner to install cron"
ck "$d" "answers at $KURL (with its key, MODEL_KEY)" "doctor: the keyed model server answers"
# D1: the open pipe's program is the pinned OpenCode named by OPENCODE_BIN in the organism's .env, not the shell's PATH
ck "$d" "open: $(ls -d "$T"/hk/.local/share/seedling/opencode/1.19.6/darwin-*/opencode | head -1) found (OPENCODE_BIN in $KO/.env)" "doctor: open pipe found through .env OPENCODE_BIN"
ck "$d" "the one the turtle uses" "doctor: the open endpoint is named as the turtle's"
ck_not "$d" "opencode not installed" "doctor: no 'opencode not installed'"
ck "$d" "python3 >= 3.8: " "doctor: says which Python runs the toolkit"
# D2: owner_check's second look at a server that wants a key, with the organism's key (never printed)
kl="$(env -i HOME="$T/hk" PATH="$TB" "$HOSTPY" -B "$KIT/lib/model_probe.py" keyed "$KO" "$KURL")"
ck "$kl" "answers with the key in $KO/.env (MODEL_KEY)" "keyed probe: answers with the organism's key"
ck_not "$kl" "$KEY" "keyed probe: key not printed"
# D4: the 5-minute launchd check refreshes the dashboards (cron's job on Linux); doctor gives Mac advice only
old() { "$HOSTPY" -c 'import os,sys,time; t=time.time()-7200; [os.utime(f,(t,t)) for f in sys.argv[1:]]' "$@"; }
old "$KO"/{walls,patches,surprises,archive}/state.json "$T/hk/Library/LaunchAgents/to.organism.turtle.$kid.ensure.plist"
rm -f "$KO/logs/.mac_refresh"
d="$(cd "$KO" && env -i HOME="$T/hk" PATH="$KIT/bin:$TB" LANG=C.UTF-8 ORGANISM_ROOT="$KO" ${EMU:+ORGANISM_PROC_BACKEND=$EMU} organism doctor 2>&1)"
ck "$d" "walls/state.json older than 1 h, though the turtle service is installed (organism refresh now" "doctor on a Mac: stale dashboards point at refresh, not cron"
ck_not "$d" "cron" "doctor on a Mac never mentions cron"
(cd "$KO" && "${kv[@]}" organism turtle ensure >/dev/null 2>&1)
[[ -f "$KO/logs/.mac_refresh" ]] && pass "ensure ran the dashboard refresh" || failt "no refresh from ensure"
d="$(cd "$KO" && env -i HOME="$T/hk" PATH="$KIT/bin:$TB" LANG=C.UTF-8 ORGANISM_ROOT="$KO" ${EMU:+ORGANISM_PROC_BACKEND=$EMU} organism doctor 2>&1)"
ck "$d" "walls/state.json fresh" "dashboards fresh after the launchd check"
# D5: from the home folder (outside any organism) the one organism with a turtle service is used, and named
out="$(cd "$T/hk" && env -i HOME="$T/hk" PATH="$KIT/bin:$TB" LANG=C.UTF-8 ${EMU:+ORGANISM_PROC_BACKEND=$EMU} organism turtle status 2>&1)"
ck "$out" "organism: using $KO (not inside an organism" "turtle status from ~: the registered organism, named"
ck "$out" "mode turtle" "turtle status from ~: shows it"
rm -f "$KO/logs/host_watchdog.jsonl"
out="$(cd "$T/hk" && env -i HOME="$T/hk" PATH="$KIT/bin:$TB" LANG=C.UTF-8 ORGANISM_SERVICE_PLATFORM=darwin ${EMU:+ORGANISM_PROC_BACKEND=$EMU} organism turtle uninstall 2>&1)"
ck "$out" "organism: using $KO" "turtle uninstall from ~: the registered organism"
ck "$out" "launchd agent removed (to.organism.turtle.$kid)" "turtle uninstall from ~: agents removed"
d="$(cd "$KO" && env -i HOME="$T/hk" PATH="$KIT/bin:$TB" LANG=C.UTF-8 ORGANISM_ROOT="$KO" ${EMU:+ORGANISM_PROC_BACKEND=$EMU} organism doctor 2>&1)"
ck "$d" "host watchdog: on a Mac it runs with the turtle service" "doctor without the service: the Mac way, as information (no WARN)"

echo "process backend"
out="$(env ${EMU:+ORGANISM_PROC_BACKEND=$EMU} "$HOSTPY" -B "$KIT/lib/organism_proc.py" selftest 2>&1)"; rc=$?
[[ $rc == 0 ]] && pass "selftest ($( ((REAL_MAC)) && echo darwin || echo darwin-emu)): argv, environment, cwd, parent, start, cpu, memory, lineage" \
  || { failt "selftest"; printf '%s\n' "$out" | sed 's/^/      | /'; }
ck "$out" '"lineage_fast": true' "lineage: a process whose parent exits at once is still followed (its process group, D8)"
out="$("$HOSTPY" -B - "$KIT/lib" "$KIT/core/turtle" <<'PY'
import sys; sys.path[:0] = sys.argv[1:3]
import organism_proc as p
import turtle as tt
p.memory = lambda: {"total_mb": 32768, "available_mb": 300, "pressure": "normal"}
assert tt._free_mb() is None                 # macOS says normal: a loaded model is not a shortage
p.memory = lambda: {"total_mb": 32768, "available_mb": 300, "pressure": "warn"}
assert tt._free_mb() == 300
p.memory = lambda: {"total_mb": 32768, "available_mb": 300}
assert tt._free_mb() == 300                  # Linux: unchanged
class D(p._Darwin):
    def __init__(self): self.ps_only = True
p._run = lambda c, **k: {"kern.memorystatus_vm_pressure_level": "1\n", "kern.memorystatus_level": "41\n"}.get(c[-1])
assert D()._sysctl_name_int("kern.memorystatus_vm_pressure_level") == 1 and D()._sysctl_name_int("kern.memorystatus_level") == 41
import inspect                                 # both readers exist: by name (pressure) and by number (KERN_ARGMAX)
assert list(inspect.signature(p._Darwin._sysctl_int).parameters) == ["self", "mib"]
print("MEM_OK")
PY
)"
ck "$out" "MEM_OK" "memory: macOS pressure 'normal' lifts the free-memory gate; warn/critical and Linux keep it (D6)"
out="$("$HOSTPY" -B - "$KIT/lib" <<'PY'
import sys; sys.path.insert(0, sys.argv[1]); import organism_proc as p, struct
vm = """Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                                5000.
Pages active:                             200000.
Pages inactive:                           190000.
Pages speculative:                          5000.
Pages wired down:                          90000.
"""
assert p.parse_vm_stat(vm) == (5000 + 5000 + 190000) * 16384 // 2**20, p.parse_vm_stat(vm)
ls = "p812\nf7\nn127.0.0.1:1234\np99\nn*:11434\nn[::1]:8080\np5\nn[fe80::1]:7000\n"
assert p.parse_lsof_listen(ls) == [(812, 1234, True), (99, 11434, True), (99, 8080, True), (5, 7000, False)], p.parse_lsof_listen(ls)
ns = """Active Internet connections (including servers)
Proto Recv-Q Send-Q  Local Address          Foreign Address        (state)      rhiwat  shiwat    pid   epid state  options
tcp4       0      0  127.0.0.1.8080         *.*                    LISTEN       131072  131072   812      0 0x0100 0x00000006
tcp46      0      0  *.11434                *.*                    LISTEN       131072  131072   99       0 0x0100 0x00000006
tcp6       0      0  fe80::1%en0.7000       *.*                    LISTEN       131072  131072   5        0 0x0100 0x00000006
tcp4       0      0  127.0.0.1.52000        127.0.0.1.8080         ESTABLISHED  408300  146988   7        0 0x0102 0x00000008
"""
assert p.parse_netstat_listen(ns) == [8080, 11434], p.parse_netstat_listen(ns)
raw = struct.pack("<i", 2) + b"/usr/bin/x\0\0\0\0" + b"x\0-p\0A=1\0ORGANISM_TURN=o/t\0\0\0"
assert p.parse_procargs(raw) == (["x", "-p"], b"A=1\0ORGANISM_TURN=o/t\0"), p.parse_procargs(raw)
b = p.BSDINFO.pack(0, 5, 0, 42, 1, 501, 20, 501, 20, 501, 20, 0, b"sleep", b"sleep", 3, 40, 0, 0, 0, 0, 1700000000, 5)
d = p.parse_bsdinfo(b)
assert (d["pid"], d["ppid"], d["uid"], d["pgid"], d["status"], d["start"]) == (42, 1, 501, 40, 5, (1700000000, 5)), d
assert p.BSDINFO.size == 136 and p.TASKINFO.size == 96 and p.VNODEPATH == 2352
assert p.parse_vnodepath(b"\0" * 152 + b"/Users/me/org".ljust(1024, b"\0")) == "/Users/me/org"
print("PARSERS_OK")
PY
)"
ck "$out" "PARSERS_OK" "macOS record layouts and command outputs parse (proc_bsdinfo 136 B, procargs, vm_stat, lsof, netstat)"

echo "test_mac: $P passed, $F failed"
((F == 0))
