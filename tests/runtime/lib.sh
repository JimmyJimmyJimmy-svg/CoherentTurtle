# shellcheck shell=bash
# tests/runtime/lib.sh — shared helpers for the runtime tests. Hermetic: stub agent CLIs on PATH, temp organisms
# under /tmp, no network, no real keys.
set -uo pipefail
T_KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export PATH="$T_KIT/tests/runtime/stub_bin:$T_KIT/bin:$PATH"
unset ORGANISM_ROOT ORGANISM_MEMBER WATERING_DOMAIN ORGANISM_PIPE_USED ORGANISM_PIPE_OVERRIDE ORGANISM_PIPE_FAILOVER_ACK ANTHROPIC_API_KEY GEMINI_API_KEY \
  ORGANISM_MAX_DEPTH ORGANISM_MAX_CHILDREN ORGANISM_BOUNDS_REASON CLAUDE_BIN CODEX_BIN GEMINI_BIN AGY_BIN OPENCODE_BIN
export ORGANISM_MIN_FREE_MB=1 GIT_CONFIG_NOSYSTEM=1
T_TMP="$(mktemp -d /tmp/seedling-A-test.XXXXXX)"
trap 'rm -rf "$T_TMP"' EXIT
T_PASS=0; T_FAIL=0; T_NAME="$(basename "$0")"
pass() { T_PASS=$((T_PASS+1)); printf '  ok   %s\n' "$*"; }
failt() { T_FAIL=$((T_FAIL+1)); printf '  FAIL %s\n' "$*"; }
check() { local d="$1"; shift; if "$@" >/dev/null 2>&1; then pass "$d"; else failt "$d"; fi; }
check_not() { local d="$1"; shift; if "$@" >/dev/null 2>&1; then failt "$d"; else pass "$d"; fi; }
check_rc() { local d="$1" want="$2"; shift 2; "$@" >/dev/null 2>&1; local rc=$?
  if [[ $rc == "$want" ]]; then pass "$d"; else failt "$d (rc=$rc want $want)"; fi; }
contains() { grep -qF -- "$2" <<<"$1"; }
new_org() {  # new_org <name>  -> creates $T_TMP/<name>, cds into it, exports ORGANISM_ROOT
  organism init "$T_TMP/$1" --name "$1" --binder "Test organism ${1}." >/dev/null || { echo "init failed"; exit 1; }
  cd "$T_TMP/$1" && export ORGANISM_ROOT="$T_TMP/$1"
}
grow_ops() {  # steward-ops with sub-billing and sub-support
  organism speciate steward ops --binder "Keep billing and support working." >/dev/null &&
  organism speciate subroot sub-billing --parent steward-ops --binder "Invoices go out correct." >/dev/null &&
  organism speciate subroot sub-support --parent steward-ops --binder "Support mail answered in a day." >/dev/null
}
done_t() { printf '%s: %d passed, %d failed\n' "$T_NAME" "$T_PASS" "$T_FAIL"; (( T_FAIL == 0 )); exit $?; }
