# shellcheck shell=bash
# lib/common.sh — shared helpers for every toolkit script. Source it; do not copy it.
#   source "$(dirname "$0")/../lib/common.sh"   (adjust the relative path to reach lib/)
# Never run with `set -x` after load_env: it would print key values.
# Runs on bash 3.2 (macOS /bin/bash) as well as bash 4/5: no associative arrays, no mapfile, and an array that may be
# empty is expanded as ${a[@]+"${a[@]}"} (bash < 4.4 calls an empty "${a[@]}" unbound under set -u).

if [[ -z "${KIT:-}" ]]; then
  KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
fi
export KIT
# tools the installer fetched into the toolkit itself (macOS without developer tools: python3, jq) come first
if [[ -d "$KIT/.tools/bin" ]]; then
  case ":$PATH:" in *":$KIT/.tools/bin:"*) ;; *) PATH="$KIT/.tools/bin:$PATH"; export PATH ;; esac
fi

ORGANISM_RESERVED_IDS=" root owner kit organism walls patches surprises archive logs stewards sub-roots templates all none "

log() { printf '[organism] %s\n' "$*" >&2; }
die() { printf '[organism] error: %s\n' "$*" >&2; exit "${2:-1}"; }

utc_now()   { date -u +%Y-%m-%dT%H:%M:%SZ; }
utc_stamp() { date -u +%Y-%m-%dT%H-%M-%SZ; }

require_cmd() {
  local c missing=()
  for c in "$@"; do command -v "$c" >/dev/null 2>&1 || missing+=("$c"); done
  ((${#missing[@]} == 0)) || die "missing command(s): ${missing[*]}"
}

# org_root: echo the organism root. Order: $ORGANISM_ROOT, else nearest ancestor of $PWD with .organism/organism.json.
org_root() {
  if [[ -n "${ORGANISM_ROOT:-}" ]]; then
    [[ -f "$ORGANISM_ROOT/.organism/organism.json" ]] || die "ORGANISM_ROOT=$ORGANISM_ROOT is not an organism (no .organism/organism.json)"
    printf '%s\n' "$ORGANISM_ROOT"; return 0
  fi
  local d; d="$(pwd -P)"
  while [[ "$d" != "/" ]]; do
    if [[ -f "$d/.organism/organism.json" ]]; then ORGANISM_ROOT="$d"; export ORGANISM_ROOT; printf '%s\n' "$d"; return 0; fi
    d="$(dirname "$d")"
  done
  die "not inside an organism (run 'organism init <dir>', cd into one, or set ORGANISM_ROOT; turtle status|install|uninstall, urgent and doctor also take --org DIR)"
}

registry_path() { printf '%s/.organism/registry.json\n' "$(org_root)"; }

# load_env: export KEY=VALUE lines from $ORGANISM_ROOT/.env without echoing them. Existing env vars win.
load_env() {
  local __oe_root __oe_f __oe_line __oe_key __oe_val
  __oe_root="$(org_root)"; __oe_f="$__oe_root/.env"
  [[ -f "$__oe_f" ]] || return 0
  # Rule (same in every loader): a variable already set in the environment wins; otherwise the LAST non-empty
  # line for that name in .env wins; an empty value means unset (init writes every name empty).
  local __oe_seen=" "      # names already taken from .env (a word list: bash 3.2 has no associative arrays)
  while IFS= read -r __oe_line || [[ -n "$__oe_line" ]]; do
    [[ "$__oe_line" =~ ^[[:space:]]*(#|$) ]] && continue
    [[ "$__oe_line" =~ ^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]] || continue
    __oe_key="${BASH_REMATCH[2]}"; __oe_val="${BASH_REMATCH[3]}"
    __oe_val="${__oe_val%$'\r'}"; __oe_val="${__oe_val#"${__oe_val%%[![:space:]]*}"}"; __oe_val="${__oe_val%"${__oe_val##*[![:space:]]}"}"   # trim like the Python loader
    if [[ "$__oe_val" =~ ^\"(.*)\"$ ]] || [[ "$__oe_val" =~ ^\'(.*)\'$ ]]; then __oe_val="${BASH_REMATCH[1]}"; fi
    [[ -z "$__oe_val" ]] && continue
    if [[ -n "${!__oe_key:-}" && "$__oe_seen" != *" $__oe_key "* ]]; then continue; fi
    __oe_seen="$__oe_seen$__oe_key "
    export "$__oe_key=$__oe_val"
  done < "$__oe_f"
}

# have_real <cmd>: command -v, except a macOS developer-tools placeholder (/usr/bin/git, python3, ...) when those tools
# are not installed: running one opens an install dialog. Same rule as organism_common.real_tool.
have_real() {
  local p; p="$(command -v "$1" 2>/dev/null)" || return 1
  [[ "$(uname -s)" == Darwin && "$p" == /usr/bin/* ]] || return 0
  case " git python3 pip3 make cc gcc clang c++ g++ lldb svn xcrun " in *" $1 "*) ;; *) return 0 ;; esac
  /usr/bin/xcode-select -p >/dev/null 2>&1
}

json_get() { require_cmd jq; jq -er "$2" "$1" 2>/dev/null; }

# atomic_write <path>: stdin -> <path>.tmp.$$ -> mv
atomic_write() {
  local p="$1" t; mkdir -p "$(dirname "$p")"; t="$p.tmp.$$"
  cat > "$t" && mv -f "$t" "$p"
}

# slug_ok <id>: kebab-case, 2-24 chars, not reserved. Returns 0/1.
slug_ok() {
  local s="$1"
  [[ "$s" =~ ^[a-z][a-z0-9-]{1,23}$ ]] || return 1
  [[ "$s" != *- && "$s" != *--* ]] || return 1
  [[ "$ORGANISM_RESERVED_IDS" != *" $s "* ]] || return 1
}
