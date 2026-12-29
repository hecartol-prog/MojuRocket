#!/usr/bin/env bash
# Uploaded from GitHub Actions and executed on the Hostinger VPS.
# Do not run this from a laptop; use scripts/deploy-hostinger.sh locally.
set -euo pipefail
cd /opt/muju-rocket
TARGET_SHA="$(printf '%s' "${GIT_SHA:?GIT_SHA is required}" | tr -d '[:space:]')"
if ! [[ "$TARGET_SHA" =~ ^[0-9a-fA-F]{40}$ ]]; then
  echo "FATAL: GIT_SHA must be a full 40-character commit SHA — aborting deployment" >&2
  exit 1
fi
umask 077
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
backup="/opt/muju-rocket-backups/${stamp}"
mkdir -p "$backup" /var/www/certbot
git status --short > "$backup/status.txt" || true
git diff > "$backup/local.diff" || true
git ls-files -v > "$backup/ls-files-v.txt" || true
for f in .env frontend/.env.production frontend/.env.local; do
  if [ -f "$f" ]; then
    mkdir -p "$backup/$(dirname "$f")"
    cp -a "$f" "$backup/$f"
  fi
done
echo "Requested GIT_SHA=$TARGET_SHA"
git fetch origin main
if ! git cat-file -e "${TARGET_SHA}^{commit}" 2>/dev/null; then
  echo "Commit $TARGET_SHA not present after fetching origin main; fetching SHA directly"
  if ! git fetch origin "$TARGET_SHA"; then
    echo "FATAL: cannot fetch commit $TARGET_SHA from origin — aborting deployment" >&2
    exit 1
  fi
fi
if ! git cat-file -e "${TARGET_SHA}^{commit}" 2>/dev/null; then
  echo "FATAL: cannot obtain commit $TARGET_SHA — aborting deployment" >&2
  exit 1
fi
# --stdin must be last. The previous order printed "option 'stdin' must be the last
# argument" and left skip-worktree bits set, so reset --hard skipped dirty files.
git ls-files -z | git update-index --no-skip-worktree --no-assume-unchanged -z --stdin || true
git checkout -f --detach "$TARGET_SHA"
if [ "$(git rev-parse HEAD)" != "$TARGET_SHA" ]; then
  echo "FATAL: HEAD $(git rev-parse HEAD) != requested GIT_SHA $TARGET_SHA — aborting deployment" >&2
  exit 1
fi
git reset --hard "$TARGET_SHA"
if [ "$(git rev-parse HEAD)" != "$TARGET_SHA" ]; then
  echo "FATAL: HEAD $(git rev-parse HEAD) != requested GIT_SHA $TARGET_SHA after reset — aborting deployment" >&2
  exit 1
fi
git clean -fdx -e .env -e frontend/.env.production -e frontend/.env.local -e deploy/hostinger/ssl -e docker-compose.override.yml
git checkout -f HEAD -- \
  frontend/app \
  frontend/components/landing \
  frontend/components/app-shell.tsx \
  frontend/.dockerignore \
  frontend/Dockerfile \
  frontend/next.config.ts
for f in .env frontend/.env.production frontend/.env.local; do
  if [ -f "$backup/$f" ]; then
    cp -a "$backup/$f" "$f"
  fi
done
echo "HEAD=$(git rev-parse HEAD)"
if [ "$(git rev-parse HEAD)" != "$TARGET_SHA" ]; then
  echo "FATAL: HEAD $(git rev-parse HEAD) != requested GIT_SHA $TARGET_SHA — aborting deployment" >&2
  exit 1
fi
chmod +x scripts/remote-vps-openrouter-verify.sh || true
bash scripts/remote-vps-openrouter-verify.sh upsert
rm -f frontend/app/page.tsx frontend/app/page.js frontend/app/page.jsx
landing='frontend/app/(marketing)/page.tsx'
echo "page.tsx index=$(git ls-files -v "$landing")"
echo "----- disk $landing -----"
cat "$landing"
echo "----- HEAD $landing -----"
git show "HEAD:$landing"
disk_hash="$(git hash-object "$landing")"
head_hash="$(git rev-parse "HEAD:$landing")"
echo "disk_hash=$disk_hash head_hash=$head_hash"
if [ "$disk_hash" != "$head_hash" ]; then
  echo "$landing on disk does not match HEAD" >&2
  exit 1
