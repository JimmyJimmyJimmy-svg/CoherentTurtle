#!/bin/bash
# tests/mac/engine_check.sh — try the toolkit's own model engine on your Mac, next to the model server you use today,
# and write what it measured to one file you can send back.
#
#   bash ~/seedling/tests/mac/engine_check.sh [--gguf FILE] [--server URL] [--org DIR] [--no-turn]
#
#   --gguf FILE    the GGUF file to run (best: the same file your current server runs, so the speeds compare).
#                  Without it: the GGUF files found in the usual places are listed and you pick one, or the model
#                  recommended for this Mac is downloaded (asks first; several GB).
#   --server URL   your current model server (default: the one your organism uses, e.g. http://127.0.0.1:8888/v1);
#                  its key is read from your organism's .env, never printed
#   --org DIR      your organism (default: the one whose turtle service is installed here)
#   --no-turn      skip the real turtle turn (it takes 5-20 minutes)
#   --mlx DIR      also try a safetensors model folder on the MLX engine (installs mlx-lm, ~120 MB, hashes checked):
#                  start, tool calling, speed
#
# Writes ~/seedling-engine-check.txt. Your organism is not changed: the check uses its own temporary organism (removed
# at the end) and its own port. It installs the engine (llama.cpp, about 17 MB, sha256 checked) into
# ~/.local/share/seedling/engines and keeps it; a model you import is linked, never copied. Runs on macOS's bash 3.2.
set -u
KIT="$(cd "$(dirname "$0")/../.." && pwd)"
ORG_BIN="$KIT/bin/organism"
OUT="$HOME/seedling-engine-check.txt"
GGUF="" SERVER="" ORG="" TURN=1 MLX=""
while [ $# -gt 0 ]; do
  case "$1" in
    --gguf) GGUF="${2:?--gguf FILE}"; shift 2 ;;
    --server) SERVER="${2:?--server URL}"; shift 2 ;;
    --org) ORG="${2:?--org DIR}"; shift 2 ;;
    --no-turn) TURN=0; shift ;;
    --mlx) MLX="${2:?--mlx DIR}"; shift 2 ;;
    -h|--help) sed -n '2,18p' "$0"; exit 0 ;;
    *) bad="$1"; echo "unknown option: $bad (see --help)"; exit 2 ;;
  esac
done
exec 3>&1
exec >"$OUT" 2>&1
say() { printf '%s\n' "$*"; }
tell() { printf '%s\n' "$*" >&3; }
sec() { printf '\n== %s\n' "$*"; printf '  %s ...\n' "$*" >&3; }
ask() { local a; printf '%s ' "$1" >&3; read -r a </dev/tty || a=""; printf '%s' "$a"; }
WORK="$(mktemp -d "${TMPDIR:-/tmp}/engine-check.XXXXXX")"
CHK="$WORK/check-org"
LOOP=""
cleanup() {
  [ -n "$LOOP" ] && kill "$LOOP" 2>/dev/null
  if [ -d "$CHK/.organism" ]; then
    (cd "$CHK" && env -u ORGANISM_ROOT "$ORG_BIN" turtle stop-turn >/dev/null 2>&1; env -u ORGANISM_ROOT "$ORG_BIN" model stop >/dev/null 2>&1)
  fi
  for i in engine-check engine-check-mlx; do "$ORG_BIN" model forget "$i" >/dev/null 2>&1; done
  rm -rf "$WORK"
}
trap cleanup EXIT
mem() { "$KIT/bin/organism" model status --json 2>/dev/null | "$PY" -c 'import json,sys; m=json.load(sys.stdin)["memory"]; print("%s of %s MB available, pressure %s" % (m.get("available_mb"), m.get("total_mb"), m.get("pressure")))' 2>/dev/null; }

say "seedling engine check, $(date -u +%Y-%m-%dT%H:%M:%SZ)"
say "toolkit: $KIT"
say "macOS $(sw_vers -productVersion 2>/dev/null), $(uname -m), $(sysctl -n machdep.cpu.brand_string 2>/dev/null)"
PY="$KIT/.tools/bin/python3"; [ -x "$PY" ] || PY="$(command -v python3)"
say "python: $PY"

sec "your organism and current model server"
if [ -z "$ORG" ]; then ORG="$("$PY" "$KIT/lib/organism_common.py" known 2>/dev/null | head -1)"; fi
say "organism: ${ORG:-none found (give --org DIR)}"
SKEY_ENV=""
if [ -z "$SERVER" ] && [ -n "$ORG" ]; then
  SERVER="$("$PY" -B "$KIT/lib/model_probe.py" endpoint "$ORG" 2>/dev/null | sed -n "s/.* at \(http[^ ,]*\).*/\1/p" | head -1)"
