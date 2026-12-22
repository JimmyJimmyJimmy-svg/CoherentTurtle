#!/usr/bin/env bash
# install.sh — one command from nothing to a working `organism turtle run`.
#
#   ./install.sh                 from a clone or an unpacked copy of the toolkit
#   curl -fsSL https://github.com/JimmyJimmyJimmy-svg/CoherentTurtle/raw/HEAD/install.sh | bash
#                                without a copy: gets the tools it needs, puts the toolkit in ~/seedling
#                                (--kit-dir DIR to choose; git clone if git is installed, else a .tar.gz
#                                download with curl), then continues from there
#   tar -xzf seedling.tar.gz && cd seedling && ./install.sh
#                                from a downloaded .tar.gz of the toolkit: no git needed
# Linux (Debian/Ubuntu, Fedora, Arch, WSL) and macOS 14 or newer (Apple Silicon or Intel). On a Mac nothing from Apple's
# developer tools or Homebrew is needed: what is missing (Python, jq) is downloaded into the toolkit's own .tools/ folder.
#
# What it does, asking before each change (nothing is installed without your yes):
#   1. system tools: bash, jq, python3 (3.8+), curl, flock and setsid (util-linux), tar; and, recommended,
#      crontab (restarts a stuck turtle) and gpg (encrypted backups). Uses apt, dnf or pacman, with sudo only
#      after you say yes. git is optional and offered once (default no): nothing needs it.
#      macOS: bash, curl and tar come with the system; python3 (3.8+) is used if a real one is installed (Homebrew,
#      python.org, conda, uv), else a pinned standalone Python is downloaded into .tools/ (sha256 checked); jq too
#      unless macOS has it (15+). No sudo, nothing outside the toolkit folder.
#   2. OpenCode, the open-source coding agent the turtle runs your local model with: the pinned version from
#      lib/install/opencode.lock, checked against its sha512 before use, never self-updating.
#   3. the toolkit's bin/ (and ~/.local/bin) on your PATH, through one marked block in your shell's rc file.
#   4. your local model server: finds servers that speak the OpenAI API on this machine (llama.cpp, Ollama, vLLM,
#      LM Studio, Unsloth, ...), lets you pick one and a model, checks with one small request that the model can
#      call tools, and reads its context length (or asks). A server started with an access key (it answers 401):
#      asks for the key with hidden typing (or --api-key-env), checks it, and stores it only in the organism's .env.
#   5. your first organism (optional): organism init + turtle mode on the local model, the server written into its
#      .organism/open_endpoints.json; offers to install the turtle as a background service (systemd user service on
#      Linux, launchd agent on macOS), only once the organism is in turtle mode and its model server answers.
#   6. organism doctor, then a plain summary: what is installed, what is missing, the command that fixes it.
# Safe to run again: it repairs what is broken and upgrades OpenCode when the toolkit pins a new version.
# The one key it asks for is your own model server's, when that server wants one; it is sent only to that server and
# stored only in the organism's .env. It prints no key, and sends nothing anywhere except the downloads it lists.
#
# Options:
#   --yes, -y           yes to every install question (system packages, OpenCode, shell rc, an organism named with
#                       --org); an organism found in the current directory is changed only with --org or a typed yes
#   --dry-run           show the plan; change nothing, download nothing
#   --org DIR           create (or reuse) the organism in DIR     --no-org     skip the organism step
#   --name NAME         organism name (default: the directory name)
#   --purpose "..."     one sentence: what the organism is for (also accepted as --binder)
#   --endpoint URL      your model server (e.g. http://127.0.0.1:8080/v1) instead of searching (repeatable)
#   --model ID          the model id to use on it          --context N   its context length in tokens
#   --api-key-env NAME  your model server's key is in the exported variable NAME (unattended runs); stored in the
#                       organism's .env under the same NAME. Without it the installer asks on the terminal (hidden).
#   --no-model          skip the model server step
#   --service           install the turtle as a background service at the end   --no-service   do not ask
#   --kit-dir DIR       where the curl|bash form clones the toolkit (default ~/seedling)
#   --no-rc             do not touch shell rc files (print the PATH line instead)
#   --no-git            do not offer git (it is optional; --yes alone installs it); remembered for later runs
#   --pinned-python     macOS: use the toolkit's pinned Python (tools.lock; downloaded, asks first) instead of a Python
#                       already installed on the Mac that the toolkit found and linked
#   -h, --help
set -uo pipefail

OPENCODE_HOME="${XDG_DATA_HOME:-$HOME/.local/share}/seedling/opencode"
LOCAL_BIN="$HOME/.local/bin"
REPO_URL="${SEEDLING_REPO_URL:-https://github.com/JimmyJimmyJimmy-svg/CoherentTurtle}"
REPO_REF="${SEEDLING_REF:-}"

