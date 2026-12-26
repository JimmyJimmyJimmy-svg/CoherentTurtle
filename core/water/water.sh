#!/usr/bin/env bash
# organism water <member-id> --task "..." | --task-file F  [--pipe P] [--model M] [--resume SID]
#                [--dry-run] [--wait] [--force] [--no-rules]
#
# Starts one agent session for a registered member: the one launch gate for every pipe.
#   pipe   --pipe > $ORGANISM_PIPE_OVERRIDE (failover switch) > the member's registry `pipe` (claude | codex | gemini |
#          antigravity | open | open:<endpoint>). A member with "pipe_locked": true keeps its pipe under an override
#          unless ORGANISM_PIPE_FAILOVER_ACK=owner.
#   model  --model > the member's registry `model` > the pipe CLI's default. Each adapter forwards only names in its
#          own namespace (lib/pipes/*.sh).
#   prompt identity + reading order + channels + canon pre-flight + standing rules + task (core/water/prompt.py).
#   --dry-run   print the exact command (prompt included) and working directory; start nothing; load no keys.
#   --wait      stay in the foreground until the session exits and return its exit code (default: background).
#   --force     stop a live session of the same member first (TERM, then KILL after 10 s).
#   --resume    continue an existing Claude Code session (claude pipe only).
# Gates before a real start: one live session per member (exit 2), at most $ORGANISM_MAX_SESSIONS live sessions in
# the organism (default 4; exit 4), at least $ORGANISM_MIN_FREE_MB MB of free memory (default 500; exit 3).
# Turtle mode (`organism turtle on`): a real start needs the turtle loop's one-time ticket; without it the request is
# queued for the loop (exit 0, "queued for the turtle"); with it but anything else of the organism alive: exit 5.
# Real runs log to logs/<member>-<stamp>.jsonl, register in .organism/run/active.json, append to
# logs/water_audit.jsonl (no prompt text, no key values) and .organism/events.jsonl, and run under run_session.py
# (heartbeat, usage ledger logs/usage.jsonl, exit record). Only the keys the pipe needs are exported from .env.
set -euo pipefail
HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}" 2>/dev/null || printf %s "${BASH_SOURCE[0]}")")" && pwd)"
# shellcheck source=../../lib/common.sh
source "$HERE/../../lib/common.sh"
PY="python3 -B"

usage() { sed -n '2,20p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }
[[ $# -eq 0 || "$1" == -h || "$1" == --help ]] && { usage; [[ $# -eq 0 ]] && exit 2; exit 0; }

MEMBER="$1"; shift
TASK=""; TASK_FILE=""; PIPE_ARG=""; MODEL_ARG=""; RESUME=""; DRY=0; WAIT=0; FORCE=0; NORULES=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --task) TASK="$2"; shift 2 ;;
    --task-file) TASK_FILE="$2"; shift 2 ;;
    --pipe) PIPE_ARG="$2"; shift 2 ;;
    --model) MODEL_ARG="$2"; shift 2 ;;
    --resume) RESUME="$2"; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    --wait) WAIT=1; shift ;;
    --force) FORCE=1; shift ;;
    --no-rules) NORULES="--no-rules"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown argument: ${1} (see organism water --help)" 2 ;;
  esac
done
[[ -n "$TASK" || -n "$TASK_FILE" ]] || die "--task or --task-file is required" 2

ROOT="$(org_root)"; export ORGANISM_ROOT="$ROOT"
REGPY="$KIT/core/registry/registry.py"
mjson="$($PY "$REGPY" get "$MEMBER")" || exit 1
mget() { jq -r "$1 // empty" <<<"$mjson"; }
MDIR="$ROOT/$(mget .dir)"; MSTATUS="$(mget .status)"; MPIPE="$(mget .pipe_effective)"; MMODEL="$(mget .model)"
LOCKED="$(mget .pipe_locked)"
[[ "$MSTATUS" == RETIRED ]] && die "member $MEMBER is RETIRED"
[[ -d "$MDIR" ]] || die "member directory missing: $MDIR"

# Non-secret pipe settings may live in .env; read only these names (existing environment wins).
envsel() {  # print NAME\0VALUE\0 for each requested name present in the environment or .env (values never echoed)
  $PY - "$ROOT/.env" "$@" <<'PY'
import os, re, sys
f, names = sys.argv[1], sys.argv[2:]
envf = {}
try:
    for l in open(f):
        m = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$", l.rstrip("\n"))
        if m:
            v = m[2].strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'": v = v[1:-1]
            if v: envf[m[1]] = v    # last non-empty wins; empty = unset (same rule as lib/common.sh)
except OSError:
    pass
for n in names:
    v = os.environ.get(n) or envf.get(n)
    if v:
        sys.stdout.write(f"{n}\0{v}\0")
PY
}
export_from_env() { local k v; while IFS= read -r -d '' k && IFS= read -r -d '' v; do export "$k=$v"; done < <(envsel "$@"); }
export_from_env CLAUDE_USE_SUBSCRIPTION CLAUDE_BIN CODEX_BIN GEMINI_BIN AGY_BIN AGY_AUTH AGY_MODEL OPENCODE_BIN \
  OPEN_PIPE_ENDPOINT ORGANISM_MAX_SESSIONS ORGANISM_MIN_FREE_MB ORGANISM_WEB_SEARCH ORGANISM_WEB_FETCH

