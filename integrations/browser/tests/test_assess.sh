#!/usr/bin/env bash
# assess: "done" needs evidence. Spec validation, failing facts record what was observed, dom-only specs are done
# without a look, visual ones wait for a verdict from ANOTHER session (core/runtime/assess.py), no leaving the site.
source "$(dirname "$0")/lib.sh"
KIT="$(cd "$B_MOD/../.." && pwd)"
ORG=(python3 -B "$KIT/core/runtime/assess.py")          # what `organism assess` runs
export ASSESS_TEST_MODE=1 ASSESS_SESSION_FOR_TESTS=builder TMPDIR="$T_TMP/tmp"; unset ORGANISM_TURN
# tests run as the owner's shell: a dev session's markers (lib/organism_common.SESSION_MARKERS) would refuse the switch
SM="$(cd "$KIT/lib" && python3 -B -c 'import organism_common as o; print(" ".join(o.SESSION_MARKERS))')" || SM="ORGANISM_MEMBER WATERING_DOMAIN ORGANISM_PIPE_USED"
for v in $SM; do unset "$v"; done
mkdir -p "$TMPDIR"
need_node
EX="$B_MOD/templates/assess.example.json"
mk() { node -e "$1" "$EX" "$2"; }   # mk 'JS editing d' OUT

echo "== spec validation (no browser needed)"
check_rc "assess --help" 0 "$BR" assess --help
check_rc "assess-brief --help" 0 "$BR" assess-brief --help
check_rc "no --out is usage" 2 "$BR" assess "$EX" --base http://127.0.0.1:1
check_rc "no --base is usage" 2 "$BR" assess "$EX" --out "$T_TMP/x0"
mk 'const fs=require("fs");const d=JSON.parse(fs.readFileSync(process.argv[1]));delete d.requirements[0].expect;fs.writeFileSync(process.argv[2],JSON.stringify(d))' "$T_TMP/noexp.json"
check_rc "a dom requirement without a machine check is refused" 2 "$BR" assess "$T_TMP/noexp.json" --base http://127.0.0.1:1 --out "$T_TMP/x1"
has "  ... and says why" "$T_TMP/last.out" "needs at least one \"expect\""
mk 'const fs=require("fs");const d=JSON.parse(fs.readFileSync(process.argv[1]));d.requirements[1].steps.unshift({goto:"https://example.com/"});fs.writeFileSync(process.argv[2],JSON.stringify(d))' "$T_TMP/away.json"
check_rc "an absolute goto off the base origin is refused before the run" 2 "$BR" assess "$T_TMP/away.json" --base http://127.0.0.1:1 --out "$T_TMP/x2"
has "  ... named" "$T_TMP/last.out" "leaves the site under test"
mk 'const fs=require("fs");const d=JSON.parse(fs.readFileSync(process.argv[1]));d.requirements[0].says="a|b";fs.writeFileSync(process.argv[2],JSON.stringify(d))' "$T_TMP/pipe.json"
check_rc "'|' in says is refused (the core's requirement format)" 2 "$BR" assess "$T_TMP/pipe.json" --base http://127.0.0.1:1 --out "$T_TMP/x3"
mk 'const fs=require("fs");const d=JSON.parse(fs.readFileSync(process.argv[1]));d.requirements[0].expect=[{text:"h1"}];fs.writeFileSync(process.argv[2],JSON.stringify(d))' "$T_TMP/nocmp.json"
check_rc "a text fact without equals/contains/matches is refused" 2 "$BR" assess "$T_TMP/nocmp.json" --base http://127.0.0.1:1 --out "$T_TMP/x4"
[[ ! -e "$T_TMP/x1" && ! -e "$T_TMP/x2" && ! -e "$T_TMP/x4" ]] && pass "a refused spec creates no folder" || failt "refused spec left a folder"

need_browser; start_fixture