# ------------------------------------------------------------------ small helpers
IS_MAC=0 TOOLS_DIR=""
API_KEY_ENV="" EP_KEY="" EP_KEY_ENV="" KEYED_S=""
YES=0 DRY=0 ORG="" ORG_ASKED=0 NO_ORG=0 NAME="" BINDER="" EP_URL="" EP_MODEL="" EP_CTX="" NO_MODEL=0 SERVICE=""
KIT_DIR="$HOME/seedling" NO_RC=0 NO_GIT=0 PINNED_PY=0 ARGS=("$@") EP_URLS=() ORG_FROM_CWD=0
INSTALLED=() PRESENT=() MISSING=() NOTES=()
say()  { printf '%s\n' "$*"; }
head1() { printf '\n== %s\n' "$*"; }
have() { command -v "$1" >/dev/null 2>&1; }
# have_real: like have, but on macOS a developer-tools placeholder (/usr/bin/git, /usr/bin/python3, ...) counts as
# missing when those tools are not installed: running one would open Apple's "install developer tools" dialog.
have_real() {
  local p; p="$(command -v "$1" 2>/dev/null)" || return 1
  [[ "$(uname -s)" == Darwin && "$p" == /usr/bin/* ]] || return 0
  case " git python3 pip3 make cc gcc clang c++ g++ lldb svn xcrun " in *" $1 "*) ;; *) return 0 ;; esac
  /usr/bin/xcode-select -p >/dev/null 2>&1
}
sha256_of() {  # sha256 of a file with whatever this system has (Linux sha256sum; macOS shasum or openssl)
  if have sha256sum; then sha256sum "$1" | awk '{print $1}'
  elif have shasum; then shasum -a 256 "$1" | awk '{print $1}'
  else openssl dgst -sha256 -r "$1" | awk '{print $1}'; fi
}
tty_ok() { [[ -r /dev/tty && -w /dev/tty ]] && { : </dev/tty; } 2>/dev/null; }
# ask "question" default(y|n) -> 0 yes / 1 no. --yes answers yes; without a terminal the answer is no (consent first).
ask() {
  local q="$1" def="${2:-n}" ans hint="[y/N]"; [[ "$def" == y ]] && hint="[Y/n]"
  if ((YES)); then say "$q $hint y (--yes)"; return 0; fi
  if ((DRY)); then say "$q $hint (dry run: showing what yes would do)"; return 0; fi
  if ! tty_ok; then say "$q $hint n (no terminal to ask on; --yes to agree in advance)"; return 1; fi
  printf '%s %s ' "$q" "$hint" >/dev/tty; IFS= read -r ans </dev/tty || ans=""
  ans="${ans:-$def}"; [[ "$ans" =~ ^[Yy] ]]
}
# prompt "question" default -> echoes the answer (default without a terminal)
prompt() {
  local q="$1" def="${2:-}" ans
  if ! tty_ok; then printf '%s' "$def"; return; fi
  printf '%s%s: ' "$q" "${def:+ [$def]}" >/dev/tty; IFS= read -r ans </dev/tty || ans=""
  printf '%s' "${ans:-$def}"
}
run() {  # run a changing command, or show it under --dry-run
  if ((DRY)); then say "  would run: $*"; return 0; fi
  say "  running: $*"; "$@"
}

usage() {
  if [[ -n "${BASH_SOURCE[0]:-}" && -f "${BASH_SOURCE[0]}" ]]; then sed -n '2,/^set -uo/p' "${BASH_SOURCE[0]}" | sed '$d; s/^# \{0,1\}//'
  else say "Options: --yes --dry-run --org DIR --name N --purpose \"...\" --endpoint URL --model ID --context N --no-model"
       say "         --api-key-env NAME --no-org --service --no-service --kit-dir DIR --no-rc --no-git. Full help: ./install.sh --help in the clone."; fi
}

parse_args() {
  while (($#)); do
    case "$1" in
      -y|--yes) YES=1 ;;
      --dry-run) DRY=1 ;;
      --org) ORG="${2:?--org needs a directory}"; ORG_ASKED=1; shift ;;
      --no-org) NO_ORG=1 ;;
      --name) NAME="${2:?}"; shift ;;
      --binder|--purpose) BINDER="${2:?}"; shift ;;
      --endpoint) EP_URLS+=("${2:?}"); EP_URL="$2"; shift ;;
      --model) EP_MODEL="${2:?}"; shift ;;
      --context) EP_CTX="${2:?}"; shift ;;
      --api-key-env) API_KEY_ENV="${2:?--api-key-env needs a variable name}"; shift
                     [[ "$API_KEY_ENV" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || { say "install.sh: --api-key-env takes a variable name"; exit 2; } ;;
      --no-model) NO_MODEL=1 ;;
      --service) SERVICE=yes ;;
      --no-service) SERVICE=no ;;
      --kit-dir) KIT_DIR="${2:?}"; shift ;;
      --no-rc) NO_RC=1 ;;
      --no-git) NO_GIT=1 ;;
      --pinned-python) PINNED_PY=1 ;;
      -h|--help) usage; exit 0 ;;
      *) say "install.sh: unknown option '$1' (see --help)"; exit 2 ;;
    esac
    shift
  done
  [[ -n "$EP_CTX" && ! "$EP_CTX" =~ ^[0-9]+$ ]] && { say "install.sh: --context must be a number of tokens"; exit 2; }
  return 0
}

# ------------------------------------------------------------------ 0. where are we
detect_os() {
  OS="$(uname -s)"; ARCH="$(uname -m)"; DISTRO="unknown"; PM=""; WSL=0; IS_MAC=0
  if [[ "$OS" == Darwin ]]; then
    IS_MAC=1; SUDO=""
    local v; v="$(sw_vers -productVersion 2>/dev/null)"; DISTRO="macOS ${v:-?}"
    # Rosetta: a shell translated from Intel reports x86_64 on an Apple Silicon Mac; use the native builds
    [[ "$ARCH" == x86_64 && "$(sysctl -n sysctl.proc_translated 2>/dev/null)" == 1 ]] && ARCH=arm64
    say "system: $DISTRO ($ARCH)"
    local need; need="$(tr -d '[:space:]' 2>/dev/null < "${KIT:-.}/mac/build/MIN_MACOS")"; need="${need%%.*}"
    [[ "$need" =~ ^[0-9]+$ ]] || need=14       # mac/build/MIN_MACOS: the pinned jq 1.8.2 needs 14.0
    if [[ "${v%%.*}" =~ ^[0-9]+$ ]] && (( ${v%%.*} < need )); then
      say "  macOS $need (Sonoma) or newer is needed; this Mac has $v."; exit 3
    fi
    return 0
  fi
  if [[ "$OS" != Linux ]]; then say "This installer supports Linux (and WSL). Found: $OS."; exit 3; fi
  [[ -r /etc/os-release ]] && DISTRO="$(. /etc/os-release; printf '%s' "${PRETTY_NAME:-$ID}")"
  grep -qi microsoft /proc/version 2>/dev/null && WSL=1
  for p in apt-get dnf pacman; do have "$p" && { PM="$p"; break; }; done
  SUDO=""; if [[ $EUID -ne 0 ]]; then have sudo && SUDO="sudo" || SUDO="none"; fi
  say "system: $DISTRO ($ARCH)$( ((WSL)) && printf ', WSL')${PM:+, packages via $PM}"
}

pkg_for() {  # tool -> package name for this package manager
  local t="$1"
  case "$PM:$t" in
    *:jq|*:git|*:curl|*:tar|*:bash) printf '%s' "$t" ;;
    pacman:python3) printf 'python' ;;
    *:python3) printf 'python3' ;;
    *:flock|*:setsid) printf 'util-linux' ;;
    apt-get:crontab) printf 'cron' ;;
    *:crontab) printf 'cronie' ;;
    apt-get:gpg|pacman:gpg) printf 'gnupg' ;;
    dnf:gpg) printf 'gnupg2' ;;
    *:certs) printf 'ca-certificates' ;;
  esac
}

# ------------------------------------------------------------------ 1. system tools
REQUIRED=(bash jq python3 curl flock setsid tar)
OPTIONAL=(crontab gpg)
system_tools() {
  head1 "1. System tools"
  local need=() opt=() pk=() t
  for t in "${REQUIRED[@]}"; do have "$t" && PRESENT+=("$t") || need+=("$t"); done
  for t in "${OPTIONAL[@]}"; do have "$t" && PRESENT+=("$t") || opt+=("$t"); done
  local cf certs=0
  for cf in /etc/ssl/certs/ca-certificates.crt /etc/pki/tls/certs/ca-bundle.crt /etc/ssl/cert.pem \
            /etc/ca-certificates/extracted/tls-ca-bundle.pem; do [[ -s "$cf" ]] && certs=1; done
  ((certs)) || need+=(certs)
  if have python3 && ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 8))' 2>/dev/null; then
    MISSING+=("python3 3.8 or newer (found $(python3 -V 2>&1)); install a newer Python from your system's packages")
  fi
  ((${#need[@]} + ${#opt[@]})) || { say "  all present: ${REQUIRED[*]} ${OPTIONAL[*]}"; return 0; }
  ((${#need[@]})) && say "  missing (required): ${need[*]//certs/ca-certificates}"
  ((${#opt[@]})) && say "  missing (recommended): ${opt[*]}  (crontab restarts a stuck turtle; gpg encrypts backups)"
  if [[ -z "$PM" ]]; then
    for t in "${need[@]}"; do MISSING+=("$t (required): install it with your system's package manager"); done
    for t in "${opt[@]}"; do MISSING+=("$t (recommended): install it with your system's package manager"); done
    return 0
  fi
  # required and recommended packages go in separate commands, so a recommended one that fails cannot block the rest
  local pre=(); [[ -n "$SUDO" && "$SUDO" != none ]] && pre=(sudo)
  local req=() rec=() cmd_req=() cmd_rec=() s
  for t in "${need[@]}"; do req+=("$(pkg_for "$t")"); done
  for t in "${opt[@]}"; do rec+=("$(pkg_for "$t")"); done
  local x; if ((${#req[@]})); then local u=(); while IFS= read -r x; do u+=("$x"); done < <(printf '%s\n' "${req[@]}" | awk 'NF && !s[$0]++'); req=(${u[@]+"${u[@]}"}); fi
  if ((${#rec[@]})); then local u2=(); while IFS= read -r x; do u2+=("$x"); done < <(printf '%s\n' "${rec[@]}" | awk 'NF && !s[$0]++'); rec=(${u2[@]+"${u2[@]}"}); fi
  pm_cmd() {  # pm_cmd first(0|1) pkgs... -> PMC array
    case "$PM" in
      apt-get) PMC=(apt-get install -y --no-install-recommends "${@:2}") ;;
      dnf) PMC=(dnf install -y "${@:2}") ;;
      pacman) if [[ "$1" == 1 ]]; then PMC=(pacman -Syu --needed --noconfirm "${@:2}"); else PMC=(pacman -S --needed --noconfirm "${@:2}"); fi ;;
    esac
  }
  local first=1
  if ((${#req[@]})); then pm_cmd 1 "${req[@]}"; cmd_req=("${PMC[@]}"); first=0; fi
  if ((${#rec[@]})); then pm_cmd "$first" "${rec[@]}"; cmd_rec=("${PMC[@]}"); fi
  local p="${pre[*]:+${pre[*]} }" upd=""; [[ "$PM" == apt-get ]] && upd="${p}apt-get update && "
  local shown_req="${cmd_req[*]:+$upd$p${cmd_req[*]}}" shown_rec="${cmd_rec[*]:+$upd$p${cmd_rec[*]}}"
  fix_for() { local x; for x in "${need[@]}"; do [[ "$x" == "$1" ]] && { printf '%s' "$shown_req"; return; }; done; printf '%s' "$shown_rec"; }
  if [[ "$SUDO" == none ]]; then
    say "  Installing these needs administrator rights and sudo is not available. As root, run:"
    [[ -n "$shown_req" ]] && say "    $shown_req"; [[ -n "$shown_rec" ]] && say "    $shown_rec"
    for t in "${need[@]}" "${opt[@]}"; do MISSING+=("${t//certs/ca-certificates}: as root, $(fix_for "$t")"); done
    return 0
  fi
  say "  will run:"; [[ -n "$shown_req" ]] && say "    $shown_req"; [[ -n "$shown_rec" ]] && say "    $shown_rec"
  [[ "$PM" == pacman ]] && say "  (pacman -Syu also brings the rest of the system up to date, as Arch requires)"
  if ! ask "  Install them now${pre[*]:+ (sudo will ask for your password)}?" y; then
    for t in "${need[@]}" "${opt[@]}"; do MISSING+=("${t//certs/ca-certificates}: $(fix_for "$t")"); done
    return 0
  fi
  if ((DRY)); then
    [[ -n "$shown_req" ]] && say "  would run: $shown_req"; [[ -n "$shown_rec" ]] && say "  would run: $shown_rec"
    return 0
  fi
  local ok=1
  if [[ "$PM" == apt-get ]]; then ${pre[@]+"${pre[@]}"} apt-get update -q || ok=0; fi
  ((${#cmd_req[@]})) && { ${pre[@]+"${pre[@]}"} "${cmd_req[@]}" || ok=0; }
  ((${#cmd_rec[@]})) && { ${pre[@]+"${pre[@]}"} "${cmd_rec[@]}" || ok=0; }
  hash -r
  for t in ${need[@]+"${need[@]}"} ${opt[@]+"${opt[@]}"}; do
    [[ "$t" == certs ]] && continue
    if have "$t"; then INSTALLED+=("$t"); else MISSING+=("$t: $(fix_for "$t")"); fi
  done
  ((ok)) || say "  the package manager reported an error (see above)"
}

# ------------------------------------------------------------------ 1 (macOS). tools into the toolkit's own folder
# No Xcode tools, no Homebrew, no sudo: bash, curl and tar ship with macOS; a real python3 >= 3.8 is used if there is one,
# else a pinned standalone Python goes into $KIT/.tools/python; jq likewise (macOS 15 has /usr/bin/jq). Every download
# is checked against lib/install/tools.lock. SEEDLING_TOOLS_PLATFORM / SEEDLING_IGNORE_SYSTEM_PYTHON are for tests.
tools_platform() {
  if [[ -n "${SEEDLING_TOOLS_PLATFORM:-}" ]]; then printf '%s' "$SEEDLING_TOOLS_PLATFORM"; return; fi
  case "$ARCH" in arm64|aarch64) printf 'darwin-arm64' ;; x86_64) printf 'darwin-x64' ;; *) return 1 ;; esac
}
py_ok() { [[ -x "$1" ]] && "$1" -c 'import sys, ctypes, fcntl, json, sqlite3; sys.exit(sys.version_info < (3, 8))' >/dev/null 2>&1; }
# py_stable: a Python the background service can rely on: not a virtual or conda environment (those come and go with
# projects such as an Unsloth install), and built for this Mac's chip (not an Intel build under Rosetta)
py_stable() {
  WANT_ARCH="$ARCH" "$1" -c 'import os, platform, sys
env = sys.prefix != getattr(sys, "base_prefix", sys.prefix) or "/envs/" in sys.prefix or os.path.isdir(os.path.join(sys.prefix, "conda-meta")) and "/envs/" in sys.executable
sys.exit(1 if env or platform.machine() != os.environ["WANT_ARCH"] else 0)' >/dev/null 2>&1
}
find_python() {  # echo the first stable real python3 >= 3.8 (never runs a developer-tools placeholder)
  local c cands=()
  [[ -n "${SEEDLING_IGNORE_SYSTEM_PYTHON:-}" ]] && return 1
  cands+=(/Library/Frameworks/Python.framework/Versions/Current/bin/python3 /opt/homebrew/bin/python3 /usr/local/bin/python3)
  for c in "$HOME"/.local/share/uv/python/cpython-3*/bin/python3; do [[ -x "$c" ]] && cands+=("$c"); done
  cands+=("$HOME/miniforge3/bin/python3" "$HOME/miniconda3/bin/python3" "$HOME/anaconda3/bin/python3")
  have_real python3 && cands+=("$(command -v python3)")
  for c in python3.13 python3.12 python3.11 python3.10 python3.9; do have "$c" && cands+=("$(command -v "$c")"); done
  if /usr/bin/xcode-select -p >/dev/null 2>&1; then cands+=(/usr/bin/python3); fi
  for c in "${cands[@]}"; do
    [[ "$c" == "$TOOLS_DIR/"* || "$c" == */shims/* ]] && continue
    case "$c" in /usr/bin/python3) /usr/bin/xcode-select -p >/dev/null 2>&1 || continue ;; esac
    if py_ok "$c" && py_stable "$c"; then printf '%s' "$c"; return 0; fi
  done
  return 1
}
lock_line() {  # lock_line tool platform -> "sha256 url"
  local a b c d
  while read -r a b c d; do
    [[ "$a" == "$1" && "$b" == "$2" ]] && { printf '%s %s\n' "$c" "$d"; return 0; }
  done < "${SEEDLING_TOOLS_LOCK:-$KIT/lib/install/tools.lock}"
}
lock_version() {  # lock_version tool -> its pinned version
  local a b c d
  while read -r a b c d; do [[ "$a" == version && "$b" == "$1" ]] && { printf '%s' "$c"; return 0; }; done \
    < "${SEEDLING_TOOLS_LOCK:-$KIT/lib/install/tools.lock}"
}
fetch_checked() {  # fetch_checked url sha256 out: download, refuse unless the sha256 matches
  local url="$1" want="$2" out="$3" got
  curl -fL --retry 3 --progress-bar -o "$out" "$url" || { say "  download failed: $url"; return 1; }
  got="$(sha256_of "$out")"
  if [[ "$got" != "$want" ]]; then rm -f "$out"; say "  REFUSED: $url does not match its pinned sha256 (nothing installed)"; return 1; fi
  say "  sha256 matches the pinned value"
}
fetch_python() {
  local plat line sha url tmp ver
  plat="$(tools_platform)" || { MISSING+=("python3: no standalone build for $ARCH"); return 1; }
  line="$(lock_line python "$plat")"; sha="${line%% *}"; url="${line#* }"
  [[ -n "$line" ]] || { MISSING+=("python3: $plat not in tools.lock"); return 1; }
  ver="$(lock_version python)"
  if ((PINNED_PY)); then say "  --pinned-python: the toolkit's own Python instead of the one it linked"
  else say "  no Python 3.8+ found (the /usr/bin/python3 on a Mac without developer tools is only an installer prompt)"; fi
  say "  will download Python $ver (about 25 MB; 80 MB unpacked) into $TOOLS_DIR/python, checked against its pinned sha256"
  if ! ask "  Download it?" y; then
    if ((PINNED_PY)) && [[ -x "$TOOLS_DIR/bin/python3" ]]; then NOTES+=("kept your Python ($("$TOOLS_DIR/bin/python3" -V 2>&1)); --pinned-python again switches when you say yes"); return 1; fi
    MISSING+=("python3 3.8+: run ./install.sh again and say yes to the Python download"); return 1; fi
  if ((DRY)); then say "  would download $url and unpack it to $TOOLS_DIR/python"; return 0; fi
  tmp="$(mktemp -d "${TMPDIR:-/tmp}/seedling-python.XXXXXX")" || return 1
  if ! fetch_checked "$url" "$sha" "$tmp/py.tgz"; then rm -rf "$tmp"; MISSING+=("python3: download failed; run ./install.sh again"); return 1; fi
  mkdir -p "$tmp/x" "$TOOLS_DIR/bin"
  if ! tar -xzf "$tmp/py.tgz" -C "$tmp/x" || ! py_ok "$tmp/x/python/bin/python3"; then
    rm -rf "$tmp"; MISSING+=("python3: the downloaded Python does not run here"); return 1
  fi
  rm -rf "$TOOLS_DIR/python.old"; [[ -d "$TOOLS_DIR/python" ]] && mv "$TOOLS_DIR/python" "$TOOLS_DIR/python.old"
  mv "$tmp/x/python" "$TOOLS_DIR/python" && rm -rf "$tmp" "$TOOLS_DIR/python.old"
  ln -sfn ../python/bin/python3 "$TOOLS_DIR/bin/python3"
  INSTALLED+=("Python $ver (in the toolkit)")
}
fetch_jq() {
  local plat line sha url tmp
  plat="$(tools_platform)" || { MISSING+=("jq: no build for $ARCH"); return 1; }
  line="$(lock_line jq "$plat")"; sha="${line%% *}"; url="${line#* }"
  [[ -n "$line" ]] || { MISSING+=("jq: $plat not in tools.lock"); return 1; }
  say "  jq is not installed: will download jq (about 1 MB) into $TOOLS_DIR/bin, checked against its pinned sha256"
  if ! ask "  Download it?" y; then MISSING+=("jq: run ./install.sh again and say yes to the jq download"); return 1; fi
  if ((DRY)); then say "  would download $url to $TOOLS_DIR/bin/jq"; return 0; fi
  tmp="$(mktemp -d "${TMPDIR:-/tmp}/seedling-jq.XXXXXX")" || return 1
  if ! fetch_checked "$url" "$sha" "$tmp/jq"; then rm -rf "$tmp"; MISSING+=("jq: download failed; run ./install.sh again"); return 1; fi
  mkdir -p "$TOOLS_DIR/bin"; chmod 755 "$tmp/jq"
  if ! "$tmp/jq" --version >/dev/null 2>&1; then rm -rf "$tmp"; MISSING+=("jq: the downloaded jq does not run here"); return 1; fi
  mv -f "$tmp/jq" "$TOOLS_DIR/bin/jq"; rm -rf "$tmp"
  INSTALLED+=("jq (in the toolkit)")
}
mac_tools() {
  head1 "1. Tools (macOS: nothing from Apple's developer tools or Homebrew is needed)"
  TOOLS_DIR="$KIT/.tools"
  say "  bash, curl, tar: part of macOS"; PRESENT+=(bash curl tar)
  # A browser marks a downloaded toolkit "from the internet" (com.apple.quarantine). The toolkit holds only scripts,
  # run through bash and python3, and the launchd agent starts bin/organism; clear the mark on the toolkit folder only
  # so that macOS never stops a script the service starts. Nothing outside the toolkit is touched.
  if xattr -p com.apple.quarantine "$KIT/install.sh" >/dev/null 2>&1 || xattr -p com.apple.quarantine "$KIT/bin/organism" >/dev/null 2>&1; then
    if ((DRY)); then say "  would clear the download mark (com.apple.quarantine) on $KIT"
    elif xattr -drs com.apple.quarantine "$KIT" 2>/dev/null; then say "  cleared the download mark (com.apple.quarantine) on the toolkit folder $KIT (only there)"
    else say "  could not clear the download mark on $KIT (xattr -drs com.apple.quarantine $KIT does it by hand)"; fi
  fi
  local py=""
  if ((PINNED_PY)) && [[ "$(readlink "$TOOLS_DIR/bin/python3" 2>/dev/null)" != ../python/bin/python3 ]]; then
    fetch_python || say "  python3: kept $(readlink "$TOOLS_DIR/bin/python3" 2>/dev/null || echo none)"
    py_ok "$TOOLS_DIR/bin/python3" && PRESENT+=(python3)
  elif py_ok "$TOOLS_DIR/bin/python3" && [[ -z "${SEEDLING_IGNORE_SYSTEM_PYTHON:-}" || -d "$TOOLS_DIR/python" ]]; then
    local pl; pl="$(readlink "$TOOLS_DIR/bin/python3" 2>/dev/null)"
    say "  python3: ${pl:-$TOOLS_DIR/bin/python3} ($("$TOOLS_DIR/bin/python3" -V 2>&1)$([[ "$pl" == ../python/bin/python3 ]] && echo ", the toolkit's pinned one" || echo "; yours, linked; --pinned-python switches to the toolkit's own"))"; PRESENT+=(python3)
  elif py="$(find_python)"; then
    say "  python3: using $py ($("$py" -V 2>&1)); the toolkit links it as $TOOLS_DIR/bin/python3"
    if ((DRY)); then say "  would link $TOOLS_DIR/bin/python3 -> $py"
    else mkdir -p "$TOOLS_DIR/bin"; ln -sfn "$py" "$TOOLS_DIR/bin/python3"; fi
    PRESENT+=(python3)
  else
    fetch_python
  fi
  if [[ -x "$TOOLS_DIR/bin/jq" ]] && "$TOOLS_DIR/bin/jq" --version >/dev/null 2>&1; then say "  jq: in the toolkit"; PRESENT+=(jq)
  elif have_real jq && [[ -z "${SEEDLING_IGNORE_SYSTEM_JQ:-}" ]]; then say "  jq: $(command -v jq)"; PRESENT+=(jq)
  else fetch_jq; fi
  [[ -d "$TOOLS_DIR/bin" ]] && export PATH="$TOOLS_DIR/bin:$PATH"
  hash -r
  say "  not needed on macOS: flock, setsid (the toolkit does their job in Python), cron (launchd restarts the turtle)"
  have gpg || NOTES+=("gpg is not installed: backups are not encrypted (optional)")
  return 0
}

# macOS keeps apps and launchd agents out of Desktop, Documents, Downloads and iCloud Drive unless they are granted
# access in System Settings; the turtle's background service could not read a toolkit or organism kept there.
mac_protected() {
  # both the home folder as written and as resolved (a home reached through a symlink, e.g. /var -> /private/var)
  local h hp; hp="$(cd "$HOME" 2>/dev/null && pwd -P)"
  for h in "$HOME" ${hp:+"$hp"}; do
    case "$1/" in "$h/Desktop/"*|"$h/Documents/"*|"$h/Downloads/"*|"$h/Library/Mobile Documents/"*) return 0 ;; esac
  done
  return 1
}
mac_move_kit() {
  ((IS_MAC)) && mac_protected "$KIT" || return 0
  local dest="$HOME/seedling"
  say ""
  say "The toolkit is in $(dirname "$KIT"). macOS does not let background services read that folder, so the turtle"
  say "could not run there as a service. The usual place is $dest."
  local old=""
  if [[ -e "$dest" ]]; then
    # an earlier toolkit there (the usual case when you download a newer one): replace it, keeping the old one aside
    local inner=""
    [[ -d "$dest" && ! -L "$dest" ]] && inner="$(find "$dest" -maxdepth 7 -path '*/.organism/organism.json' 2>/dev/null | head -1)"
    if [[ -n "$inner" ]]; then
      inner="${inner%/.organism/organism.json}"
      say "  $dest holds an earlier copy of the toolkit with an organism inside it ($inner)."
      say "  Move that organism out of $dest first (for example: mv $inner ~/), then run this install.sh again."
      NOTES+=("organism inside the old toolkit folder ($inner): move it out of $dest, then ./install.sh again")
      return 0
    elif [[ ! -L "$dest" && -f "$dest/install.sh" && -x "$dest/bin/organism" && -d "$dest/core/turtle" ]]; then
      old="$dest.previous-$(date -u +%Y%m%dT%H%M%SZ)"
      say "  $dest holds an earlier copy of the toolkit. This copy replaces it there; the earlier one is kept as $old."
      say "  No organism is inside it; yours are not touched. Anything else you keep in $dest moves with it to $old."
    else
      say "  $dest already exists and is not a copy of this toolkit: move this folder somewhere outside Desktop, Documents and Downloads, then run install.sh from there."
      NOTES+=("the toolkit is in $(dirname "$KIT"): the background service cannot use it there (move it, then ./install.sh again)")
      return 0
    fi
  fi
  local q="Move the toolkit to $dest and continue from there?"; [[ -n "$old" ]] && q="Replace it and continue from $dest?"
  if ask "  $q" y; then
    if ((DRY)); then say "  would ${old:+move $dest to $old, then }move $KIT to $dest"; return 0; fi
    if [[ -n "$old" ]]; then
      mv "$dest" "$old" || { say "  could not move $dest aside; continuing here"; return 0; }
      # the Python and jq it downloaded are the same pinned files: keep them instead of downloading again
      if [[ -d "$old/.tools" && ! -e "$KIT/.tools" ]] && cmp -s "$old/lib/install/tools.lock" "$KIT/lib/install/tools.lock"; then
        mv "$old/.tools" "$KIT/.tools" 2>/dev/null || true
      fi
    fi
    if ! mv "$KIT" "$dest"; then
      if [[ -n "$old" ]]; then
        [[ -d "$KIT/.tools" && ! -e "$old/.tools" ]] && mv "$KIT/.tools" "$old/.tools" 2>/dev/null
        mv "$old" "$dest" 2>/dev/null
      fi
      say "  could not move it; continuing here"; return 0
    fi
    say "  moved; continuing from $dest/install.sh"
    [[ -n "$old" ]] && export SEEDLING_REPLACED_KIT="$old"
    exec bash "$dest/install.sh" ${ARGS[@]+"${ARGS[@]}"}
  fi
  NOTES+=("the toolkit is in $(dirname "$KIT"): the background service cannot use it there (move it, then ./install.sh again)")
}

# git is optional: nothing in the turtle needs it. It keeps your organism's history and applies patch bundles that
# carry .patch files. Offered once, default no; a no (or --no-git) is remembered and never asked again.
GIT_DECLINED="${XDG_DATA_HOME:-$HOME/.local/share}/seedling/git-declined"
git_offer() {
  if have_real git; then PRESENT+=(git); return 0; fi
  local why="nothing needs it; with it your organism keeps a history of its changes and can apply patch files"
  if ((NO_GIT)) || [[ -f "$GIT_DECLINED" ]]; then
    say "  git: not installed (your choice; $why). To be asked again: rm $GIT_DECLINED"
    if ((NO_GIT)) && ! ((DRY)) && [[ ! -f "$GIT_DECLINED" ]]; then mkdir -p "$(dirname "$GIT_DECLINED")" && : > "$GIT_DECLINED"; fi
    return 0
  fi
  say "  git: not installed. Optional: $why."
  local cmd=""
  case "$PM" in apt-get) cmd="apt-get install -y --no-install-recommends git" ;; dnf) cmd="dnf install -y git" ;; pacman) cmd="pacman -S --needed --noconfirm git" ;; esac
  if [[ -z "$cmd" || "$SUDO" == none ]]; then NOTES+=("git is not installed; that is fine (optional: organism history, patch files)"); return 0; fi   # macOS: no package manager here, never the developer-tools dialog
  local pre=(); [[ -n "$SUDO" ]] && pre=(sudo)
  if ask "  Install git (optional)?" n; then
    if ((DRY)); then say "  would run: ${pre[*]:+${pre[*]} }$cmd"; return 0; fi
    [[ "$PM" == apt-get ]] && ${pre[@]+"${pre[@]}"} apt-get update -q
    # shellcheck disable=SC2086
    ${pre[@]+"${pre[@]}"} $cmd; hash -r
    if have_real git; then INSTALLED+=(git); else NOTES+=("git did not install; that is fine (optional)"); fi
  else
    if tty_ok && ! ((YES)) && ! ((DRY)); then mkdir -p "$(dirname "$GIT_DECLINED")" && : > "$GIT_DECLINED"; say "  not installing git; you will not be asked again (to be asked again: rm $GIT_DECLINED)"; fi
    NOTES+=("git is not installed; that is fine (optional: organism history, patch files)")
  fi
}

# ------------------------------------------------------------------ bootstrap (curl | bash, no toolkit here yet)
# Where the toolkit download comes from when git is not installed: SEEDLING_TARBALL_URL, else the repository's
# archive of SEEDLING_REF (default: its main branch).
tarball_url() {
  if [[ -n "${SEEDLING_TARBALL_URL:-}" ]]; then printf '%s' "$SEEDLING_TARBALL_URL"; return; fi
  [[ "$REPO_URL" == https://github.com/* ]] || return 1
  printf '%s/archive/%s.tar.gz' "${REPO_URL%.git}" "${REPO_REF:-HEAD}"
}
# fetch_tarball DEST: download, unpack into a temporary directory beside DEST, check it is the toolkit, move it to DEST
fetch_tarball() {
  local dest="$1" url tmp top
  url="$(tarball_url)" || { say "  no download address for $REPO_URL; set SEEDLING_TARBALL_URL, or install git"; return 1; }
  if ((DRY)); then say "  would download $url and unpack it to $dest"; return 0; fi
  tmp="$(mktemp -d "$(dirname "$dest")/.seedling-download.XXXXXX")" || return 1
  trap 'rm -rf "$tmp"' EXIT; trap 'rm -rf "$tmp"; exit 130' INT TERM    # an interrupted download leaves nothing
  say "  downloading $url"
  if ! curl -fsSL --retry 2 -o "$tmp/kit.tar.gz" "$url"; then say "  download failed"; rm -rf "$tmp"; trap - EXIT INT TERM; return 1; fi
  mkdir "$tmp/x"
  if ! tar -xzf "$tmp/kit.tar.gz" -C "$tmp/x" --no-same-owner; then say "  the download is not a readable .tar.gz"; rm -rf "$tmp"; trap - EXIT INT TERM; return 1; fi
  top="$tmp/x"; [[ -f "$top/bin/organism" ]] || top="$(find "$tmp/x" -mindepth 2 -maxdepth 3 -path '*/bin/organism' -type f -print -quit)"
  top="${top%/bin/organism}"
  if [[ -z "$top" || ! -f "$top/bin/organism" || ! -f "$top/install.sh" ]]; then say "  the download does not contain the toolkit"; rm -rf "$tmp"; trap - EXIT INT TERM; return 1; fi
  mv "$top" "$dest" || { rm -rf "$tmp"; trap - EXIT INT TERM; return 1; }
  rm -rf "$tmp"; trap - EXIT INT TERM
}
bootstrap() {
  say "Coherent Turtle installer (no toolkit here yet)"
  root_guard
  detect_os
  if ((!IS_MAC)) && { ! have curl || ! have tar; }; then
    REQUIRED=(curl tar); OPTIONAL=(); system_tools
    have curl && have tar || { say "curl and tar are needed to get the toolkit; install them and run this again."; exit 1; }
  fi
  head1 "Get the toolkit"
  if [[ -f "$KIT_DIR/bin/organism" && -d "$KIT_DIR/.git" ]] && have_real git; then
    say "  toolkit already at $KIT_DIR"
    if ask "  Update it (git pull --ff-only)?" y; then run git -C "$KIT_DIR" pull --ff-only || say "  update failed; using it as it is"; fi
  elif [[ -f "$KIT_DIR/bin/organism" ]]; then
    say "  toolkit already at $KIT_DIR (to update it: download a new copy, or run this with --kit-dir to put it elsewhere)"
  elif [[ -e "$KIT_DIR" ]]; then
    say "  $KIT_DIR exists and is not the toolkit; choose another place with --kit-dir DIR"; exit 1
  else
    if [[ "$REPO_URL" == @@* && -z "${SEEDLING_TARBALL_URL:-}" ]]; then
      say "  no repository address in this copy of the installer; set SEEDLING_REPO_URL (or SEEDLING_TARBALL_URL)"; exit 1
    fi
    if have_real git && [[ "$REPO_URL" != @@* ]]; then
      say "  will clone $REPO_URL to $KIT_DIR"
      ask "  Clone it now?" y || exit 1
      run git clone ${REPO_REF:+--branch "$REPO_REF"} "$REPO_URL" "$KIT_DIR" || exit 1
    else
      if have_real git; then say "  downloading the toolkit as a .tar.gz"
      else say "  git is not installed, so the toolkit is downloaded as a .tar.gz instead (git is not needed)"; fi
      say "  will download it to $KIT_DIR"
      ask "  Download it now?" y || exit 1
      mkdir -p "$(dirname "$KIT_DIR")" 2>/dev/null
      fetch_tarball "$KIT_DIR" || exit 1
    fi
  fi
  if ((DRY)) && [[ ! -f "$KIT_DIR/install.sh" ]]; then say "(dry run: the rest of the plan is shown once the toolkit is here)"; exit 0; fi
  exec bash "$KIT_DIR/install.sh" ${ARGS[@]+"${ARGS[@]}"}
}

# ------------------------------------------------------------------ 2. OpenCode
oc_platform() {
  local p
  if ((IS_MAC)); then
    case "$ARCH" in
      arm64) p=darwin-arm64 ;;
      x86_64) p=darwin-x64; sysctl -n machdep.cpu.leaf7_features 2>/dev/null | grep -qw AVX2 || p=darwin-x64-baseline ;;
      *) return 1 ;;
    esac
    printf '%s' "$p"; return 0
  fi
  case "$ARCH" in
    x86_64|amd64) p=linux-x64; grep -qw avx2 /proc/cpuinfo 2>/dev/null || p=linux-x64-baseline ;;
    aarch64|arm64) p=linux-arm64 ;;
    *) return 1 ;;
  esac
  if ldd --version 2>&1 | grep -qi musl || ls /lib/ld-musl-* >/dev/null 2>&1; then p="$p-musl"; fi
  printf '%s' "$p"
}
opencode_step() {
  head1 "2. OpenCode (runs your local model)"
  local lock="${SEEDLING_OPENCODE_LOCK:-$KIT/lib/install/opencode.lock}" ver plat sri url
  ver="$(awk '$1=="version"{print $2}' "$lock")"
  if ! plat="$(oc_platform)"; then
    MISSING+=("OpenCode: no build for $ARCH; install it from https://opencode.ai and set OPENCODE_BIN in your organism's .env")
    say "  no OpenCode build for $ARCH"; return 0
  fi
  read -r _ sri url < <(awk -v p="$plat" '$1==p' "$lock")
  [[ -n "${sri:-}" ]] || { MISSING+=("OpenCode: $plat not in $lock"); return 0; }
  OC_BIN="$OPENCODE_HOME/$ver/$plat/opencode"
  if [[ -x "$OC_BIN" && -f "$OC_BIN.sha256" ]] && [[ "$(sha256_of "$OC_BIN" 2>/dev/null)" == "$(awk '{print $1}' "$OC_BIN.sha256" 2>/dev/null)" ]] \
     && [[ "$("$OC_BIN" --version 2>/dev/null | tr -d '[:space:]')" == "$ver" ]]; then
    say "  OpenCode $ver present ($OC_BIN)"; PRESENT+=("OpenCode $ver")
  else
    [[ -e "$OC_BIN" ]] && say "  OpenCode $ver at $OC_BIN is damaged or incomplete: it will be installed again"
    say "  will download $url"
    say "  (about 80 MB; 200 MB unpacked) to $OPENCODE_HOME/$ver/, and check its sha512 before using it"
    if ! ask "  Install OpenCode $ver?" y; then MISSING+=("OpenCode $ver: re-run ./install.sh"); OC_BIN=""; return 0; fi
    if ((DRY)); then say "  would download, check sha512, unpack bin/opencode to $OC_BIN"; else
      have curl && have tar || { MISSING+=("OpenCode: needs curl and tar first"); OC_BIN=""; return 0; }
      local tmp; tmp="$(mktemp -d)"
      if ! curl -fL --retry 3 --progress-bar -o "$tmp/oc.tgz" "${SEEDLING_OPENCODE_URL:-$url}"; then
        rm -rf "$tmp"; MISSING+=("OpenCode: download failed (network?); re-run ./install.sh"); OC_BIN=""; return 0
      fi
      local got; got="sha512-$(python3 -c 'import base64,hashlib,sys; h=hashlib.sha512(open(sys.argv[1],"rb").read()); print(base64.b64encode(h.digest()).decode())' "$tmp/oc.tgz")"
      if [[ "$got" != "$sri" ]]; then
        rm -rf "$tmp"; say "  REFUSED: the download does not match the pinned sha512 (nothing installed)"
        MISSING+=("OpenCode: download did not match its checksum; try again later"); OC_BIN=""; return 0
      fi
      say "  sha512 matches the pinned value"
      tar -xzf "$tmp/oc.tgz" -C "$tmp" package/bin/opencode || { rm -rf "$tmp"; MISSING+=("OpenCode: unpack failed"); OC_BIN=""; return 0; }
      mkdir -p "$(dirname "$OC_BIN")"
      install -m 755 "$tmp/package/bin/opencode" "$OC_BIN.new" && mv -f "$OC_BIN.new" "$OC_BIN"
      printf '%s  opencode\n' "$(sha256_of "$OC_BIN")" > "$OC_BIN.sha256"
      rm -rf "$tmp"
      local v; v="$("$OC_BIN" --version 2>/dev/null | tr -d '[:space:]')"
      if [[ "$v" != "$ver" ]] && ((IS_MAC)); then   # macOS: the darwin builds carry a Developer ID signature; say why if not
        say "  OpenCode did not start; its signature check says: $(codesign --verify "$OC_BIN" 2>&1 | head -1)"
      fi
      if [[ "$v" != "$ver" ]]; then MISSING+=("OpenCode: installed but does not run here (got '$v')"); OC_BIN=""; return 0; fi
      INSTALLED+=("OpenCode $ver")
    fi
  fi
  # OpenCode's plugin packages, pinned (lib/install/opencode_deps.py): put next to the binary, copied into OpenCode's
  # config folder before a session, so OpenCode never fetches them from npm itself (about 10 MB download, 64 MB unpacked)
  local seed="$(dirname "$OC_BIN")/config-seed"
  if [[ -f "$seed/MANIFEST.sha256" && -d "$seed/node_modules" ]]; then
    say "  OpenCode's plugin packages present ($seed)"
  elif ((DRY)); then say "  would download OpenCode's plugin packages (sha512 each) to $seed"
  elif python3 -B "$KIT/lib/install/opencode_deps.py" fetch --platform "$plat" --dest "$seed" --cache "$(dirname "$OC_BIN")/.npm-cache" --opencode-lock "$lock"; then
    rm -rf "$(dirname "$OC_BIN")/.npm-cache"; INSTALLED+=("OpenCode plugin packages $ver")
  else
    MISSING+=("OpenCode's plugin packages: download failed; re-run ./install.sh (until then OpenCode fetches them itself)")
  fi
  # the command name: ~/.local/bin/opencode -> the pinned copy, unless you have your own there
  local link="$LOCAL_BIN/opencode"
  if [[ -L "$link" && "$(readlink "$link")" == "$OPENCODE_HOME/"* ]] || [[ ! -e "$link" && ! -L "$link" ]]; then
    if [[ "$(readlink "$link" 2>/dev/null)" != "$OC_BIN" ]]; then
      if ((DRY)); then say "  would link $link -> $OC_BIN"; else mkdir -p "$LOCAL_BIN"; ln -sfn "$OC_BIN" "$link"; say "  linked $link"; fi
    fi
  else
    say "  $link is your own OpenCode; left as it is. Organisms set up here use the pinned copy (OPENCODE_BIN)."
  fi
  return 0
}