PIPE="${PIPE_ARG:-${ORGANISM_PIPE_OVERRIDE:-$MPIPE}}"; PIPE="${PIPE:-claude}"
if [[ -z "$PIPE_ARG" && -n "${ORGANISM_PIPE_OVERRIDE:-}" && "$LOCKED" == true && "$PIPE" != "$MPIPE" \
      && "${ORGANISM_PIPE_FAILOVER_ACK:-}" != owner ]]; then
  log "$MEMBER is pipe_locked to $MPIPE; ignoring ORGANISM_PIPE_OVERRIDE=$ORGANISM_PIPE_OVERRIDE (set ORGANISM_PIPE_FAILOVER_ACK=owner to override)"
  PIPE="$MPIPE"
fi
BASE="${PIPE%%:*}"; ENDPOINT=""; [[ "$PIPE" == *:* ]] && ENDPOINT="${PIPE#*:}"
case "$BASE" in claude|codex|gemini|antigravity|open) ;; *) die "unknown pipe '$PIPE'" 2 ;; esac
[[ -n "$ENDPOINT" && "$BASE" != open ]] && die "only the open pipe takes an endpoint suffix (got '$PIPE')" 2
[[ -n "$RESUME" && "$BASE" != claude ]] && die "--resume works on the claude pipe only" 2
MODEL="${MODEL_ARG:-$MMODEL}"

# The session's context budget, read once (lib/context_budget.py: what the model holds, asked from the engine, minus
# the buffer): the prompt, the OpenCode config and the session runner then use the same numbers.
ORGANISM_CONTEXT_BUDGET="$(ORGANISM_CONTEXT_BUDGET= $PY "$KIT/lib/context_budget.py" --dispatch "$ROOT" "$PIPE" "${MODEL:-}" 2>/dev/null || true)"
export ORGANISM_CONTEXT_BUDGET
TMPD="$(mktemp -d)"; trap 'rm -rf "$TMPD"' EXIT
if [[ -n "$TASK_FILE" ]]; then cp "$TASK_FILE" "$TMPD/task"; else printf '%s' "$TASK" > "$TMPD/task"; fi
if [[ -n "$RESUME" ]]; then PROMPT="$(cat "$TMPD/task")"
else PROMPT="$($PY "$HERE/prompt.py" "$MEMBER" "$TMPD/task" $NORULES --pipe "$PIPE")"; fi

# shellcheck source=/dev/null
source "$KIT/lib/pipes/$BASE.sh"
DISPATCH_CMD=(); DISPATCH_KEYS=()
export ORGANISM_PLAN_MEMBER="$MEMBER"     # open_config.py: a planner may not write its open parts' files (plan_gate)
case "$BASE" in
  claude) build_cmd_claude "$MODEL" "$PROMPT" "$ROOT" "$RESUME" ;;
  open)   build_cmd_open "$MODEL" "$PROMPT" "$ROOT" "$ENDPOINT" || exit 1 ;;
  *)      "build_cmd_$BASE" "$MODEL" "$PROMPT" "$ROOT" || exit 1 ;;
esac

STAMP="$(utc_stamp)"; LOG="$ROOT/logs/$MEMBER-$STAMP.jsonl"
if [[ "$DRY" -eq 1 ]]; then
  echo "DRY-RUN member=$MEMBER pipe=$PIPE model=${MODEL:-<cli default>} cwd=$MDIR"
  echo "keys exported on a real run (names only): ${DISPATCH_KEYS[*]:-none}"
  echo "log on a real run: $LOG"
  # Shell-quoted without printf %q: macOS bash 3.2's %q escapes each byte of a UTF-8 character on its own and prints
  # invalid UTF-8 (mac-app runs 50008465000 / 50155834914, test_turtle.py UnicodeDecodeError). Plain words stay bare.
  sq="'"; esq="'\\''"
  for a in "${DISPATCH_CMD[@]}"; do
    if [[ -n "$a" && "$a" =~ ^[A-Za-z0-9_./:=,@+%-]+$ ]]; then printf '%s ' "$a"; else printf "'%s' " "${a//$sq/$esq}"; fi
  done; echo
  exit 0
