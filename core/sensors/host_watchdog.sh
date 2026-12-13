#!/usr/bin/env bash
# organism sensors host [--no-file]  — memory and disk watchdog for the machine the organism runs on.
#   memory  MemAvailable below ORGANISM_WATCH_MIN_MEM_MB (default 400) -> critical surprise (macOS: critical memory
#           pressure, or below the limit while pressure is not normal)
#   disk    free space on the organism's filesystem below ORGANISM_WATCH_MIN_DISK_PCT percent (default 10) -> critical
#   logs    logs/ larger than ORGANISM_WATCH_MAX_LOGS_MB (default 2048) -> routine surprise
# One open surprise per condition (repeats raise its count). If ORGANISM_ALERT_CMD is set (e.g. a notify integration
# command), it is run with the alert text as its single argument. Prints one status line; exits 1 on any breach.
# Its own liveness: every run appends to logs/host_watchdog.jsonl; `organism doctor` warns when that is stale (SW-10).
set -uo pipefail
HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}" 2>/dev/null || printf %s "${BASH_SOURCE[0]}")")" && pwd)"
# shellcheck source=../../lib/common.sh
source "$HERE/../../lib/common.sh"
[[ "${1:-}" == -h || "${1:-}" == --help ]] && { sed -n '2,9p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0; }
ROOT="$(org_root)"; NOFILE=0; [[ "${1:-}" == --no-file ]] && NOFILE=1

pressure=-
if [[ -r /proc/meminfo ]]; then mem_mb=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo 2>/dev/null || echo -1)
else
  read -r mem_mb pressure <<<"$(python3 -B "$KIT/lib/organism_proc.py" mem --pressure 2>/dev/null)"
  [[ "${mem_mb:-}" =~ ^-?[0-9]+$ ]] || mem_mb=-1
fi
used=$(df -P "$ROOT" | awk 'NR==2 {print $(5)}'); used="${used%\%}"; disk_pct=$((100 - ${used:-0}))
logs_mb=$(du -sm "$ROOT/logs" 2>/dev/null | awk '{print $1}'); logs_mb=${logs_mb:-0}
breach=()
# macOS: its own pressure level decides (a large local model leaves little free + inactive memory while macOS is fine)
if [[ "${pressure:--}" == critical ]]; then breach+=("memory|critical|macOS reports critical memory pressure (${mem_mb} MB free or inactive)")
elif [[ "${pressure:--}" != normal ]] && (( mem_mb >= 0 && mem_mb < ${ORGANISM_WATCH_MIN_MEM_MB:-400} )); then
  breach+=("memory|critical|available memory ${mem_mb} MB below ${ORGANISM_WATCH_MIN_MEM_MB:-400} MB")
fi
(( disk_pct < ${ORGANISM_WATCH_MIN_DISK_PCT:-10} )) && breach+=("disk|critical|free disk ${disk_pct}% below ${ORGANISM_WATCH_MIN_DISK_PCT:-10}%")
(( logs_mb > ${ORGANISM_WATCH_MAX_LOGS_MB:-2048} )) && breach+=("logs|routine|logs/ is ${logs_mb} MB (limit ${ORGANISM_WATCH_MAX_LOGS_MB:-2048} MB)")

mkdir -p "$ROOT/logs"
printf '{"ts":"%s","mem_mb":%s,"disk_free_pct":%s,"logs_mb":%s,"breaches":%s}\n' "$(utc_now)" "$mem_mb" "$disk_pct" \
  "$logs_mb" "${#breach[@]}" >> "$ROOT/logs/host_watchdog.jsonl"
for b in ${breach[@]+"${breach[@]}"}; do
  IFS='|' read -r key urg text <<<"$b"
  log "host: BREACH $text"
  if [[ "$NOFILE" -eq 0 ]]; then
    python3 -B "$KIT/core/pillars/surprise.py" file --originator root --key "host:$key" --urgency "$urg" \
      --direction "$text" --affects "every member on this machine" --desc "host-$key" \
      --cite "SW-10: host layer sensor" --anti-binder "wait for the machine to recover by itself" \
      --why-rejected "sessions fail without warning when memory or disk runs out" \
      --resurrection "the threshold fires while the machine is healthy" >/dev/null
    [[ -n "${ORGANISM_ALERT_CMD:-}" ]] && $ORGANISM_ALERT_CMD "organism host alert: $text" >/dev/null 2>&1 || true
  fi
done
echo "host: mem=${mem_mb}MB disk_free=${disk_pct}% logs=${logs_mb}MB breaches=${#breach[@]}"
(( ${#breach[@]} == 0 ))