fi
if [ -n "$SERVER" ] && [ -n "$ORG" ]; then SKEY_ENV="$("$PY" -B "$KIT/lib/install/local_model.py" keyfor "$ORG" "$SERVER" 2>/dev/null)"; fi
say "current server: ${SERVER:-none}${SKEY_ENV:+ (key in $ORG/.env as $SKEY_ENV)}"
SMODEL=""
if [ -n "$SERVER" ]; then
  if [ -n "$SKEY_ENV" ]; then
    SMODEL="$(cd "$ORG" && "$PY" -B "$KIT/lib/model_probe.py" keyed "$ORG" "$SERVER" 2>/dev/null | head -1)"
  fi
  say "  $SMODEL"
fi
say "memory now: $(mem)"

sec "the model to run"
if [ -z "$GGUF" ]; then
  say "GGUF files found (largest first):"
  LIST="$WORK/ggufs"
  find -L "$HOME" -maxdepth 7 \( -path "$HOME/Library" -o -path "$HOME/.Trash" \) -prune -o -name '*.gguf' -size +100M -print 2>/dev/null \
    | grep -v -i mmproj | while IFS= read -r f; do printf '%s\t%s\n' "$(stat -f %z "$f" 2>/dev/null || stat -c %s "$f")" "$f"; done \
    | sort -rn | head -12 | cut -f2 > "$LIST"
  sed 's/^/  /' "$LIST"
  if [ -s "$LIST" ]; then
    tell "GGUF files on this Mac:"; awk '{printf "  %d) %s\n", NR, $0}' "$LIST" >&3
    n="$(ask "Which one should the engine run (number; Enter = the model recommended for this Mac, downloaded)?")"
    case "$n" in ''|*[!0-9]*) ;; *) GGUF="$(sed -n "${n}p" "$LIST")" ;; esac
  fi
fi
mkdir -p "$CHK"
(cd "$WORK" && env -u ORGANISM_ROOT "$ORG_BIN" init "$CHK" >/dev/null) || { say "could not create the check organism"; tell "failed (see $OUT)"; exit 1; }
cd "$CHK" || exit 1
export ORGANISM_ROOT="$CHK"
if [ -n "$GGUF" ]; then
  say "file: $GGUF"
  fmb=$(( $(stat -L -f %z "$GGUF" 2>/dev/null || stat -L -c %s "$GGUF") / 1048576 ))
  amb="$("$KIT/bin/organism" model status --json 2>/dev/null | "$PY" -c 'import json,sys; m=json.load(sys.stdin)["memory"]; print(m.get("available_mb") or 0, m.get("pressure") or "-")' 2>/dev/null)"
  avail="${amb% *}"; press="${amb#* }"
  say "model file $fmb MB; available now ${avail:-?} MB, macOS pressure ${press:-?}"
  if [ "${avail:-0}" -lt $(( fmb + 4096 )) ] 2>/dev/null; then
    a="$(ask "Free memory (${avail:-?} MB, macOS pressure ${press:-?}) is less than this model needs next to what runs now ($fmb MB + 4 GB). Continue anyway? [y/N]")"
    case "$a" in y|Y|yes) ;; *) say "stopped: not enough free memory"; tell "stopped: stop your current server's model first, then run this again"; exit 0 ;; esac
  fi
  "$ORG_BIN" model import "$GGUF" --name engine-check || { tell "that file cannot be used (see $OUT)"; exit 1; }
  MID="$("$ORG_BIN" model list --json | "$PY" -c 'import json,sys; print([r["id"] for r in json.load(sys.stdin) if r.get("imported") and r["path"]==sys.argv[1]][0])' "$("$PY" -c 'import os,sys;print(os.path.realpath(sys.argv[1]))' "$GGUF")")"
else
  MID="$("$ORG_BIN" model recommend --json | "$PY" -c 'import json,sys; print(json.load(sys.stdin)["model"]["id"])')"
  "$ORG_BIN" model recommend
  a="$(ask "Download $MID now (see $OUT for its size)? [y/N]")"
  case "$a" in y|Y|yes) ;; *) say "no model chosen; stopped"; tell "stopped: no model chosen"; exit 0 ;; esac
fi
say "model id: $MID"

