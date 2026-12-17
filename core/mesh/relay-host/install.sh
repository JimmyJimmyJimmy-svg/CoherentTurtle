#!/bin/sh
# Install a Turtle relay on a Debian 12 host as root:  install.sh <host name> <turtle-net binary built with
# `cargo build --release --locked --features relay`>
# Needs: nginx, certbot + python3-certbot-nginx, ufw; the host name's DNS A record pointing at this host.
# Opens 443/tcp (relay over HTTPS) and 80/tcp (ACME challenge + redirect only) besides SSH. Keeps no logs on disk.
set -eu
HOST=${1:?host name}; BIN=${2:?turtle-net binary}
HERE=$(cd "$(dirname "$0")" && pwd)
install -m 755 "$BIN" /usr/local/bin/turtle-net
install -d -m 755 /usr/local/lib/turtle-relay
install -m 755 "$HERE/budget.sh" /usr/local/lib/turtle-relay/budget.sh
install -m 644 "$HERE/turtle-relay.service" "$HERE/turtle-relay-budget.service" "$HERE/turtle-relay-budget.timer" /etc/systemd/system/
[ -e /etc/default/turtle-relay ] || printf 'TURTLE_RELAY_CAP_GB=1000\n' > /etc/default/turtle-relay

# security updates applied automatically; snakeoil pair so nginx starts before the first ACME certificate
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq unattended-upgrades ssl-cert >/dev/null
printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' > /etc/apt/apt.conf.d/20auto-upgrades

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

ufw allow 443/tcp >/dev/null; ufw allow 80/tcp >/dev/null; ufw logging off >/dev/null
systemctl daemon-reload
/usr/local/lib/turtle-relay/budget.sh update
systemctl enable --now turtle-relay-budget.timer turtle-relay.service
sleep 2
RV=$(journalctl -u turtle-relay -o cat -n 50 --no-pager | grep -o '"rendezvous": *"[0-9a-f]*"' | tail -1 | grep -o '[0-9a-f]\{64\}')
echo "relay setting for turtles: https://$HOST/#$RV"
