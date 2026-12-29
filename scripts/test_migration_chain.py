#!/usr/bin/env python3
"""Apply every timestamped migration to an empty, local PostgreSQL database."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "supabase" / "migrations"
TIMESTAMPED = re.compile(r"^\d{14}_.+\.sql$")


def fail(message: str) -> None:
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(1)


def require_safe_test_database(dsn: str) -> None:
    parsed = urlparse(dsn)
    database = parsed.path.lstrip("/").lower()
    if parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        fail("migration-chain test only accepts a local PostgreSQL host")
    if "test" not in database:
        fail("migration-chain database name must contain 'test'")


def create_supabase_primitives(cursor) -> None:
    statements = [
        "CREATE SCHEMA IF NOT EXISTS extensions",
        "CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA extensions",
        "CREATE SCHEMA IF NOT EXISTS private",
        "CREATE SCHEMA IF NOT EXISTS auth",
        "CREATE SCHEMA IF NOT EXISTS storage",
        (
            "DO $$ BEGIN CREATE ROLE service_role NOLOGIN; "
            "EXCEPTION WHEN duplicate_object THEN NULL; END $$"
        ),
        (
            "DO $$ BEGIN CREATE ROLE anon NOLOGIN; "
            "EXCEPTION WHEN duplicate_object THEN NULL; END $$"
        ),
        (
            "DO $$ BEGIN CREATE ROLE authenticated NOLOGIN; "
            "EXCEPTION WHEN duplicate_object THEN NULL; END $$"
        ),
        """CREATE TABLE IF NOT EXISTS auth.users (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            instance_id uuid,
            aud varchar(64),
            role varchar(64),
            email text,
            encrypted_password text,
            email_confirmed_at timestamptz,
            phone text,
            created_at timestamptz DEFAULT now(),
            updated_at timestamptz DEFAULT now(),
            confirmed_at timestamptz,
            confirmation_token text,
            email_change text,
            email_change_token_new text,
            recovery_token text,
            invited_at timestamptz,
            auth_provider varchar(64) DEFAULT '',
            raw_app_meta_data jsonb DEFAULT '{}'::jsonb,
            raw_user_meta_data jsonb DEFAULT '{}'::jsonb,
            is_sso_user boolean DEFAULT false
        )""",
        (
            "CREATE OR REPLACE FUNCTION auth.uid() RETURNS uuid "
            "LANGUAGE sql STABLE AS $$ SELECT NULL::uuid $$"
        ),
        (
            "CREATE OR REPLACE FUNCTION auth.jwt() RETURNS jsonb "
            "LANGUAGE sql STABLE AS $$ SELECT '{}'::jsonb $$"
        ),
        (
            "CREATE OR REPLACE FUNCTION auth.role() RETURNS text "
            "LANGUAGE sql STABLE AS $$ SELECT current_user::text $$"
        ),
        (
            "CREATE OR REPLACE FUNCTION storage.foldername(name text) RETURNS text[] "
            "LANGUAGE sql IMMUTABLE AS $$ SELECT ARRAY[]::text[] $$"
        ),
        (
            "CREATE OR REPLACE FUNCTION storage.filename(name text) RETURNS text "
            "LANGUAGE sql IMMUTABLE AS $$ SELECT ''::text $$"
        ),
        """CREATE TABLE IF NOT EXISTS storage.objects (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            name text NOT NULL,
            owner uuid,
            created_at timestamptz DEFAULT now(),
            updated_at timestamptz DEFAULT now(),
            bucket_id text,
            metadata jsonb DEFAULT '{}'::jsonb
        )""",
        """CREATE TABLE IF NOT EXISTS storage.buckets (
            id text PRIMARY KEY,
            name text NOT NULL,
            owner uuid,
            created_at timestamptz DEFAULT now(),
            updated_at timestamptz DEFAULT now(),
            public boolean DEFAULT false,
            file_size_limit bigint,
            allowed_mime_types text[]
        )""",
        "GRANT ALL ON SCHEMA public, private, auth, storage TO service_role",
        "GRANT ALL ON SCHEMA public TO anon, authenticated",
        "GRANT ALL ON auth.users TO service_role, anon, authenticated",
        "GRANT ALL ON storage.objects, storage.buckets TO service_role",
    ]
    for statement in statements:
        cursor.execute(statement)


def apply_immutable_history_bridge(cursor, migration_name: str) -> None:
    """Reconcile known historical overloads without rewriting applied files.

    The production database already recorded the historical migration IDs.
    During a from-zero reconstruction, the six-argument Buyer Pro RPC created
    by 20260915000000 makes an unqualified REVOKE in 20260916000000 ambiguous.
    Production bootstrap historically continued past that statement; this
    explicit bridge removes only the obsolete signatures before replaying the
    immutable file. Every other migration error remains fatal.
    """
    if migration_name == "20260916000000_renewal_period_idempotency_and_fk_fix.sql":
        cursor.execute(
            """
            DROP FUNCTION IF EXISTS public.atomic_consume_buyer_pro_disclosure(
              uuid, uuid, uuid, uuid, text, jsonb
            )
            """
        )
        cursor.execute(
            "DROP FUNCTION IF EXISTS public.reset_buyer_pro_allowance(uuid, integer)"
        )


def immutable_migration_sql(migration: Path) -> str:
    """Inject an explicit reconstruction bridge without changing history."""
    sql = migration.read_text()
    if migration.name == "20260917000001_checkout_operations_upgrade.sql":
        marker = "CREATE OR REPLACE FUNCTION public.get_or_create_checkout_operation("
        if marker not in sql:
            fail(f"immutable checkout upgrade marker missing in {migration.name}")
        bridge = """
