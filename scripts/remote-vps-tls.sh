#!/usr/bin/env bash
# Hostinger TLS-only: expand www SAN and reload Docker nginx. No app rebuild.
set -euo pipefail
cd /opt/muju-rocket
mkdir -p /var/www/certbot/.well-known/acme-challenge
git fetch origin main
git show origin/main:scripts/ensure-tls-sans.sh > /tmp/ensure-tls-sans.sh
chmod +x /tmp/ensure-tls-sans.sh
bash /tmp/ensure-tls-sans.sh
docker compose exec -T proxy nginx -t
docker compose exec -T proxy nginx -s reload
echo "----- live certificate SAN (no key material) -----"
openssl x509 -in /etc/letsencrypt/live/mojurocket.com/fullchain.pem -noout -subject -issuer -dates -ext subjectAltName
echo "TLS_SAN_ENSURED"
