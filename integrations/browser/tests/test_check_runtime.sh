#!/usr/bin/env bash
# check + runtime against the bundled fixture site: the good page passes, the broken pages fail on the right checks.
source "$(dirname "$0")/lib.sh"
need_browser; start_fixture
echo "== check"
check_rc "good page passes at 5 widths" 0 "$BR" check --out "$T_TMP/good" --base "$BASE" /
n=$(ls "$T_TMP/good"/*.png | wc -l); [[ $n == 15 ]] && pass "15 screenshots (5 widths x top/scrolled/full)" || failt "$n screenshots, want 15"
has "report.json verdict" "$T_TMP/good/report.json" '"verdict": "PASS"'
check_rc "broken page fails" 1 "$BR" check --out "$T_TMP/bad" --widths 390,1440 --base "$BASE" /broken.html
for c in viewport-meta horizontal-scroll contrast repeated-image broken-image leftover-text tap-target page-error; do
  has "broken page: $c" "$T_TMP/bad/REPORT.md" "FAIL\*\* $c"; done
check_rc "phone-broken page fails" 1 "$BR" check --out "$T_TMP/bm" --widths 390,1440 --base "$BASE" /broken-mobile.html
for c in no-mobile-nav headline-lines footer-clipped; do has "phone-broken page: $c" "$T_TMP/bm/REPORT.md" "FAIL\*\* $c"; done
hasnt "no-mobile-nav only at phone width" "$T_TMP/bm/REPORT.md" "no-mobile-nav @ [0-9/]*1440"
check_rc "--kind app: the landing-page headline rule is not an app rule" 1 "$BR" check --kind app --out "$T_TMP/bma" --widths 390,1440 --base "$BASE" /broken-mobile.html
hasnt "--kind app: no headline-lines" "$T_TMP/bma/REPORT.md" "headline-lines"
has "--kind app: layout rules still apply (footer-clipped)" "$T_TMP/bma/REPORT.md" "FAIL\*\* footer-clipped"
check_rc "--kind app: a console error fails the app" 1 "$BR" check --kind app --out "$T_TMP/bka" --widths 390 --base "$BASE" /broken.html
has "--kind app: console error is a FAIL" "$T_TMP/bka/REPORT.md" "FAIL\*\* page-error.*console error"
has "--kind site: console error stays a WARN" "$T_TMP/bad/REPORT.md" "WARN\*\* page-error.*console error"
check_rc "--kind other refused" 2 "$BR" check --kind other --out "$T_TMP/k" --base "$BASE" /
check_rc "dark theme runs too" 0 "$BR" check --out "$T_TMP/dark" --widths 390 --themes light,dark --base "$BASE" /
ls "$T_TMP/dark"/*__dark__top.png >/dev/null 2>&1 && pass "dark screenshots written" || failt "no dark screenshots"
start=$(date +%s); check_rc "hung page with --timeout 3000 -> 2" 2 "$BR" check --out "$T_TMP/hang" --widths 390 --timeout 3000 --base "$BASE" /hang
(( $(date +%s) - start < 20 )) && pass "--timeout bounds a hung page (checker finding 9)" || failt "--timeout not applied"
check_rc "unreachable site -> 2" 2 "$BR" check --out "$T_TMP/none" --widths 390 http://127.0.0.1:9/
echo "== runtime"
check_rc "clean page passes" 0 "$BR" runtime --out "$T_TMP/rt1" --base "$BASE" /
check_rc "script error fails" 1 "$BR" runtime --out "$T_TMP/rt2" --base "$BASE" /broken.html
has "uncaught error reported" "$T_TMP/rt2/runtime.json" "fixture uncaught error"
check_rc "HTTP 500 + error screen fails" 1 "$BR" runtime --out "$T_TMP/rt3" --base "$BASE" /boom
has "error text reported" "$T_TMP/rt3/RUNTIME.md" "Internal Server Error"
check_rc "--fail-on-console with an allow-list" 1 "$BR" runtime --out "$T_TMP/rt4" --fail-on-console --allow-console "404" --base "$BASE" /broken.html
has "console error counted" "$T_TMP/rt4/RUNTIME.md" "console error"
done_t
