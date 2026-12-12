#!/usr/bin/env bash
# tests/run_all.sh — run every hermetic test in the toolkit and print a summary. No network, no real keys.
#   tests/**/test_*.sh  tests/**/test_*.py  integrations/*/tests/test_*
# Each test runs in its own process with a 120 s limit (a test may raise it: a '# test-timeout: N' line). Exit 0 only if every test passed.
set -uo pipefail
KIT="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}" 2>/dev/null || printf %s "${BASH_SOURCE[0]}")")/.." && pwd)"
cd "$KIT"
mapfile -t tests < <( { find tests -type f \( -name 'test_*.sh' -o -name 'test_*.py' \) ;
                        find integrations -path '*/tests/test_*' -type f 2>/dev/null; } | sort -u )
pass=0; fail=0; failed=(); start=$(date +%s)
for t in "${tests[@]}"; do
  case "$t" in
    *.py) cmd=(python3 -B "$t") ;;
    *.sh) cmd=(bash "$t") ;;
    *) [[ -x "$t" ]] && cmd=("./$t") || cmd=(bash "$t") ;;
  esac
  lim=120; l="$(grep -m1 -oE '^# test-timeout: [0-9]+' "$t" 2>/dev/null | grep -oE '[0-9]+$')"; [[ -n "$l" ]] && lim="$l"
  out="$(timeout "$lim" "${cmd[@]}" 2>&1)"; rc=$?
  if [[ $rc -eq 0 ]]; then pass=$((pass+1)); printf 'PASS %s\n' "$t"
  else fail=$((fail+1)); failed+=("$t"); printf 'FAIL %s (rc=%s)\n' "$t" "$rc"; printf '%s\n' "$out" | tail -25 | sed 's/^/    /'; fi
done
printf '\n%d test files: %d passed, %d failed (%ss)\n' "${#tests[@]}" "$pass" "$fail" "$(( $(date +%s) - start ))"
((fail)) && printf 'failed: %s\n' "${failed[*]}"
(( fail == 0 ))
