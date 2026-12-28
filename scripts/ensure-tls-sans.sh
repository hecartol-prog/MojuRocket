#!/usr/bin/env bash
# Expand the production Let's Encrypt lineage so it covers apex + www.
# Nginx in Docker serves /etc/letsencrypt/live/mojurocket.com/*. Do not print keys.
set -euo pipefail

CERT_NAME="${TLS_CERT_NAME:-mojurocket.com}"
APEX="${TLS_APEX_DOMAIN:-mojurocket.com}"
WWW="${TLS_WWW_DOMAIN:-www.mojurocket.com}"
WEBROOT="${TLS_WEBROOT:-/var/www/certbot}"
LIVE_CERT="/etc/letsencrypt/live/${CERT_NAME}/fullchain.pem"

mkdir -p "${WEBROOT}/.well-known/acme-challenge"

if ! command -v certbot >/dev/null 2>&1; then
  echo "certbot is not installed on this host; skip TLS SAN ensure" >&2
  exit 0
fi

needs_expand=1
if [ -f "$LIVE_CERT" ]; then
  sans="$(openssl x509 -in "$LIVE_CERT" -noout -ext subjectAltName 2>/dev/null || true)"
  echo "current certificate SAN: $(echo "$sans" | tr '\n' ' ')"
  if echo "$sans" | grep -q "DNS:${WWW}" && echo "$sans" | grep -q "DNS:${APEX}"; then
    needs_expand=0
  fi
else
  echo "no live certificate at $LIVE_CERT"
fi

if [ "$needs_expand" -eq 0 ]; then
  echo "TLS SAN already includes ${APEX} and ${WWW}"
  exit 0
fi

echo "issuing/expanding ${CERT_NAME} for ${APEX} and ${WWW} (HTTP-01 webroot)"
# Do not pass --keep-until-expiring: that skips --expand while the apex-only
# certificate is still valid, which is what left www.mojurocket.com unmatched.
certbot certonly --webroot -w "$WEBROOT" \
  -d "$APEX" -d "$WWW" \
  --expand --cert-name "$CERT_NAME" \
  --non-interactive --agree-tos --register-unsafely-without-email
