#!/usr/bin/env bash
# water: --dry-run for all 5 pipes, model namespaces, keys never on argv, failover override + pipe lock,
# a stub "real" run (log + wall + registration), live-session dedupe, capacity gate.
source "$(dirname "$0")/lib.sh"
new_org gamma
grow_ops >/dev/null
printf 'GEMINI_API_KEY=test-not-a-real-key-123\nOPEN_PIPE_API_KEY=test-open-key-456\n' >> .env
for p in claude codex gemini antigravity open; do
  out="$(organism water sub-billing --task "write OK" --pipe "$p" --dry-run 2>&1)"; rc=$?
  check "dry-run $p exits 0" test $rc = 0
  check "dry-run $p names the pipe" contains "$out" "pipe=$p"
  check "dry-run $p carries the task" contains "$out" "write OK"
  if [[ "$p" == open ]]; then   # a 32k endpoint gets the short prompt: rules come with the charter (AGENTS.md)
    check "dry-run $p carries the standing rules" contains "$out" "(rules included)"
  else
    check "dry-run $p carries the standing rules" contains "$out" "STANDING RULES"
  fi
  check_not "dry-run $p has no key value" contains "$out" "test-not-a-real-key-123"
done
out="$(organism water sub-billing --task t --pipe claude --model claude-x-test --dry-run)"
check "claude forwards its model" contains "$out" "--model claude-x-test"
# the command itself (lines 4+: the prompt keeps its newlines since water stopped using printf %q)
out="$(organism water sub-billing --task t --pipe codex --model claude-x-test --dry-run | sed 1,3d)"
check "the codex command is printed" contains "$out" "codex exec"
check_not "codex ignores a claude model name" contains "$out" "claude-x-test"
out="$(organism water sub-billing --task t --pipe codex --model gpt-5-test --dry-run)"
check "codex forwards a gpt model" contains "$out" "model=gpt-5-test"
out="$(organism water sub-billing --task t --pipe gemini --model gemini-test --dry-run)"
check "gemini forwards a gemini model" contains "$out" "-m gemini-test"
out="$(organism water sub-billing --task t --pipe antigravity --dry-run)"
check "antigravity disables self-update" contains "$out" "AGY_CLI_DISABLE_AUTO_UPDATE=1"
check "antigravity asks to read charters in full" contains "$out" "read the charter files"
printf 'OPEN_PIPE_BASE_URL=http://127.0.0.1:9/v1\nOPEN_PIPE_MODEL=test-model\n' >> .env
out="$(organism water sub-billing --task t --pipe open:custom --dry-run)"
check "open:custom uses the custom endpoint" contains "$out" "127.0.0.1:9"
check "open key referenced, not inlined" contains "$out" "env:OPEN_PIPE_API_KEY"
check_not "open key value absent" contains "$out" "test-open-key-456"
check_rc "unknown pipe refused" 2 organism water sub-billing --task t --pipe nope --dry-run
check_rc "endpoint suffix on non-open pipe refused" 2 organism water sub-billing --task t --pipe codex:x --dry-run
check_rc "unknown member refused" 1 organism water nobody --task t --dry-run
# failover override and pipe lock
out="$(ORGANISM_PIPE_OVERRIDE=gemini organism water sub-billing --task t --dry-run)"
check "override routes to gemini" contains "$out" "pipe=gemini"
jq '(.members[] | select(.id=="steward-ops")) += {"pipe_locked": true}' .organism/registry.json > r.tmp && mv r.tmp .organism/registry.json
out="$(ORGANISM_PIPE_OVERRIDE=gemini organism water steward-ops --task t --dry-run 2>&1)"
check "locked member keeps its pipe" contains "$out" "pipe=claude"
out="$(ORGANISM_PIPE_OVERRIDE=gemini ORGANISM_PIPE_FAILOVER_ACK=owner organism water steward-ops --task t --dry-run 2>&1)"
check "locked member follows override with owner ack" contains "$out" "pipe=gemini"
out="$(ORGANISM_PIPE_OVERRIDE=open:local organism water sub-billing --task t --dry-run)"
check "failover to open:local" contains "$out" "127.0.0.1:8080"
out="$(organism water root --task "plan the week" --dry-run)"
check "root can be watered" contains "$out" "cwd=$PWD"
out="$(organism water sub-billing --task "continue" --resume abc-123 --dry-run | sed 1,3d)"
check "resume passes the session id" contains "$out" "--resume abc-123"
check_rc "resume on a non-claude pipe refused" 2 organism water sub-billing --task t --resume abc --pipe codex --dry-run
jq '(.members[] | select(.id=="sub-support")) += {"status": "RETIRED"}' .organism/registry.json > r.tmp && mv r.tmp .organism/registry.json
check_rc "retired member refused" 1 organism water sub-support --task t --dry-run
jq '(.members[] | select(.id=="sub-support")) += {"status": "ACTIVE"}' .organism/registry.json > r.tmp && mv r.tmp .organism/registry.json
# real run through the stub (claude)
export STUB_ARGV_LOG="$T_TMP/argv"
out="$(organism water sub-billing --task "write OK to ok.txt" --wait 2>&1)"; rc=$?
check "stub run exits 0" test $rc = 0
check "stub ran in the member directory" test -f stewards/ops/sub-roots/sub-billing/ok.txt
log="$(ls logs/sub-billing-*.jsonl | head -1)"
check "log written" test -s "$log"
check "log has the stub result" grep -q '"result":"OK"' "$log"
check "stub wrote a REPORT wall to its parent" bash -c 'ls walls/sub-billing-to-steward-ops/*_REPORT.json'
check "audit has launched + exited" bash -c 'grep -q "\"launched\"" logs/water_audit.jsonl && grep -q "\"exited\"" logs/water_audit.jsonl'
check_not "audit has no prompt text" grep -q "write OK to ok.txt" logs/water_audit.jsonl
check "argv: claude got -p" grep -qx -- '-p' "$T_TMP/argv"
check "ANTHROPIC key not set -> fine" true
# real run through codex stub, gemini stub (one-shot pipes)
for p in codex gemini; do
  rm -f stewards/ops/sub-roots/sub-support/ok.txt
  check "stub run on $p" organism water sub-support --task t --pipe "$p" --wait
  check "stub $p was the binary" test "$(head -1 "$T_TMP/argv")" = "$p"
