#!/usr/bin/env python3
"""Migration verification script for MUJU Rocket.

Performs two levels of verification:
  1. STRUCTURAL: Validates SQL files are parseable, correctly ordered,
     and contain expected DDL/DML without obvious syntax issues.
  2. EXECUTION: If a PostgreSQL connection is available AND the target
     is confirmed to be a disposable/test database, executes all
     migrations in order.

SAFETY INVARIANT (Issue 7):
    Migration execution verification must NEVER accidentally mutate
    production. The script requires:
      a) An explicitly supplied --dsn AND --allow-execution flag
      b) The DSN must contain keywords indicating it is a test/disposable
         database, OR the user must pass --confirm-disposable

    If execution mode cannot establish that the target is safe: FAIL CLOSED.

DISTINCTION INVARIANT (Issue 8):
    STRUCTURAL PASS vs DATABASE EXECUTION PASS are always distinct.
    If no PostgreSQL database is available: EXECUTION = NOT VERIFIED.
    If structural passes but execution cannot run: report explicitly
    as "STRUCTURAL: PASS, EXECUTION: NOT VERIFIED".

Usage:
  python scripts/verify_migrations.py [--dsn DSN] [--structural-only]
                                      [--allow-execution] [--confirm-disposable]

Exit codes:
  0 — all requested verifications passed (or NOT VERIFIED with --structural-only)
  1 — structural verification failed
  2 — execution verification failed (SQL error during migration)
  3 — safety guard triggered (refusing to execute against non-disposable database)
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

MIGRATION_DIR = Path("supabase/migrations")

# Expected tables after all migrations
EXPECTED_TABLES = [
    "rfq_projects",
    "rfq_cost_estimates",
    "suppliers",
    "supplier_memberships_v2",
    "rfq_opportunities",
    "supplier_quotations",
    "disclosure_payments",
    "stripe_webhook_events",
    "commercial_transactions",
    "membership_renewal_effects",
    "schema_migrations",
]

# Expected functions after all migrations
EXPECTED_FUNCTIONS = [
    "atomic_increment_opportunity_count",
    "atomic_dispatch_opportunity",
    "claim_webhook_event",
    "release_webhook_event",
    "finalize_webhook_event",
    "atomic_activate_membership",
    "atomic_complete_disclosure",
    "atomic_cancel_membership",
    "atomic_refund_disclosure",
    "atomic_renew_membership",
    "atomic_get_or_create_company",
]

# Patterns that indicate a disposable/test database (case-insensitive check in DSN)
DISPOSABLE_DB_PATTERNS = [
    "test",
    "tmp",
    "temp",
    "disposable",
    "sandbox",
    "ci_",
    "_test",
    "_tmp",
    "_ci",
    "verify_migrations",
]

# Patterns that indicate a production database (BLOCKED from execution)
PRODUCTION_DB_PATTERNS = [
    "prod",
    "production",
    "live",
    "main",
    "primary",
    "replica",
    "readreplica",
    "rw-",  # common cloud naming: rw-0, rw-1
]


def _is_likely_disposable(dsn: str) -> bool:
    """Check if a DSN appears to point to a disposable/test database."""
    dsn_lower = dsn.lower()
    for pattern in DISPOSABLE_DB_PATTERNS:
        if pattern in dsn_lower:
            return True
    return False


def _is_likely_production(dsn: str) -> bool:
    """Check if a DSN appears to point to a production database.

    FAIL-CLOSED: If the DSN matches production patterns, refuse execution
    even if --confirm-disposable is passed. This is a hard safety guard
    that cannot be overridden by flags.
    """
    dsn_lower = dsn.lower()
    for pattern in PRODUCTION_DB_PATTERNS:
        if pattern in dsn_lower:
            return True
    return False


def verify_structural() -> list[str]:
    """Validate migration files structurally. Returns list of errors."""
    errors: list[str] = []

    if not MIGRATION_DIR.is_dir():
        errors.append(f"Migration directory not found: {MIGRATION_DIR}")
        return errors

    sql_files = sorted(MIGRATION_DIR.glob("*.sql"))

    # Filter out non-timestamped files (e.g., create_admin_user.sql)
    timestamped = [f for f in sql_files if re.match(r"^\d{14}", f.stem)]

    if not timestamped:
        errors.append("No timestamped migration files found")
        return errors

    print(f"Found {len(timestamped)} timestamped migration files")

    # Check ordering (timestamps should be strictly increasing)
    prev_ts = ""
    for f in timestamped:
        ts = f.stem[:14]  # first 14 chars are the timestamp
        if ts <= prev_ts:
            errors.append(f"Migration ordering violation: {f.name} (ts={ts}) <= prev (ts={prev_ts})")
        prev_ts = ts

    # Check each file is non-empty and doesn't have obvious issues
    for f in timestamped:
        content = f.read_text()
        if not content.strip():
            errors.append(f"Empty migration file: {f.name}")
            continue

        # Check for balanced transaction BEGIN/COMMIT (not PL/pgSQL BEGIN..END)
        # PL/pgSQL uses BEGIN inside DO blocks and CREATE FUNCTION — we must
        # exclude those. A transaction BEGIN appears at the start of a line
        # or after a semicolon, not after LANGUAGE plpgsql.
        tx_begins = len(re.findall(r"(?:^|;)\s*BEGIN\s*;", content, re.MULTILINE))
        tx_commits = len(re.findall(r"\bCOMMIT\s*;", content, re.IGNORECASE))
        if tx_begins > 0 and tx_begins != tx_commits:
            errors.append(f"{f.name}: unbalanced transaction BEGIN ({tx_begins}) / COMMIT ({tx_commits})")

    # Check that schema_migrations table is created somewhere
    schema_migration_found = False
    for f in timestamped:
        content = f.read_text()
        if re.search(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:public\.)?schema_migrations", content, re.IGNORECASE):
            schema_migration_found = True
            break
    if not schema_migration_found:
        errors.append("schema_migrations table not defined in any migration")

    # Check that critical RPCs are defined
    critical_rpcs = ["atomic_increment_opportunity_count", "atomic_dispatch_opportunity",
                     "claim_webhook_event", "release_webhook_event", "finalize_webhook_event",
                     "atomic_activate_membership", "atomic_complete_disclosure",
                     "atomic_cancel_membership", "atomic_refund_disclosure",
                     "atomic_renew_membership", "atomic_get_or_create_company"]
    for rpc_name in critical_rpcs:
        rpc_found = False
        for f in timestamped:
            content = f.read_text()
            if re.search(rf"CREATE\s+(?:OR\s+REPLACE\s+)?FUNCTION\s+(?:public\.)?{rpc_name}", content, re.IGNORECASE):
                rpc_found = True
                break
        if not rpc_found:
            errors.append(f"{rpc_name} RPC not defined in any migration")

    # Check for dangerous operations (DROP TABLE without IF EXISTS)
    for f in timestamped:
        content = f.read_text()
        if re.search(r"\bDROP\s+TABLE\b(?!\s+IF\s+EXISTS)", content, re.IGNORECASE):
            errors.append(f"{f.name}: contains DROP TABLE without IF EXISTS")

    # Check for GRANT/REVOKE consistency (every GRANT should have context)
    for f in timestamped:
        content = f.read_text()
        grants = re.findall(r"GRANT\s+.+?TO\s+(\w+)", content, re.IGNORECASE)
        for grantee in grants:
            if grantee.upper() in ("PUBLIC",):
                errors.append(f"{f.name}: GRANT TO PUBLIC is a security risk")

    return errors


def verify_execution(dsn: str) -> list[str]:
    """Execute migrations against a real database. Returns list of errors."""
    import psycopg2
    errors: list[str] = []

    try:
        conn = psycopg2.connect(dsn)
        conn.autocommit = True
        cur = conn.cursor()

        # Get sorted migration files
        sql_files = sorted(f for f in MIGRATION_DIR.glob("*.sql") if re.match(r"^\d{14}", f.stem))

        # Execute each migration in order
        for f in sql_files:
            print(f"  Applying {f.name}...")
            content = f.read_text()
            try:
                cur.execute(content)
            except Exception as exc:
                errors.append(f"Migration failed: {f.name}: {exc}")
                break

        if not errors:
            # Verify expected tables exist
            cur.execute("""
                SELECT tablename FROM pg_tables
                WHERE schemaname = 'public'
            """)
            existing_tables = {row[0] for row in cur.fetchall()}
            for t in EXPECTED_TABLES:
                if t not in existing_tables:
                    errors.append(f"Expected table not found: {t}")

            # Verify expected functions exist
            cur.execute("""
                SELECT routine_name FROM information_schema.routines
                WHERE routine_schema = 'public'
            """)
            existing_functions = {row[0] for row in cur.fetchall()}
            for fn in EXPECTED_FUNCTIONS:
                if fn not in existing_functions:
                    errors.append(f"Expected function not found: {fn}")

            # Verify schema_migrations state
            cur.execute("SELECT COUNT(*) FROM schema_migrations")
            count = cur.fetchone()[0]
            print(f"  schema_migrations rows: {count}")

        cur.close()
        conn.close()
    except Exception as exc:
        errors.append(f"Database connection/query error: {exc}")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify MUJU Rocket database migrations")
    parser.add_argument("--dsn", default=os.environ.get("DATABASE_URL"), help="PostgreSQL DSN")
    parser.add_argument("--structural-only", action="store_true", help="Only structural verification")
    parser.add_argument("--allow-execution", action="store_true",
                        help="Allow execution verification (requires --confirm-disposable for production DSNs)")
    parser.add_argument("--confirm-disposable", action="store_true",
                        help="Confirm the target database is disposable/test (safety guard)")
    args = parser.parse_args()

    print("=" * 60)
    print("MIGRATION VERIFICATION — MUJU Rocket")
    print("=" * 60)

    # Phase 1: Structural verification (always runs)
    print("\n--- STRUCTURAL VERIFICATION ---")
    structural_errors = verify_structural()
    if structural_errors:
        print("FAIL — structural errors:")
        for e in structural_errors:
            print(f"  X {e}")
        return 1
    print("PASS — structural verification OK")

    # Phase 2: Execution verification (only if explicitly requested)
    if args.structural_only:
        print("\n--- EXECUTION VERIFICATION ---")
        print("NOT VERIFIED — --structural-only flag set")
        print("STRUCTURAL: PASS")
        print("EXECUTION: NOT VERIFIED")
        return 0

    print("\n--- EXECUTION VERIFICATION ---")
    if not args.dsn:
        print("NOT VERIFIED — no DATABASE_URL available and no --dsn provided")
        print("Migrations have NOT been executed against a real database.")
        print("STRUCTURAL: PASS")
        print("EXECUTION: NOT VERIFIED")
        return 0

    if not args.allow_execution:
        print("NOT VERIFIED — execution not requested (--allow-execution flag required)")
        print("SAFETY: To execute migrations against a database, you must explicitly")
        print("  pass --allow-execution and --confirm-disposable.")
        print("  The target DSN MUST be a disposable/test database.")
        print("  This script will NEVER execute migrations against production.")
        print("STRUCTURAL: PASS")
        print("EXECUTION: NOT VERIFIED")
        return 0

    # Safety guard: HARD BLOCK production DSNs (cannot be overridden)
    if _is_likely_production(args.dsn):
        print("FATAL — PRODUCTION DSN DETECTED.")
        print("  The DSN matches production database patterns:", ", ".join(PRODUCTION_DB_PATTERNS))
        print("  Migration execution against a production database is ABSOLUTELY FORBIDDEN.")
        print("  This check cannot be overridden by --confirm-disposable.")
        print("STRUCTURAL: PASS")
        print("EXECUTION: NOT VERIFIED (production DSN blocked)")
        return 3

    # Safety guard: Verify the target is likely disposable
    if not _is_likely_disposable(args.dsn) and not args.confirm_disposable:
        print("FATAL — SAFETY GUARD: DSN does not appear to be a disposable/test database.")
        print("  The DSN must contain one of these patterns: " + ", ".join(DISPOSABLE_DB_PATTERNS))
        print("  Or you must pass --confirm-disposable to explicitly confirm the target is disposable.")
        print("  Migration execution against a non-disposable database is FORBIDDEN.")
        print("STRUCTURAL: PASS")
        print("EXECUTION: NOT VERIFIED (safety guard)")
        return 3

    try:
        import psycopg2  # noqa: F401
    except ImportError:
        print("NOT VERIFIED — psycopg2 not available, cannot execute migrations")
        print("STRUCTURAL: PASS")
        print("EXECUTION: NOT VERIFIED")
        return 0

    print(f"Executing migrations against: {args.dsn.split('@')[-1] if '@' in args.dsn else '<provided DSN>'}")
    execution_errors = verify_execution(args.dsn)
    if execution_errors:
        print("FAIL — execution errors:")
        for e in execution_errors:
            print(f"  X {e}")
        print("STRUCTURAL: PASS")
        print("EXECUTION: FAIL")
        return 2
    print("PASS — execution verification OK")
    print("STRUCTURAL: PASS")
    print("EXECUTION: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
