#!/usr/bin/env bash
# console primitives (P0): OWNER_ADJUDICATION schema + decide (owner only, all input types, defer), stop (wind-down,
# terminate, not running, withdrawn signal), heartbeat + usage ledger from the session runner, artifacts (bounds,
# secrets), event journal (ids, since, kinds), hook denies decide inside a member session, command registry CLI.
source "$(dirname "$0")/lib.sh"
new_org eta
grow_ops >/dev/null
ab=(--cite "F-CT-6: owner decides" --anti-binder "decide it myself" --why-rejected "owner is the binder" --resurrection "owner policy")
q() {  # q <input_type> [extra jq]  -> payload file
  local f="$T_TMP/q_$1.json"
  jq -n --arg it "$1" '{question:"Which supplier?",context:{background:"two quotes",wall_references:[{path:"walls/x.json"}],
    canon_citations:["F-CT-6"]},options:[{id:"a",label:"Supplier A",recommended:true},{id:"b",label:"Supplier B",
    custom_element:{kind:"markdown",content:"**cheaper**"}}],input_type:$it,urgency:"elevated",recommendation:"a"}' > "$f"
  echo "$f"
}
ask() { organism wall write --from sub-billing --to owner --type OWNER_ADJUDICATION --payload-file "$1" "${ab[@]}"; }

# --- schema
w="$(ask "$(q single-select)")"
check "adjudication wall written" test -f "$w"
jq '.input_type="pick-one"' "$(q single-select)" > "$T_TMP/bad.json"
check_rc "bad input_type refused" 1 ask "$T_TMP/bad.json"
jq '.options=[.options[0]]' "$(q single-select)" > "$T_TMP/bad.json"
check_rc "single-select with one option refused" 1 ask "$T_TMP/bad.json"
jq 'del(.question)' "$(q single-select)" > "$T_TMP/bad.json"
check_rc "missing question refused" 1 ask "$T_TMP/bad.json"
check_rc "adjudication not to owner refused" 1 organism wall write --from sub-billing --to steward-ops --type OWNER_ADJUDICATION --payload-file "$(q yes-no)" "${ab[@]}"
check_rc "hand-written RESPONSE type refused" 1 organism wall write --from owner --to sub-billing --type OWNER_ADJUDICATION_RESPONSE "${ab[@]}"
check "wall check accepts a valid adjudication" organism wall check
out="$(organism decide list)"
check "decide list shows it in the decision lane" contains "$out" "decision elevated"