# ------------------------------------------------------------------ 3. PATH
path_step() {
  head1 "3. The organism command on your PATH"
  local line="export PATH=\"$KIT/bin:\$HOME/.local/bin:\$PATH\""
  # macOS: the toolkit's own python3/jq come first, so nothing you start by hand meets Apple's /usr/bin/python3 prompt
  ((IS_MAC)) && line="export PATH=\"$KIT/.tools/bin:$KIT/bin:\$HOME/.local/bin:\$PATH\""
  export PATH="$KIT/bin:$LOCAL_BIN:$PATH"
  RC_LINE="$line"
  if ((NO_RC)); then say "  add this to your shell's startup file: $line"; NOTES+=("PATH: add to your shell rc: $line"); return 0; fi
  local rc
  case "$(basename "${SHELL:-bash}")" in
    zsh) rc="$HOME/.zshrc" ;;
    bash) rc="$HOME/.bashrc"; ((IS_MAC)) && rc="$HOME/.bash_profile" ;;   # macOS Terminal starts login shells
    fish) say "  fish: run once: fish_add_path $KIT/bin $LOCAL_BIN"; NOTES+=("PATH (fish): fish_add_path $KIT/bin $LOCAL_BIN"); RC_LINE="fish_add_path $KIT/bin $LOCAL_BIN"; return 0 ;;
    *) rc="$HOME/.profile" ;;
  esac
  local begin="# >>> seedling (added by install.sh; run it again to repair) >>>" end="# <<< seedling <<<"
  local want; want="$(printf '%s\n%s\n%s' "$begin" "$line" "$end")"
  if [[ -f "$rc" ]] && awk -v b="$begin" -v e="$end" '$0==b{f=1} f{print} $0==e{f=0}' "$rc" | cmp -s - <(printf '%s\n' "$want"); then
    say "  already in $rc"; PRESENT+=("PATH in $rc"); RC_CHANGED="$rc"; return 0
  fi
  local nb ne
  nb="$(grep -cxF "$begin" "$rc" 2>/dev/null)"; ne="$(grep -cxF "$end" "$rc" 2>/dev/null)"
  local order_ok=1
  [[ -f "$rc" ]] && ! awk -v b="$begin" -v e="$end" '$0==b{if(open)bad=1; open=1} $0==e{if(!open)bad=1; open=0} END{exit (bad||open)}' "$rc" && order_ok=0
  if [[ -f "$rc" ]] && { [[ "${nb:-0}" != "${ne:-0}" ]] || ((${nb:-0} > 1)) || ! ((order_ok)); }; then
    say "  $rc has a damaged seedling block (start and end lines do not pair up): not touching it."
    MISSING+=("PATH: fix the lines between '$begin' and '$end' in $rc by hand, keeping only: $line")
    return 0
  fi
  say "  will add to $rc:"; say "    $line"
  ask "  Change $rc?" y || { NOTES+=("PATH: add to $rc: $line"); return 0; }
  ((DRY)) && { say "  would update $rc"; return 0; }
  local tmp; tmp="$(mktemp)"
  [[ -f "$rc" ]] && awk -v b="$begin" -v e="$end" '$0==b{skip=1; next} skip&&$0==e{skip=0; next} !skip' "$rc" > "$tmp"
  printf '%s\n' "$want" >> "$tmp"
  if [[ -f "$rc" ]]; then cp -p "$rc" "$rc.seedling-backup" 2>/dev/null; fi
  if cat "$tmp" > "$rc" 2>/dev/null; then INSTALLED+=("PATH in $rc"); RC_CHANGED="$rc"
  else say "  could not write $rc"; MISSING+=("PATH: could not write $rc; add this line yourself: $line"); fi
  rm -f "$tmp"
}

