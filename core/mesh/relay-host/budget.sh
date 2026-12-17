#!/bin/sh
# Monthly byte budget for a Turtle relay host. Counts the default interface's bytes in + out (totals only, no
# addresses), keeps the month's total across reboots, and stops the relay when the month's total passes the cap
# (direct connections between turtles keep working); the relay starts again in the next month.
#   budget.sh update   (timer, every 5 min)   budget.sh check   (before the relay starts: exit 1 when over)
# Settings in /etc/default/turtle-relay: TURTLE_RELAY_CAP_GB (default 1000; 0 = relay off), TURTLE_RELAY_IF (default:
# the default route's interface). Bytes in + out both count. If the budget cannot be measured (no interface, bad
# setting) the relay is stopped too (fail closed) and status.json says why.
set -eu
[ -r /etc/default/turtle-relay ] && . /etc/default/turtle-relay
CAP_GB=${TURTLE_RELAY_CAP_GB:-1000}
IF=${TURTLE_RELAY_IF:-$(ip route show default | sed -n 's/.* dev \([^ ]*\).*/\1/p' | head -n 1)}
D=/var/lib/turtle-relay-budget
mkdir -p "$D"; chmod 755 "$D"
M=$(date -u +%Y-%m)
MODE=${1:-update}
fail() {   # cannot measure: stop relaying and say so
  why=$*
  [ "$MODE" = check ] && { echo "turtle relay budget: $why" >&2; exit 1; }
  systemctl stop turtle-relay 2>/dev/null || true; touch "$D/stopped_for_budget"
  printf '{"month":"%s","error":"%s","over":"unknown","relay":"%s","at":"%s"}\n' "$M" "$why" \
    "$(systemctl is-active turtle-relay || true)" "$(date -u +%FT%TZ)" > "$D/status.json.tmp"
  mv "$D/status.json.tmp" "$D/status.json"; chmod 644 "$D/status.json"; exit 1
}
case "$CAP_GB" in ''|*[!0-9]*) fail "TURTLE_RELAY_CAP_GB is not a whole number";; esac
CAP_GB=$(printf '%s' "$CAP_GB" | sed 's/^0*//'); CAP_GB=${CAP_GB:-0}     # 08 is not octal here
[ -n "$IF" ] && [ -r "/sys/class/net/$IF/statistics/rx_bytes" ] || fail "no network interface to count"
cap=$((CAP_GB * 1000 * 1000 * 1000))
now=$(( $(cat "/sys/class/net/$IF/statistics/rx_bytes") + $(cat "/sys/class/net/$IF/statistics/tx_bytes") ))
boot=$(cat /proc/sys/kernel/random/boot_id)
month=$M; used=0; last=0; lastboot=none
[ -s "$D/state" ] && read -r month used last lastboot < "$D/state"
case "$used$last" in ''|*[!0-9]*) fail "budget state file is damaged ($D/state)";; esac
if [ "$month" != "$M" ]; then month=$M; used=0; fi
if [ "$lastboot" = "$boot" ] && [ "$now" -ge "$last" ]; then used=$((used + now - last)); elif [ "$lastboot" != "none" ]; then used=$((used + now)); fi
printf '%s %s %s %s\n' "$month" "$used" "$now" "$boot" > "$D/state.tmp" && mv "$D/state.tmp" "$D/state"
over=no; [ "$used" -ge "$cap" ] && over=yes
case "$MODE" in
  check) [ "$over" = yes ] && { echo "turtle relay: monthly byte budget used ($used of $cap bytes)" >&2; exit 1; }; exit 0 ;;
esac
if [ "$over" = yes ]; then
  systemctl is-active --quiet turtle-relay && systemctl stop turtle-relay
  touch "$D/stopped_for_budget"
elif [ -e "$D/stopped_for_budget" ]; then
  rm -f "$D/stopped_for_budget"; systemctl start turtle-relay || true
fi
relay=$(systemctl is-active turtle-relay || true)
pct=100; [ "$cap" -gt 0 ] && pct=$((used * 100 / cap))
printf '{"month":"%s","used_bytes":%s,"cap_bytes":%s,"pct":%s,"over":"%s","relay":"%s","at":"%s"}\n' \
  "$month" "$used" "$cap" "$pct" "$over" "$relay" "$(date -u +%FT%TZ)" > "$D/status.json.tmp"
mv "$D/status.json.tmp" "$D/status.json"; chmod 644 "$D/status.json"
