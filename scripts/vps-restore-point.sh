#!/usr/bin/env bash
# =============================================================================
# VPS Restore Point — backs up everything needed to roll back a deployment
# =============================================================================
# Usage:  ssh root@187.52.122.49 'bash -s' < scripts/vps-restore-point.sh
#   Or:   Copy to VPS, then:  bash vps-restore-point.sh
# =============================================================================
set -euo pipefail

TIMESTAMP="$(date +%Y%m%d-%H%M%S)"
BACKUP_DIR="/root/restore-points/${TIMESTAMP}"
PROJECT_DIR="$(docker inspect --format '{{range .Mounts}}{{.Source}}{{end}}' muju-rocket-app-proxy-1 2>/dev/null | sed 's|/deploy/hostinger.*||' || echo '/root/muju-rocket-app')"

mkdir -p "${BACKUP_DIR}"
echo "=== Restore Point: ${TIMESTAMP} ==="
echo "=== Backup dir: ${BACKUP_DIR} ==="
echo "=== Detected project dir: ${PROJECT_DIR} ==="
echo ""

# ── 1. Git commit SHA of currently running code ──
echo "[1/7] Saving current git state..."
cd "${PROJECT_DIR}" 2>/dev/null && git rev-parse HEAD > "${BACKUP_DIR}/git-sha.txt" 2>/dev/null || echo "unknown" > "${BACKUP_DIR}/git-sha.txt"
git log --oneline -5 > "${BACKUP_DIR}/git-recent.txt" 2>/dev/null || true
echo "  Current SHA: $(cat "${BACKUP_DIR}/git-sha.txt")"

# ── 2. Docker image tags (so we can re-tag / re-use them) ──
echo "[2/7] Saving Docker image references..."
docker images --format '{{.Repository}}:{{.Tag}} {{.ID}} {{.CreatedAt}}' | grep -E 'muju|rocket|api|web|proxy' > "${BACKUP_DIR}/docker-images.txt" 2>/dev/null || true

# ── 3. Save current containers as tar (for instant rollback) ──
echo "[3/7] Exporting running Docker containers..."
for ctr in api web proxy; do
  FULL="$(docker ps --filter "name=${ctr}" --format '{{.Names}}' 2>/dev/null | head -1)"
  if [ -n "$FULL" ]; then
    echo "  Exporting container: ${FULL}"
    docker export "$FULL" > "${BACKUP_DIR}/container-${ctr}.tar" 2>/dev/null || echo "  (export skipped for ${ctr})"
  else
    echo "  Container '${ctr}' not running — skipping export"
  fi
done

# ── 4. .env file (contains all secrets) ──
echo "[4/7] Backing up .env file..."
cp "${PROJECT_DIR}/.env" "${BACKUP_DIR}/.env.bak" 2>/dev/null || echo "  WARNING: .env not found at ${PROJECT_DIR}/.env"

# ── 5. Docker compose config ──
echo "[5/7] Backing up docker-compose config..."
cp "${PROJECT_DIR}/docker-compose.yml" "${BACKUP_DIR}/docker-compose.yml.bak" 2>/dev/null || true
cp "${PROJECT_DIR}/deploy/hostinger/nginx.conf" "${BACKUP_DIR}/nginx.conf.bak" 2>/dev/null || true
cp "${PROJECT_DIR}/deploy/hostinger/proxy_locations.conf" "${BACKUP_DIR}/proxy_locations.conf.bak" 2>/dev/null || true

# ── 6. Container logs (last 1000 lines per container) ──
echo "[6/7) Saving recent container logs..."
for ctr in api web proxy; do
  FULL="$(docker ps --filter "name=${ctr}" --format '{{.Names}}' 2>/dev/null | head -1)"
  if [ -n "$FULL" ]; then
    docker logs --tail 1000 "$FULL" > "${BACKUP_DIR}/logs-${ctr}.txt" 2>&1 || true
  fi
done

# ── 7. Docker images tar (full image backup for guaranteed rollback) ──
echo "[7/7] Saving Docker images..."
docker save \
  $(docker images --format '{{.Repository}}:{{.Tag}}' | grep -E 'muju-rocket-app-(api|web)' | head -10) \
  > "${BACKUP_DIR}/docker-images.tar" 2>/dev/null || echo "  (docker save skipped — images may be large)"

# ── Summary ──
echo ""
echo "============================================"
echo "  RESTORE POINT COMPLETE"
echo "============================================"
echo "  Location: ${BACKUP_DIR}"
echo ""
du -sh "${BACKUP_DIR}"/* 2>/dev/null || true
echo ""
echo "To rollback:"
echo "  1. cd ${PROJECT_DIR}"
echo "  2. git checkout $(cat ${BACKUP_DIR}/git-sha.txt)"
echo "  3. docker compose up -d --force-recreate"
echo ""
echo "To list all restore points:"
echo "  ls -la /root/restore-points/"
echo "============================================"