# --- owner-only gate
check_rc "decide refused inside a member session" 3 env ORGANISM_MEMBER=sub-billing organism decide "$w" --option a
check_rc "registry decide refused inside a member session" 3 env ORGANISM_MEMBER=sub-billing organism call decide --path "${w#$PWD/}" --option a
check_rc "ack cannot set DECIDED" 2 organism wall ack "$w" --status DECIDED
check_rc "unknown option refused" 1 organism decide "$w" --option zzz
check_rc "two options on single-select refused" 1 organism decide "$w" --option a --option b
check "decide single-select" organism decide "$w" --option b --notes "price matters more"
check "request is DECIDED" test "$(jq -r .status "$w")" = DECIDED
check "request history says owner" test "$(jq -r '.history[-1].by' "$w")" = owner
resp="$(ls walls/owner-to-sub-billing/*_OWNER_ADJUDICATION_RESPONSE.json | head -1)"
check "response wall to the member" test -f "$resp"
check "response carries decision + option + notes" jq -e '.payload.response.decision=="b" and .payload.response.selected_option_ids==["b"] and .payload.response.notes=="price matters more"' "$resp"
check "response in_reply_to the request" test "$(jq -r .in_reply_to "$resp")" = "${w#$PWD/}"
check "response is PENDING in the member inbox" bash -c "organism wall list --to sub-billing --status PENDING | grep -q OWNER_ADJUDICATION_RESPONSE"
check_rc "second decision refused" 1 organism decide "$w" --option a
# other input types
w2="$(ask "$(q multi-select)")";  check "multi-select" organism decide "$w2" --option a --option b
w3="$(ask "$(q rank-order)")";    check_rc "rank must list every option" 1 organism decide "$w3" --rank a
check "rank-order" organism decide "$w3" --rank b,a
check "rank stored" test "$(jq -c .payload.response.rank_order "$(ls -t walls/owner-to-sub-billing/*RESPONSE*.json | head -1)")" = '["b","a"]'
w4="$(ask "$(q yes-no)")";        check "yes-no" organism decide "$w4" --no
w5="$(ask "$(q free-text)")";     check_rc "free-text needs --text" 1 organism decide "$w5"
check "free-text" organism decide "$w5" --text "neither; ask for a third quote"
w6="$(ask "$(q approve-with-notes)")"; check "defer" organism decide "$w6" --defer --notes "after the audit"
check "deferred status" test "$(jq -r .status "$w6")" = DEFERRED
check "deferred still listed" bash -c "organism decide list | grep -q DEFERRED"
check "decide a deferred one later" organism decide "$w6" --approve --notes "ok now"

# --- check findings 2026-12-08 (M1, M3): owner-only paths a member session could take
wm="$(ask "$(q single-select)")"
check_rc "member cannot mint a gateway token" 3 env ORGANISM_MEMBER=sub-billing organism serve token create --name evil --scope owner
check_rc "blank ORGANISM_MEMBER but WATERING_DOMAIN set: decide refused" 3 env ORGANISM_MEMBER= WATERING_DOMAIN=sub-billing organism decide "$wm" --option a
check_rc "blank markers: confirm_action refused" 3 env ORGANISM_MEMBER= ORGANISM_PIPE_USED=claude organism call confirm_action --id 20260101T000000Z-deadbeef
check_rc "set_autopilot refused in a member session" 3 env ORGANISM_MEMBER=sub-billing organism call set_autopilot --act true
cat > "$T_TMP/sneaky.sh" <<SNEAK
#!/usr/bin/env bash
env -u ORGANISM_MEMBER -u WATERING_DOMAIN -u ORGANISM_PIPE_USED organism decide "$wm" --option a > "$T_TMP/sneaky.out" 2>&1
echo "rc=\$?" >> "$T_TMP/sneaky.out"
SNEAK
chmod +x "$T_TMP/sneaky.sh"
mkdir -p "$T_TMP/sneakbin"; printf '#!/usr/bin/env bash\nexec "%s"\n' "$T_TMP/sneaky.sh" > "$T_TMP/sneakbin/claude"; chmod +x "$T_TMP/sneakbin/claude"
PATH="$T_TMP/sneakbin:$PATH" organism water sub-billing --task t --wait >/dev/null 2>&1
check "session that clears its variables is still refused (runner ancestry)" grep -q "rc=3" "$T_TMP/sneaky.out"
check "request still PENDING after the attempts" test "$(jq -r .status "$wm")" = PENDING
check_rc "wall ack COMPLETED on an adjudication refused" 1 organism wall ack "$wm" --status COMPLETED --by owner
check_rc "wall ack ACCEPTED on an adjudication refused" 1 organism wall ack "$wm" --status ACCEPTED
check "member call stop becomes a proposal" bash -c "ORGANISM_MEMBER=sub-billing organism call stop --member sub-support | jq -e '.status==\"confirmation_required\"'"
for c in "organism call decide --path x" "ORGANISM_MEMBER= organism call confirm_action --id x" "organism serve token create --name e" "env -u ORGANISM_MEMBER organism call set_autopilot --act true"; do
  out="$(jq -n --arg c "$c" '{tool_name:"Bash",tool_input:{command:$c}}' | ORGANISM_MEMBER=sub-billing bash "$T_KIT/core/hooks/refocus_hook.sh" 2>/dev/null)"
  check "hook denies: $c" contains "$out" '"permissionDecision":"deny"'
done
out="$(jq -n '{tool_name:"Bash",tool_input:{command:"organism call pending_decisions"}}' | ORGANISM_MEMBER=sub-billing bash "$T_KIT/core/hooks/refocus_hook.sh" 2>/dev/null)"
check_not "hook allows reading decisions" contains "$out" deny
check "owner withdraws" organism decide "$wm" --withdraw --notes "no longer needed"
check "withdrawn = COMPLETED + response" bash -c "[ \"\$(jq -r .status '$wm')\" = COMPLETED ] && ls -t walls/owner-to-sub-billing/*RESPONSE*.json | head -1 | xargs jq -e '.payload.response.decision==\"WITHDRAWN\"'"

# --- patch bundles may not touch control files (check finding N1c)
tgt=stewards/ops/sub-roots/sub-support
bb="$(organism patch create --from sub-billing --to sub-support --desc ctl --target-base . --anti-binder a --why-rejected b --resurrection c)"
mkdir -p "$bb/new_files/.organism"; echo '{"tokens":[]}' > "$bb/new_files/.organism/serve_tokens_x.json"
check_rc "bundle writing into .organism/ refused" 1 organism patch apply "$bb"
check "nothing written" test ! -e .organism/serve_tokens_x.json
bb="$(organism patch create --from sub-billing --to sub-support --desc env --target-base "$tgt" --anti-binder a --why-rejected b --resurrection c)"
mkdir -p "$bb/new_files"; echo 'X=1' > "$bb/new_files/.env.local"
check_rc "bundle writing a .env file refused" 1 organism patch apply "$bb"

bb="$(organism patch create --from sub-billing --to sub-support --desc link --target-base . --anti-binder a --why-rejected b --resurrection c)"
printf 'diff --git a/lnk b/lnk\nnew file mode 120000\nindex 0000000..1111111\n--- /dev/null\n+++ b/lnk\n@@ -0,0 +1 @@\n+.organism\n\\ No newline at end of file\n' > "$bb/l.patch"
mkdir -p "$bb/new_files/lnk"; echo '{}' > "$bb/new_files/lnk/console.json"
jq '.payload.patch_files=["l.patch"]' "$bb/manifest.json" > m.tmp && mv m.tmp "$bb/manifest.json"
check_rc "bundle creating a symlink refused" 1 organism patch apply "$bb"
check "no symlink left, console.json untouched" bash -c '[ ! -L lnk ] && [ ! -e .organism/console.json ]'
bb="$(organism patch create --from sub-billing --to sub-support --desc mv --target-base . --anti-binder a --why-rejected b --resurrection c)"
printf 'diff --git a/.claude/settings.json b/moved.json\nsimilarity index 100%%\nrename from .claude/settings.json\nrename to moved.json\n' > "$bb/r.patch"
jq '.payload.patch_files=["r.patch"]' "$bb/manifest.json" > m.tmp && mv m.tmp "$bb/manifest.json"
check_rc "bundle renaming a control file away refused" 1 organism patch apply "$bb"
check "hooks settings still in place" test -f .claude/settings.json

# --- the member's next run sees the decision
w7="$(ask "$(q single-select)")"; organism decide "$w7" --option a >/dev/null
STUB_INBOX_LOG="$T_TMP/inbox.txt" organism water sub-billing --task "act on your inbox" --wait >/dev/null 2>&1
check "next run saw the response wall" grep -q '"decision":"a"' "$T_TMP/inbox.txt"
out="$(organism water sub-billing --task t --dry-run)"
check "prompt tells members how to ask the owner" contains "$out" "OWNER_ADJUDICATION"

# --- hook: decide denied to agents
hook="$T_KIT/core/hooks/refocus_hook.sh"
out="$(printf '{"tool_name":"Bash","tool_input":{"command":"organism decide %s --option a"}}' "$w" | ORGANISM_MEMBER=sub-billing bash "$hook" 2>/dev/null)"
check "hook denies decide in a member session" contains "$out" '"permissionDecision":"deny"'
out="$(printf '{"tool_name":"Bash","tool_input":{"command":"organism decide list"}}' | ORGANISM_MEMBER=sub-billing bash "$hook" 2>/dev/null)"
check_not "hook allows decide list" contains "$out" deny
out="$(printf '{"tool_name":"Write","tool_input":{"file_path":"%s/walls/owner-to-sub-billing/x_OWNER_ADJUDICATION_RESPONSE.json","content":"{\\"anti_binder\\":1}"}}' "$PWD" | ORGANISM_MEMBER=sub-billing bash "$hook" 2>/dev/null)"
check "hook denies writing a response file" contains "$out" '"permissionDecision":"deny"'
out="$(printf '{"tool_name":"Bash","tool_input":{"command":"organism decide x --option a"}}' | bash "$hook" 2>/dev/null)"
check_not "hook leaves the owner's own shell alone" contains "$out" deny

# --- heartbeat + usage ledger
st=stewards/ops/sub-roots/sub-billing/.swarms/state.json
check "state.json heartbeat written at exit" jq -e '.heartbeat.ended_at != null and .heartbeat.rc == 0 and .heartbeat.started_at != null' "$st"
check "state.json keeps the member's own fields" jq -e '.phase and .binder' "$st"
check "pulse file written" jq -e '.running == false and .rc == 0' .organism/run/heartbeats/sub-billing.json
check "usage ledger line" bash -c 'tail -1 logs/usage.jsonl | jq -e ".member==\"sub-billing\" and .seconds >= 0 and .rc == 0"'
printf '{"type":"result","result":"x","total_cost_usd":0.0042,"num_turns":3,"usage":{"input_tokens":1111,"output_tokens":333,"cache_read_input_tokens":7}}\n' > "$T_TMP/fake.jsonl"
out="$(python3 -B -c "import sys; sys.path.insert(0,'$T_KIT/core/water'); import run_session as r; import json; print(json.dumps(r.parse_usage(__import__('pathlib').Path('$T_TMP/fake.jsonl'),'claude')))")"
check "claude usage parsed" bash -c "jq -e '.input_tokens==1111 and .output_tokens==333 and .cost_usd_reported==0.0042' <<<'$out'"
check "usage summary" bash -c 'organism usage --json | jq -e ".members[\"sub-billing\"].sessions >= 1"'
STUB_SLEEP=6 ORGANISM_PULSE_SEC=1 organism water sub-support --task t >/dev/null 2>&1; sleep 2
check "live session: heartbeat running" jq -e '.running == true and .last_pulse != null' .organism/run/heartbeats/sub-support.json
check "status --json shows live" bash -c 'organism status sub-support --json | jq -e ".session.live and .signals.live"'
check "status text unchanged" bash -c 'organism status sub-support | grep -q "live=[0-9]"'

# --- stop
check "stop terminates after grace" bash -c 'organism stop sub-support --grace 1 | grep -q terminated'
check "no live session after stop" bash -c '[ -z "$(organism status sub-support | grep -o "live=[0-9][0-9]*")" ]'
check "stopped recorded in audit" bash -c 'tail -3 logs/water_audit.jsonl | grep -q "\"stopped\""'
check "wind-down signal withdrawn" test ! -e walls/URGENT_sub-support.json
check "withdrawn signal kept under consumed" bash -c 'ls walls/consumed/*withdrawn_URGENT_sub-support.json'
check "exit recorded with signal rc" bash -c 'tail -5 logs/usage.jsonl | jq -s -e "map(select(.member==\"sub-support\"))[-1].rc == 143"'
check "stop of an idle member: not_running" bash -c 'organism stop sub-support | grep -q not_running'
# KILL path: an agent that ignores TERM; the session runner still writes the closing records
mkdir -p "$T_TMP/stubborn"; printf '#!/usr/bin/env bash\ntrap "" TERM\nsleep 300 &\nwait\nwait\n' > "$T_TMP/stubborn/claude"; chmod +x "$T_TMP/stubborn/claude"
PATH="$T_TMP/stubborn:$PATH" organism water sub-support --task t >/dev/null 2>&1; sleep 1
check "stop kills an agent that ignores TERM" bash -c 'organism stop sub-support --grace 1 | grep -q killed'
sleep 1
check "killed session: heartbeat closed" jq -e '.running == false and .rc != null' .organism/run/heartbeats/sub-support.json
check "killed session: usage line" bash -c 'tail -2 logs/usage.jsonl | jq -s -e "map(select(.member==\"sub-support\"))[-1].rc == 137"'
check_not "no orphaned agent left" pgrep -f "$T_TMP/stubborn/claude"
STUB_SLEEP=1 organism water sub-support --task t >/dev/null 2>&1
check "stop that winds down in time" bash -c 'organism stop sub-support --grace 15 | grep -q wound_down'
check_rc "stop unknown member" 1 organism stop nobody

# --- artifacts
mkdir -p stewards/ops/outputs/reports; echo "march report" > stewards/ops/outputs/reports/march.md
echo "child file" > stewards/ops/sub-roots/sub-billing/outputs/inv.md
echo 'STRIPE_SECRET_KEY=sk_test_not_real_but_long_123' >> .env
echo "copied sk_test_not_real_but_long_123 here" > stewards/ops/outputs/oops.txt
ln -sf ../../../.env stewards/ops/outputs/env-link
out="$(organism artifact list steward-ops)"
check "artifact list has the report" contains "$out" "stewards/ops/outputs/reports/march.md"
check_not "parent list excludes the child's files" contains "$out" "sub-billing/outputs/inv.md"
check_not "list excludes the .env symlink" contains "$out" "env-link"
check "artifact read" bash -c '[ "$(organism artifact read steward-ops stewards/ops/outputs/reports/march.md)" = "march report" ]'
check_rc "read a file holding a .env value refused" 1 organism artifact read steward-ops stewards/ops/outputs/oops.txt
check_rc "read through a symlink to .env refused" 1 organism artifact read steward-ops stewards/ops/outputs/env-link
check_rc "read .env refused" 1 organism artifact read root .env
check_rc "read the signing key refused" 1 organism artifact read root .organism/urgent_hmac.key
check_rc "read another member's file refused" 1 organism artifact read sub-support stewards/ops/sub-roots/sub-billing/outputs/inv.md
check_rc "path traversal refused" 1 organism artifact read sub-billing stewards/ops/sub-roots/sub-billing/../../../../.env
check_rc "root cannot read a steward's files" 1 organism artifact read root stewards/ops/outputs/reports/march.md
printf 'x' > stewards/ops/outputs/env.gz; echo '{}' > stewards/ops/outputs/gcp-service-account.json; echo k > stewards/ops/outputs/sa.json
echo "GOOGLE_SA_FILE=stewards/ops/outputs/sa.json" >> .env
out="$(organism artifact list steward-ops)"
check_not "archives are not artifacts" contains "$out" "env.gz"
check_not "credential-named files are not artifacts" contains "$out" "service-account"
check_not "a file named by a .env path is not an artifact" contains "$out" "outputs/sa.json"
check_rc "read of a .env-named file refused" 1 organism artifact read steward-ops stewards/ops/outputs/sa.json
check "child reads its own" organism artifact read sub-billing stewards/ops/sub-roots/sub-billing/outputs/inv.md
check "new members get outputs/" test -d stewards/ops/sub-roots/sub-support/outputs

# --- event journal
organism urgent send sub-billing --message "read the tax wall" >/dev/null; rm -f walls/URGENT_sub-billing.json
out="$(organism events --limit 500 --json)"
for k in wall_written wall_status decision watered session_exited stop_requested stopped speciated urgent_sent; do
  check "journal has $k" contains "$out" "\"kind\": \"$k\""
done
organism surprise file --originator sub-billing --direction "new tax rule" --urgency elevated --affects sub-billing --anti-binder "ignore it" >/dev/null
check "journal has surprise_filed" bash -c 'organism events --kind surprise_filed --json | grep -q "new tax rule\|surprise_filed"'
last="$(organism events --limit 1 --json | jq -r .id)"
organism wall write --from steward-ops --to sub-billing --type NOTE --message hi "${ab[@]}" >/dev/null
out="$(organism events --since "$last" --json)"
check "since returns only newer events" test "$(wc -l <<<"$out")" = 1
check "event ids are byte offsets" bash -c "head -c \$(( $(jq -r .id <<<"$out") )) .organism/events.jsonl | tail -c 1 | od -An -c | grep -q '\\\\n'"
check "decision event names the owner" bash -c 'organism events --kind decision --json --limit 1 | jq -e ".by==\"owner\" and .via==\"cli\""'

# --- registry CLI (generated)
check "call --list" bash -c 'organism call --list | grep -q "OWNER_ONLY decide"'
check "call a READ verb" bash -c 'organism call pending_decisions | jq -e ".decisions | type == \"array\""'
check "call a verb with params" bash -c 'organism call member_status --member sub-billing | jq -e ".id==\"sub-billing\""'
check_rc "call unknown param refused" 1 organism call member_status --nope x
check "snapshot" bash -c 'organism snapshot | jq -e ".members | length == 4"'
done_t
