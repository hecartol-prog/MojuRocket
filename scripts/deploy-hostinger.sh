#!/usr/bin/env bash
# VPS Docker deploy. For Hostinger Node.js API deploys see scripts/hostinger_nodejs_deploy.py.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ ! -f .env ]]; then
  echo "Copy .env.example to .env and fill production values before deploying."
  exit 1
fi

export GIT_SHA="${GIT_SHA:-$(git rev-parse HEAD)}"
export BUILD_TIME="${BUILD_TIME:-$(date -u +%Y-%m-%dT%H:%M:%SZ)}"
export DEPLOYMENT_TARGET="${DEPLOYMENT_TARGET:-hostinger-vps}"
mkdir -p /var/www/certbot

if ! grep -F 'return <LandingPage />' frontend/app/\(marketing\)/page.tsx; then
  echo "frontend/app/(marketing)/page.tsx is not LandingPage; refusing to build." >&2
  exit 1
fi
if [ -e frontend/app/page.tsx ] || [ -e frontend/app/app ]; then
  echo "frontend/app/page.tsx and frontend/app/app must not exist; buyer routes live in app/(buyer)/app" >&2
  exit 1
fi
rm -rf frontend/.next frontend/pages frontend/src || true

docker compose build \
  --build-arg GIT_SHA="$GIT_SHA" \
  --build-arg BUILD_TIME="$BUILD_TIME" \
  --build-arg DEPLOYMENT_TARGET="$DEPLOYMENT_TARGET"
docker compose up -d --force-recreate --remove-orphans
docker compose ps
echo
echo "App proxy is on ports 80 and 443. Point the Hostinger domain A record to this VPS."
echo "Health check: curl -fsS http://127.0.0.1/health"
curl -fsS --retry 8 --retry-delay 2 --retry-connrefused http://127.0.0.1/health
echo
if ! curl -fsS --retry 4 --retry-delay 2 http://127.0.0.1/health/ready; then
  echo "Readiness check failed." >&2
  exit 1
fi
echo
echo "Version: $(curl -fsS http://127.0.0.1/api/version)"
