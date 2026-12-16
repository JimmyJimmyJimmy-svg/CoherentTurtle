#!/usr/bin/env bash
# CLI, argument validation, route/flow file validation, review gate logic and the slot pool. No browser needed.
source "$(dirname "$0")/lib.sh"
need_node
echo "== cli"
check_rc "help exits 0" 0 "$BR" help
check_rc "no command is usage (2)" 2 "$BR"
check_rc "unknown command is usage (2)" 2 "$BR" nope
check_rc "check --help exits 0" 0 "$BR" check --help
check_rc "check without urls is usage (2)" 2 "$BR" check
check_rc "check bad width is usage (2)" 2 "$BR" check --widths 50 http://127.0.0.1:1/
check_rc "check relative path without --base is usage (2)" 2 "$BR" check /x
check_rc "unknown option is usage (2)" 2 "$BR" runtime --frobnicate http://127.0.0.1:1/
check_rc "every command has --help" 0 bash -c "for c in check capture runtime flow review slot; do '$BR' \$c --help | grep -q organism || exit 1; done"

echo "== route list validation"
printf '{"routes":[{"id":"a","path":"/"},{"id":"a","path":"/b"}]}' >"$T_TMP/dup.json"
check_rc "duplicate route id rejected" 2 "$BR" capture --routes "$T_TMP/dup.json" --base http://127.0.0.1:1
printf '{"routes":[{"id":"a b","path":"/"}]}' >"$T_TMP/badid.json"
check_rc "bad route id rejected" 2 "$BR" capture --routes "$T_TMP/badid.json" --base http://127.0.0.1:1
printf '{"routes":[{"id":"a","path":"/","open":[{"clik":"x"}]}]}' >"$T_TMP/badstep.json"
check_rc "unknown step action rejected" 2 "$BR" capture --routes "$T_TMP/badstep.json" --base http://127.0.0.1:1
printf '{"routes":[{"id":"a","path":"/","account":"owner"}]}' >"$T_TMP/acct.json"
check_rc "signed-in route without --auth rejected" 2 "$BR" capture --routes "$T_TMP/acct.json" --base http://127.0.0.1:1
check_rc "capture without base rejected" 2 "$BR" capture --routes "$B_MOD/templates/routes.example.json"
check_rc "flow without steps rejected" 2 bash -c "echo '{\"steps\":[]}' > '$T_TMP/f.json'; '$BR' flow '$T_TMP/f.json'"
printf '{"steps":[{"expect_request":{"method":"POST"}}]}' >"$T_TMP/nourl.json"
check_rc "expect_request without url rejected (checker finding 11)" 2 "$BR" flow "$T_TMP/nourl.json" --base http://127.0.0.1:1
check_rc "--only with an unknown id rejected (checker finding 10)" 2 "$BR" capture --routes "$B_MOD/templates/routes.example.json" --base http://127.0.0.1:1 --only nosuch
check_rc "bad --timeout rejected" 2 "$BR" check --timeout 5 http://127.0.0.1:1/
check_rc "--save-storage with two flows rejected" 2 "$BR" flow "$B_MOD/templates/flow.example.json" "$B_MOD/templates/login.example.json" --save-storage "$T_TMP/x.json"
check_rc "templates are valid JSON" 0 bash -c "for f in '$B_MOD'/templates/*.json; do node -e 'JSON.parse(require(\"fs\").readFileSync(process.argv[1]))' \"\$f\" || exit 1; done"

