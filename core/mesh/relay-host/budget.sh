#!/bin/sh
# Monthly byte budget for a Turtle relay host. Counts the default interface's bytes in + out (totals only, no
# addresses), keeps the month's total across reboots, and stops the relay when the month's total passes the cap
# (direct connections between turtles keep working); the relay starts again in the next month.
#   budget.sh update   (timer, every 5 min)   budget.sh check   (before the relay starts: exit 1 when over)
# Settings in /etc/default/turtle-relay: TURTLE_RELAY_CAP_GB (default 1000), TURTLE_RELAY_IF (default: route's).
set -eu
[ -r /etc/default/turtle-relay ] && . /etc/default/turtle-relay
CAP_GB=${TURTLE_RELAY_CAP_GB:-1000}
IF=${TURTLE_RELAY_IF:-$(ip route show default | sed -n 's/.* dev \([^ ]*\).*/\1/p' | head -n 1)}
D=/var/lib/turtle-relay-budget
mkdir -p "$D"; chmod 755 "$D"
M=$(date -u +%Y-%m)
cap=$((CAP_GB * 1000 * 1000 * 1000))
now=$(( $(cat "/sys/class/net/$IF/statistics/rx_bytes") + $(cat "/sys/class/net/$IF/statistics/tx_bytes") ))
boot=$(cat /proc/sys/kernel/random/boot_id)
month=$M; used=0; last=0; lastboot=none
[ -s "$D/state" ] && read -r month used last lastboot < "$D/state"
if [ "$month" != "$M" ]; then month=$M; used=0; fi
if [ "$lastboot" = "$boot" ] && [ "$now" -ge "$last" ]; then used=$((used + now - last)); elif [ "$lastboot" != "none" ]; then used=$((used + now)); fi
printf '%s %s %s %s\n' "$month" "$used" "$now" "$boot" > "$D/state.tmp" && mv "$D/state.tmp" "$D/state"
over=no; [ "$used" -ge "$cap" ] && over=yes
case "${1:-update}" in
  check) [ "$over" = yes ] && { echo "turtle relay: monthly byte budget used ($used of $cap bytes)" >&2; exit 1; }; exit 0 ;;
esac
if [ "$over" = yes ]; then
  systemctl is-active --quiet turtle-relay && systemctl stop turtle-relay
  touch "$D/stopped_for_budget"
elif [ -e "$D/stopped_for_budget" ]; then
  rm -f "$D/stopped_for_budget"; systemctl start turtle-relay || true
fi
relay=$(systemctl is-active turtle-relay || true)
printf '{"month":"%s","used_bytes":%s,"cap_bytes":%s,"pct":%s,"over":"%s","relay":"%s","at":"%s"}\n' \
  "$month" "$used" "$cap" "$((used * 100 / cap))" "$over" "$relay" "$(date -u +%FT%TZ)" > "$D/status.json.tmp"
mv "$D/status.json.tmp" "$D/status.json"; chmod 644 "$D/status.json"