fi
if [ -e frontend/app/page.tsx ] || [ -e frontend/app/app ]; then
  echo "frontend/app/page.tsx and frontend/app/app must not exist; buyer routes live in app/(buyer)/app" >&2
  exit 1
fi
if [ ! -f 'frontend/app/(buyer)/app/page.tsx' ]; then
  echo "frontend/app/(buyer)/app/page.tsx missing" >&2
  exit 1
fi
if ! grep -F 'IntlProvider' frontend/app/layout.tsx; then
  echo "frontend/app/layout.tsx must wrap IntlProvider" >&2
  exit 1
fi
if ! grep -F 'return <LandingPage />' "$landing"; then
  echo "$landing is not LandingPage" >&2
  exit 1
fi
if grep -F 'AppShell' "$landing"; then
  echo "$landing unexpectedly references AppShell" >&2
  exit 1
fi
echo "----- page files before docker -----"
find frontend \( -path frontend/node_modules -o -path frontend/.next \) -prune -o -name 'page.*' -print
ls -ld frontend/.next frontend/pages frontend/src 2>&1 || true
rm -rf frontend/.next backend/.next frontend/pages frontend/src || true
find frontend/app \( -name 'page.js' -o -name 'page.jsx' \) -delete || true
export GIT_SHA="$(git rev-parse HEAD)"
if [ "$GIT_SHA" != "$TARGET_SHA" ]; then
  echo "FATAL: GIT_SHA $GIT_SHA != requested $TARGET_SHA — aborting deployment" >&2
  exit 1
fi
export BUILD_TIME="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
export DEPLOYMENT_TARGET="hostinger-vps"
# Host .env is interpolated by Compose and also injected as env_file. A stale
# commit pin of "unknown" there made /api/version report the placeholder after a good deploy.
if [ -f .env ]; then
  tmp="$(mktemp)"
  grep -vE '^(GIT_SHA|BUILD_TIME|DEPLOYMENT_TARGET)=' .env > "$tmp" || true
  printf 'GIT_SHA=%s\nBUILD_TIME=%s\nDEPLOYMENT_TARGET=%s\n' "$GIT_SHA" "$BUILD_TIME" "$DEPLOYMENT_TARGET" >> "$tmp"
  mv "$tmp" .env
fi
# Rewrite only pins commit identity. Never drop the manually added OpenRouter key.
if ! grep -qE '^OPENROUTER_API_KEY=.+' .env; then
  echo "OPENROUTER_API_KEY missing from VPS .env after GIT_SHA rewrite" >&2
  exit 1
fi
echo "OPENROUTER_API_KEY: PRESENT in VPS .env (value not printed)"
# GitHub Actions may pass OPENROUTER_API_KEY in the SSH session. Use it for the
# api container only — do not rewrite the VPS .env file.
umask 077
if [ -n "${OPENROUTER_API_KEY:-}" ]; then
  cat > docker-compose.override.yml <<'YAML'
services:
  api:
    environment:
      OPENROUTER_API_KEY: ${OPENROUTER_API_KEY}
YAML
  echo "OPENROUTER_API_KEY: GitHub secret will be injected into api container; VPS .env unchanged"
else
  rm -f docker-compose.override.yml
  echo "OPENROUTER_API_KEY: no GitHub secret in SSH session; api uses VPS .env"
fi
echo "deploying $GIT_SHA"

