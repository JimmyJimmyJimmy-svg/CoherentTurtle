#!/usr/bin/env bash
# organism doctor — checks that cost nothing and change nothing. Exit 1 if any FAIL (WARN does not fail).
#   tools      bash, jq, python3 (>= 3.8), curl, flock, setsid (required; flock and setsid not on macOS); git, gpg,
#              crontab (optional)
#   pipes      which agent CLIs are installed, and signs that each is logged in (files / keys present; no API call)
#   organism   registry valid (bounds, owns, dirs), charters + AGENTS.md mirrors, rules copies current, hooks current,
#              .env mode 600, URGENT key present, root binder filled in, uncertified members, sensor liveness
#   keys       for each integration: which of its keys are missing from .env (names only, never values)
set -uo pipefail
HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}" 2>/dev/null || printf %s "${BASH_SOURCE[0]}")")" && pwd)"
# shellcheck source=../../lib/common.sh
source "$HERE/../../lib/common.sh"
[[ "${1:-}" == -h || "${1:-}" == --help ]] && { sed -n '2,8p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0; }
PY="python3 -B"; FAILS=0; WARNS=0
ok()   { printf '  ok    %s\n' "$*"; }
warn() { printf '  WARN  %s\n' "$*"; WARNS=$((WARNS+1)); }
fail() { printf '  FAIL  %s\n' "$*"; FAILS=$((FAILS+1)); }

echo "tools"
DARWIN=0; [[ "$(uname -s)" == Darwin ]] && DARWIN=1
need="bash jq python3 curl flock setsid"; ((DARWIN)) && need="bash jq python3 curl"   # macOS: lib/portable.py
for c in $need; do
  have_real "$c" && ok "$c" || fail "$c not found$( ((DARWIN)) && [[ $c == jq || $c == python3 ]] && printf ' (./install.sh fetches it into the toolkit)')"
done
if have_real python3 && python3 -c 'import sys; sys.exit(sys.version_info < (3, 8))' 2>/dev/null; then
  ok "python3 >= 3.8: $(python3 -B "$KIT/lib/install/local_model.py" pyinfo "$KIT" 2>/dev/null || python3 -V 2>&1)"
else fail "python3 >= 3.8 needed"; fi
if ((DARWIN)) && [[ -n "${ORGANISM_TURN:-}${ORGANISM_MEMBER:-}" ]]; then
  # review R3-2: inside a turn the probe's test program would be a process of the turn, and the turtle could take it
  # for a second AI session. Run doctor outside a turn for this check.
  printf '  --    process facts: not checked inside a turn (run organism doctor in your own terminal)\n'
elif ((DARWIN)) && have_real python3; then     # macOS: can the toolkit see what the one-session check needs?
  st="$(python3 -B "$KIT/lib/organism_proc.py" selftest 2>/dev/null)"
  if grep -q '"all_ok": true' <<<"$st" && grep -q '"environ_agent": null' <<<"$st" && ls "$HOME"/.local/share/seedling/opencode/*/*/opencode >/dev/null 2>&1; then
    warn "process facts readable, but whether macOS shows OpenCode's environment could not be checked (python3 $KIT/lib/organism_proc.py selftest)"
  elif grep -q '"all_ok": true' <<<"$st"; then ok "process facts readable (program, folder, environment, parent)"
  else fail "this Mac does not show the toolkit enough about processes for the one-session check (python3 $KIT/lib/organism_proc.py selftest)"; fi
fi
opt="gpg crontab"; ((DARWIN)) && opt="gpg"    # macOS: a launchd agent restarts a stuck turtle, not cron
for c in $opt; do command -v "$c" >/dev/null 2>&1 && ok "$c (optional)" || warn "$c not found (optional)"; done
# git: not needed to run; without it there is no organism history and .patch files in patch bundles cannot be applied
have_real git && ok "git (optional)" || printf '  --    git not installed (optional: organism history, patch files)\n'

ROOT=""
if ROOT="$(org_root 2>/dev/null)"; then :; else ROOT=""; fi
# same rule as lib/common.sh load_env: a key counts as set when some line gives it a non-empty value (quotes/space trimmed)
envhas() { [[ -n "$ROOT" && -f "$ROOT/.env" ]] && grep -Eq "^[[:space:]]*(export[[:space:]]+)?$1=[[:space:]]*[\"']?[^[:space:]\"']" "$ROOT/.env"; }

# envval NAME: NAME's value as the turtle and water.sh see it: the environment wins, else the last non-empty line for
# NAME in the organism's .env (same rule as lib/common.sh load_env). Used for the *_BIN program paths only.
envval() {
  local v="${!1:-}"
  if [[ -z "$v" && -n "$ROOT" && -f "$ROOT/.env" ]]; then
    v="$(tr -d '\r' < "$ROOT/.env" | grep -E "^[[:space:]]*(export[[:space:]]+)?$1=" \
      | sed -E "s/^[[:space:]]*(export[[:space:]]+)?$1=//; s/^[[:space:]]+//; s/[[:space:]]+\$//; s/^\"(.*)\"\$/\\1/; s/^'(.*)'\$/\\1/" \
      | grep -v '^$' | tail -1)"
  fi
  printf '%s' "$v"
}

