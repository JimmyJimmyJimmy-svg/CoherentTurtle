#!/bin/bash
# tests/mac/owner_check.sh — check this toolkit on your Mac and write what it finds to one file you can send back.
#
#   bash ~/seedling/tests/mac/owner_check.sh            (from wherever the toolkit is; takes 2 to 5 minutes)
#
# Writes ~/seedling-mac-check.txt. It leaves your Mac as it was: its test runs in a temporary folder that is removed at
# the end, uses a stand-in for launchctl and downloads nothing (local stand-in files); while your own turtle is running
# that test is skipped (the turtle would see the test's stand-in sessions and wait for them). It reads: macOS version and chip, which tools are present, whether this toolkit can see processes
# the way the turtle needs (program, working folder, environment, parent), the model servers listening on this Mac
# (address, kind, model names), and `organism doctor` for your organism. It records no keys, no .env contents and no
# environment variables. The file does contain folder paths, which include your user name.
# Runs on the bash that comes with macOS (3.2).
set -u
KIT="$(cd "$(dirname "$0")/../.." && pwd)"
OUT="${1:-$HOME/seedling-mac-check.txt}"
exec 3>&1
exec >"$OUT" 2>&1
say() { printf '%s\n' "$*"; }
sec() { printf '\n== %s\n' "$*"; printf '  %s ...\n' "$*" >&3; }

say "seedling macOS check, $(date -u +%Y-%m-%dT%H:%M:%SZ)"
say "toolkit: $KIT"

sec "machine"
say "(the turtle's own test suite is not run here: GitHub's Mac runners run it; see .github/workflows/macos.yml)"
say "macOS $(sw_vers -productVersion 2>/dev/null) ($(sw_vers -buildVersion 2>/dev/null)), $(uname -m), $(sysctl -n machdep.cpu.brand_string 2>/dev/null)"
say "memory: $(( $(sysctl -n hw.memsize 2>/dev/null || echo 0) / 1048576 )) MB; Rosetta shell: $(sysctl -n sysctl.proc_translated 2>/dev/null || echo 0)"
say "bash: $BASH_VERSION (/bin/bash)"
if /usr/bin/xcode-select -p >/dev/null 2>&1; then say "Apple developer tools: installed ($(/usr/bin/xcode-select -p))"
else say "Apple developer tools: not installed (expected; /usr/bin/python3 and /usr/bin/git are only installer prompts)"; fi
say "Homebrew: $( [ -x /opt/homebrew/bin/brew ] || [ -x /usr/local/bin/brew ] && echo present || echo absent)"

sec "tools the toolkit uses"
PY=""
for c in "$KIT/.tools/bin/python3" /opt/homebrew/bin/python3 /usr/local/bin/python3 \
         /Library/Frameworks/Python.framework/Versions/Current/bin/python3; do
  if [ -x "$c" ] && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 8))' 2>/dev/null; then PY="$c"; break; fi
done
if [ -z "$PY" ] && /usr/bin/xcode-select -p >/dev/null 2>&1; then PY=/usr/bin/python3; fi
say "python3: ${PY:-NONE FOUND (run ./install.sh first; it downloads one into the toolkit)}${PY:+ -> $("$PY" -B "$KIT/lib/install/local_model.py" pyinfo "$KIT" 2>/dev/null || "$PY" -V 2>&1)}"
say "toolkit .tools/: $(ls "$KIT/.tools/bin" 2>/dev/null | tr '\n' ' ')"
for c in jq curl tar codesign launchctl lsof netstat vm_stat; do
  p="$(PATH="$KIT/.tools/bin:/usr/bin:/bin:/usr/sbin:/sbin" command -v "$c" 2>/dev/null)"; say "$c: ${p:-missing}"
done
OC="$(ls -d "$HOME"/.local/share/seedling/opencode/*/darwin-*/opencode 2>/dev/null | tail -1)"
if [ -n "$OC" ]; then
  say "OpenCode: $OC -> $("$OC" --version 2>&1 | head -1)"
  say "  signature: $(codesign --verify --verbose=1 "$OC" 2>&1 | tail -1)"
  say "  quarantine flag: $(xattr -p com.apple.quarantine "$OC" 2>/dev/null || echo none)"