echo "== the example: machine checks pass, visual ones wait for another session"
check_rc "example spec runs (exit 0: every machine check passed)" 0 "$BR" assess "$EX" --base "$BASE" --out "$T_TMP/a" --width 1440,390
has "next step named in plain words" "$T_TMP/last.out" "a different session must look: organism browser assess-brief"
has "request fact recorded with the body the page sent" "$T_TMP/a/evidence.json" 'POST request matching .*utm_source.*newsletter'
has "screenshot evidence carries a sha256" "$T_TMP/a/evidence.json" '"sha256": "[0-9a-f]{64}"'
has "evidence stamped with the builder session" "$T_TMP/a/evidence.json" '"made_by": "builder"'
check_rc "assess check: not done before a look" 1 "${ORG[@]}" check "$T_TMP/a"
has "  ... waiting for another session" "$T_TMP/last.out" "hero-look .*waiting for another session"
check_rc "assess-brief prints the checker's task" 0 "$BR" assess-brief "$T_TMP/a"
has "  ... with the screenshot files" "$T_TMP/last.out" "file: .*/evidence/e[0-9]+_hero-look_390_light.png"
has "  ... the verdict shape" "$T_TMP/last.out" '"per_req"'
has "  ... and the next commands" "$T_TMP/last.out" "organism assess verdict .* --file"
ids() { node -e 'const fs=require("fs");const ev=JSON.parse(fs.readFileSync(process.argv[1])).items;console.log(JSON.stringify(ev.filter(e=>e.req===process.argv[2]&&e.kind===process.argv[3]).map(e=>e.id)))' "$T_TMP/a/evidence.json" "$1" "$2"; }
HERO="$(ids hero-look screenshot)"; SEND="$(ids send-button screenshot)"; HDOM="$(ids home-headline dom)"
printf '{"per_req":[{"req":"hero-look","pass":true,"evidence":%s,"why":"drawing beside the headline, button clear"},{"req":"send-button","pass":true,"evidence":%s,"why":"large, high contrast"}]}' "$HERO" "$SEND" >"$T_TMP/v.json"
check_rc "the builder cannot give the verdict on its own evidence" 2 "${ORG[@]}" verdict "$T_TMP/a" --file "$T_TMP/v.json"
printf '{"per_req":[{"req":"hero-look","pass":true,"evidence":[],"why":"looks fine"}]}' >"$T_TMP/v0.json"
check_rc "a pass that cites no evidence is refused (done without evidence)" 2 env ASSESS_SESSION_FOR_TESTS=checker "${ORG[@]}" verdict "$T_TMP/a" --file "$T_TMP/v0.json"
printf '{"per_req":[{"req":"hero-look","pass":true,"evidence":%s,"why":"looks fine"}]}' "$HDOM" >"$T_TMP/v1.json"
check_rc "a pass citing another requirement's evidence is refused" 2 env ASSESS_SESSION_FOR_TESTS=checker "${ORG[@]}" verdict "$T_TMP/a" --file "$T_TMP/v1.json"
check_rc "a different session gives the verdict" 0 env ASSESS_SESSION_FOR_TESTS=checker "${ORG[@]}" verdict "$T_TMP/a" --file "$T_TMP/v.json"
check_rc "assess check: done" 0 "${ORG[@]}" check "$T_TMP/a"
f="$(ls "$T_TMP/a/evidence/"*hero-look_1440_light.png)"; printf x >>"$f"
check_rc "a screenshot changed after the verdict reopens it" 1 "${ORG[@]}" check "$T_TMP/a"
has "  ... said plainly" "$T_TMP/last.out" "changed after it was judged"

echo "== a failing fact: exit 1, ok false, the observed value recorded"
mk 'const fs=require("fs");const d=JSON.parse(fs.readFileSync(process.argv[1]));d.requirements=[d.requirements[0]];d.requirements[0].expect[1].equals="Kitchens that fall apart";fs.writeFileSync(process.argv[2],JSON.stringify(d))' "$T_TMP/bad.json"
check_rc "failing expect exits 1" 1 "$BR" assess "$T_TMP/bad.json" --base "$BASE" --out "$T_TMP/b"
node -e 'const ev=JSON.parse(require("fs").readFileSync(process.argv[1])).items;const b=ev.find(e=>e.ok===false);process.exit(b&&/observed "Kitchens built to last"/.test(b.fact)?0:1)' "$T_TMP/b/evidence.json" \
  && pass "ok false evidence holds what was actually there" || failt "no ok:false item with the observed headline"
check_rc "assess check: not done" 1 "${ORG[@]}" check "$T_TMP/b"
has "  ... a check failed" "$T_TMP/last.out" "a check failed"
check_rc "assessing into the same folder again is refused" 2 "$BR" assess "$T_TMP/bad.json" --base "$BASE" --out "$T_TMP/b"