echo "pipes (installed / logged in; no API calls)"
pipe_line() {  # name VAR default auth-description auth-ok
  local name="$1" var="$2" bin how="$4" authok="$5" from
  bin="$(envval "$var")"; from=""
  [[ -n "$bin" && -z "${!var:-}" ]] && from=" ($var in $ROOT/.env)"
  [[ -n "$bin" ]] || bin="$3"
  if command -v "$bin" >/dev/null 2>&1; then
    if [[ "$authok" == 1 ]]; then ok "$name: $bin found$from; $how"; else warn "$name: $bin found$from; not logged in ($how)"; fi
  elif [[ -n "$from" || -n "${!var:-}" ]]; then
    warn "$name: $var is $bin$from, but no program is there (run ./install.sh again, or fix $var)"
  else
    printf '  --    %s: %s not installed (optional)\n' "$name" "$bin"
  fi
}
a=0; [[ -s "$HOME/.claude/.credentials.json" || -s "$HOME/.claude.json" ]] || envhas ANTHROPIC_API_KEY && a=1
pipe_line claude CLAUDE_BIN claude "login in ~/.claude or ANTHROPIC_API_KEY in .env" $a
a=0; [[ -s "$HOME/.codex/auth.json" ]] && a=1
pipe_line codex CODEX_BIN codex "~/.codex/auth.json (printenv OPENAI_API_KEY | codex login --with-api-key)" $a
a=0; envhas GEMINI_API_KEY || [[ -n "${GEMINI_API_KEY:-}" ]] && a=1
pipe_line gemini GEMINI_BIN gemini "GEMINI_API_KEY in .env" $a
pipe_line antigravity AGY_BIN agy "GEMINI_API_KEY in .env (AGY_AUTH=apikey) or a signed-in account" $a
# open: which endpoint the organism's open pipe uses (the turtle's own when the organism runs in turtle mode on open)
how="endpoint from lib/pipes/open_endpoints.json (check: organism water <id> --pipe open --dry-run)"
if [[ -n "$ROOT" ]]; then
  epl="$($PY "$KIT/lib/model_probe.py" endpoint "$ROOT" 2>/dev/null)" && [[ -n "$epl" ]] && how="$epl"
fi
pipe_line open OPENCODE_BIN opencode "$how" 1

echo "organism"
if [[ -z "$ROOT" ]]; then
  warn "not inside an organism (run: organism init <dir>)"
else
  ok "root: $ROOT"
  kit_rec="$(jq -r '.kit // empty' "$ROOT/.organism/organism.json" 2>/dev/null)"
  [[ "$kit_rec" == "$KIT" ]] && ok "toolkit path matches organism.json" \
    || warn "organism.json records kit $kit_rec but this toolkit is $KIT (moved? run: organism hooks install)"
  out="$($PY "$KIT/core/registry/registry.py" validate 2>&1)" && ok "registry valid" || fail "registry: $(tr '\n' ';' <<<"$out")"
  out="$($PY "$KIT/core/speciate/agents_md.py" --report 2>&1)" && ok "AGENTS.md mirrors" \
    || warn "AGENTS.md: $(grep -v SYMLINK_OK <<<"$out" | tr '\n' ';') (fix: organism agents-md)"
  out="$($PY "$KIT/rules/render.py" check 2>&1)" && ok "rules copies current" || fail "rules: $(grep STALE <<<"$out" | tr '\n' ';') (fix: organism rules render)"
  out="$($PY "$KIT/core/hooks/install.py" install --check 2>&1)" && ok "hooks installed" || fail "hooks stale or missing (fix: organism hooks install)"
  if [[ -f "$ROOT/.env" ]]; then
    m="$(stat -c %a "$ROOT/.env" 2>/dev/null || stat -f %Lp "$ROOT/.env")"; [[ "$m" == 600 ]] && ok ".env mode 600" || fail ".env mode $m (fix: chmod 600 .env)"
  else warn "no .env"; fi
  klen="$(tr -d '[:space:]' < "$ROOT/.organism/urgent_hmac.key" 2>/dev/null | wc -c)"
  (( klen >= 32 )) && ok "URGENT signing key present" || fail "URGENT signing key missing or shorter than 32 characters (.organism/urgent_hmac.key)"
  grep -q 'REPLACE ME' "$ROOT/CLAUDE.md" 2>/dev/null && warn "root binder not written yet (edit CLAUDE.md and the registry binder)" || ok "root binder set"
  unc="$(jq -r '[.members[] | select(.kind != "root" and .status == "ACTIVE" and (.certification == null))] | map(.id) | join(",")' "$ROOT/.organism/registry.json")"
  [[ -z "$unc" ]] && ok "every member certified" || warn "uncertified members: $unc (organism speciate certify request ...)"
  out="$($PY "$KIT/core/pillars/wall.py" check 2>&1)" && ok "walls well-formed" || warn "$(tail -1 <<<"$out") (organism wall check)"
  ep=""; ep_new=0     # macOS: the turtle service's 5-minute check (launchd agent <label>.ensure) stands in for cron
  if ((DARWIN)); then
    oid="$($PY -c 'import sys; sys.path.insert(0, sys.argv[1]); import slot; from pathlib import Path
