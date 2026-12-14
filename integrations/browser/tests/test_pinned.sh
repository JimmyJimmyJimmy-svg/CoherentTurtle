#!/usr/bin/env bash
# The pinned setup path (organism browser setup on a Mac, or with --pinned): Node.js, playwright-core and Chrome
# Headless Shell fetched from lib/install/browser.lock-style rows, each refused unless its sha256 matches, unpacked into
# the data folder in Playwright's layout, then found by the wrapper with no node or npm on PATH. Hermetic: fake
# downloads as file:// URLs, uname says Darwin, SEEDLING_ENGINE_PLATFORM=darwin-arm64. The parts that run JavaScript
# use this box's node behind the fake pinned node (SKIP without one). MAC_TEST_BASH=/path/to/bash-3.2 runs the
# wrapper with that bash.
# SEEDLING_NET_TESTS=1 adds the real check: downloads the real pinned files for linux-x64 (installs, starts the real
# Chromium, runs a check on the fixture site) and for darwin-arm64 (sha256, layout, Mach-O arm64, and the path real
# playwright-core resolves for mac15-arm64). About 330 MB; BROWSER_NET_CACHE=DIR keeps the downloads between runs.
# test-timeout: 900
source "$(dirname "$0")/lib.sh"
KIT="$(cd "$B_MOD/../.." && pwd)"
HOSTPY="$(command -v python3)"; HOSTNODE="$(command -v node 2>/dev/null || true)"
RUNBASH="${MAC_TEST_BASH:-$(command -v bash)}"
sha() { "$HOSTPY" -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$1"; }

# --- PATH of a Mac without Node.js, npm or Homebrew; uname says Darwin
TB="$T_TMP/bin"; mkdir -p "$TB"
for c in sh env awk sed grep cat dirname basename readlink mv cp rm mkdir chmod ls head tail tr mktemp sleep date; do
  p="$(command -v "$c" 2>/dev/null)" && [[ "$p" == /* ]] && ln -sf "$p" "$TB/$c"
done
ln -sf "$RUNBASH" "$TB/bash"; ln -sf "$HOSTPY" "$TB/python3"
printf '#!/bin/sh\ncase "$1" in -m) echo arm64 ;; *) echo Darwin ;; esac\n' >"$TB/uname"; chmod +x "$TB/uname"
"$TB/bash" -c 'echo "wrapper runs with bash $BASH_VERSION"'

# --- the fake downloads
F="$T_TMP/dl"; mkdir -p "$F/node-v24.24.0-darwin-arm64/bin" "$F/node-v24.24.0-darwin-arm64/lib/node_modules/npm/bin" "$F/pw/package" "$F/shell"
if [[ -n "$HOSTNODE" ]]; then printf '#!/bin/sh\nexec %s "$@"\n' "$HOSTNODE"; else printf '#!/bin/sh\necho fake-node\n'; fi \
  >"$F/node-v24.24.0-darwin-arm64/bin/node"
chmod +x "$F/node-v24.24.0-darwin-arm64/bin/node"; echo "MIT" >"$F/node-v24.24.0-darwin-arm64/LICENSE"
echo '// npm' >"$F/node-v24.24.0-darwin-arm64/lib/node_modules/npm/bin/npm-cli.js"
ln -s ../lib/node_modules/npm/bin/npm-cli.js "$F/node-v24.24.0-darwin-arm64/bin/npm"   # like the real tarball
tar -czf "$F/node.tgz" -C "$F" node-v24.24.0-darwin-arm64
cat >"$F/pw/package/package.json" <<'EOF'
{"name":"playwright-core","version":"1.59.1","main":"index.js"}
EOF
echo '{"browsers":[{"name":"chromium-headless-shell","revision":"1217"}]}' >"$F/pw/package/browsers.json"
# a stand-in for playwright-core: launch() looks where Playwright 1.59 looks on mac-arm64 and runs that file
cat >"$F/pw/package/index.js" <<'EOF'
const fs = require("fs"), path = require("path"), cp = require("child_process");
exports.chromium = { launch: async () => {
  const exe = path.join(process.env.PLAYWRIGHT_BROWSERS_PATH || "/nonexistent", "chromium_headless_shell-1217", "chrome-headless-shell-mac-arm64", "chrome-headless-shell");
  if (!fs.existsSync(exe)) throw new Error("browserType.launch: Executable doesn't exist at " + exe);
  const v = cp.execFileSync(exe).toString().trim();
  return { version: () => v, close: async () => {}, newPage: async () => ({ setContent: async () => {}, evaluate: async () => 100 }) };
} };
EOF
tar -czf "$F/pw.tgz" -C "$F/pw" package
mkzip() {  # mkzip OUT [bad|link]
  "$HOSTPY" - "$@" <<'EOF'
import sys, zipfile
out, kind = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "")
d = "chrome-headless-shell-mac-arm64/"
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    i = zipfile.ZipInfo(d + "chrome-headless-shell"); i.external_attr = 0o100755 << 16
    z.writestr(i, "#!/bin/sh\necho HeadlessChrome/147.0.7727.15\n")
    i = zipfile.ZipInfo(d + "icudtl.dat"); i.external_attr = 0o100644 << 16; z.writestr(i, "data")
    if kind == "bad":
        z.writestr("../escaped.txt", "x")
    if kind == "link":
        i = zipfile.ZipInfo(d + "evil"); i.external_attr = 0o120777 << 16; z.writestr(i, "/etc/passwd")
EOF
}
mkzip "$F/shell.zip"; mkzip "$F/bad.zip" bad; mkzip "$F/link.zip" link
mklock() {  # mklock OUT ZIP [node-sha]
  { echo "version node 24.24.0"; echo "version playwright-core 1.59.1"; echo "version chromium-headless-shell 1217"
    echo "version chrome-for-testing 147.0.7727.15"
    echo "node darwin-arm64 ${3:-$(sha "$F/node.tgz")} file://$F/node.tgz"
    echo "playwright-core any $(sha "$F/pw.tgz") file://$F/pw.tgz"
    echo "chromium-headless-shell darwin-arm64 $(sha "$2") file://$2"; } >"$1"
}
mklock "$T_TMP/ok.lock" "$F/shell.zip"
mklock "$T_TMP/badsha.lock" "$F/shell.zip" "$(printf '0%.0s' $(seq 64))"
mklock "$T_TMP/bad.lock" "$F/bad.zip"; mklock "$T_TMP/link.lock" "$F/link.zip"

br() {  # br DATAHOME LOCK args...   (clean environment: a Mac without node, npm or Homebrew)
  local d="$1" l="$2"; shift 2
  env -i HOME="$T_TMP/home" PATH="$TB" SEEDLING_DATA_HOME="$d" SEEDLING_BROWSER_LOCK="$l" \
    SEEDLING_ENGINE_PLATFORM=darwin-arm64 BROWSER_SLOT_DIR="$T_TMP/slots" BROWSER_MIN_FREE_MB=1 \
    BROWSER_AUTO_SETUP="${AUTO:-1}" "$TB/bash" "$BR" "$@" </dev/null
}

echo "== a Mac without Node.js: setup is the pinned path"
D="$T_TMP/data"
check_rc "commands before setup say how to get Node.js (exit 5)" 5 br "$D" "$T_TMP/ok.lock" doctor
has "the message names organism browser setup" "$T_TMP/last.out" "organism browser setup"
AUTO=0 check_rc "with first-use download off, a browser command says how to get it (exit 5)" 5 \
  br "$T_TMP/d10" "$T_TMP/ok.lock" check http://127.0.0.1:9/
has "...naming organism browser setup" "$T_TMP/last.out" "organism browser setup"
[[ ! -e "$T_TMP/d10/browser/node-24.24.0" ]] && pass "...and downloads nothing" || failt "downloaded with BROWSER_AUTO_SETUP=0"
check_rc "first use: a failed download says so (exit 5), nothing half-installed" 5 \
  br "$T_TMP/d9" "$T_TMP/bad.lock" check http://127.0.0.1:9/
has "...first use announced" "$T_TMP/last.out" "first use: downloading the pinned browser"
br "$T_TMP/d11" "$T_TMP/ok.lock" check http://127.0.0.1:9/ >"$T_TMP/last.out" 2>&1 || true
[[ -f "$T_TMP/d11/browser/node-24.24.0/.complete" ]] && grep -q "first use" "$T_TMP/last.out" \
  && pass "first use: a browser command downloads the pinned browser, then runs" || failt "first use did not install: $(tail -3 "$T_TMP/last.out")"
check_rc "setup exits 0" 0 br "$D" "$T_TMP/ok.lock" setup
has "Node.js fetched and checked" "$T_TMP/last.out" "Node.js 24.24.0 \(darwin-arm64.*sha256 checked"
has "playwright-core fetched and checked" "$T_TMP/last.out" "playwright-core 1.59.1"
has "Chrome Headless Shell fetched and checked" "$T_TMP/last.out" "Chrome Headless Shell 147.0.7727.15 \(revision 1217"
[[ -x "$D/browser/node-24.24.0/bin/node" && -f "$D/browser/node-24.24.0/LICENSE" ]] && pass "node binary + LICENSE in the data folder" || failt "no pinned node"
[[ ! -e "$D/browser/node-24.24.0/bin/npm" && ! -e "$D/browser/node-24.24.0/lib" ]] && pass "npm and its links are not unpacked" || failt "npm unpacked"
[[ -f "$D/browser/playwright-core-1.59.1/node_modules/playwright-core/package.json" ]] && pass "playwright-core in node_modules layout" || failt "no playwright-core"
S="$D/browser/ms-playwright/chromium_headless_shell-1217"
[[ -x "$S/chrome-headless-shell-mac-arm64/chrome-headless-shell" ]] && pass "browser in Playwright's layout, execute bit kept" || failt "shell missing or not executable"
[[ -f "$S/INSTALLATION_COMPLETE" ]] && pass "Playwright's INSTALLATION_COMPLETE marker written" || failt "no marker"
[[ "$(stat -c %a "$S/chrome-headless-shell-mac-arm64/icudtl.dat" 2>/dev/null || stat -f %Lp "$S/chrome-headless-shell-mac-arm64/icudtl.dat")" == 644 ]] && pass "data files not executable" || failt "data file mode"
[[ -z "$(ls -A "$D/browser" | grep '^\.setup-')" ]] && pass "no staging folders left" || failt "staging left"
[[ ! -e "$B_MOD/node_modules" ]] && pass "nothing written into the toolkit" || failt "node_modules appeared in the toolkit"
check_rc "setup again is a no-op" 0 br "$D" "$T_TMP/ok.lock" setup
has "already installed reported" "$T_TMP/last.out" "Chrome Headless Shell 147.0.7727.15 already installed"
check_rc "pinned.py status: all installed" 0 env SEEDLING_DATA_HOME="$D" SEEDLING_BROWSER_LOCK="$T_TMP/ok.lock" SEEDLING_ENGINE_PLATFORM=darwin-arm64 "$HOSTPY" -B "$B_MOD/lib/pinned.py" status

# review D-m3: a node binary swapped after setup (marker kept) is noticed by status and replaced by setup
cp "$D/browser/node-24.24.0/bin/node" "$T_TMP/node.keep"; printf '#!/bin/sh\necho forged\n' >"$D/browser/node-24.24.0/bin/node"
check_rc "pinned.py status: a swapped node binary is not 'installed' (D-m3)" 1 env SEEDLING_DATA_HOME="$D" SEEDLING_BROWSER_LOCK="$T_TMP/ok.lock" SEEDLING_ENGINE_PLATFORM=darwin-arm64 "$HOSTPY" -B "$B_MOD/lib/pinned.py" status
check_rc "setup replaces the swapped node binary" 0 br "$D" "$T_TMP/ok.lock" setup
cmp -s "$D/browser/node-24.24.0/bin/node" "$T_TMP/node.keep" && pass "...with the pinned one again" || failt "node not restored"
# D-m9: versions the lock no longer pins are removed after a setup
mkdir -p "$D/browser/node-1.0.0/bin" "$D/browser/ms-playwright/chromium_headless_shell-1"
check_rc "setup with old versions around" 0 br "$D" "$T_TMP/ok.lock" setup
[[ ! -e "$D/browser/node-1.0.0" && ! -e "$D/browser/ms-playwright/chromium_headless_shell-1" && -x "$D/browser/node-24.24.0/bin/node" ]] \
  && pass "older pinned versions removed, the current one kept" || failt "old versions left or current removed"
# D-m8: an uppercase sha256 is the same hash; D-m7: a relative lock path works the same in the wrapper and setup
"$HOSTPY" -c 'import sys
for ln in open(sys.argv[1]):
    p = ln.split()
    print(" ".join(p[:2] + [p[2].upper()] + p[3:]) if len(p) >= 4 and p[0] not in ("#", "version") else ln.rstrip("\n"))' "$T_TMP/ok.lock" >"$T_TMP/upper.lock"
(cd "$T_TMP" && check_rc "an uppercase sha256 in the lock is accepted (D-m8), relative lock path (D-m7)" 0 br "$T_TMP/d12" "upper.lock" setup)

echo "== refusals (nothing half-installed)"
check_rc "a wrong sha256 is refused" 1 br "$T_TMP/d2" "$T_TMP/badsha.lock" setup
has "REFUSED printed" "$T_TMP/last.out" "REFUSED: node.tgz does not match its pinned sha256"
[[ ! -e "$T_TMP/d2/browser/node-24.24.0" ]] && pass "no node installed after a refusal" || failt "node installed despite refusal"
mkdir -p "$T_TMP/d8/browser/.downloads"; head -c 100 "$F/shell.zip" >"$T_TMP/d8/browser/.downloads/shell.zip.part"
check_rc "a leftover partial download does not break setup" 0 br "$T_TMP/d8" "$T_TMP/ok.lock" setup
[[ ! -e "$T_TMP/d8/browser/.downloads" ]] && pass "downloaded archives removed once everything is installed" || failt ".downloads left"
check_rc "a zip entry outside its folder is refused" 1 br "$T_TMP/d3" "$T_TMP/bad.lock" setup
has "unsafe entry named" "$T_TMP/last.out" "REFUSED: the archive holds an unsafe entry \(../escaped.txt\)"
[[ ! -e "$T_TMP/d3/escaped.txt" && ! -e "$T_TMP/d3/browser/escaped.txt" && ! -e "$T_TMP/d3/browser/ms-playwright/chromium_headless_shell-1217" ]] && pass "nothing written outside, no browser installed" || failt "escaped or installed"
check_rc "a symlink in the zip is refused" 1 br "$T_TMP/d4" "$T_TMP/link.lock" setup
has "link refused" "$T_TMP/last.out" "unsafe entry \(chrome-headless-shell-mac-arm64/evil\)"
check_rc "--with-deps on the pinned path is a usage error" 2 br "$T_TMP/d5" "$T_TMP/ok.lock" setup --with-deps
check_rc "a platform with no pinned build says so" 1 env -i HOME="$T_TMP/home" PATH="$TB" SEEDLING_DATA_HOME="$T_TMP/d6" SEEDLING_BROWSER_LOCK="$T_TMP/ok.lock" SEEDLING_ENGINE_PLATFORM=linux-arm64 "$TB/bash" "$BR" setup --pinned
has "unsupported platform message" "$T_TMP/last.out" "no pinned browser build for linux-arm64"

if [[ -z "$HOSTNODE" ]]; then echo "SKIP the JavaScript half: node not installed on this box"; done_t; fi
echo "== after setup, with no node on PATH: the wrapper finds the pinned files"
check_rc "doctor passes with the pinned node + playwright-core + browser" 0 br "$D" "$T_TMP/ok.lock" doctor
has "pinned playwright-core reported" "$T_TMP/last.out" "playwright-core 1.59.1 \(pinned"
has "browser started from Playwright's layout" "$T_TMP/last.out" "Chromium starts \(HeadlessChrome/147.0.7727.15\)"
has "doctor names the node it runs on" "$T_TMP/last.out" "^info node /"   # (the fake pinned node execs this box's)
check_rc "__node runs the pinned node" 0 br "$D" "$T_TMP/ok.lock" __node -e 'process.stdout.write(process.env.PATH.split(":")[0])'
has "pinned node's folder first on PATH for child commands" "$T_TMP/last.out" "/browser/node-24.24.0/bin$"
check_rc "help works" 0 br "$D" "$T_TMP/ok.lock" help
out="$(env -i HOME="$T_TMP/home" PATH="$TB" SEEDLING_DATA_HOME="$D" SEEDLING_BROWSER_LOCK="$T_TMP/ok.lock" BROWSER_SLOT_DIR="$T_TMP/slots" BROWSER_MIN_FREE_MB=1 "$HOSTPY" -B "$B_MOD/smoke")"
[[ "$out" == "SMOKE browser PASS"* ]] && pass "organism smoke browser passes without node on PATH" || failt "smoke: $out"
out="$(env -i HOME="$T_TMP/home" PATH="$TB" SEEDLING_DATA_HOME="$T_TMP/empty" "$HOSTPY" -B "$B_MOD/smoke")"; rc=$?
[[ $rc == 3 && "$out" == "SMOKE browser SKIP"* ]] && pass "smoke is SKIP (3) before setup" || failt "smoke before setup: rc=$rc $out"

echo "== Linux with Node.js and npm: setup stays on npm (npm ci with package-lock.json)"
LB="$T_TMP/linbin"; mkdir -p "$LB"; for c in "$TB"/*; do ln -sf "$(readlink "$c" || echo "$c")" "$LB/$(basename "$c")"; done
rm -f "$LB/uname"; ln -sf "$(command -v uname)" "$LB/uname"; ln -sf "$HOSTNODE" "$LB/node"
printf '#!/bin/sh\necho "npm $*" >> %s/npm.log\nexit 1\n' "$T_TMP" >"$LB/npm"; chmod +x "$LB/npm"
if [[ "$(uname -s)" == Linux ]]; then
  check_rc "npm path taken (the fake npm fails: exit 1)" 1 env -i HOME="$T_TMP/home" PATH="$LB" SEEDLING_DATA_HOME="$T_TMP/d7" "$LB/bash" "$BR" setup
  has "npm ci, not npm install" "$T_TMP/npm.log" "^npm ci "
  has "the failure names the pinned alternative" "$T_TMP/last.out" "organism browser setup --pinned"
  [[ ! -e "$T_TMP/d7/browser" ]] && pass "no pinned download on the npm path" || failt "pinned path ran"
fi
[[ -f "$B_MOD/package-lock.json" ]] && "$HOSTPY" - "$B_MOD" "$KIT/lib/install/browser.lock" <<'EOF' && pass "package.json, package-lock.json and browser.lock pin the same playwright-core" || failt "playwright-core pins disagree"
import json, sys
m, lockf = sys.argv[1], sys.argv[2]
pkg = json.load(open(m + "/package.json"))["dependencies"]["playwright-core"]
pl = json.load(open(m + "/package-lock.json"))["packages"]["node_modules/playwright-core"]
lk = {l.split()[1]: l.split()[2] for l in open(lockf) if l.startswith("version ")}
assert pkg == pl["version"] == lk["playwright-core"], (pkg, pl["version"], lk)
assert pl["integrity"].startswith("sha512-") and pl["resolved"].endswith(f"playwright-core-{pkg}.tgz")
EOF

if [[ "${SEEDLING_NET_TESTS:-}" == 1 ]]; then
  echo "== network: the real pinned files"
  NC="${BROWSER_NET_CACHE:-$T_TMP/net}"
  if [[ "$(uname -s)-$(uname -m)" == Linux-x86_64 ]]; then
    check_rc "real setup --pinned on linux-x64" 0 env SEEDLING_DATA_HOME="$NC/linux" "$BR" setup --pinned
    check_rc "real Chromium starts (doctor)" 0 env SEEDLING_DATA_HOME="$NC/linux" BROWSER_PLAYWRIGHT= PATH="$TB" "$BR" doctor
    has "real headless shell version" "$T_TMP/last.out" "Chromium starts \(147.0.7727.15\)"
    PATH="$LB:$PATH" start_fixture
    check_rc "real check on the fixture site passes" 0 env SEEDLING_DATA_HOME="$NC/linux" PATH="$TB" "$BR" check --out "$T_TMP/chk" --base "$BASE" /
  fi
  check_rc "real setup for darwin-arm64 (download + sha256 + unpack)" 0 env SEEDLING_DATA_HOME="$NC/mac" SEEDLING_ENGINE_PLATFORM=darwin-arm64 "$HOSTPY" -B "$B_MOD/lib/pinned.py" setup
  MS="$NC/mac/browser/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-mac-arm64/chrome-headless-shell"
  if command -v file >/dev/null; then
    file "$MS" | grep -q "Mach-O 64-bit arm64 executable" && pass "headless shell is Mach-O arm64" || failt "headless shell arch: $(file "$MS")"
    file "$NC/mac/browser/node-24.24.0/bin/node" | grep -q "Mach-O 64-bit arm64 executable" && pass "node is Mach-O arm64" || failt "node arch"
  fi
  got="$(PLAYWRIGHT_HOST_PLATFORM_OVERRIDE=mac15-arm64 PLAYWRIGHT_BROWSERS_PATH="$NC/mac/browser/ms-playwright" "$HOSTNODE" -e '
    const r = require(process.argv[1] + "/lib/server/registry/index.js").registry;
    process.stdout.write(r.findExecutable("chromium-headless-shell").executablePath());' "$NC/mac/browser/playwright-core-1.59.1/node_modules/playwright-core")"
  [[ "$got" == "$MS" ]] && pass "real playwright-core (as mac15-arm64) looks exactly where the browser was put" || failt "playwright expects $got, have $MS"
fi
done_t
