#!/usr/bin/env bash
# operations: CLI surface, cron print/install guard, wake (dry run + apply via stub), drift sensor, host watchdog,
# agents-md repair, backup + restore (plain; encrypted when gpg is present).
source "$(dirname "$0")/lib.sh"
check "organism help" organism help
check_rc "unknown command" 2 organism nope
for c in init doctor speciate water wall surprise patch archive refresh prune urgent rules hooks agents-md wake cron backup decide stop artifact events usage serve mcp call; do
  check "$c --help" organism $c --help
done
new_org zeta
grow_ops >/dev/null
out="$(organism cron print)"
check "cron print has refresh every 15 min" contains "$out" "*/15 * * * *"
check "cron print uses absolute organism path" contains "$out" "ORGANISM_ROOT=$PWD"
check_rc "cron install needs --yes" 2 organism cron install
export STUB_CRONTAB_FILE="$T_TMP/crontab"; printf '0 1 * * * echo mine\n' > "$STUB_CRONTAB_FILE"
check "cron install --yes (stub crontab)" organism cron install --yes
check "cron block installed" grep -q "organism refresh" "$STUB_CRONTAB_FILE"
check "existing cron line kept" grep -q "echo mine" "$STUB_CRONTAB_FILE"
organism cron install --yes >/dev/null
check "install is idempotent" test "$(grep -c '# BEGIN organism' "$STUB_CRONTAB_FILE")" = 1
check "cron remove --yes" organism cron remove --yes
check_not "block removed" grep -q "organism refresh" "$STUB_CRONTAB_FILE"
check "other line still kept" grep -q "echo mine" "$STUB_CRONTAB_FILE"
# wake: an old pending wall to sub-support, nobody running
wf="$(organism wall write --from steward-ops --to sub-support --type REQUEST --cite F-CT-6 --anti-binder a --why-rejected b --resurrection c --message 'answer ticket 7')"
jq '.created_at = "2026-01-01T00:00:00Z"' "$wf" > w.tmp && mv w.tmp "$wf"
jq '.created_at = (now - 7200 | strftime("%Y-%m-%dT%H:%M:%SZ"))' "$wf" > w.tmp && mv w.tmp "$wf"
out="$(organism wake)"
check "wake dry run picks sub-support" contains "$out" "would start sub-support"
check "dry run starts nothing" test ! -e stewards/ops/sub-roots/sub-support/ok.txt
out="$(organism wake --apply)"
sleep 2
check "wake --apply started it" contains "$out" "started sub-support"
check "stub session ran" test -e stewards/ops/sub-roots/sub-support/ok.txt
check "wake does not repeat within a day" bash -c '! organism wake | grep -q sub-support'
# drift sensor: sub-billing writes walls without rule ids
for i in 1 2 3; do organism wall write --from sub-billing --to steward-ops --type NOTE --cite "see notes" --anti-binder a --why-rejected b --resurrection c >/dev/null; done
out="$(organism sensors drift)"
check "drift flags missing rule citations" contains "$out" "BREACH citations"
check "drift filed one surprise" test "$(ls surprises/root/*drift-sub-billing-citations*.json | wc -l)" = 1
organism sensors drift >/dev/null
check "repeat raises the count, no new file" test "$(jq -r .count surprises/root/*drift-sub-billing-citations*.json)" = 2
# host watchdog (thresholds forced)
check_rc "host watchdog breach on impossible memory floor" 1 env ORGANISM_WATCH_MIN_MEM_MB=999999999 organism sensors host
check "host breach filed as critical surprise" bash -c 'jq -e ".urgency == \"critical\"" surprises/root/*host-memory*.json'
check "watchdog liveness log" test -s logs/host_watchdog.jsonl
# agents-md
rm stewards/ops/AGENTS.md
check_rc "agents-md report finds the missing mirror" 1 organism agents-md --report
check "agents-md repairs it" organism agents-md
check "mirror back" test "$(readlink stewards/ops/AGENTS.md)" = CLAUDE.md
# backup / restore (plain: keys left out)
echo 'SOME_KEY=not-a-real-secret' >> .env
check "backup plain" organism backup --dest "$T_TMP/bk"
arc="$(ls "$T_TMP"/bk/organism-zeta-*.tar.gz | head -1)"
check "sidecar written" test -f "$arc.json"
sleep 1; organism backup --dest "$T_TMP/bk" >/dev/null; sleep 1
check "backup --keep 1" organism backup --dest "$T_TMP/bk" --keep 1
check "only one archive kept" test "$(ls "$T_TMP"/bk/*.tar.gz | wc -l)" = 1
arc="$(ls "$T_TMP"/bk/organism-zeta-*.tar.gz | head -1)"
check_not "plain backup holds no .env" bash -c "tar tzf '$arc' | grep -qx .env"
check "restore" organism restore "$arc" --into "$T_TMP/restored"
check "restored registry valid" env ORGANISM_ROOT="$T_TMP/restored" organism registry validate
check "restored hooks point at the new place" grep -q "$T_TMP/restored" "$T_TMP/restored/.claude/settings.json"
check_rc "restore into a non-empty dir refused" 1 organism restore "$arc" --into "$T_TMP/restored"
printf 'x' >> "$arc"
check_rc "damaged archive refused" 1 organism restore "$arc" --into "$T_TMP/restored2"
if command -v gpg >/dev/null; then
  export GNUPGHOME="$T_TMP/gnupg"; mkdir -m 700 -p "$GNUPGHOME"
  printf 'test passphrase\n' > "$T_TMP/pass"
  check "backup encrypted" organism backup --dest "$T_TMP/bk2" --passphrase-file "$T_TMP/pass"
  arc2="$(ls "$T_TMP"/bk2/*.gpg | head -1)"
  check "restore encrypted" organism restore "$arc2" --into "$T_TMP/restored3" --passphrase-file "$T_TMP/pass"
  check "encrypted backup carried .env" grep -q SOME_KEY "$T_TMP/restored3/.env"
  check ".env restored with mode 600" test "$(stat -c %a "$T_TMP/restored3/.env")" = 600
  gpgconf --kill gpg-agent >/dev/null 2>&1 || true
fi
# env-example / smoke dispatch to integrations (unit B) or a clear message
out="$(organism env-example 2>&1)"; rc=$?
if [[ $rc == 0 ]] || contains "$out" "integrations not installed"; then pass "env-example runs or says not installed"
else failt "env-example runs or says not installed"; fi
done_t