fi

# Coherent Turtle mode (organism.json run_mode=turtle): only the turtle loop starts sessions, one at a time. Any other
# real start (root, the console, wake, a member) becomes a queue entry for the loop (core/turtle/turtle.py gate).
if [[ "$(jq -r '.run_mode // empty' "$ROOT/.organism/organism.json" 2>/dev/null)" == turtle ]] \
   || { [[ -d "$ROOT/.organism/turtle" ]] && $PY "$KIT/core/turtle/turtle.py" active; }; then
  [[ "$FORCE" -eq 1 ]] && die "--force is not available in turtle mode (use: organism turtle stop-turn)" 2
  export ORGANISM_MAX_SESSIONS=1
  grc=0; $PY "$KIT/core/turtle/turtle.py" gate "$MEMBER" || grc=$?
  if [[ "$grc" -eq 10 ]]; then
    $PY "$KIT/core/turtle/turtle.py" enqueue "$MEMBER" --task-file "$TMPD/task" --by "${ORGANISM_MEMBER:-${ORGANISM_ACTOR:-cli}}"
    exit 0
  elif [[ "$grc" -ne 0 ]]; then
    die "turtle: another session of this organism is still running; not started" 5
  fi
fi

require_cmd "${DISPATCH_CMD[0]}"
if [[ "${DISPATCH_CMD[0]}" == env ]]; then   # the real binary is the first word after env's options and VAR=value
  skip=0
  for w in "${DISPATCH_CMD[@]:1}"; do
    if (( skip )); then skip=0; continue; fi
    case "$w" in -u) skip=1 ;; -*|*=*) ;; *) require_cmd "$w"; AGENT_BIN="$w"; break ;; esac
  done
fi
# OpenCode installs its plugin packages from npm into its config folder on a first start (~120 MB, minutes, versions of
# that day). They ship pinned next to the binary (lib/install/opencode_deps.py): copy them in first, so a session
# downloads nothing. A folder that already has packages, or the person's own plugins, is left alone.
if [[ "$BASE" == open && -n "${AGENT_BIN:-}" ]]; then
  ocr="$($PY "$KIT/lib/install/opencode_deps.py" seed --bin "$AGENT_BIN" --cwd "$MDIR" 2>/dev/null || true)"
  case "$ocr" in *failed*|*bad-seed*) echo "water: $ocr (OpenCode may fetch its packages itself)" >&2 ;; esac
fi

mkdir -p "$ROOT/logs" "$ROOT/.organism/run"
SESS="$KIT/core/registry/sessions.py"
audit() {  # audit <event> [pid] [rc]
  $PY - "$ROOT/logs/water_audit.jsonl" "$1" "$MEMBER" "$PIPE" "${MODEL:-}" "${2:-}" "${3:-}" "$LOG" "$KIT/lib" "$ROOT" <<'PY'
import json, sys, time
f, ev, mem, pipe, model, pid, rc, log, lib, root = sys.argv[1:11]
e = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "event": ev, "member": mem, "pipe": pipe,
     "model": model or None, "log": log}
if pid: e["pid"] = int(pid)
if rc: e["rc"] = int(rc)
sys.path.insert(0, lib)
import organism_events as events
with events.open_append(f) as fh:          # never through a link a task left in logs/ (review M10 recheck)
    fh.write(json.dumps(e) + "\n")
kind = {"launched": "watered", "forced_stop": "stopped"}.get(ev, "water_refused" if ev.startswith("refused") else None)
if kind:
    events.emit(root, kind, member=mem, pipe=pipe, pid=int(pid) if pid else None,
                reason=ev if kind != "watered" else None, outcome="forced" if ev == "forced_stop" else None)
PY
}

exec 9>"$ROOT/.organism/run/water.lock"
# flock(1) and setsid(1) are util-linux; where they are missing (macOS) lib/portable.py does the same through Python
if command -v flock >/dev/null 2>&1 && [[ -z "${ORGANISM_FORCE_PORTABLE:-}" ]]; then
  flock -w 30 -x 9 || die "another start of this organism is stuck holding water.lock (30 s)" 6
elif [[ "${OSTYPE:-}" == msys* || "${OSTYPE:-}" == cygwin* ]]; then
  # Windows: a native Python cannot use this shell's descriptor 9, and the lock would end with it; a holder keeps
  # the lock until this shell (its Windows pid) ends (lib/portable.py hold)
  $PY "$KIT/lib/portable.py" hold "$ROOT/.organism/run/water.lock" "$(cat /proc/$$/winpid)" 30 "$TMPD/lock.ok" \
    </dev/null >/dev/null 2>&1 &
  for _ in $(seq 1 330); do [[ -e "$TMPD/lock.ok" || -e "$TMPD/lock.ok.fail" ]] && break; sleep 0.1; done
  [[ -e "$TMPD/lock.ok" ]] || die "another start of this organism is stuck holding water.lock (30 s)" 6