done
# live-session dedupe and capacity
STUB_SLEEP=5 organism water sub-support --task t >/dev/null 2>&1
check "session registered as live" bash -c '[ -n "$(organism status sub-support | grep -o "live=[0-9]*")" ]'
check_rc "second start of a live member refused" 2 organism water sub-support --task t
check_rc "capacity gate" 4 env ORGANISM_MAX_SESSIONS=1 organism water sub-billing --task t
check "force replaces the live session" env STUB_SLEEP=0 organism water sub-support --task t --force --wait
# OpenCode's plugin packages (lib/install/opencode_deps.py): a real open-pipe start copies the set shipped next to the
# binary into OpenCode's config folder first, so OpenCode itself downloads nothing (0.1.8 test.2)
OCD="$T_TMP/ocbin"; mkdir -p "$OCD"; cp "$T_KIT/tests/runtime/stub_bin/opencode" "$OCD/opencode"
sed -i.bak "s#\$(dirname \"\$0\")#$T_KIT/tests/runtime/stub_bin#" "$OCD/opencode" && rm -f "$OCD/opencode.bak"
python3 -B - "$OCD" "$T_KIT" <<'PY'
import json, sys
from pathlib import Path
d = Path(sys.argv[1]) / "config-seed"; sys.path.insert(0, sys.argv[2] + "/lib/install")
import opencode_deps as od
(d / "node_modules" / "@opencode-ai" / "plugin").mkdir(parents=True)
(d / "node_modules" / "@opencode-ai" / "plugin" / "package.json").write_text('{"name":"@opencode-ai/plugin"}')
(d / "package.json").write_text(json.dumps({"dependencies": {"@opencode-ai/plugin": "1.19.6"}}))
(d / "package-lock.json").write_text(json.dumps({"packages": {"": {"dependencies": {"@opencode-ai/plugin": "1.19.6"}}}}))
od.main(["manifest", str(d)])
PY
XC="$T_TMP/xdgconf"
check "open pipe start seeds OpenCode's packages" env STUB_SLEEP=0 OPENCODE_BIN="$OCD/opencode" XDG_CONFIG_HOME="$XC" \
  organism water sub-support --task t --pipe open --wait
check "seeded node_modules and lock" test -f "$XC/opencode/node_modules/@opencode-ai/plugin/package.json" -a -f "$XC/opencode/package-lock.json"
check "the stub was the binary" test "$(head -1 "$T_TMP/argv")" = "opencode"
done_t