else say "OpenCode: not installed yet"; fi
say "toolkit files carry a quarantine flag: $(xattr -p com.apple.quarantine "$KIT/install.sh" >/dev/null 2>&1 && echo "yes (./install.sh clears it on the toolkit folder)" || echo no)"
say "programs in the toolkit that are not scripts (macOS checks only these): $(find "$KIT" -path "$KIT/.tools" -prune -o -type f -perm -u+x -print 2>/dev/null | while IFS= read -r f; do file -b "$f" 2>/dev/null | grep -q Mach-O && printf '%s ' "${f#$KIT/}"; done; echo "(end of list)")"
[ -d "$KIT/.tools/python" ] && say "  .tools/python quarantine flag: $(xattr -p com.apple.quarantine "$KIT/.tools/python/bin/python3" >/dev/null 2>&1 && echo yes || echo no)"
[ -z "$PY" ] && { say ""; say "No Python: the remaining checks need it. Run ./install.sh --no-git, then this again."; exec 1>&3; echo "Wrote $OUT"; exit 1; }
export PATH="$KIT/.tools/bin:$(dirname "$PY"):$KIT/bin:/usr/bin:/bin:/usr/sbin:/sbin"

sec "process facts (what the one-session guard reads)"
"$PY" -B "$KIT/lib/organism_proc.py" selftest
say "lineage on a parent that exits at once (followed by its process group): see lineage_fast above (true = caught)"

sec "memory (the turtle reads free + inactive + speculative pages, and macOS's own pressure level)"
vm_stat 2>/dev/null | grep -E 'page size|Pages (free|active|inactive|speculative|wired down|purgeable|occupied by compressor)|File-backed|Anonymous' | sed 's/^/  /'
say "  $(memory_pressure -Q 2>/dev/null | grep -i 'free percentage' || echo 'memory_pressure: not available')"
say "  pressure level (1 normal, 2 warn, 4 critical): $(sysctl -n kern.memorystatus_vm_pressure_level 2>/dev/null); swap: $(sysctl -n vm.swapusage 2>/dev/null)"
say "  largest programs by memory: $(ps -axo rss=,comm= 2>/dev/null | "$PY" -c 'import os, sys
rows = sorted((int(l.split(None, 1)[0]), os.path.basename(l.split(None, 1)[1].strip())) for l in sys.stdin if l.strip()[:1].isdigit())
print("; ".join("%d MB %s" % (k // 1024, n) for k, n in rows[::-1][:3]))')"

ORG="${ORGANISM_ROOT:-}"
[ -z "$ORG" ] && for d in "$HOME/my-org" "$HOME"/*; do [ -f "$d/.organism/organism.json" ] && { ORG="$d"; break; }; done

sec "model servers on this Mac"
"$PY" -B "$KIT/lib/install/local_model.py" scan > "${TMPDIR:-/tmp}/seedling-scan.$$" 2>/dev/null
"$PY" - "${TMPDIR:-/tmp}/seedling-scan.$$" "$KIT/lib" "$ORG" <<'PY'
import json, sys
sys.path.insert(0, sys.argv[2])
import model_probe
try:
    servers = json.load(open(sys.argv[1]))
except ValueError:
    servers = None
    print("scan failed")
for s in servers or []:
    models = ", ".join(m["id"] + (" (context %s)" % m["context"] if m.get("context") else "") for m in s["models"])
    note = ""
    if s.get("needs_key"):
        # asked without a key by the scan; ask again with the key the organism keeps for it (never printed)
        k = model_probe.keyed_line(sys.argv[3], s["base_url"]) if sys.argv[3] else ""
        note = " [wants a key; %s]" % k if k else " [wants a key; no organism here keeps one for it]"
    print("%s at %s: %s%s" % (s["kind"], s["base_url"], models or ("no models listed without the key" if s.get("needs_key") else "no models listed"), note))
if servers == []:
    print("no model server answered")
PY
rm -f "${TMPDIR:-/tmp}/seedling-scan.$$"
say "listening ports seen: $("$PY" -B -c "import sys; sys.path.insert(0, '$KIT/lib'); import organism_proc as p; print(p.listening_ports())")"

sec "your organism"
if [ -n "$ORG" ]; then
  say "organism: $ORG"
  (cd "$ORG" && ORGANISM_ROOT="$ORG" "$KIT/bin/organism" doctor 2>&1 | grep -v '^  ok ' | head -40)
  (cd "$ORG" && ORGANISM_ROOT="$ORG" "$KIT/bin/organism" turtle status 2>&1 | head -12)
  id="$("$PY" -c 'import json,sys; print(json.load(open(sys.argv[1])).get("id",""))' "$ORG/.organism/organism.json" 2>/dev/null)"
  if [ -n "$id" ] && launchctl print "gui/$(id -u)/to.organism.turtle.$id" >/dev/null 2>&1; then
    say "launchd agent to.organism.turtle.$id: loaded"
    launchctl print "gui/$(id -u)/to.organism.turtle.$id" 2>&1 | grep -E '^\s*(state|pid|last exit code|runs) =' | sed 's/^/  /'
  else say "launchd agent: not installed (organism turtle install)"; fi
  tail -3 "$ORG/logs/turns.jsonl" 2>/dev/null | "$PY" -c "$(cat <<'PY'
import json, sys
for l in sys.stdin:
    try:
        t = json.loads(l)
    except ValueError:
        continue
    print("turn", t.get("member"), t.get("outcome"), "%s s" % t.get("seconds"), "i1:", len(t.get("i1_violations") or []))
PY
)"
else say "no organism found (./install.sh creates one)"; fi

sec "the toolkit's macOS test (temporary folder, stand-ins, no downloads)"
if pgrep -f 'core/turtle/turtle.py run' >/dev/null 2>&1; then
  say "skipped: your turtle is running. To include this test: organism turtle uninstall (or stop the loop), run this"
  say "script again, then organism turtle install."
else
  MAC_TEST_BASH=/bin/bash PATH="$KIT/.tools/bin:$(dirname "$PY"):/usr/bin:/bin:/usr/sbin:/sbin" /bin/bash "$KIT/tests/install/test_mac.sh" 2>&1 | tail -60
fi

exec 1>&3
echo "Wrote $OUT. Please send that file back."