print(slot.org_id(Path(sys.argv[2])))' "$KIT/core/turtle" "$ROOT" 2>/dev/null)"
    ep="$HOME/Library/LaunchAgents/to.organism.turtle.$oid.ensure.plist"
    [[ -f "$ep" && $(( $(date +%s) - $(stat -c %Y "$ep" 2>/dev/null || stat -f %m "$ep") )) -lt 900 ]] && ep_new=1
  fi
  for s in walls patches surprises archive; do
    f="$ROOT/$s/state.json"
    if [[ ! -f "$f" ]]; then warn "$s/state.json missing (organism refresh)"
    elif [[ $(( $(date +%s) - $(stat -c %Y "$f" 2>/dev/null || stat -f %m "$f") )) -gt 3600 ]]; then
      if ! ((DARWIN)); then warn "$s/state.json older than 1 h (cron not running? organism cron print)"
      elif ((ep_new)); then printf '  --    %s/state.json: the turtle service was just installed; its 5-minute check refreshes it soon\n' "$s"
      elif [[ -f "$ep" ]]; then warn "$s/state.json older than 1 h, though the turtle service is installed (organism refresh now; organism turtle install repairs the service)"
      else warn "$s/state.json older than 1 h (organism refresh now; on a Mac the turtle service refreshes it every 15 minutes: organism turtle install, once turtle mode is on)"; fi
    else ok "$s/state.json fresh"; fi
  done
  wd="$ROOT/logs/host_watchdog.jsonl"
  if [[ -f "$wd" && $(( $(date +%s) - $(stat -c %Y "$wd" 2>/dev/null || stat -f %m "$wd") )) -lt 3600 ]]; then ok "host watchdog alive"
  elif ((DARWIN)); then
    # macOS has no cron here (a user crontab makes macOS ask for permission): the turtle service's 5-minute check
    # (launchd agent <label>.ensure) runs the watchdog
    if ((ep_new)); then
      printf '  --    host watchdog: the turtle service was just installed; its 5-minute check runs it soon\n'
    elif [[ -f "$ep" ]]; then
      warn "host watchdog has not run in the last hour, though the turtle service is installed (organism sensors host runs it now; organism turtle install repairs the service)"
    else printf '  --    host watchdog: on a Mac it runs with the turtle service (organism turtle install, once turtle mode is on)\n'; fi
  else warn "host watchdog has not run in the last hour (organism cron install --yes)"; fi
  # the local model server, asked the way the turtle asks (with its key when it has one; GET /models costs nothing)
  while IFS= read -r l; do
    case "$l" in "ok "*) ok "${l#ok }" ;; "warn "*) warn "${l#warn }" ;; "fail "*) fail "${l#fail }" ;; "-- "*) printf '  --    %s\n' "${l#-- }" ;; esac
  done < <($PY "$KIT/lib/model_probe.py" doctor "$ROOT" 2>/dev/null)
  crit="$(jq -r '.open_by_urgency.critical // 0' "$ROOT/surprises/state.json" 2>/dev/null || echo 0)"
  [[ "$crit" == 0 ]] && ok "no open critical surprises" || warn "$crit open critical surprise(s): organism surprise list"
fi

echo "keys (names only)"
if [[ -z "$ROOT" ]]; then
  printf '  --    (inside an organism only)\n'
else
  shopt -s nullglob; any=0
  for ex in "$KIT"/integrations/*/env.example; do
    any=1; name="$(basename "$(dirname "$ex")")"; miss=()
    while IFS= read -r line; do
      [[ "$line" =~ ^[[:space:]]*([A-Z][A-Z0-9_]*)= ]] || continue
      envhas "${BASH_REMATCH[1]}" || miss+=("${BASH_REMATCH[1]}")
    done < "$ex"
    if ((${#miss[@]})); then printf '  --    %s: not set: %s\n' "$name" "${miss[*]}"; else ok "$name: all keys set"; fi
  done
  ((any)) || printf '  --    no integrations installed\n'
fi

echo "doctor: $FAILS fail, $WARNS warn"
(( FAILS == 0 ))