sec "starting the toolkit's engine (llama.cpp, Metal)"
t0=$(date +%s)
"$ORG_BIN" model use "$MID" --context 32768 && "$ORG_BIN" model start --timeout 900
ok=$?
say "start: exit $ok after $(( $(date +%s) - t0 )) s"
"$ORG_BIN" model status
say "memory with the engine loaded: $(mem)"
[ "$ok" = 0 ] || { tell "the engine did not start (see $OUT)"; tail -30 "$CHK/logs/model-engine.log"; exit 1; }

sec "tool calling (what OpenCode needs)"
EKEY="$("$PY" -B "$KIT/lib/install/local_model.py" getenv "$CHK" ORGANISM_ENGINE_KEY)"
EURL="$("$ORG_BIN" model status --json | "$PY" -c 'import json,sys; print(json.load(sys.stdin)["base_url"])')"
SEEDLING_MODEL_KEY="$EKEY" "$PY" -B "$KIT/lib/install/local_model.py" toolcheck "$EURL" "$MID" llama.cpp
unset EKEY

sec "speed: the toolkit's engine"
"$ORG_BIN" model bench --runs 3
"$ORG_BIN" model bench --runs 3 --json
if [ -n "$SERVER" ]; then
  sec "speed: your current server ($SERVER)"
  if [ -n "$SKEY_ENV" ]; then "$ORG_BIN" model bench --org "$ORG" --url "$SERVER" --key-env "$SKEY_ENV" --runs 3
  else "$ORG_BIN" model bench --url "$SERVER" --runs 3; fi
  say "(same file on both gives a fair comparison; a different model on your server does not)"
fi
say "memory now: $(mem)"

if [ "$TURN" = 1 ]; then
  sec "a real turtle turn on the toolkit's engine (OpenCode; up to 25 minutes)"
  OCB="$( [ -n "$ORG" ] && "$PY" -B "$KIT/lib/install/local_model.py" getenv "$ORG" OPENCODE_BIN)"
  [ -n "$OCB" ] && printf 'OPENCODE_BIN=%s\n' "$OCB" >> "$CHK/.env"
  "$ORG_BIN" turtle on --local && "$ORG_BIN" turtle set slot_scope organism >/dev/null
  "$ORG_BIN" turtle urgent "Create the file NOTES/engine-check.md containing one sentence that says which model you are and that this turn ran on the toolkit's own engine. Then stop."
  "$ORG_BIN" turtle run >"$WORK/loop.log" 2>&1 &
  LOOP=$!
  end=$(( $(date +%s) + 1500 ))
  while [ "$(date +%s)" -lt "$end" ]; do
    if "$ORG_BIN" turtle turns 2>/dev/null | grep -q .; then break; fi
    sleep 15
  done
  "$ORG_BIN" turtle turns 2>&1 | tail -5
  say "NOTES/engine-check.md: $(cat "$CHK/NOTES/engine-check.md" 2>/dev/null || echo 'not written')"
  "$ORG_BIN" turtle status 2>&1 | head -5
  kill "$LOOP" 2>/dev/null; wait "$LOOP" 2>/dev/null; LOOP=""
fi

if [ -n "$MLX" ]; then
  sec "safetensors on the MLX engine ($MLX)"
  "$ORG_BIN" model stop >/dev/null 2>&1
  if "$ORG_BIN" model import "$MLX" --name engine-check-mlx; then
    MMID="$("$ORG_BIN" model list --json | "$PY" -c 'import json,sys; print([r["id"] for r in json.load(sys.stdin) if r.get("imported") and r.get("format")=="safetensors"][-1])')"
    t0=$(date +%s)
    if "$ORG_BIN" model use "$MMID" --context 32768 && "$ORG_BIN" model start --timeout 900; then
      say "start: $(( $(date +%s) - t0 )) s"; "$ORG_BIN" model status
      MURL="$("$ORG_BIN" model status --json | "$PY" -c 'import json,sys; print(json.load(sys.stdin)["base_url"])')"
      "$PY" -B "$KIT/lib/install/local_model.py" toolcheck "$MURL" default_model mlx
      "$ORG_BIN" model bench --runs 3
      say "memory with MLX loaded: $(mem)"
    else
      say "MLX engine did not start; last log lines:"; tail -30 "$CHK/logs/model-engine.log"
    fi
    "$ORG_BIN" model stop
  fi
fi

sec "done"
"$ORG_BIN" model stop
say "the engine and any downloaded model stay in ~/.local/share/seedling (organism model list); the check organism is removed"
tell "written: $OUT (send it back; it holds no keys)"