echo "== review gate (fake check output)"
C="$T_TMP/check"; R="$T_TMP/review"; mkdir -p "$C"
for w in 1440 768 390 320; do for s in top scrolled full; do printf 'png' >"$C/home__${w}__light__$s.png"; done; done
node -e '
const fs=require("fs"),C=process.argv[1];const shots=fs.readdirSync(C).filter(f=>f.endsWith(".png")).map(f=>C+"/"+f);
fs.writeFileSync(C+"/report.json",JSON.stringify({verdict:"PASS",counts:{FAIL:0,WARN:1},pages:[{url:"http://x/",screenshots:shots}]}));
fs.writeFileSync(C+"/REPORT.md","# browser check: PASS\n");' "$C"
check_rc "prepare needs --author" 2 "$BR" review prepare --check "$C" --dir "$R"
check_rc "status before any pass is 1" 1 "$BR" review status --dir "$R"
check_rc "prepare pass 1" 0 "$BR" review prepare --check "$C" --dir "$R" --author builder-a
n=$(ls "$R/pass_1"/*.png | wc -l); [[ $n == 9 ]] && pass "pass 1 holds the 9-shot pack (3 widths x 3 views)" || failt "pass 1 has $n shots, want 9"
has "brief filled in" "$R/pass_1/REVIEWER_BRIEF.md" "pass 1 of at most 5"
hasnt "no unfilled placeholders" "$R/pass_1/REVIEWER_BRIEF.md" "\{\{"
check_rc "pending verdict is not yet (1)" 1 "$BR" review status --dir "$R"
RA="$T_TMP/review_app"
check_rc "prepare --kind app" 0 "$BR" review prepare --kind app --check "$C" --dir "$RA" --author builder-a --widths 1440,390 --max 4
has "--kind app: the app brief" "$RA/pass_1/REVIEWER_BRIEF.md" "Design check of an app, round 1 of at most 4"
hasnt "--kind app: no landing-page headline rule" "$RA/pass_1/REVIEWER_BRIEF.md" "headline is at most 2 lines"
hasnt "--kind app: no unfilled placeholders" "$RA/pass_1/REVIEWER_BRIEF.md" "\{\{"
has "--kind app: recorded in the pass" "$RA/pass_1/pass.json" '"kind": "app"'
check_rc "--kind other refused" 2 "$BR" review prepare --kind other --check "$C" --dir "$T_TMP/rk" --author b
v() { node -e 'const fs=require("fs");const f=process.argv[1];const v=JSON.parse(fs.readFileSync(f));Object.assign(v,JSON.parse(process.argv[2]));fs.writeFileSync(f,JSON.stringify(v));' "$1" "$2"; }
ALL='{"1":"pass","2":"pass","3":"pass","4":"pass","5":"pass","6":"pass","7":"pass","8":"pass"}'
v "$R/pass_1/verdict.json" "{\"verdict\":\"PASS\",\"reviewer\":\"builder-a\",\"hard_rules\":$ALL}"
check_rc "self-review PASS is rejected" 1 "$BR" review status --dir "$R"
has "self-review reason printed" "$T_TMP/last.out" "self-review"
v "$R/pass_1/verdict.json" "{\"verdict\":\"PASS\",\"reviewer\":\"reviewer-b\",\"hard_rules\":$ALL,\"defects\":[{\"what\":\"x\",\"severity\":\"major\"}]}"
check_rc "PASS with a major defect is rejected" 1 "$BR" review status --dir "$R"
v "$R/pass_1/verdict.json" "{\"verdict\":\"PASS\",\"reviewer\":\"reviewer-b\",\"hard_rules\":{\"1\":\"pass\"},\"defects\":[]}"
check_rc "PASS without all 8 hard rules is rejected" 1 "$BR" review status --dir "$R"
v "$R/pass_1/verdict.json" "{\"verdict\":\"PASS\",\"reviewer\":\"reviewer-b\",\"hard_rules\":$ALL,\"defects\":[{\"what\":\"y\",\"severity\":\"minor\"}]}"
check_rc "valid independent PASS is 0" 0 "$BR" review status --dir "$R"
R2="$T_TMP/review2"
for i in 1 2 3; do "$BR" review prepare --check "$C" --dir "$R2" --author a --max 3 >/dev/null; v "$R2/pass_$i/verdict.json" '{"verdict":"FAIL","reviewer":"b","defects":[{"what":"z","severity":"major"}]}'; done
check_rc "max passes without PASS escalates (4)" 4 "$BR" review status --dir "$R2" --max 3
check_rc "a 4th pass is refused at max 3" 2 "$BR" review prepare --check "$C" --dir "$R2" --author a --max 3
node -e 'const fs=require("fs"),f=process.argv[1]+"/report.json";const r=JSON.parse(fs.readFileSync(f));r.verdict="FAIL";r.counts.FAIL=2;fs.writeFileSync(f,JSON.stringify(r));' "$C"
R3="$T_TMP/review3"; "$BR" review prepare --check "$C" --dir "$R3" --author a >/dev/null
v "$R3/pass_1/verdict.json" "{\"verdict\":\"PASS\",\"reviewer\":\"b\",\"hard_rules\":$ALL}"
check_rc "PASS over a failing mechanical check is rejected" 1 "$BR" review status --dir "$R3"
echo "== review gate: tampering and strict values (checker findings 1, 5, 6)"
node -e 'const fs=require("fs"),f=process.argv[1]+"/report.json";const r=JSON.parse(fs.readFileSync(f));r.verdict="PASS";r.counts.FAIL=0;fs.writeFileSync(f,JSON.stringify(r));' "$C"
R4="$T_TMP/review4"; "$BR" review prepare --check "$C" --dir "$R4" --author builder-a >/dev/null
v "$R4/pass_1/verdict.json" "{\"verdict\":\"PASS\",\"reviewer\":\"builder-a\",\"author\":\"someone-else\",\"hard_rules\":$ALL}"
check_rc "rewriting author in verdict.json does not allow a self-review" 1 "$BR" review status --dir "$R4"
v "$R4/pass_1/verdict.json" "{\"verdict\":\"PASS\",\"reviewer\":\"rev-b\",\"author\":\"builder-a\",\"hard_rules\":$ALL}"
check_rc "independent PASS (control)" 0 "$BR" review status --dir "$R4"
cp "$R4/pass_1/pass.json" "$T_TMP/pass.bak"; rm "$R4/pass_1/pass.json"
check_rc "missing pass.json is invalid" 1 "$BR" review status --dir "$R4"
cp "$T_TMP/pass.bak" "$R4/pass_1/pass.json"
node -e 'const fs=require("fs"),f=process.argv[1];const r=JSON.parse(fs.readFileSync(f));r.verdict="PASS";fs.writeFileSync(f,JSON.stringify(r)+" ");' "$R4/pass_1/check_report.json"
check_rc "check report changed after prepare is invalid" 1 "$BR" review status --dir "$R4"
echo "== review gate: sealed record outside the review folder (directive MAJOR 1)"
R6="$T_TMP/review6"; "$BR" review prepare --check "$C" --dir "$R6" --author builder-a >/dev/null
v "$R6/pass_1/verdict.json" "{\"verdict\":\"PASS\",\"reviewer\":\"builder-a\",\"hard_rules\":$ALL}"
node -e 'const fs=require("fs"),f=process.argv[1];const r=JSON.parse(fs.readFileSync(f));r.author="someone-else";fs.writeFileSync(f,JSON.stringify(r));' "$R6/pass_1/pass.json"
check_rc "rewriting author in pass.json too does not allow a self-review" 1 "$BR" review status --dir "$R6"
has "edit reason printed" "$T_TMP/last.out" "differs from the sealed record"
[[ -n "$(find "$BROWSER_REVIEW_LEDGER" -name pass_1.json -perm 0400 | head -1)" ]] && pass "sealed record is read-only, outside the review folder" || failt "no read-only sealed record in ledger"
R7="$T_TMP/review7"; mkdir -p "$R7/pass_1"; cp "$R4/pass_1/"* "$R7/pass_1/"
check_rc "a hand-made pass folder (no sealed record) is invalid" 1 "$BR" review status --dir "$R7"
R5="$T_TMP/review5"; "$BR" review prepare --check "$C" --dir "$R5" --author a >/dev/null
v "$R5/pass_1/verdict.json" '{"verdict":"PASS","reviewer":"b","hard_rules":{"1":"no","2":"pass","3":"pass","4":"pass","5":"pass","6":"pass","7":"x","8":"false"}}'
check_rc "hard rule values other than pass/fail are rejected" 1 "$BR" review status --dir "$R5"
v "$R5/pass_1/verdict.json" '{"verdict":"PASS","reviewer":"b","hard_rules":{"a":"pass","b":"pass","c":"pass","d":"pass","e":"pass","f":"pass","g":"pass","h":"pass"}}'
check_rc "hard rule keys other than 1..8 are rejected" 1 "$BR" review status --dir "$R5"
v "$R5/pass_1/verdict.json" "{\"verdict\":\"PASS\",\"reviewer\":\"b\",\"hard_rules\":$ALL,\"defects\":[{\"what\":\"x\",\"severity\":\"critical\"}]}"
check_rc "unknown severity is rejected" 1 "$BR" review status --dir "$R5"
check_rc "the pass limit cannot be moved after pass 1 (prepare)" 2 "$BR" review prepare --check "$C" --dir "$R2" --author a --max 9
check_rc "the pass limit cannot be moved after pass 1 (status still escalates)" 4 "$BR" review status --dir "$R2" --max 9

echo "== slot pool"
check_rc "slot status" 0 "$BR" slot status
check_rc "slot run returns the command's exit code" 7 "$BR" slot run -- sh -c 'exit 7'
check_rc "slot run marks the slot as held for nested commands" 0 "$BR" slot run -- sh -c '[ "$BROWSER_SLOT_HELD" = 1 ]'
export BROWSER_SLOTS=1
start=$(date +%s%N)
"$BR" slot run -- sleep 1.5 & p1=$!; sleep 0.3
"$BR" slot run -- true; wait $p1
ms=$(( ($(date +%s%N) - start) / 1000000 ))
(( ms >= 1400 )) && pass "with 1 slot a second command waits for the first (${ms} ms)" || failt "second command did not wait (${ms} ms)"
mkdir -p "$BROWSER_SLOT_DIR"; echo 999999 >"$BROWSER_SLOT_DIR/slot0"
check_rc "a slot held by a dead pid is reclaimed" 0 "$BR" slot run -- true
BROWSER_SLOT_WAIT=2 BROWSER_MIN_FREE_MB=999999999 "$BR" slot run -- true >"$T_TMP/mem.out" 2>&1; rc=$?
[[ $rc == 75 ]] && pass "memory guard: no slot while memory is short (75)" || { [[ ! -r /proc/meminfo ]] && pass "memory guard skipped (no /proc/meminfo)" || failt "memory guard rc=$rc"; }
unset BROWSER_SLOTS
echo "== slot run with a server"
PORT=$(node -e 'const s=require("net").createServer().listen(0,"127.0.0.1",()=>{console.log(s.address().port);s.close()})')
check_rc "server started, command sees it, server stopped" 0 "$BR" slot run --server "node '$B_MOD/fixtures/serve.mjs' $PORT" --port "$PORT" -- \
  node -e "require('http').get('http://127.0.0.1:$PORT/',r=>process.exit(r.statusCode===200?0:1)).on('error',()=>process.exit(1))"
sleep 0.5
node -e "require('http').get('http://127.0.0.1:$PORT/',()=>process.exit(1)).on('error',()=>process.exit(0))" && pass "server is gone after slot run" || failt "server still answering after slot run"
echo "== slot run interrupted (checker finding 3)"
PORT2=$(node -e 'const s=require("net").createServer().listen(0,"127.0.0.1",()=>{console.log(s.address().port);s.close()})')
"$BR" slot run --server "node '$B_MOD/fixtures/serve.mjs' $PORT2" --port "$PORT2" -- sleep 60 >/dev/null 2>&1 & sp=$!
for _ in $(seq 1 50); do node -e "require('http').get('http://127.0.0.1:$PORT2/',()=>process.exit(0)).on('error',()=>process.exit(1))" && break; sleep 0.2; done
kill -TERM "$sp"; wait $sp; rc=$?   # the browser wrapper execs node: $sp is the CLI itself
[[ $rc == 143 ]] && pass "SIGTERM -> exit 143" || failt "SIGTERM exit rc=$rc"
sleep 0.5
node -e "require('http').get('http://127.0.0.1:$PORT2/',()=>process.exit(1)).on('error',()=>process.exit(0))" && pass "server group stopped on SIGTERM" || failt "server still running after SIGTERM"
pgrep -x -P "$sp" sleep >/dev/null 2>&1 && failt "command still running after SIGTERM" || pass "command stopped on SIGTERM"
"$BR" slot run -- sh -c 'sleep 71 & sleep 72; wait' >/dev/null 2>&1 & sp2=$!; sleep 1
kill -INT "$sp2"; wait $sp2; rc=$?; sleep 0.5
[[ $rc == 130 ]] && pass "SIGINT -> exit 130" || failt "SIGINT exit rc=$rc"
pgrep -x -f 'sleep 7[12]' >/dev/null && failt "command's children still running after SIGINT" || pass "whole command group stopped on SIGINT"
[[ -z "$(ls -A "$BROWSER_SLOT_DIR" 2>/dev/null)" ]] && pass "slot freed" || failt "slot still held: $(ls "$BROWSER_SLOT_DIR")"
check_rc "server that never answers -> 70" 70 "$BR" slot run --server "sleep 30" --port "$PORT" --ready-timeout 2 -- true
done_t
