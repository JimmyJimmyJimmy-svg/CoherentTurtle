#!/bin/sh
# Install a Turtle relay on a Debian 12 host as root:  install.sh <host name> <turtle-net binary built with
# `cargo build --release --locked --features relay`>
# Needs: the host name's DNS A record pointing at this host (installs nginx, certbot, ufw itself).
# Firewall (ufw): SSH, 443/tcp (relay over HTTPS) and 80/tcp (ACME challenge + redirect only), nothing else.
# Logs: journal in memory only (2 days), no syslog files, nginx without access log, fail2ban state in memory.
# Safe to run again (e.g. with a new host name, or a new binary: the relay is restarted; its rendezvous id stays).
set -eu
HOST=${1:?host name}; BIN=${2:?turtle-net binary}
HERE=$(cd "$(dirname "$0")" && pwd)
install -m 755 "$BIN" /usr/local/bin/turtle-net
install -d -m 755 /usr/local/lib/turtle-relay
install -m 755 "$HERE/budget.sh" /usr/local/lib/turtle-relay/budget.sh
install -m 644 "$HERE/turtle-relay.service" "$HERE/turtle-relay-budget.service" "$HERE/turtle-relay-budget.timer" /etc/systemd/system/
[ -e /etc/default/turtle-relay ] || printf 'TURTLE_RELAY_CAP_GB=1000\n' > /etc/default/turtle-relay

# security updates applied automatically; snakeoil pair so nginx starts before the first ACME certificate
apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq nginx certbot python3-certbot-nginx ufw unattended-upgrades ssl-cert >/dev/null
printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' > /etc/apt/apt.conf.d/20auto-upgrades
printf 'Unattended-Upgrade::Automatic-Reboot "true";\nUnattended-Upgrade::Automatic-Reboot-Time "04:30";\n' > /etc/apt/apt.conf.d/52turtle-relay-reboot

# firewall first (certbot needs port 80)
SSH_PORTS=$(sshd -T 2>/dev/null | sed -n 's/^port //p'); for p in ${SSH_PORTS:-22}; do ufw allow "$p/tcp" >/dev/null; done
ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null; ufw logging off >/dev/null
ufw --force enable >/dev/null

# no logs on disk: journal in memory, no syslog daemon, fail2ban (if used) with its state in memory
install -d /etc/systemd/journald.conf.d
printf '[Journal]\nStorage=volatile\nRuntimeMaxUse=64M\nMaxRetentionSec=2day\nForwardToSyslog=no\n' > /etc/systemd/journald.conf.d/10-turtle-relay.conf
systemctl restart systemd-journald; rm -rf /var/log/journal/*
systemctl disable --now rsyslog.service syslog.socket 2>/dev/null || true
# login records (wtmp, btmp with scanners' addresses, lastlog) go nowhere
printf 'L+ /var/log/wtmp - - - - /dev/null\nL+ /var/log/btmp - - - - /dev/null\nL+ /var/log/lastlog - - - - /dev/null\n' > /etc/tmpfiles.d/turtle-relay-nologs.conf
systemd-tmpfiles --create /etc/tmpfiles.d/turtle-relay-nologs.conf
if [ -d /etc/fail2ban ]; then
  printf '[DEFAULT]\nlogtarget = SYSTEMD-JOURNAL\ndbfile = :memory:\n' > /etc/fail2ban/fail2ban.d/10-turtle-relay.local
  printf '[sshd]\nenabled = true\nbackend = systemd\n' > /etc/fail2ban/jail.d/10-turtle-relay.conf
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3-systemd >/dev/null; systemctl restart fail2ban || true
fi

# nginx: no access log, errors to the journal (RAM) only
sed -i -e 's|^\(\s*\)access_log .*;|\1access_log off;|' -e 's|^\(\s*\)error_log .*;|\1error_log stderr crit;|' /etc/nginx/nginx.conf
grep -q '^error_log' /etc/nginx/nginx.conf || sed -i '1i error_log stderr crit;' /etc/nginx/nginx.conf
sed "s/relay\.example\.org/$HOST/g" "$HERE/turtle-relay.nginx.conf" > /etc/nginx/sites-available/turtle-relay
rm -f /etc/nginx/sites-enabled/*
ln -s /etc/nginx/sites-available/turtle-relay /etc/nginx/sites-enabled/turtle-relay
if [ -d "/etc/letsencrypt/live/$HOST" ]; then
  sed -i -e "s|/etc/ssl/certs/ssl-cert-snakeoil.pem|/etc/letsencrypt/live/$HOST/fullchain.pem|" \
         -e "s|/etc/ssl/private/ssl-cert-snakeoil.key|/etc/letsencrypt/live/$HOST/privkey.pem|" /etc/nginx/sites-available/turtle-relay
fi
nginx -t
systemctl reload nginx
[ -d "/etc/letsencrypt/live/$HOST" ] || certbot --nginx -d "$HOST" --non-interactive --agree-tos --register-unsafely-without-email
nginx -t && systemctl reload nginx

systemctl daemon-reload
/usr/local/lib/turtle-relay/budget.sh update
systemctl enable turtle-relay-budget.timer turtle-relay.service
systemctl restart turtle-relay-budget.timer turtle-relay.service
sleep 2
RV=$(journalctl -u turtle-relay -o cat -n 50 --no-pager | grep -o '"rendezvous": *"[0-9a-f]*"' | tail -1 | grep -o '[0-9a-f]\{64\}' || true)
if systemctl is-active --quiet turtle-relay && [ -n "$RV" ]; then
  echo "relay setting for turtles: https://$HOST/#$RV"
else
  echo "the relay is not running (see /var/lib/turtle-relay-budget/status.json and journalctl -u turtle-relay)" >&2; exit 1
fi