else
  $PY "$KIT/lib/portable.py" flock 9 30 || die "another start of this organism is stuck holding water.lock (30 s)" 6
fi
alive="$($PY "$SESS" alive "$MEMBER")"
if [[ -n "$alive" ]]; then
  if [[ "$FORCE" -ne 1 ]]; then
    audit refused_alive; die "member $MEMBER already has a live session (pid $alive); use --force to replace it, or 'organism urgent send $MEMBER' to reach it" 2
  fi
  for p in ${alive//,/ }; do kill -TERM -- "-$p" 2>/dev/null || kill -TERM "$p" 2>/dev/null || true; done
  for _ in $(seq 20); do [[ -z "$($PY "$SESS" alive "$MEMBER")" ]] && break; sleep 0.5; done
  for p in ${alive//,/ }; do kill -KILL -- "-$p" 2>/dev/null || kill -KILL "$p" 2>/dev/null || true; done
  audit forced_stop "${alive%%,*}"
fi
max="${ORGANISM_MAX_SESSIONS:-4}"; n="$($PY "$SESS" count)"
if (( n >= max )); then audit refused_capacity; die "$n live sessions (max $max, ORGANISM_MAX_SESSIONS); try again later" 4; fi
free_mb=""
[[ -r /proc/meminfo ]] && free_mb=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo 2>/dev/null)
# no MemAvailable (macOS has no /proc; Git for Windows' /proc/meminfo has no such line): the toolkit's own reader
[[ "$free_mb" =~ ^[0-9]+$ ]] || free_mb="$($PY "$KIT/lib/organism_proc.py" mem 2>/dev/null)"
[[ "$free_mb" =~ ^[0-9]+$ ]] || free_mb=999999
if (( free_mb < ${ORGANISM_MIN_FREE_MB:-500} )); then
  audit refused_memory; die "only ${free_mb} MB free memory (< ORGANISM_MIN_FREE_MB=${ORGANISM_MIN_FREE_MB:-500})" 3
fi

export_from_env ${DISPATCH_KEYS[@]+"${DISPATCH_KEYS[@]}"}
# codex exec reads CODEX_API_KEY; the console stores the OpenAI key as OPENAI_API_KEY (one name per provider)
[[ "$BASE" == codex && -z "${CODEX_API_KEY:-}" && -n "${OPENAI_API_KEY:-}" ]] && export CODEX_API_KEY="$OPENAI_API_KEY"
export ORGANISM_MEMBER="$MEMBER" WATERING_DOMAIN="$MEMBER" ORGANISM_PIPE_USED="$PIPE"
export PATH="$KIT/bin:$PATH"
cd "$MDIR"
# run_session.py keeps the heartbeat, the usage ledger and the exit record (it passes signals to the agent)
SETSID=(setsid); command -v setsid >/dev/null 2>&1 && [[ -z "${ORGANISM_FORCE_PORTABLE:-}" ]] || SETSID=($PY "$KIT/lib/portable.py" setsid)
NOHUP=(nohup)
if [[ "${OSTYPE:-}" == msys* || "${OSTYPE:-}" == cygwin* ]]; then
  # Windows (Git for Windows' bash): no setsid or nohup in front (Windows has no exec: the wrapper would end at once and
  # --wait with it); the turtle's job group already holds the runner, and Windows has no hang-up signal
  SETSID=(); NOHUP=()
fi
ORGANISM_SESSION_TASK="$(head -c 600 "$TMPD/task")" ${SETSID[@]+"${SETSID[@]}"} ${NOHUP[@]+"${NOHUP[@]}"} $PY "$HERE/run_session.py" "$MEMBER" "$PIPE" "${MODEL:--}" "$LOG" -- "${DISPATCH_CMD[@]}" >"$LOG" 2>&1 </dev/null 9>&- &
PID=$!
RPID="$PID"      # Git for Windows' bash numbers its own processes: the session is registered by its Windows pid
[[ -r "/proc/$PID/winpid" ]] && RPID="$(cat "/proc/$PID/winpid")"
$PY "$SESS" register "$MEMBER" "$RPID" "$PIPE" "$LOG"
audit launched "$RPID"
command -v flock >/dev/null 2>&1 && flock -u 9; exec 9>&-
echo "WATERING $MEMBER pipe=$PIPE pid=$RPID"
echo "  log: $LOG"
if [[ "$WAIT" -eq 1 ]]; then
  rc=0; wait "$PID" || rc=$?
  echo "  exit: $rc"
  exit "$rc"
fi