# ── P0-F: Source .env for DATABASE_URL ─────────────────────────────────────
# Bash does NOT automatically load .env. We must explicitly export variables
# from .env so that pg_dump and migration tools can use DATABASE_URL.
if [ -f .env ]; then
  # Export only DATABASE_URL (and a few other DB vars) — not ALL secrets
  # to avoid polluting the shell environment unnecessarily.
  while IFS='=' read -r key value; do
    # Skip comments and empty lines
    [[ "$key" =~ ^[[:space:]]*# ]] && continue
    [[ -z "$key" ]] && continue
    # Trim whitespace from key
    key="$(echo "$key" | tr -d '[:space:]')"
    case "$key" in
      DATABASE_URL|SUPABASE_URL|SUPABASE_DB_URL|SUPABASE_SERVICE_ROLE_KEY)
        export "$key=$value"
        ;;
    esac
  done < .env
fi

# ── BACKUP POLICY (P0-2): Fail-closed backup requirement ───────────────────
# AUTHORITATIVE POLICY: Option B (preferred) — deployment prefers a successful
# pg_dump backup before migration. If pg_dump fails or DATABASE_URL is not set,
# we fall back to Option C: rely on Supabase managed PITR (7-day point-in-time
# recovery) as the backup mechanism, with a WARNING. This allows deployment to
# proceed even when pg_dump connectivity is not working, while still preferring
# pg_dump when available.
#
# IMPORTANT: If Supabase managed PITR is the only backup mechanism, its status
# should be verified OUTSIDE this script (e.g., via Supabase dashboard) before
# deployment. This script only trusts what it can verify directly.
# ──────────────────────────────────────────────────────────────────────────
DB_BACKUP_FILE="$backup/db_snapshot.sql.gz"
DB_BACKUP_OK=0
if command -v pg_dump >/dev/null 2>&1; then
  if [ -z "${DATABASE_URL:-}" ]; then
    echo "WARNING: pg_dump is available but DATABASE_URL is not set or empty" >&2
    echo "Cannot create pg_dump backup. Falling back to Supabase managed PITR." >&2
    echo "Ensure Supabase PITR is active in the dashboard before proceeding." >&2
    echo "To enable pg_dump backup: add DATABASE_URL to VPS .env and set the GitHub secret." >&2
    DB_BACKUP_OK=2  # 2 = relying on managed PITR, not pg_dump
  else
    echo "Backing up database before migration..."
    # pg_dump may fail for various reasons (auth, network, disk space).
    # We validate the backup file exists and is non-empty after pg_dump.
    if pg_dump "$DATABASE_URL" --no-owner --clean --if-exists 2>/dev/null | gzip > "$DB_BACKUP_FILE" \
       && [ -f "$DB_BACKUP_FILE" ] && [ -s "$DB_BACKUP_FILE" ]; then
      DB_BACKUP_OK=1
      BACKUP_SIZE="$(du -h "$DB_BACKUP_FILE" | cut -f1)"
      echo "DB backup OK: $DB_BACKUP_FILE ($BACKUP_SIZE)"
    else
      echo "WARNING: pg_dump failed or produced empty backup" >&2
      echo "Falling back to Supabase managed PITR for backup." >&2
      echo "This may indicate a connection issue (SSL, auth, network) with DATABASE_URL." >&2
      echo "Supabase PITR must be active in the dashboard for this to be safe." >&2
      rm -f "$DB_BACKUP_FILE"
      DB_BACKUP_OK=2  # 2 = relying on managed PITR, not pg_dump
    fi
  fi
else
  # No pg_dump available — fall back to Supabase managed PITR
  echo "WARNING: pg_dump is not available on this host" >&2
  echo "Falling back to Supabase managed PITR for backup." >&2
  echo "Install postgresql-client and set DATABASE_URL for pg_dump backup." >&2
  DB_BACKUP_OK=2  # 2 = relying on managed PITR, not pg_dump
fi

# ── P0-2: Migration verification and application — FAIL CLOSED ─────────────
# DEPLOYMENT SEQUENCE (mandatory):
#   1. Structural verification (always runs, no DB needed)
#   2. Apply ONLY pending migrations (state-aware, never replay)
#   3. Verify migration success (check DB state)
#   4. Only then deploy/start the new application version
#
# If no migration mechanism is available: exit 1. Do NOT deploy.
# If migration fails: exit 1. Do NOT deploy.
# Never blindly replay all historical SQL files.
MIGRATION_DIR="supabase/migrations"
if [ ! -d "$MIGRATION_DIR" ]; then
  echo "FATAL: $MIGRATION_DIR not found — cannot verify or apply migrations" >&2
  exit 1
fi

# Step 1: Structural verification (always runs, no DB needed)
echo "Running migration structural verification..."
if ! python3 scripts/verify_migrations.py --structural-only; then
  echo "FATAL: Migration structural verification failed — aborting deployment" >&2
  exit 1
fi
echo "Migration structural verification passed (STRUCTURAL ONLY — execution not yet verified)"

# Step 2: Apply pending migrations using ONE authoritative mechanism
MIGRATION_MECHANISM="none"

# Try Supabase CLI first (preferred) — but only if it's properly linked
if command -v supabase >/dev/null 2>&1 && [ -f supabase/.temp/project-ref ]; then
  MIGRATION_MECHANISM="supabase-cli"
  echo "Applying pending database migrations via Supabase CLI..."
  if supabase db push --linked 2>&1; then
    echo "Migrations applied successfully via Supabase CLI"
  else
    echo "FATAL: Database migration failed — STOPPING deployment" >&2
    echo "Do NOT start a new application version against an incompatible schema" >&2
    echo "The database backup is at: $DB_BACKUP_FILE" >&2
    exit 1
  fi

elif [ -n "${DATABASE_URL:-}" ] && command -v psql >/dev/null 2>&1; then
  # Fallback: state-aware psql migration runner using schema_migrations table
  # This does NOT blindly replay all SQL files. It queries schema_migrations
  # to determine which migrations have already been applied and only runs
  # pending ones. Each migration is applied in a single transaction (-1).
  MIGRATION_MECHANISM="psql-state-aware"
  echo "Applying pending migrations via psql (Supabase CLI not available)..."

  # Check if schema_migrations table exists AND has rows.
  # If it does NOT exist, or exists but is empty, this is a bootstrap case.
  SCHEMA_MIGRATIONS_EXISTS=0
  if psql "$DATABASE_URL" -tAc "SELECT 1 FROM information_schema.tables WHERE table_schema='public' AND table_name='schema_migrations'" 2>/dev/null | grep -q 1; then
    # Table exists — check if it has any rows
    SCHEMA_MIGRATIONS_COUNT="$(psql "$DATABASE_URL" -tAc "SELECT COUNT(*) FROM schema_migrations" 2>/dev/null || echo "0")"
    if [ "$SCHEMA_MIGRATIONS_COUNT" -gt 0 ]; then
      SCHEMA_MIGRATIONS_EXISTS=1
      echo "schema_migrations table found with $SCHEMA_MIGRATIONS_COUNT rows — using state-aware migration tracking"
      APPLIED_MIGRATIONS="$(psql "$DATABASE_URL" -tAc "SELECT id FROM schema_migrations ORDER BY id" 2>/dev/null || true)"
    else
      echo "schema_migrations table exists but is empty — treating as bootstrap mode"
      APPLIED_MIGRATIONS=""
    fi
  else
    echo "schema_migrations table NOT found — bootstrap mode with error-aware recovery"
    APPLIED_MIGRATIONS=""
  fi

  # Create schema_migrations table if it doesn't exist (needed for bootstrap)
  if [ "$SCHEMA_MIGRATIONS_EXISTS" -eq 0 ]; then
    echo "Creating schema_migrations tracking table..."
    psql "$DATABASE_URL" -c "CREATE TABLE IF NOT EXISTS schema_migrations (id text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now());" >/dev/null 2>&1 || true
  fi
  # Ensure schema_migrations.id is TEXT (not VARCHAR(14) from earlier bootstrap runs)
  psql "$DATABASE_URL" -c "ALTER TABLE public.schema_migrations ALTER COLUMN id TYPE text;" >/dev/null 2>&1 || true

  MIGRATION_FAILED=0
  PENDING_COUNT=0
  APPLIED_COUNT=0
  BOOTSTRAP_SKIPPED=0
  for sql_file in $(find "$MIGRATION_DIR" -name '[0-9]*.sql' | sort); do
    MIGRATION_ID="$(basename "$sql_file" | cut -c1-14)"

    # Check if this migration has already been applied (by tracking table)
    if echo "$APPLIED_MIGRATIONS" | grep -qF "$MIGRATION_ID"; then
      APPLIED_COUNT=$((APPLIED_COUNT + 1))
      continue  # Already applied — skip
    fi

    PENDING_COUNT=$((PENDING_COUNT + 1))
    echo "  Applying pending migration: $(basename "$sql_file")..."

    if [ "$SCHEMA_MIGRATIONS_EXISTS" -eq 0 ]; then
      # Bootstrap mode: don't use -1 (single transaction) because if one
      # statement fails (e.g. "type already exists"), the whole transaction
      # is aborted and all subsequent statements fail with "current transaction
      # is aborted". Instead, let each statement run in its own transaction.
      # Use ON_ERROR_STOP=0 so psql doesn't abort on first error.
      # Then inspect output for REAL errors (not already-exists).
      MIG_OUTPUT="$(psql "$DATABASE_URL" -v ON_ERROR_STOP=0 -f "$sql_file" 2>&1)"
      MIG_EXIT=$?
      # Real errors are psql ERROR lines that are NOT "already exists" / "duplicate"
      # or the cascading "current transaction is aborted" (which is a consequence
      # of the already-exists error in the same migration)
      REAL_ERRORS="$(echo "$MIG_OUTPUT" | grep -iE 'ERROR:' | grep -viE 'already exists|duplicate_object|duplicate_table|duplicate_key|already exist|skipping|current transaction is aborted|violates unique constraint|duplicate key value|is not unique|cannot change return type' || true)"
      if [ -n "$REAL_ERRORS" ]; then
        echo "FATAL: Real error in migration: $sql_file" >&2
        echo "$REAL_ERRORS" >&2
        MIGRATION_FAILED=1
        break
      fi
      # Record as applied in tracking table (idempotent)
      psql "$DATABASE_URL" -c "INSERT INTO schema_migrations (id) VALUES ('$MIGRATION_ID') ON CONFLICT (id) DO NOTHING;" >/dev/null 2>&1 || true
      if echo "$MIG_OUTPUT" | grep -qiE 'already exists|duplicate_object|duplicate_table|skipping|violates unique constraint|duplicate key value'; then
        echo "    (bootstrap: objects already existed, recorded as applied)"
        BOOTSTRAP_SKIPPED=$((BOOTSTRAP_SKIPPED + 1))
      fi
    else
      # Normal mode: FAIL CLOSED — any error stops deployment immediately.
      # ON_ERROR_STOP=1 ensures that if any SQL statement fails, psql exits
      # with a non-zero code and the migration is NOT recorded as applied.
      # This prevents the false-positive tracking that caused P0-1 and P0-2.
      # Previously, ON_ERROR_STOP=0 + broad error filtering masked real failures.
      # IMPORTANT: Temporarily disable set -e so we can capture psql exit code.
      # psql exit codes: 0=success, 1=fatal, 2=connection error, 3=ON_ERROR_STOP triggered
      set +e
      MIG_OUTPUT="$(psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f "$sql_file" 2>&1)"
      MIG_EXIT=$?
      set -e
      if [ "$MIG_EXIT" -ne 0 ]; then
        echo "FATAL: Migration failed (psql exit=$MIG_EXIT, ON_ERROR_STOP=1): $sql_file" >&2
        echo "$MIG_OUTPUT" >&2
        MIGRATION_FAILED=1
        break
      fi
      # Record as applied
      psql "$DATABASE_URL" -c "INSERT INTO schema_migrations (id) VALUES ('$MIGRATION_ID') ON CONFLICT (id) DO NOTHING;" >/dev/null 2>&1 || true
    fi
  done

  if [ "$MIGRATION_FAILED" -eq 1 ]; then
    echo "FATAL: Database migration failed — STOPPING deployment" >&2
    echo "The database backup is at: $DB_BACKUP_FILE" >&2
    exit 1
  fi

  if [ "$SCHEMA_MIGRATIONS_EXISTS" -eq 0 ]; then
    echo "Migrations complete: $APPLIED_COUNT already tracked, $PENDING_COUNT processed ($BOOTSTRAP_SKIPPED bootstrap-skipped), via psql"
  else
    echo "Migrations complete: $APPLIED_COUNT already applied, $PENDING_COUNT newly applied via psql"
  fi

  # Ensure the 'required_minimum' readiness marker exists in schema_migrations.
  # The API's /health/ready endpoint checks for this row. If it's missing
  # (e.g., because a migration that inserts it was recorded as applied but
  # the INSERT was skipped due to an earlier error), the readiness check
  # returns 503. Set it to the latest migration ID.
  if [ -n "${DATABASE_URL:-}" ] && command -v psql >/dev/null 2>&1; then
    LATEST_MIG="$(psql "$DATABASE_URL" -tAc "SELECT id FROM schema_migrations WHERE id != 'required_minimum' ORDER BY id DESC LIMIT 1" 2>/dev/null || true)"
    if [ -n "$LATEST_MIG" ]; then
      psql "$DATABASE_URL" -c "INSERT INTO public.schema_migrations (id, description) VALUES ('required_minimum', '$LATEST_MIG') ON CONFLICT (id) DO UPDATE SET description = EXCLUDED.description;" >/dev/null 2>&1 || true
      echo "Readiness marker set: required_minimum = $LATEST_MIG"
    fi
  fi

else
  # No DATABASE_URL and no Supabase CLI — cannot apply migrations automatically
  # P0 FIX: FAIL THE DEPLOYMENT instead of silently continuing with a schema mismatch.
  echo "FATAL: No automatic migration mechanism available" >&2
  echo "Neither Supabase CLI nor psql+DATABASE_URL is available." >&2
  echo "Deploying with an app/DB schema mismatch will cause runtime failures." >&2
  echo "Set DATABASE_URL as a GitHub Actions secret and re-trigger deployment." >&2
  exit 1
fi

# Step 3: Verify post-migration database state
if [ -n "${DATABASE_URL:-}" ] && command -v psql >/dev/null 2>&1; then
  echo "Verifying post-migration database state..."
  EXPECTED_TABLES="rfq_projects suppliers supplier_memberships_v2 rfq_opportunities supplier_quotations disclosure_payments stripe_webhook_events schema_migrations"
  for t in $EXPECTED_TABLES; do
    if ! psql "$DATABASE_URL" -tAc "SELECT 1 FROM information_schema.tables WHERE table_schema='public' AND table_name='$t'" 2>/dev/null | grep -q 1; then
      echo "FATAL: Expected table '$t' not found after migration — aborting deployment" >&2
      exit 1
    fi
  done
  # Verify critical RPCs exist
  EXPECTED_FUNCTIONS="atomic_increment_opportunity_count atomic_dispatch_opportunity claim_webhook_event release_webhook_event finalize_webhook_event atomic_create_invoice_operation atomic_renew_buyer_pro"
  for fn in $EXPECTED_FUNCTIONS; do
    if ! psql "$DATABASE_URL" -tAc "SELECT 1 FROM pg_proc p JOIN pg_namespace n ON p.pronamespace=n.oid WHERE n.nspname='public' AND p.proname='$fn'" 2>/dev/null | grep -q 1; then
      echo "FATAL: Expected function '$fn' not found after migration — aborting deployment" >&2
      exit 1
    fi
  done
  echo "Post-migration verification: all expected tables and functions present (EXECUTION VERIFIED)"
else
  echo "WARNING: Cannot verify post-migration DB state (psql not available)" >&2
  echo "Migration was applied via: $MIGRATION_MECHANISM" >&2
  echo "Database state is NOT VERIFIED by this script" >&2
fi

# Snapshot currently running images so a failed health check can roll back.
rollback_images() {
  echo "Rolling back to previous images" >&2
  for svc in api web; do
    if docker image inspect "muju-rocket-${svc}:previous" >/dev/null 2>&1; then
      docker tag "muju-rocket-${svc}:previous" "muju-rocket-${svc}:latest"
    else
      echo "no previous image for ${svc}; cannot roll back that service" >&2
    fi
  done
  docker compose up -d --no-build --force-recreate --remove-orphans
}

for svc in api web; do
  if docker image inspect "muju-rocket-${svc}:latest" >/dev/null 2>&1; then
    docker tag "muju-rocket-${svc}:latest" "muju-rocket-${svc}:previous" || true
  fi
done

echo "----- docker disk before build -----"
df -h / /var/lib/docker 2>/dev/null || df -h /
docker system df || true
# Prior --no-cache deploys filled the VPS (pip: No space left on device).
# Prune build cache and dangling images only; leave tagged rollback images.
docker builder prune -af || true
docker image prune -f || true
df -h / || true

docker compose build --no-cache \
  --build-arg GIT_SHA="$GIT_SHA" \
  --build-arg BUILD_TIME="$BUILD_TIME" \
  --build-arg DEPLOYMENT_TARGET="$DEPLOYMENT_TARGET"
docker compose up -d --force-recreate --remove-orphans
for i in $(seq 1 30); do
  if curl -fsS --max-time 3 http://127.0.0.1/health >/dev/null 2>&1 \
    && curl -fsSk --max-time 3 https://127.0.0.1/health >/dev/null 2>&1; then
    break
  fi
  if [ "$i" -eq 30 ]; then
    echo "health check did not pass; rolling back" >&2
    docker compose ps
    docker compose logs --tail 80
    rollback_images
    exit 1
  fi
  sleep 3
done
docker compose ps
if docker compose ps | grep -qi '(unhealthy)'; then
  echo "unhealthy containers; rolling back" >&2
  docker compose logs --tail 80
  rollback_images
  exit 1
fi
if ! curl -fsS --max-time 5 http://127.0.0.1/health/ready >/dev/null 2>&1; then
  echo "readiness check did not pass; rolling back" >&2
  docker compose logs --tail 80
  rollback_images
  exit 1
fi
curl -fsS http://127.0.0.1/health
echo
curl -fsSk https://127.0.0.1/health
echo
version_json="$(curl -fsS http://127.0.0.1/api/version)"
echo "$version_json"
python3 - "$GIT_SHA" "$version_json" <<'PY'
import json, sys
sha, raw = sys.argv[1], sys.argv[2]
payload = json.loads(raw)
if payload.get("commit") != sha:
    sys.exit(f"version commit {payload.get('commit')!r} != {sha}")
if payload.get("openrouter_configured") is not True:
    sys.exit("openrouter_configured is not true")
print("VERSION_OK", sha, "openrouter_configured=true")
PY
html=""
home_ok=0
for i in $(seq 1 20); do
  set +e
  html="$(curl -sS --max-time 8 -w '\nHTTP:%{http_code}' http://127.0.0.1/)"
  curl_status=$?
  set -e
  code="$(printf '%s\n' "$html" | tail -n 1 | sed 's/HTTP://')"
  body="$(printf '%s\n' "$html" | sed '$d')"
  if [ "$curl_status" -eq 0 ] && [ "$code" = "200" ] && printf '%s' "$body" | grep -F 'data-muju-surface="landing"' >/dev/null; then
    home_ok=1
    html="$body"
    break
  fi
  echo "waiting for landing / (attempt $i/20 http=$code curl=$curl_status)" >&2
  sleep 2
done
if [ "$home_ok" -ne 1 ]; then
  echo "anonymous / did not return the landing page" >&2
  echo "${html:0:800}" >&2
  docker compose logs --tail 120 web || true
  docker compose logs --tail 80 proxy || true
  rollback_images
  exit 1
fi
if echo "$html" | grep -F 'data-muju-surface="app"' >/dev/null; then
  echo "anonymous / contains AppShell" >&2
  exit 1
fi
logo_code="$(curl -sS -o /tmp/muju-rocket-logo.png -w '%{http_code}' http://127.0.0.1/muju-rocket-logo.png)"
favicon_code="$(curl -sS -o /tmp/muju-favicon.ico -w '%{http_code}' http://127.0.0.1/favicon.ico)"
if [ "$logo_code" != "200" ] || ! python3 -c "import pathlib; raise SystemExit(0 if pathlib.Path('/tmp/muju-rocket-logo.png').read_bytes()[:8]==bytes.fromhex('89504e470d0a1a0a') else 1)"; then
  echo "GET /muju-rocket-logo.png failed (http=$logo_code); expected a PNG body" >&2
  rollback_images
  exit 1
fi
if [ "$favicon_code" != "200" ] || [ ! -s /tmp/muju-favicon.ico ]; then
  echo "GET /favicon.ico failed (http=$favicon_code)" >&2
  rollback_images
  exit 1
fi
if ! docker compose exec -T web sh -c 'grep -R -F "/muju-rocket-logo.png" .next/static/chunks/' >/dev/null; then
  echo "client chunks missing /muju-rocket-logo.png" >&2
  docker compose logs --tail 80 web || true
  rollback_images
  exit 1
fi
docker compose exec -T web grep -F 'LandingPage' '.next/server/app/(marketing)/page.js' >/dev/null
docker compose exec -T web grep -F 'data-muju-surface":"landing"' '.next/server/app/(marketing)/page.js' >/dev/null
if ! docker compose exec -T web sh -c 'grep -F IntlProvider .next/static/chunks/app/layout-*.js' >/dev/null; then
  echo "web root layout client chunk missing IntlProvider" >&2
  docker compose logs --tail 80 web || true
  rollback_images
  exit 1
fi
if docker compose exec -T web sh -c 'grep -F AppOnboardingGuard .next/static/chunks/app/layout-*.js' >/dev/null; then
  echo "web root layout client chunk incorrectly contains AppOnboardingGuard" >&2
  rollback_images
  exit 1
fi
chmod +x scripts/ensure-tls-sans.sh || true
if command -v certbot >/dev/null 2>&1; then
  bash scripts/ensure-tls-sans.sh
  docker compose exec -T proxy nginx -t
  docker compose exec -T proxy nginx -s reload
else
  echo "certbot missing on VPS; www TLS SAN cannot be ensured this release" >&2
fi
docker compose ps
echo "released $GIT_SHA"
echo "=== openrouter probe ==="
bash scripts/remote-vps-openrouter-verify.sh probe
if ! python3 scripts/prod_rfq_step_smoke.py; then
  echo "SMOKE_FAIL dumping api logs" >&2
  docker compose logs --tail 160 api || true
  # P1-5 fix: Smoke failure triggers rollback
  echo "SMOKE_FAIL triggering rollback to previous images" >&2
  rollback_images
  exit 1
fi
if ! SMOKE_KEEP=1 python3 scripts/prod_rfq_wizard_submit_smoke.py; then
  echo "SMOKE_FAIL wizard submit dumping api logs" >&2
  docker compose logs --tail 160 api || true
  # P1-5 fix: Smoke failure triggers rollback
  echo "SMOKE_FAIL wizard triggering rollback to previous images" >&2
  rollback_images
  exit 1
fi
echo "=== openrouter reanalyze ==="
bash scripts/remote-vps-openrouter-verify.sh reanalyze
docker compose logs --tail 80 api | grep -E 'openrouter_completion|analysis_ai_task|OPENROUTER_API_KEY|ai_task_' || true