echo "== a passing dom-only spec is done without a look"
mk 'const fs=require("fs");const d=JSON.parse(fs.readFileSync(process.argv[1]));d.requirements=d.requirements.filter(r=>r.how==="dom");d.requirements[1].expect.push({hidden:"#nosuch"});fs.writeFileSync(process.argv[2],JSON.stringify(d))' "$T_TMP/dom.json"
check_rc "dom-only spec passes" 0 "$BR" assess "$T_TMP/dom.json" --base "$BASE" --out "$T_TMP/c" --theme light,dark
has "both themes checked" "$T_TMP/c/ASSESS.md" "\[1440 dark\]"
has "a hidden fact is recorded" "$T_TMP/c/ASSESS.md" "ok   .*#nosuch is hidden: yes"
check_rc "assess check: done" 0 "${ORG[@]}" check "$T_TMP/c"
check_rc "a hand-added pass (assess add --ok yes) is refused" 2 "${ORG[@]}" add "$T_TMP/c" --req home-headline --kind dom --fact "looks right to me" --ok yes
check_rc "a hand-added item without a result is accepted" 0 "${ORG[@]}" add "$T_TMP/c" --req home-headline --kind dom --fact "I checked it by hand"
check_rc "  ... and the requirement now waits for another session's look" 1 "${ORG[@]}" check "$T_TMP/c"
has "  ... said plainly" "$T_TMP/last.out" "home-headline .*waiting for another session"
has "tool's items carry the tool name" "$T_TMP/c/evidence.json" '"tool": "browser-assess"'

echo "== the form request is checked against what the page really sends"
mk 'const fs=require("fs");const d=JSON.parse(fs.readFileSync(process.argv[1]));const r=d.requirements[1];r.page+="&bug=nested";d.requirements=[r];fs.writeFileSync(process.argv[2],JSON.stringify(d))' "$T_TMP/nested.json"
check_rc "nested-body bug fails the requirement" 1 "$BR" assess "$T_TMP/nested.json" --base "$BASE" --out "$T_TMP/n"
has "  ... naming the missing field" "$T_TMP/n/ASSESS.md" "no value at 'utm_source'"

echo "== a step failure and leaving the site fail the requirement"
printf '{"task":"t","requirements":[{"id":"s","says":"there is a Buy button","how":"visual","page":"/","steps":[{"click":{"role":"button","name":"Buy now"}}]}]}' >"$T_TMP/step.json"
check_rc "visual requirement whose step fails exits 1" 1 "$BR" assess "$T_TMP/step.json" --base "$BASE" --out "$T_TMP/s" --timeout 2000
has "  ... the failing step named" "$T_TMP/s/ASSESS.md" "FAIL .*steps did not finish: step 0 \(click\)"
printf '{"task":"t","requirements":[{"id":"away","says":"partners link works","how":"dom","page":"/leave.html","steps":[{"click":{"role":"link","name":"Visit the timber yard"}}],"expect":[{"title":"."}]}]}' >"$T_TMP/leave.json"
check_rc "a click that leaves the base origin fails the requirement" 1 "$BR" assess "$T_TMP/leave.json" --base "$BASE" --out "$T_TMP/l" --timeout 3000
has "  ... refused and recorded" "$T_TMP/l/ASSESS.md" "tried to leave the site under test .*127.0.0.1:9.*refused"

echo "== assess-brief --look: answers are context, not a verdict"
cat >"$T_TMP/org.sh" <<'EOF'
#!/usr/bin/env bash
[[ "$1 $2" == "app look" ]] || exit 9
echo '{"by": "stub model", "model": "stub", "seconds": 0, "answer": "yes: the drawing sits beside the headline"}'
EOF
chmod +x "$T_TMP/org.sh"
check_rc "assess for --look" 0 "$BR" assess "$EX" --base "$BASE" --out "$T_TMP/k"
check_rc "assess-brief --look runs app look per screenshot" 0 env ORGANISM_BIN="$T_TMP/org.sh" "$BR" assess-brief "$T_TMP/k" --look
has "  ... answer shown as context" "$T_TMP/last.out" "context from organism app look .*not a verdict"
has "  ... saved apart from the evidence" "$T_TMP/k/look_notes.json" "NOT a verdict"
check_rc "  ... and the requirement is still not done" 1 "${ORG[@]}" check "$T_TMP/k"
hasnt "  ... nothing from the look entered evidence.json" "$T_TMP/k/evidence.json" "stub model"

echo "== no stray files"
[[ -z "$(ls -A "$TMPDIR")" ]] && pass "temp screenshots removed" || failt "left in TMPDIR: $(ls -A "$TMPDIR")"
done_t