# ------------------------------------------------------------------ 4. local model server
EP_NAME="" EP_BASE="" EP_TOOLS="" EP_KIND="" KEY_AUTO=0
# The organism this run will use, when it already exists (to reuse the key it holds for a server).
org_guess() {
  local o="$ORG"
  [[ -z "$o" ]] && ! ((NO_ORG)) && is_org "$(pwd)" && o="$(pwd)"
  [[ -n "$o" ]] || return 1
  o="${o/#\~/$HOME}"; [[ "$o" == /* ]] || o="$(pwd)/$o"
  is_org "$o" && printf '%s' "$o"
}
# The key travels only in SEEDLING_MODEL_KEY in the environment of these python3 calls: never on a command line,
# never printed. local_model.py sends it only to the server named with --url.
key_valid() {
  SEEDLING_MODEL_KEY="$1" python3 -B -c 'import os, sys; sys.path.insert(0, sys.argv[1]); import model_probe
sys.exit(not model_probe.key_ok(os.environ["SEEDLING_MODEL_KEY"]))' "$KIT/lib"
}
key_try() {  # key_try BASE: prints the server's scan entry and returns 0 when it accepts $EP_KEY
  local r; r="$(SEEDLING_MODEL_KEY="$EP_KEY" python3 -B "$KIT/lib/install/local_model.py" scan --url "$1" 2>/dev/null)" || r="[]"
  r="$(jq -c --arg b "$1" '[.[] | select(.base_url == $b)][0] // empty' <<<"$r" 2>/dev/null)"
  [[ -n "$r" && "$(jq -r .needs_key <<<"$r")" == false ]] || return 1
  printf '%s' "$r"
}
KEY_FIX="put the key in an exported variable (for example: read -rs MODEL_KEY && export MODEL_KEY) and add --api-key-env MODEL_KEY, or run ./install.sh in a terminal: it asks"
# model_key BASE: get the server's key (the organism's .env, --api-key-env, or typed hidden) and check the server takes
# it. Sets EP_KEY, EP_KEY_ENV (empty = name chosen later), KEYED_S (the server's entry seen with the key).
model_key() {
  local base="$1" org k r tries=0
  EP_KEY="" EP_KEY_ENV="" KEYED_S=""
  if org="$(org_guess)"; then
    k="$(python3 -B "$KIT/lib/install/local_model.py" keyfor "$org" "$base" 2>/dev/null)"
    if [[ -n "$k" ]]; then
      EP_KEY="$(python3 -B "$KIT/lib/install/local_model.py" getenv "$org" "$k" 2>/dev/null)"
      if r="$(key_try "$base")"; then EP_KEY_ENV="$k"; KEYED_S="$r"; say "  using the key already in $org/.env ($k)"; return 0; fi
      say "  the model server refused the key in $org/.env ($k)"; EP_KEY=""
      if ((KEY_AUTO)) && [[ -n "$API_KEY_ENV" ]]; then     # found by looking: the exported key needs a yes too
        if ((YES)) || ! tty_ok || ! ask "  Send the key in \$$API_KEY_ENV to $base (found by looking; make sure it is your model server)?" n; then
          MISSING+=("model server at $base refused the stored key; name it with --endpoint $base to send \$$API_KEY_ENV"); return 1
        fi
      fi
    fi
  fi
  if [[ -n "$API_KEY_ENV" ]]; then
    EP_KEY="${!API_KEY_ENV:-}"
    if [[ -z "$EP_KEY" ]]; then
      say "  --api-key-env $API_KEY_ENV: that variable is empty or not exported"
      MISSING+=("model server at $base wants its key: \$$API_KEY_ENV is empty; $KEY_FIX"); return 1
    fi
    if ! key_valid "$EP_KEY"; then
      EP_KEY=""; say "  the key in \$$API_KEY_ENV cannot be stored in .env as it is (spaces, control characters, or a quote at either end)"
      MISSING+=("model server key in \$$API_KEY_ENV: .env cannot hold it as it is; give the server a key without spaces or quotes"); return 1
    fi
    if r="$(key_try "$base")"; then EP_KEY_ENV="$API_KEY_ENV"; KEYED_S="$r"; say "  the model server accepted the key from \$$API_KEY_ENV"; return 0; fi
    EP_KEY=""; say "  the model server refused the key from \$$API_KEY_ENV"
    MISSING+=("model server at $base refused the key in \$$API_KEY_ENV: check it, then ./install.sh again"); return 1
  fi
  if ((DRY)); then say "  would ask for the server's key (typing hidden; stored only in the organism's .env)"; return 1; fi
  if ! tty_ok; then
    say "  no terminal to type the key on"
    MISSING+=("model server at $base wants its key: $KEY_FIX"); return 1
  fi
  say "  Its key is stored only in your organism's .env (mode 600): not shown, not logged, sent only to this server."
  while ((tries < 3)); do
    tries=$((tries+1))
    printf '  Key for %s (typing is hidden; Enter to skip): ' "$base" >/dev/tty
    IFS= read -rs EP_KEY </dev/tty || EP_KEY=""
    printf '\n' >/dev/tty
    [[ -n "$EP_KEY" ]] || break
    if ! key_valid "$EP_KEY"; then
      EP_KEY=""; say "  that key cannot be stored in .env as it is (spaces, control characters, or a quote at either end)"; continue
    fi
    if r="$(key_try "$base")"; then KEYED_S="$r"; say "  the model server accepted the key"; return 0; fi
    EP_KEY=""; say "  the model server refused that key"
  done
  MISSING+=("model server at $base: no key it accepts was given; when you have it: ./install.sh --org <your organism> (asks again)")
  return 1
}
model_step() {
  head1 "4. Your local model server"
  ((NO_MODEL)) && { say "  skipped (--no-model)"; return 0; }
  local py=(python3 -B "$KIT/lib/install/local_model.py") js n u urlargs=() want="[]" i
  for i in ${EP_URLS[@]+"${!EP_URLS[@]}"}; do   # an address typed without http:// still counts
    u="${EP_URLS[$i]%/}"; [[ "$u" =~ ^https?:// ]] || u="http://$u"; EP_URLS[$i]="$u"
    urlargs+=(--url "$u"); want="$(jq -c --arg u "$u" '. + [$u, $u + "/v1"]' <<<"$want")"
  done
  say "  looking for model servers on this machine${EP_URL:+ and at ${EP_URLS[*]}} ..."
  js="$("${py[@]}" scan ${urlargs[@]+"${urlargs[@]}"} 2>/dev/null)" || js="[]"
  if ((${#EP_URLS[@]})); then   # you named servers: use only those
    js="$(jq -c --argjson w "$want" '[.[] | select(.base_url as $b | $w | index($b))]' <<<"$js")"
  fi
  n="$(jq length <<<"$js")"
  if [[ "$n" == 0 ]]; then
    if [[ -n "$EP_URL" ]]; then say "  nothing answered at $EP_URL (GET .../v1/models)"
    else say "  no model server answered (looked at ports 8080, 11434, 8000, 1234, 30000, ... and other ports listening on 127.0.0.1)"; fi
    if [[ -z "$EP_URL" ]] && tty_ok && ! ((YES)); then
      local u; u="$(prompt "  If yours is running, type its address (e.g. http://127.0.0.1:8080/v1), or press Enter to skip" "")"
      if [[ -n "$u" ]]; then EP_URL="$u"; EP_URLS=("$u"); model_step; return; fi
    fi
    if ((IS_MAC)); then MISSING+=("model server: start yours (LM Studio's server, Ollama, mlx_lm.server, or llama-server --jinja -m model.gguf --port 8080), then run ./install.sh again")
    else MISSING+=("model server: start yours (for example llama-server --jinja -m model.gguf --port 8080), then run ./install.sh again"); fi
    return 0
  fi
  # servers that answer without a key first; a key is only ever sent to a server you named (--endpoint) or picked here
  js="$(jq -c 'sort_by(.needs_key)' <<<"$js")"
  local auto=1; ((${#EP_URLS[@]})) && auto=0
  KEY_AUTO=$auto
  local i=0 pick=0 def=1
  [[ "$(jq -r '.[0].needs_key' <<<"$js")" == true ]] && def=""
  say "  found:"
  while ((i < n)); do
    say "    $((i+1)). $(jq -r ".[$i] | \"\(.kind) at \(.base_url)\" + (if .needs_key then \" (wants an access key)\" else \" — \" + ([.models[].id] | join(\", \")) end)" <<<"$js")"
    i=$((i+1))
  done
  if ((n > 1)); then
    if tty_ok && ! ((YES)); then
      while :; do
        pick="$(prompt "  Which one (number)" "$def")"
        [[ "$pick" =~ ^[0-9]+$ ]] && ((pick >= 1 && pick <= n)) && { pick=$((pick-1)); break; }
        say "  please type a number from 1 to $n"
      done
    else pick=0; fi
  fi
  local s; s="$(jq -c ".[$pick]" <<<"$js")"
  EP_BASE="$(jq -r .base_url <<<"$s")"; EP_KIND="$(jq -r .kind <<<"$s")"
  if [[ "$(jq -r .needs_key <<<"$s")" == true ]]; then
    say "  $EP_BASE wants an access key (the server was started with one)."
    if ((auto)); then
      # found by the scan, not named: it could be any program on that port. A key goes to it only when the organism
      # already keeps a key for exactly this address, when you type the key at its prompt, or when you say yes here.
      local og stored=""
      og="$(org_guess)" && stored="$(python3 -B "$KIT/lib/install/local_model.py" keyfor "$og" "$EP_BASE" 2>/dev/null)"
      if [[ -z "$stored" ]]; then
        if ((YES)) || ! tty_ok; then
          say "  it was found by looking, not named, so no key is sent to it. If it is your model server:"
          say "    ./install.sh --endpoint $EP_BASE --api-key-env MODEL_KEY   (or run ./install.sh in a terminal: it asks)"
          MISSING+=("model server at $EP_BASE wants its key: name it with --endpoint $EP_BASE and $KEY_FIX")
          EP_BASE=""; return 0
        fi
        if [[ -n "$API_KEY_ENV" ]] && ! ask "  Send the key in \$$API_KEY_ENV to $EP_BASE (found by looking; make sure it is your model server)?" n; then
          MISSING+=("model server at $EP_BASE: key not sent; name it with --endpoint $EP_BASE if it is yours")
          EP_BASE=""; return 0
        fi
      fi
    fi
    model_key "$EP_BASE" || { EP_BASE=""; return 0; }
    ((${#EP_KEY} < 8)) && NOTES+=("the model server's key is shorter than 8 characters: logs cannot reliably hide so short a key; a longer one is safer")
    s="$KEYED_S"; EP_KIND="$(jq -r .kind <<<"$s")"
  fi
  local nm; nm="$(jq '.models | length' <<<"$s")"
  if [[ -z "$EP_MODEL" ]]; then
    if ((nm == 0)); then EP_MODEL="$(prompt "  The server lists no models. Model id to use" "")"
    elif ((nm == 1)); then EP_MODEL="$(jq -r '.models[0].id' <<<"$s")"
    elif tty_ok && ! ((YES)); then
      jq -r '.models | to_entries[] | "    \(.key+1). \(.value.id)"' <<<"$s"
      local k
      while :; do
        k="$(prompt "  Which model (number or id)" 1)"
        if [[ "$k" =~ ^[0-9]+$ ]] && ((k >= 1 && k <= nm)); then EP_MODEL="$(jq -r --argjson k "$((k-1))" '.models[$k].id' <<<"$s")"; break; fi
        if jq -e --arg m "$k" 'any(.models[]; .id == $m)' <<<"$s" >/dev/null; then EP_MODEL="$k"; break; fi
        say "  please type a number from 1 to $nm, or one of the ids above"
      done
    else EP_MODEL="$(jq -r '.models[0].id' <<<"$s")"; fi
  fi
  [[ -n "$EP_MODEL" ]] || { MISSING+=("model id: run ./install.sh --model <id>"); EP_BASE=""; return 0; }
  if ((nm > 0)) && ! jq -e --arg m "$EP_MODEL" 'any(.models[]; .id == $m)' <<<"$s" >/dev/null; then
    say "  note: the server does not list a model called '$EP_MODEL' (it lists: $(jq -r '[.models[].id] | join(", ")' <<<"$s"))"
    NOTES+=("model '$EP_MODEL' is not in the server's list; check the id (./install.sh --model <id>)")
  fi
  say "  using $EP_MODEL on $EP_BASE ($EP_KIND)"
  local c note; c="$(jq -r --arg m "$EP_MODEL" '(.models[] | select(.id==$m) | .context) // empty' <<<"$s")"
  note="$(jq -r --arg m "$EP_MODEL" '(.models[] | select(.id==$m) | .context_note) // empty' <<<"$s")"
  [[ -n "$note" ]] && say "  note: $note"
  if [[ -z "$EP_CTX" ]]; then
    if [[ -n "$c" && "$c" != null ]]; then EP_CTX="$c"; say "  context length (from the server): $EP_CTX tokens"
    else
      if tty_ok && ! ((YES)); then
        EP_CTX="$(prompt "  Context length the server gives this model, in tokens (it did not say)" 32768)"
        [[ "$EP_CTX" =~ ^[0-9]+$ ]] || EP_CTX=32768
      else
        EP_CTX=32768
        say "  the server did not say its context length: ASSUMING $EP_CTX tokens. If yours is smaller, run again with --context N"
        NOTES+=("context length $EP_CTX was assumed, not read from the server; set the real one with ./install.sh --context N")
      fi
    fi
  fi
  ((EP_CTX < 16384)) && NOTES+=("context $EP_CTX is small: swarm prompts start near 8k tokens; give the model 32k if it fits (llama-server -c 32768)")
  if ((DRY)); then say "  would check tool calling with one small request"; EP_TOOLS="not checked (dry run)"
  else
    say "  checking that the model can call tools (one small request; can take a minute or two on a CPU) ..."
    local r; r="$(SEEDLING_MODEL_KEY="$EP_KEY" "${py[@]}" toolcheck "$EP_BASE" "$EP_MODEL" "$EP_KIND")"
    if [[ "$(jq -r .ok <<<"$r")" == true ]]; then EP_TOOLS="works"; say "  tool calling works: $(jq -r .detail <<<"$r")"
    else
      EP_TOOLS="NOT working"
      say "  TOOL CALLING DOES NOT WORK: $(jq -r .detail <<<"$r")."
      say "  Swarms need it to read and write files. Fix: $(jq -r .fix <<<"$r"); then run ./install.sh again."
      MISSING+=("tool calling on $EP_MODEL at $EP_BASE: $(jq -r .fix <<<"$r"); then ./install.sh again")
    fi
  fi
  case "$EP_KIND" in llama.cpp) EP_NAME=llamacpp ;; lm-studio) EP_NAME=lmstudio ;; vllm-like) EP_NAME=vllm ;; server) EP_NAME=my-server ;; *) EP_NAME="$EP_KIND" ;; esac
  if [[ -n "$EP_KEY" && -z "$EP_KEY_ENV" ]]; then     # e.g. MY_SERVER_API_KEY, LLAMACPP_API_KEY
    EP_KEY_ENV="$(printf '%s' "$EP_NAME" | tr 'abcdefghijklmnopqrstuvwxyz.-' 'ABCDEFGHIJKLMNOPQRSTUVWXYZ__' | tr -cd 'A-Z0-9_')_API_KEY"
  fi
  python3 -B "$KIT/lib/install/local_model.py" islocal "$EP_BASE" || \
    NOTES+=("$EP_BASE is not on this machine: the turtle counts it as a paid provider for your spending limit")
}

# ------------------------------------------------------------------ 5. organism
is_org() { [[ -f "$1/.organism/registry.json" && -f "$1/.organism/organism.json" ]]; }
org_step() {
  head1 "5. Your organism"
  ((NO_ORG)) && { say "  skipped (--no-org)"; return 0; }
  if [[ -z "$ORG" ]]; then
    local cur; cur="$(pwd)"
    if is_org "$cur"; then ORG="$cur"; ORG_FROM_CWD=1; say "  this directory is an organism: $ORG"
    elif ((YES)); then say "  no --org given: not creating one (unattended). Later: ./install.sh --org ~/my-org"; return 0
    elif ! tty_ok; then say "  no terminal to ask on: not creating one. Later: ./install.sh --org ~/my-org"; return 0
    elif ask "  Create your first organism now?" y; then ORG="$(prompt "  Where" "$HOME/my-org")"
    else say "  not now. Later: ./install.sh --org ~/my-org"; return 0; fi
  fi
  ORG="${ORG/#\~/$HOME}"; [[ "$ORG" == /* ]] || ORG="$(pwd)/$ORG"
  if ((IS_MAC)) && mac_protected "$ORG"; then
    say "  note: macOS keeps background services out of Desktop, Documents, Downloads and iCloud Drive; the turtle service"
    say "  could not work on an organism in $ORG. A folder such as $HOME/my-org works."
    NOTES+=("organism $ORG is in a folder macOS hides from background services: run the turtle in a terminal (organism turtle run) or move it")
  fi
  local created=0
  if is_org "$ORG"; then
    say "  using the organism at $ORG"
  else
    [[ -e "$ORG" && -n "$(ls -A "$ORG" 2>/dev/null)" ]] && { say "  $ORG exists and is not empty; choose another directory"; MISSING+=("organism: $ORG is not empty"); ORG=""; return 0; }
    [[ -n "$NAME" ]] || NAME="$(prompt "  Name" "$(basename "$ORG")")"
    [[ -n "$BINDER" ]] || BINDER="$(prompt "  In one sentence, what is it for" "")"
    local args=("$ORG" --name "$NAME"); [[ -n "$BINDER" ]] && args+=(--binder "$BINDER")
    [[ -n "$BINDER" ]] || NOTES+=("write the organism's purpose (one sentence) at the top of $ORG/CLAUDE.md")
    run organism init "${args[@]}" || { MISSING+=("organism: init failed (see above)"); ORG=""; return 0; }
    created=1
    ((DRY)) || INSTALLED+=("organism $ORG")
  fi
  # what would change in the organism
  local mode="" dp="" oldef="" envoc="" changes=() set_mode=0 set_ep=0 set_oc=0 set_key=0
  if ! ((created)) || ! ((DRY)); then
    mode="$(jq -r '.run_mode // ""' "$ORG/.organism/organism.json" 2>/dev/null)"
    dp="$(jq -r '.default_pipe // ""' "$ORG/.organism/registry.json" 2>/dev/null)"
    oldef="$(jq -r '.default // ""' "$ORG/.organism/open_endpoints.json" 2>/dev/null)"
    envoc="$(python3 -B "$KIT/lib/install/local_model.py" getenv "$ORG" OPENCODE_BIN 2>/dev/null)"
  fi
  if [[ -z "$EP_BASE" ]]; then
    if [[ "$mode" != turtle || "$dp" != open ]]; then
      say "  no model server chosen, so its swarms are not switched to the local model"
      NOTES+=("when your model server runs: ./install.sh --org $(printf '%q' "$ORG") (switches it to turtle mode on that model)")
    fi
  else
    local erc=3 emsg=""
    if ! ((created && DRY)); then
      emsg="$(python3 -B "$KIT/lib/install/local_model.py" check "$ORG" "$EP_NAME" "$EP_BASE" "$EP_MODEL" "$EP_CTX" "$EP_KEY_ENV" 2>&1)"; erc=$?
    fi
    if ((erc != 0 && erc != 3)); then       # the endpoints file is damaged: change nothing about the model (else swarms break)
      say "  $emsg"; say "  so the organism's mode and model server are left as they are"
      MISSING+=("model server not written: $emsg")
    else
      [[ "$mode" == turtle && "$dp" == open ]] || { set_mode=1; changes+=("turtle mode, every swarm on your local model (organism turtle on --local)"); }
      if ((erc == 3)); then
        set_ep=1
        if [[ -n "$oldef" && "$oldef" != "$EP_NAME" ]]; then changes+=("make '$EP_NAME' ($EP_MODEL at $EP_BASE) the default model server instead of '$oldef'")
        else changes+=("model server '$EP_NAME': $EP_MODEL at $EP_BASE, context $EP_CTX"); fi
      else say "  model server '$EP_NAME' ($EP_MODEL at $EP_BASE): already the default"; fi
      if [[ -n "$EP_KEY" ]]; then
        local curk=""
        ((created && DRY)) || curk="$(python3 -B "$KIT/lib/install/local_model.py" getenv "$ORG" "$EP_KEY_ENV" 2>/dev/null)"
        [[ "$curk" == "$EP_KEY" ]] || { set_key=1; changes+=("the model server's key into $ORG/.env as $EP_KEY_ENV (mode 600; never shown)"); }
        curk=""
      fi
    fi
  fi
  if [[ -n "${OC_BIN:-}" && "$envoc" != "$OC_BIN" ]]; then
    if [[ -n "$envoc" && "$envoc" != "$OPENCODE_HOME/"* ]]; then
      say "  .env names your own OpenCode ($envoc): left as it is"
    else set_oc=1; changes+=("OPENCODE_BIN in .env -> the pinned OpenCode"); fi
  fi
  ((${#changes[@]})) || { say "  nothing to change"; return 0; }
  if ! ((created)); then        # an organism that was already there: ask first
    say "  this would change $ORG:"; printf '    - %s\n' "${changes[@]}"
    if ((ORG_FROM_CWD && YES)); then  # --yes covers installs, not an organism you did not name
      say "  not changed: name it to change it unattended (./install.sh --yes --org $(printf '%q' "$ORG"))"
      NOTES+=("organism left as it was; to switch it: ./install.sh --org $(printf '%q' "$ORG")"); return 0
    fi
    if ! ask "  Make these changes?" y; then
      NOTES+=("organism left as it was; to switch it later: ./install.sh --org $(printf '%q' "$ORG")"); return 0
    fi
  fi
  if ((DRY)); then printf '  would: %s\n' "${changes[@]}"; return 0; fi
  if ((set_key)); then      # first: without its key the server refuses every turn, so nothing else switches over
    local ke
    if ke="$(SEEDLING_MODEL_KEY="$EP_KEY" python3 -B "$KIT/lib/install/local_model.py" setkey "$ORG" "$EP_KEY_ENV" 2>&1)"; then
      say "  key stored in $ORG/.env as $EP_KEY_ENV (mode 600)"
    else
      say "  $ke"; MISSING+=("model server key not stored ($ke); then ./install.sh --org $(printf '%q' "$ORG") again")
      set_mode=0; set_ep=0
    fi
  fi
  if ((set_mode)); then
    (cd "$ORG" && ORGANISM_ROOT="$ORG" organism turtle on --local) || MISSING+=("turtle mode: cd $(printf '%q' "$ORG") && organism turtle on --local")
  elif [[ -n "$EP_BASE" && "$mode" == turtle && "$dp" == open ]]; then say "  turtle mode on the local model: already on"; fi
  if ((set_ep)); then
    local f
    if f="$(python3 -B "$KIT/lib/install/local_model.py" write "$ORG" "$EP_NAME" "$EP_BASE" "$EP_MODEL" "$EP_CTX" "$EP_KEY_ENV" 2>&1)"; then
      say "  model server written to $f (endpoint '$EP_NAME', the default)"
      local bk; bk="$(cd "$KIT/core/turtle" && python3 -B -c 'import sys, cost; from pathlib import Path; print(cost.billing_kind(Path(sys.argv[1]), "open", {}))' "$ORG" 2>/dev/null)"
      [[ "$bk" == local ]] && say "  the turtle will count it as a local model (\$0)"
    else say "  $f"; MISSING+=("model server not written: $f"); fi
  fi
  if ((set_oc)); then
    # the organism names the pinned OpenCode itself, so another opencode earlier on a PATH (the service's PATH starts
    # with /usr/local/bin) is never picked by mistake
    local se
    if se="$(python3 -B "$KIT/lib/install/local_model.py" setenv "$ORG" OPENCODE_BIN "$OC_BIN" 2>&1)"; then
      say "  OPENCODE_BIN set in $ORG/.env (the pinned OpenCode; the previous .env is kept as .env.before-install)"
    else say "  $se"; MISSING+=("OPENCODE_BIN: could not update $ORG/.env ($se); add the line OPENCODE_BIN=$OC_BIN"); fi
  fi
}

service_step() {
  [[ -n "$ORG" ]] && is_org "$ORG" || return 0
  head1 "Background service"
  local oid unit file="" installed=0 kitok=1 mode dp ready=0 why="" l
  oid="$(python3 -B -c 'import sys; sys.path.insert(0, sys.argv[1]); import slot; from pathlib import Path
print(slot.org_id(Path(sys.argv[2])))' "$KIT/core/turtle" "$ORG" 2>/dev/null)"     # the id the service is named by
  if ((IS_MAC)); then unit="to.organism.turtle.$oid"; file="$HOME/Library/LaunchAgents/$unit.plist"
  else unit="organism-turtle-$oid.service"; file="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/$unit"; fi
  [[ -f "$file" ]] && installed=1
  ((installed)) && ! grep -qF "$KIT/bin/organism" "$file" 2>/dev/null && kitok=0
  # only for an organism that can work unattended: turtle mode, members on the local model, the model server answering
  mode="$(jq -r '.run_mode // ""' "$ORG/.organism/organism.json" 2>/dev/null)"
  dp="$(jq -r '.default_pipe // ""' "$ORG/.organism/registry.json" 2>/dev/null)"
  if [[ "$mode" != turtle || "$dp" != open ]]; then
    why="the organism is not in turtle mode on a local model"
  else
    l="$(python3 -B "$KIT/lib/model_probe.py" doctor "$ORG" 2>/dev/null | head -1)"
    case "$l" in "ok "*|"-- "*) ready=1 ;; "") why="its model server could not be checked" ;; *) why="${l#* }" ;; esac
  fi
  if ((installed)); then
    if ! ((ready)); then
      say "  the turtle service is installed ($unit), but $why."
      say "  It starts no AI sessions meanwhile: it waits, and begins on its own once that is fixed."
      SERVICE_STATE="installed, waiting ($why)"
      NOTES+=("the turtle service waits until the organism is set up; or remove it: cd $(printf '%q' "$ORG") && organism turtle uninstall")
      return 0
    fi
    if ((kitok)); then
      if [[ -n "${SEEDLING_REPLACED_KIT:-}" ]]; then
        say "  the toolkit was replaced: restarting the turtle service ($unit) on the new copy"
      elif ((IS_MAC)) && launchctl print "gui/$(id -u)/$unit" >/dev/null 2>&1; then
        say "  the turtle service is installed and loaded ($unit, launchd)"; PRESENT+=("turtle service"); SERVICE_STATE="running"; return 0
      elif ((!IS_MAC)) && have systemctl && systemctl --user is-active --quiet "$unit" 2>/dev/null; then
        say "  the turtle service is already running ($unit)"; PRESENT+=("turtle service"); SERVICE_STATE="running"; return 0
      else
        say "  the turtle service is installed ($unit) but not loaded: installing it again"
      fi
    else
      say "  the turtle service ($unit) runs another copy of the toolkit: installing it again for $KIT"
    fi
    if ((DRY)); then say "  would run: organism turtle install"; SERVICE_STATE="would reinstall"
    elif (cd "$ORG" && ORGANISM_ROOT="$ORG" organism turtle install); then SERVICE_STATE="installed"; INSTALLED+=("turtle service")
    else SERVICE_STATE="not working"; MISSING+=("turtle service: cd $(printf '%q' "$ORG") && organism turtle install"); fi
    return 0
  fi
  [[ "$SERVICE" == no ]] && { SERVICE_STATE="not installed"; return 0; }
  if ! ((ready)) && ! ((DRY)); then
    say "  not offered: $why. A background turtle would have nothing to run on."
    SERVICE_STATE="not installed ($why)"
    return 0
  fi
  if ((IS_MAC)); then say "  The turtle can run in the background (a launchd agent) and start again after a crash, and when you log in."
  else say "  The turtle can run in the background and start again after a crash or a reboot."; fi
  local yes=0
  if [[ "$SERVICE" == yes ]]; then yes=1
  elif ! ((YES)) && tty_ok && ask "  Install it as a service now?" n; then yes=1; fi
  if ((yes)); then
    if ((DRY)); then say "  would run: organism turtle install"; SERVICE_STATE="would install"
    elif (cd "$ORG" && ORGANISM_ROOT="$ORG" organism turtle install); then SERVICE_STATE="installed"; INSTALLED+=("turtle service")
    else SERVICE_STATE="not installed"; MISSING+=("turtle service: cd $(printf '%q' "$ORG") && organism turtle install (or run it in a terminal: organism turtle run)"); fi
  else SERVICE_STATE="not installed (later: cd $(printf '%q' "$ORG") && organism turtle install)"; fi
}

doctor_step() {
  head1 "6. Check (organism doctor)"
  if ((DRY)) && ! { [[ -n "$ORG" ]] && is_org "$ORG"; }; then say "  would run organism doctor"; return 0; fi
  local out rc
  if [[ -n "$ORG" ]] && is_org "$ORG"; then out="$(cd "$ORG" && ORGANISM_ROOT="$ORG" organism doctor 2>&1)"; rc=$?
  else out="$(cd "$HOME" && env -u ORGANISM_ROOT organism doctor 2>&1)"; rc=$?; fi
  printf '%s\n' "$out" | sed 's/^/  /'
  DOCTOR_LINE="$(tail -1 <<<"$out")"
  while IFS= read -r l; do MISSING+=("doctor: ${l#*FAIL  }"); done < <(grep '^  FAIL' <<<"$out")
  return 0
}

summary() {
  head1 "Summary"
  ((DRY)) && say "  (dry run: nothing was changed)"
  ((${#INSTALLED[@]})) && say "  installed now:  $(IFS=,; printf '%s' "${INSTALLED[*]}" | sed 's/,/, /g')"
  ((${#PRESENT[@]}))   && say "  already there:  $(IFS=,; printf '%s' "${PRESENT[*]}" | sed 's/,/, /g')"
  [[ -n "$EP_BASE" ]] && say "  model server:   $EP_MODEL at $EP_BASE (context $EP_CTX; tool calling ${EP_TOOLS:-not checked})"
  if [[ -n "$ORG" ]] && is_org "$ORG"; then say "  organism:       $ORG ($(jq -r '.run_mode // "normal"' "$ORG/.organism/organism.json" 2>/dev/null) mode, default pipe $(jq -r '.default_pipe // "claude"' "$ORG/.organism/registry.json" 2>/dev/null))"
  elif [[ -n "$ORG" ]] && ((DRY)); then say "  organism:       $ORG (would be created)"; fi
  [[ -n "${SERVICE_STATE:-}" ]] && say "  service:        $SERVICE_STATE"
  [[ -n "${DOCTOR_LINE:-}" ]] && say "  check:          $DOCTOR_LINE"
  if ((${#MISSING[@]})); then
    say ""; say "Still missing, and the command that fixes it:"
    printf '%s\n' "${MISSING[@]}" | awk '!s[$0]++' | sed 's/^/  - /'
  fi
  if ((${#NOTES[@]})); then say ""; say "Notes:"; printf '%s\n' "${NOTES[@]}" | sed 's/^/  - /'; fi
  say ""
  # the shell you ran this from does not see the PATH change: make that the first step, not a note
  local first=""
  if ! ((DRY)) && ! (unset -f organism 2>/dev/null; PATH="$PATH0"; hash -r; command -v organism >/dev/null 2>&1); then  # (bash 3.2: no VAR=x before a builtin)
    if [[ -n "${RC_CHANGED:-}" ]]; then first="source $RC_CHANGED"
    elif [[ -n "${RC_LINE:-}" ]]; then first="$RC_LINE"; fi
  fi
  if [[ -n "$ORG" ]] && { is_org "$ORG" || ((DRY)); }; then
    say "Next:"
    [[ -n "$first" ]] && say "  $first      # FIRST: this terminal does not know the organism command yet (new terminals do)"
    say "  cd $(printf '%q' "$ORG")"
    case "${SERVICE_STATE:-}" in
      installed|running) say "  organism turtle status        # the turtle is running in the background" ;;
      *) say "  organism turtle run           # watch it work (Ctrl-C stops it)" ;;
    esac
    say "  organism turtle urgent \"What you want done, in a sentence or two.\""
  else
    say "Next:"
    [[ -n "$first" ]] && say "  $first      # FIRST: this terminal does not know the organism command yet (new terminals do)"
    say "  ./install.sh --org ~/my-org   (creates your organism on the model server found above)"
  fi
  ((${#MISSING[@]} == 0))
}

root_guard() {  # sudo ./install.sh would set everything up for root; --yes does not cover going on
  if [[ $EUID -eq 0 && -n "${SUDO_USER:-}" ]]; then
    say "You ran this with sudo: everything would be set up for root, not for $SUDO_USER."
    say "Run it as yourself (./install.sh); it asks for sudo only for system packages."
    local a=""; if tty_ok; then printf 'Continue as root anyway? [y/N] ' >/dev/tty; IFS= read -r a </dev/tty || a=""; fi
    [[ "$a" =~ ^[Yy] ]] || { say "Stopped (--yes does not cover this; answer on a terminal to go on as root)."; exit 1; }
  fi
}

PATH0="$PATH"     # the PATH of the shell that ran the installer (the summary tells it how to find organism)
main() {
  parse_args "$@"
  local here=""
  [[ -n "${BASH_SOURCE[0]:-}" && -f "${BASH_SOURCE[0]}" ]] && here="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}" 2>/dev/null || printf %s "${BASH_SOURCE[0]}")")" && pwd)"
  if [[ -z "$here" || ! -f "$here/bin/organism" ]]; then bootstrap; return; fi
  KIT="$here"
  root_guard
  say "Coherent Turtle installer — toolkit at $KIT$( ((DRY)) && printf ' (dry run: nothing will change)')"
  detect_os
  if ((IS_MAC)); then mac_move_kit; mac_tools; else system_tools; fi
  git_offer
  # a dry run plans the jq / Python download but does not do it: say so instead of "cannot continue" (D9)
  local m; for m in jq python3; do
    have_real "$m" && continue
    if ((DRY)); then summary; say "(dry run stops here: the next steps need $m, which a real run downloads first)"; return 0; fi
    summary; say "Cannot continue without $m."; return 1
  done
  opencode_step
  path_step
  model_step
  org_step
  doctor_step
  service_step
  summary
}

main "$@"