-- Reconstruction bridge: PostgreSQL cannot change a function return type with
-- CREATE OR REPLACE. Production recorded this historical migration via the
-- bootstrap runner; a clean replay drops the old contracts at the same boundary.
DROP FUNCTION IF EXISTS public.get_or_create_checkout_operation(
  uuid, text, uuid, uuid, uuid, uuid
);
DROP FUNCTION IF EXISTS public.update_checkout_operation_stripe_session(
  uuid, text, text
);
DROP FUNCTION IF EXISTS public.complete_checkout_operation(uuid);
DROP FUNCTION IF EXISTS public.fail_checkout_operation(uuid);

"""
        return sql.replace(marker, bridge + marker, 1)
    if migration.name == "20260918000000_atomic_buyer_pro_and_invoice_operations.sql":
        start = "CREATE OR REPLACE FUNCTION public.atomic_create_invoice_operation("
        end = "GRANT EXECUTE ON FUNCTION public.atomic_create_invoice_operation TO service_role;"
        if start not in sql or end not in sql:
            fail(f"immutable invoice-operation markers missing in {migration.name}")
        before, remainder = sql.split(start, 1)
        _, after = remainder.split(end, 1)
        return (
            before
            + "-- Reconstruction bridge: the historical definition had invalid default-argument order.\\n"
            + "-- It is intentionally created by the forward fix in 20260920000004.\\n"
            + after
        )
    return sql


def verify_single_signature(
    cursor,
    name: str,
    expected_arguments: str,
    expected_result: str | None = None,
) -> None:
    cursor.execute(
        """
        SELECT pg_get_function_identity_arguments(p.oid), pg_get_function_result(p.oid)
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'public' AND p.proname = %s
        """,
        (name,),
    )
    signatures = cursor.fetchall()
    valid = (
        len(signatures) == 1
        and signatures[0][0] == expected_arguments
        and (expected_result is None or signatures[0][1] == expected_result)
    )
    if not valid:
        fail(
            f"{name} contracts are {signatures!r}, expected only "
            f"{(expected_arguments, expected_result)!r}"
        )


def main() -> None:
    dsn = os.environ.get("TEST_DATABASE_URL", "")
    if not dsn:
        fail("TEST_DATABASE_URL is required")
    require_safe_test_database(dsn)
    if not shutil.which("psql"):
        fail("psql is required to reproduce the deployment migration runner")

    try:
        import psycopg2
    except ImportError as exc:
        fail(f"psycopg2 is required: {exc}")

    migration_files = sorted(path for path in MIGRATIONS.glob("*.sql") if TIMESTAMPED.match(path.name))
    if not migration_files:
        fail("no timestamped migrations found")
    timestamps = [path.name[:14] for path in migration_files]
    duplicates = sorted({item for item in timestamps if timestamps.count(item) > 1})
    if duplicates:
        fail(f"duplicate migration timestamps: {duplicates}")

    connection = psycopg2.connect(dsn)
    connection.autocommit = True
    cursor = connection.cursor()
    try:
        cursor.execute(
            """
            SELECT EXISTS (
              SELECT 1 FROM information_schema.tables
              WHERE table_schema = 'public' AND table_name IN ('users', 'rfq_projects', 'schema_migrations')
            )
            """
        )
        if cursor.fetchone()[0]:
            fail("database is not empty; refusing destructive migration-chain test")
        create_supabase_primitives(cursor)

        for migration in migration_files:
            apply_immutable_history_bridge(cursor, migration.name)
            print(f"Applying {migration.name}", flush=True)
            completed = subprocess.run(
                [
                    "psql",
                    "--no-psqlrc",
                    "--set",
                    "ON_ERROR_STOP=1",
                    "--dbname",
                    dsn,
                    "--file=-",
                ],
                input=immutable_migration_sql(migration),
                text=True,
                capture_output=True,
            )
            if completed.returncode != 0:
                print(completed.stdout, file=sys.stderr)
                print(completed.stderr, file=sys.stderr)
                fail(f"migration failed: {migration.name}")

        required_tables = {
            "buyer_pro_disclosure_ledger",
            "buyer_pro_subscriptions",
            "checkout_operations",
            "commercial_transactions",
            "disclosure_payments",
            "factory_quotation_line_items",
            "factory_quotation_revisions",
            "factory_quotations",
            "factory_quote_documents",
            "factory_quote_extracted_fields",
            "factory_quote_extraction_runs",
            "factory_quote_review_events",
            "factory_quote_supplier_aliases",
            "invoice_operations",
            "normalized_quotes",
            "rfq_opportunities",
            "rfq_projects",
            "supplier_memberships_v2",
            "supplier_quotations",
        }
        cursor.execute(
            """
            SELECT table_name FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name = ANY(%s)
            """,
            (list(required_tables),),
        )
        found_tables = {row[0] for row in cursor.fetchall()}
        if found_tables != required_tables:
            fail(f"missing required tables: {sorted(required_tables - found_tables)}")

        verify_single_signature(
            cursor,
            "claim_webhook_event",
            "p_stripe_event_id text, p_event_type text, p_stale_timeout_seconds integer",
        )
        verify_single_signature(
            cursor,
            "release_webhook_event",
            "p_stripe_event_id text, p_claim_token uuid",
        )
        verify_single_signature(
            cursor,
            "finalize_webhook_event",
            "p_stripe_event_id text, p_result jsonb, p_claim_token uuid",
        )
        verify_single_signature(
            cursor,
            "atomic_consume_buyer_pro_disclosure",
            (
                "p_subscription_id uuid, p_company_id uuid, p_user_id uuid, "
                "p_rfq_project_id uuid, p_idempotency_key text, "
                "p_billing_period_start timestamp with time zone, p_metadata jsonb"
            ),
        )
        verify_single_signature(
            cursor,
            "reset_buyer_pro_allowance",
            "p_subscription_id uuid, p_new_allowance integer, p_stripe_invoice_id text",
        )
        verify_single_signature(
            cursor,
            "get_or_create_checkout_operation",
            (
                "p_checkout_operation_id uuid, p_product_type text, p_company_id uuid, "
                "p_user_id uuid, p_rfq_project_id uuid, p_supplier_id uuid"
            ),
            "jsonb",
        )
        verify_single_signature(
            cursor,
            "update_checkout_operation_stripe_session",
            (
                "p_checkout_operation_id uuid, p_stripe_checkout_session_id text, "
                "p_stripe_customer_id text"
            ),
            "jsonb",
        )
        verify_single_signature(
            cursor,
            "complete_checkout_operation",
            "p_checkout_operation_id uuid",
            "jsonb",
        )
        verify_single_signature(
            cursor,
            "fail_checkout_operation",
            "p_checkout_operation_id uuid",
            "jsonb",
        )
        cursor.execute(
            "SELECT description FROM public.schema_migrations WHERE id = '20260923000000'"
        )
        row = cursor.fetchone()
        if not row:
            fail("forward cleanup migration was not recorded")
    finally:
        cursor.close()
        connection.close()

    print(f"PASS: {len(migration_files)} migrations applied from zero with canonical RPC signatures")


if __name__ == "__main__":
    main()
