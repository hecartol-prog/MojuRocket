# ═══════════════════════════════════════════════════════════════════════════
# PostgreSQL Integration Tests — Checkout Operations Lifecycle
# ═══════════════════════════════════════════════════════════════════════════
#
# Tests the checkout_operations lifecycle, concurrency safety, authorization,
# Buyer Pro activation, invoice idempotency, and renewal idempotency against
# a real PostgreSQL database.
#
# SAFETY: These tests NEVER connect to production.
# The DSN must NOT contain production patterns, or they fail.
#
# To run locally:
#   TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/muju_test \
#     python -m pytest tests/test_checkout_operations_integration.py -v
# ═══════════════════════════════════════════════════════════════════════════

from __future__ import annotations

import json
import os
import re
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from threading import Barrier

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
MIGRATION_DIR = REPO_ROOT / "supabase" / "migrations"

# Safety: these patterns in DSN indicate production — BLOCKED
PRODUCTION_PATTERNS = ["prod", "production", "live", "main", "primary"]


def _get_test_dsn():
    """Get test database DSN from environment, with safety checks."""
    dsn = os.environ.get("TEST_DATABASE_URL", "")
    if not dsn:
        return None
    dsn_lower = dsn.lower()
    for pattern in PRODUCTION_PATTERNS:
        if pattern in dsn_lower:
            raise RuntimeError(
                f"FATAL: TEST_DATABASE_URL matches production pattern '{pattern}'. "
                f"Integration tests must NEVER run against production."
            )
    return dsn


def _can_connect(dsn):
    """Check if we can connect to the database."""
    try:
        import psycopg2
        conn = psycopg2.connect(dsn)
        conn.close()
        return True
    except Exception:
        return False


def _apply_migrations(dsn):
    """Apply all migrations to the test database. Returns list of errors."""
    import psycopg2
    errors = []
    conn = psycopg2.connect(dsn)
    conn.autocommit = True
    cur = conn.cursor()

    sql_files = sorted(
        f for f in MIGRATION_DIR.glob("*.sql")
        if re.match(r"^\d{14}", f.stem)
    )

    for f in sql_files:
        content = f.read_text()
        try:
            cur.execute(content)
        except Exception as exc:
            errors.append(f"Migration {f.name} failed: {exc}")
            break

    cur.close()
    conn.close()
    return errors


# Skip all tests if no test database is available
pytestmark = pytest.mark.skipif(
    not _get_test_dsn(),
    reason="TEST_DATABASE_URL not set — PostgreSQL integration tests require a disposable test database"
)


@pytest.fixture(scope="module")
def db_conn():
    """Module-scoped database connection with migrations applied."""
    dsn = _get_test_dsn()
    if not dsn or not _can_connect(dsn):
        pytest.skip("Cannot connect to test database")

    errors = _apply_migrations(dsn)
    if errors:
        pytest.fail(f"Migration errors: {errors}")

    import psycopg2
    conn = psycopg2.connect(dsn)
    conn.autocommit = False
    yield conn
    conn.close()


# ═══════════════════════════════════════════════════════════════════════════
# Helper Functions
# ═══════════════════════════════════════════════════════════════════════════


def _create_test_company(cur, db_conn):
    """Insert a test company. Returns company_id."""
    company_id = str(uuid.uuid4())
    name = f"TestCo_{uuid.uuid4().hex[:8]}"
    cur.execute(
        "INSERT INTO companies (id, name, name_normalized) VALUES (%s, %s, %s)",
        (company_id, name, name.lower()),
    )
    db_conn.commit()
    return company_id


def _create_test_supplier(cur, db_conn, company_id):
    """Insert a test supplier for the given company. Returns supplier_id."""
    supplier_id = str(uuid.uuid4())
    cur.execute(
        "INSERT INTO suppliers (id, company_id, company_name) VALUES (%s, %s, %s)",
        (supplier_id, company_id, f"TestSupplier_{uuid.uuid4().hex[:8]}"),
    )
    db_conn.commit()
    return supplier_id


def _create_test_rfq_project(cur, db_conn, company_id):
    """Insert a test RFQ project for the given company. Returns rfq_project_id.

    Note: rfq_projects.created_by is NOT NULL and references users(id).
    We create a minimal auth.users + public.users entry to satisfy the FK.
    """
    user_id = str(uuid.uuid4())
    project_id = str(uuid.uuid4())
    # Insert into auth.users (minimal) then public.users
    cur.execute(
        """
        INSERT INTO auth.users (id, instance_id, aud, role, email, raw_app_meta_data, created_at, updated_at)
        VALUES (%s, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', %s, '{}', now(), now())
        """,
        (user_id, f"test_{uuid.uuid4().hex[:8]}@example.com"),
    )
    cur.execute(
        """
        INSERT INTO users (id, email, company_id, role, onboarding_status, created_at)
        VALUES (%s, %s, %s, 'buyer', 'completed', now())
        """,
        (user_id, f"test_{uuid.uuid4().hex[:8]}@example.com", company_id),
    )
    cur.execute(
        """
        INSERT INTO rfq_projects (id, company_id, created_by, title, status, created_at)
        VALUES (%s, %s, %s, %s, 'draft', now())
        """,
        (project_id, company_id, user_id, f"TestProject_{uuid.uuid4().hex[:8]}"),
    )
    db_conn.commit()
    return project_id, user_id


def _create_buyer_pro_subscription(cur, db_conn, company_id, user_id=None, status="checkout_pending"):
    """Insert a buyer_pro_subscriptions row. Returns subscription_id."""
    sub_id = str(uuid.uuid4())
    idem_key = f"bps_test_{uuid.uuid4().hex[:12]}"
    cur.execute(
        """
        INSERT INTO buyer_pro_subscriptions
            (id, company_id, user_id, status, idempotency_key, amount_cents, currency,
             created_at, updated_at)
        VALUES (%s, %s, %s, %s, %s, 19900, 'USD', now(), now())
        """,
        (sub_id, company_id, user_id, status, idem_key),
    )
    db_conn.commit()
    return sub_id


def _cleanup_company(cur, db_conn, company_id):
    """Delete a company and all dependent records (cascades)."""
    cur.execute("DELETE FROM companies WHERE id = %s", (company_id,))
    db_conn.commit()


def _parse_jsonb(val):
    """Parse JSONB return value from psycopg2 (may be str or dict)."""
    if isinstance(val, str):
        return json.loads(val)
    if isinstance(val, dict):
        return val
    return val


# ═══════════════════════════════════════════════════════════════════════════
# 1. CHECKOUT OPERATION LIFECYCLE
# ═══════════════════════════════════════════════════════════════════════════


class TestCheckoutOperationLifecycle:
    """Test the checkout_operations state machine against real PostgreSQL.

    LIFECYCLE:
      pending → completed  (checkout.session.completed)
      pending → expired    (checkout.session.expired)
      pending → failed     (async_payment_failed)
      TERMINAL: completed, expired, failed — no further transitions
    """

    def test_pending_to_completed(self, db_conn):
        """pending → completed: normal successful checkout flow."""
        cur = db_conn.cursor()
        company_id = _create_test_company(cur, db_conn)

        # Create a checkout operation
        cur.execute(
            """
            SELECT * FROM get_or_create_checkout_operation(
                p_company_id := %s,
                p_user_id := NULL,
                p_product_type := 'buyer_pro',
                p_amount_cents := 19900
            )
            """,
            (company_id,),
        )
        op = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()

        assert op.get("status") == "pending", f"Expected pending, got {op}"
        assert op.get("reused_existing") is False
        op_id = op["id"]

        # Complete it
        cur.execute(
            """
            SELECT * FROM complete_checkout_operation(
                p_operation_id := %s,
                p_result := '{"method": "stripe"}'::jsonb
            )
            """,
            (op_id,),
        )
        result = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()

        assert result.get("completed") is True, f"Expected completed=true, got {result}"
        assert result.get("status") == "completed"

        # Verify in DB
        cur.execute(
            "SELECT status, completed_at FROM checkout_operations WHERE id = %s",
            (op_id,),
        )
        row = cur.fetchone()
        assert row[0] == "completed"
        assert row[1] is not None

        _cleanup_company(cur, db_conn, company_id)

    def test_pending_to_expired(self, db_conn):
        """pending → expired: checkout session expired."""
        cur = db_conn.cursor()
        company_id = _create_test_company(cur, db_conn)

        cur.execute(
            """
            SELECT * FROM get_or_create_checkout_operation(
                p_company_id := %s, p_user_id := NULL,
                p_product_type := 'buyer_pro', p_amount_cents := 19900
            )
            """,
            (company_id,),
        )
        op = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()
        op_id = op["id"]

        # Expire it
        cur.execute(
            "SELECT * FROM expire_checkout_operation(p_operation_id := %s)",
            (op_id,),
        )
        result = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()

        assert result.get("expired") is True
        assert result.get("status") == "expired"

        cur.execute(
            "SELECT status FROM checkout_operations WHERE id = %s", (op_id,)
        )
        assert cur.fetchone()[0] == "expired"

        _cleanup_company(cur, db_conn, company_id)

    def test_pending_to_failed(self, db_conn):
        """pending → failed: async payment failed."""
        cur = db_conn.cursor()
        company_id = _create_test_company(cur, db_conn)

        cur.execute(
            """
            SELECT * FROM get_or_create_checkout_operation(
                p_company_id := %s, p_user_id := NULL,
                p_product_type := 'buyer_pro', p_amount_cents := 19900
            )
            """,
            (company_id,),
        )
        op = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()
        op_id = op["id"]

        # Fail it
        cur.execute(
            """
            SELECT * FROM fail_checkout_operation(
                p_operation_id := %s,
                p_result := '{"error": "card_declined"}'::jsonb
            )
            """,
            (op_id,),
        )
        result = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()

        assert result.get("failed") is True
        assert result.get("status") == "failed"

        cur.execute(
            "SELECT status FROM checkout_operations WHERE id = %s", (op_id,)
        )
        assert cur.fetchone()[0] == "failed"

        _cleanup_company(cur, db_conn, company_id)

    def test_completed_is_terminal(self, db_conn):
        """completed → cannot transition (terminal state)."""
        cur = db_conn.cursor()
        company_id = _create_test_company(cur, db_conn)

        # Create and complete
        cur.execute(
            """
            SELECT * FROM get_or_create_checkout_operation(
                p_company_id := %s, p_user_id := NULL,
                p_product_type := 'buyer_pro', p_amount_cents := 19900
            )
            """,
            (company_id,),
        )
        op = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()
        op_id = op["id"]

        cur.execute(
            "SELECT * FROM complete_checkout_operation(p_operation_id := %s)",
            (op_id,),
        )
        db_conn.commit()

        # Attempt to expire → rejected
        cur.execute(
            "SELECT * FROM expire_checkout_operation(p_operation_id := %s)",
            (op_id,),
        )
        result = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()
        assert result.get("expired") is False
        assert result.get("reason") == "already_completed"

        # Attempt to fail → rejected
        cur.execute(
            "SELECT * FROM fail_checkout_operation(p_operation_id := %s)",
            (op_id,),
        )
        result = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()
        assert result.get("failed") is False
        assert result.get("reason") == "already_completed"

        _cleanup_company(cur, db_conn, company_id)

    def test_expired_is_terminal(self, db_conn):
        """expired → cannot transition (terminal state)."""
        cur = db_conn.cursor()
        company_id = _create_test_company(cur, db_conn)

        cur.execute(
            """
            SELECT * FROM get_or_create_checkout_operation(
                p_company_id := %s, p_user_id := NULL,
                p_product_type := 'buyer_pro', p_amount_cents := 19900
            )
            """,
            (company_id,),
        )
        op = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()
        op_id = op["id"]

        cur.execute(
            "SELECT * FROM expire_checkout_operation(p_operation_id := %s)",
            (op_id,),
        )
        db_conn.commit()

        # Attempt to complete → rejected
        cur.execute(
            "SELECT * FROM complete_checkout_operation(p_operation_id := %s)",
            (op_id,),
        )
        result = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()
        assert result.get("completed") is False
        assert result.get("reason") == "already_expired"

        # Attempt to fail → rejected
        cur.execute(
            "SELECT * FROM fail_checkout_operation(p_operation_id := %s)",
            (op_id,),
        )
        result = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()
        assert result.get("failed") is False
        assert result.get("reason") == "already_expired"

        _cleanup_company(cur, db_conn, company_id)

    def test_failed_is_terminal(self, db_conn):
        """failed → cannot transition (terminal state)."""
        cur = db_conn.cursor()
        company_id = _create_test_company(cur, db_conn)

        cur.execute(
            """
            SELECT * FROM get_or_create_checkout_operation(
                p_company_id := %s, p_user_id := NULL,
                p_product_type := 'buyer_pro', p_amount_cents := 19900
            )
            """,
            (company_id,),
        )
        op = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()
        op_id = op["id"]

        cur.execute(
            "SELECT * FROM fail_checkout_operation(p_operation_id := %s)",
            (op_id,),
        )
        db_conn.commit()

        # Attempt to complete → rejected
        cur.execute(
            "SELECT * FROM complete_checkout_operation(p_operation_id := %s)",
            (op_id,),
        )
        result = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()
        assert result.get("completed") is False
        assert result.get("reason") == "already_failed"

        # Attempt to expire → rejected
        cur.execute(
            "SELECT * FROM expire_checkout_operation(p_operation_id := %s)",
            (op_id,),
        )
        result = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()
        assert result.get("expired") is False
        assert result.get("reason") == "already_failed"

        _cleanup_company(cur, db_conn, company_id)

    def test_duplicate_complete_is_idempotent(self, db_conn):
        """Duplicate complete_checkout_operation → idempotent (no error)."""
        cur = db_conn.cursor()
        company_id = _create_test_company(cur, db_conn)

        cur.execute(
            """
            SELECT * FROM get_or_create_checkout_operation(
                p_company_id := %s, p_user_id := NULL,
                p_product_type := 'buyer_pro', p_amount_cents := 19900
            )
            """,
            (company_id,),
        )
        op = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()
        op_id = op["id"]

        # First complete
        cur.execute(
            "SELECT * FROM complete_checkout_operation(p_operation_id := %s)",
            (op_id,),
        )
        result1 = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()
        assert result1.get("completed") is True

        # Second complete (idempotent)
        cur.execute(
            "SELECT * FROM complete_checkout_operation(p_operation_id := %s)",
            (op_id,),
        )
        result2 = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()
        assert result2.get("completed") is False
        assert result2.get("reason") == "already_completed"
        assert result2.get("id") == op_id

        _cleanup_company(cur, db_conn, company_id)


# ═══════════════════════════════════════════════════════════════════════════
# 2. CONCURRENT CHECKOUT CREATION
# ═══════════════════════════════════════════════════════════════════════════


class TestConcurrentCheckoutCreation:
    """Test that concurrent attempts to create the same logical checkout
    operation produce exactly ONE pending operation."""

    def test_10_concurrent_buyer_pro_create_one_pending(self, db_conn):
        """10 concurrent attempts to create a buyer_pro checkout for the same
        company → exactly ONE pending operation exists."""
        cur = db_conn.cursor()
        company_id = _create_test_company(cur, db_conn)

        dsn = _get_test_dsn()
        results = []
        barrier = Barrier(10)

        def worker(_):
            import psycopg2
            conn = psycopg2.connect(dsn)
            conn.autocommit = True
            c = conn.cursor()
            barrier.wait(timeout=15)
            try:
                c.execute(
                    """
                    SELECT * FROM get_or_create_checkout_operation(
                        p_company_id := %s, p_user_id := NULL,
                        p_product_type := 'buyer_pro', p_amount_cents := 19900
                    )
                    """,
                    (company_id,),
                )
                row = c.fetchone()[0]
                results.append(_parse_jsonb(row))
            except Exception as e:
                results.append({"error": str(e)})
            finally:
                c.close()
                conn.close()

        with ThreadPoolExecutor(max_workers=10) as executor:
            futures = [executor.submit(worker, i) for i in range(10)]
            for f in futures:
                f.result(timeout=30)

        # Assert: all callers received a result (no errors)
        errors = [r for r in results if "error" in r]
        assert len(errors) == 0, f"Workers had errors: {errors}"

        # Assert: all callers received the same operation ID
        op_ids = set(r.get("id") for r in results)
        assert len(op_ids) == 1, (
            f"Expected exactly 1 unique operation ID, got {len(op_ids)}: {op_ids}"
        )

        # Assert: exactly ONE pending operation exists in the DB
        cur.execute(
            """
            SELECT COUNT(*) FROM checkout_operations
            WHERE company_id = %s AND product_type = 'buyer_pro' AND status = 'pending'
            """,
            (company_id,),
        )
        pending_count = cur.fetchone()[0]
        assert pending_count == 1, (
            f"Expected exactly 1 pending operation, got {pending_count}"
        )

        # Assert: no duplicate operation records exist
        cur.execute(
            """
            SELECT COUNT(*) FROM checkout_operations
            WHERE company_id = %s AND product_type = 'buyer_pro'
            """,
            (company_id,),
        )
        total_count = cur.fetchone()[0]
        assert total_count == 1, (
            f"Expected exactly 1 total operation record, got {total_count}"
        )

        _cleanup_company(cur, db_conn, company_id)

    def test_10_concurrent_buyer_disclosure_create_one_pending(self, db_conn):
        """10 concurrent attempts for buyer_disclosure with same (company, rfq_project)
        → exactly ONE pending operation."""
        cur = db_conn.cursor()
        company_id = _create_test_company(cur, db_conn)
        rfq_project_id, user_id = _create_test_rfq_project(cur, db_conn, company_id)

        dsn = _get_test_dsn()
        results = []
        barrier = Barrier(10)

        def worker(_):
            import psycopg2
            conn = psycopg2.connect(dsn)
            conn.autocommit = True
            c = conn.cursor()
            barrier.wait(timeout=15)
            try:
                c.execute(
                    """
                    SELECT * FROM get_or_create_checkout_operation(
                        p_company_id := %s, p_user_id := NULL,
                        p_product_type := 'buyer_disclosure',
                        p_rfq_project_id := %s, p_amount_cents := 4990
                    )
                    """,
                    (company_id, rfq_project_id),
                )
                row = c.fetchone()[0]
                results.append(_parse_jsonb(row))
            except Exception as e:
                results.append({"error": str(e)})
            finally:
                c.close()
                conn.close()

        with ThreadPoolExecutor(max_workers=10) as executor:
            futures = [executor.submit(worker, i) for i in range(10)]
            for f in futures:
                f.result(timeout=30)

        errors = [r for r in results if "error" in r]
        assert len(errors) == 0, f"Workers had errors: {errors}"

        op_ids = set(r.get("id") for r in results)
        assert len(op_ids) == 1, f"Expected 1 unique op ID, got {len(op_ids)}"

        cur.execute(
            """
            SELECT COUNT(*) FROM checkout_operations
            WHERE company_id = %s AND product_type = 'buyer_disclosure'
              AND rfq_project_id = %s AND status = 'pending'
            """,
            (company_id, rfq_project_id),
        )
        assert cur.fetchone()[0] == 1

        _cleanup_company(cur, db_conn, company_id)


# ═══════════════════════════════════════════════════════════════════════════
# 3. AUTHORIZATION / TENANT ISOLATION
# ═══════════════════════════════════════════════════════════════════════════


class TestCheckoutAuthorization:
    """Verify that checkout RPCs are restricted to service_role only."""

    CHECKOUT_RPCS = [
        "get_or_create_checkout_operation",
        "update_checkout_operation_stripe_session",
        "complete_checkout_operation",
        "expire_checkout_operation",
        "fail_checkout_operation",
        "get_checkout_operation_by_stripe_session",
    ]

    def test_service_role_has_execute_on_checkout_rpcs(self, db_conn):
        """service_role has EXECUTE on all checkout RPCs."""
        cur = db_conn.cursor()
        for rpc_name in self.CHECKOUT_RPCS:
            cur.execute(
                """
                SELECT COUNT(*) FROM information_schema.routine_privileges
                WHERE routine_schema = 'public'
                  AND routine_name = %s
                  AND grantee = 'service_role'
                  AND privilege_type = 'EXECUTE'
                """,
                (rpc_name,),
            )
            count = cur.fetchone()[0]
            assert count >= 1, (
                f"service_role lacks EXECUTE on {rpc_name}"
            )

    def test_anon_no_execute_on_checkout_rpcs(self, db_conn):
        """anon does NOT have EXECUTE on any checkout RPC."""
        cur = db_conn.cursor()
        for rpc_name in self.CHECKOUT_RPCS:
            cur.execute(
                """
                SELECT COUNT(*) FROM information_schema.routine_privileges
                WHERE routine_schema = 'public'
                  AND routine_name = %s
                  AND grantee = 'anon'
                  AND privilege_type = 'EXECUTE'
                """,
                (rpc_name,),
            )
            count = cur.fetchone()[0]
            assert count == 0, (
                f"anon unexpectedly has EXECUTE on {rpc_name}"
            )

    def test_authenticated_no_execute_on_checkout_rpcs(self, db_conn):
        """authenticated does NOT have EXECUTE on any checkout RPC."""
        cur = db_conn.cursor()
        for rpc_name in self.CHECKOUT_RPCS:
            cur.execute(
                """
                SELECT COUNT(*) FROM information_schema.routine_privileges
                WHERE routine_schema = 'public'
                  AND routine_name = %s
                  AND grantee = 'authenticated'
                  AND privilege_type = 'EXECUTE'
                """,
                (rpc_name,),
            )
            count = cur.fetchone()[0]
            assert count == 0, (
                f"authenticated unexpectedly has EXECUTE on {rpc_name}"
            )

    def test_buyer_pro_and_invoice_rpcs_service_role_only(self, db_conn):
        """atomic_activate_buyer_pro, atomic_renew_buyer_pro, and
        atomic_create_invoice_operation are service_role-only."""
        cur = db_conn.cursor()
        restricted_rpcs = [
            "atomic_activate_buyer_pro",
            "atomic_renew_buyer_pro",
            "atomic_create_invoice_operation",
            "complete_invoice_operation",
        ]
        for rpc_name in restricted_rpcs:
            # service_role has EXECUTE
            cur.execute(
                """
                SELECT COUNT(*) FROM information_schema.routine_privileges
                WHERE routine_schema = 'public'
                  AND routine_name = %s
                  AND grantee = 'service_role'
                  AND privilege_type = 'EXECUTE'
                """,
                (rpc_name,),
            )
            assert cur.fetchone()[0] >= 1, (
                f"service_role lacks EXECUTE on {rpc_name}"
            )

            # anon does NOT
            cur.execute(
                """
                SELECT COUNT(*) FROM information_schema.routine_privileges
                WHERE routine_schema = 'public'
                  AND routine_name = %s
                  AND grantee = 'anon'
                  AND privilege_type = 'EXECUTE'
                """,
                (rpc_name,),
            )
            assert cur.fetchone()[0] == 0, (
                f"anon unexpectedly has EXECUTE on {rpc_name}"
            )

    def test_cross_tenant_checkout_isolation(self, db_conn):
        """A checkout operation for company A cannot be accessed by
        querying company B's operations (RLS / query-level isolation).

        We verify this by creating operations for two companies and
        ensuring they are isolated by company_id.
        """
        cur = db_conn.cursor()
        company_a = _create_test_company(cur, db_conn)
        company_b = _create_test_company(cur, db_conn)

        # Create checkout for company A
        cur.execute(
            """
            SELECT * FROM get_or_create_checkout_operation(
                p_company_id := %s, p_user_id := NULL,
                p_product_type := 'buyer_pro', p_amount_cents := 19900
            )
            """,
            (company_a,),
        )
        op_a = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()

        # Create checkout for company B
        cur.execute(
            """
            SELECT * FROM get_or_create_checkout_operation(
                p_company_id := %s, p_user_id := NULL,
                p_product_type := 'buyer_pro', p_amount_cents := 19900
            )
            """,
            (company_b,),
        )
        op_b = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()

        # Different operations, different companies
        assert op_a["id"] != op_b["id"]
        assert op_a["company_id"] != op_b["company_id"]

        # Verify no cross-contamination
        cur.execute(
            """
            SELECT COUNT(*) FROM checkout_operations
            WHERE company_id = %s AND id = %s
            """,
            (company_a, op_b["id"]),
        )
        assert cur.fetchone()[0] == 0, "Company A should not see Company B's operation"

        cur.execute(
            """
            SELECT COUNT(*) FROM checkout_operations
            WHERE company_id = %s AND id = %s
            """,
            (company_b, op_a["id"]),
        )
        assert cur.fetchone()[0] == 0, "Company B should not see Company A's operation"

        _cleanup_company(cur, db_conn, company_a)
        _cleanup_company(cur, db_conn, company_b)


# ═══════════════════════════════════════════════════════════════════════════
# 4. BUYER PRO ACTIVATION
# ═══════════════════════════════════════════════════════════════════════════


class TestBuyerProActivation:
    """Test atomic_activate_buyer_pro: checkout_pending → active with allowance=50.

    INVARIANTS:
    - First activation: sets allowance=50, consumed=0
    - Duplicate webhook (already_active): no allowance reset
    - Payment recovery: does not reset allowance
    - Renewal: resets allowance (tested via atomic_renew_buyer_pro)
    """

    def test_activate_checkout_pending_to_active(self, db_conn):
        """checkout_pending → active: allowance=50, consumed=0."""
        cur = db_conn.cursor()
        company_id = _create_test_company(cur, db_conn)
        sub_id = _create_buyer_pro_subscription(cur, db_conn, company_id)

        # Activate
        cur.execute(
            """
            SELECT * FROM atomic_activate_buyer_pro(
                p_subscription_id := %s,
                p_disclosure_allowance := 50
            )
            """,
            (sub_id,),
        )
        result = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()

        assert result.get("activated") is True, f"Expected activated=true, got {result}"
        assert result.get("allowance") == 50
        assert result.get("consumed") == 0
        assert result.get("status") == "active"

        # Verify in DB
        cur.execute(
            """
            SELECT status, disclosure_allowance, disclosures_consumed
            FROM buyer_pro_subscriptions WHERE id = %s
            """,
            (sub_id,),
        )
        row = cur.fetchone()
        assert row[0] == "active"
        assert row[1] == 50
        assert row[2] == 0

        _cleanup_company(cur, db_conn, company_id)

    def test_duplicate_webhook_already_active_no_reset(self, db_conn):
        """Already active → duplicate webhook does NOT reset allowance.

        If the subscription has consumed some allowance and a duplicate
        webhook fires, the allowance must NOT be reset to 50.
        """
        cur = db_conn.cursor()
        company_id = _create_test_company(cur, db_conn)
        sub_id = _create_buyer_pro_subscription(cur, db_conn, company_id)

        # First activation
        cur.execute(
            """
            SELECT * FROM atomic_activate_buyer_pro(
                p_subscription_id := %s, p_disclosure_allowance := 50
            )
            """,
            (sub_id,),
        )
        db_conn.commit()

        # Simulate some consumption
        cur.execute(
            """
            UPDATE buyer_pro_subscriptions
            SET disclosures_consumed = 30, disclosure_allowance = 50
            WHERE id = %s
            """,
            (sub_id,),
        )
        db_conn.commit()

        # Duplicate webhook (already active) — must NOT reset
        cur.execute(
            """
            SELECT * FROM atomic_activate_buyer_pro(
                p_subscription_id := %s, p_disclosure_allowance := 50
            )
            """,
            (sub_id,),
        )
        result = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()

        assert result.get("activated") is False
        assert result.get("reason") == "already_active"
        # Allowance and consumed must be preserved (not reset)
        assert result.get("allowance") == 50
        assert result.get("consumed") == 30

        # Verify in DB — no reset
        cur.execute(
            """
            SELECT disclosure_allowance, disclosures_consumed
            FROM buyer_pro_subscriptions WHERE id = %s
            """,
            (sub_id,),
        )
        allowance, consumed = cur.fetchone()
        assert allowance == 50, "Allowance should NOT be reset on duplicate webhook"
        assert consumed == 30, "Consumed should NOT be reset on duplicate webhook"

        _cleanup_company(cur, db_conn, company_id)

    def test_payment_recovery_no_allowance_reset(self, db_conn):
        """Payment recovery (e.g., past_due → active) via
        atomic_activate_buyer_pro does NOT reset allowance.

        atomic_activate_buyer_pro only transitions checkout_pending → active.
        If the subscription is in 'past_due', the RPC returns
        activated=false with reason — it does NOT reset allowance.
        """
        cur = db_conn.cursor()
        company_id = _create_test_company(cur, db_conn)
        sub_id = _create_buyer_pro_subscription(cur, db_conn, company_id)

        # First activation
        cur.execute(
            """
            SELECT * FROM atomic_activate_buyer_pro(
                p_subscription_id := %s, p_disclosure_allowance := 50
            )
            """,
            (sub_id,),
        )
        db_conn.commit()

        # Simulate consumption
        cur.execute(
            """
            UPDATE buyer_pro_subscriptions
            SET disclosures_consumed = 25, status = 'past_due'
            WHERE id = %s
            """,
            (sub_id,),
        )
        db_conn.commit()

        # Attempt activation on past_due → not a checkout_pending transition
        cur.execute(
            """
            SELECT * FROM atomic_activate_buyer_pro(
                p_subscription_id := %s, p_disclosure_allowance := 50
            )
            """,
            (sub_id,),
        )
        result = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()

        assert result.get("activated") is False
        assert result.get("reason") == "subscription_past_due"
        # Allowance and consumed preserved
        assert result.get("consumed") == 25

        _cleanup_company(cur, db_conn, company_id)

    def test_renewal_resets_allowance(self, db_conn):
        """atomic_renew_buyer_pro resets allowance to 50 and consumed to 0.

        Renewal is the ONLY operation besides first activation that
        resets the allowance.
        """
        cur = db_conn.cursor()
        company_id = _create_test_company(cur, db_conn)
        sub_id = _create_buyer_pro_subscription(cur, db_conn, company_id)

        # Activate first
        cur.execute(
            """
            SELECT * FROM atomic_activate_buyer_pro(
                p_subscription_id := %s, p_disclosure_allowance := 50
            )
            """,
            (sub_id,),
        )
        db_conn.commit()

        # Simulate consumption
        cur.execute(
            """
            UPDATE buyer_pro_subscriptions
            SET disclosures_consumed = 40
            WHERE id = %s
            """,
            (sub_id,),
        )
        db_conn.commit()

        invoice_id = f"in_renew_{uuid.uuid4().hex[:8]}"

        # Renew
        cur.execute(
            """
            SELECT * FROM atomic_renew_buyer_pro(
                p_subscription_id := %s,
                p_stripe_invoice_id := %s,
                p_duration_days := 365,
                p_disclosure_allowance := 50
            )
            """,
            (sub_id, invoice_id),
        )
        result = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()

        assert result.get("renewed") is True, f"Expected renewed=true, got {result}"
        assert result.get("allowance") == 50
        assert result.get("consumed") == 0

        # Verify in DB
        cur.execute(
            """
            SELECT disclosure_allowance, disclosures_consumed
            FROM buyer_pro_subscriptions WHERE id = %s
            """,
            (sub_id,),
        )
        allowance, consumed = cur.fetchone()
        assert allowance == 50, "Renewal should reset allowance to 50"
        assert consumed == 0, "Renewal should reset consumed to 0"

        _cleanup_company(cur, db_conn, company_id)


# ═══════════════════════════════════════════════════════════════════════════
# 5. INVOICE IDEMPOTENCY
# ═══════════════════════════════════════════════════════════════════════════


class TestInvoiceIdempotency:
    """Test atomic_create_invoice_operation idempotency guarantees.

    - Same invoice_operation_id → idempotent (returns existing)
    - Different invoice_operation_ids → different records
    """

    def test_same_operation_id_is_idempotent(self, db_conn):
        """Create invoice operation with same ID twice → idempotent."""
        cur = db_conn.cursor()
        company_id = _create_test_company(cur, db_conn)
        op_id = str(uuid.uuid4())

        # First create
        cur.execute(
            """
            SELECT * FROM atomic_create_invoice_operation(
                p_invoice_operation_id := %s,
                p_company_id := %s,
                p_amount_cents := 19900,
                p_currency := 'USD',
                p_description := 'Buyer Pro Invoice'
            )
            """,
            (op_id, company_id),
        )
        result1 = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()

        assert result1.get("reused_existing") is False, "First call should create new"
        assert result1.get("invoice_operation_id") == op_id

        # Second create with same operation_id → idempotent
        cur.execute(
            """
            SELECT * FROM atomic_create_invoice_operation(
                p_invoice_operation_id := %s,
                p_company_id := %s,
                p_amount_cents := 19900,
                p_currency := 'USD',
                p_description := 'Buyer Pro Invoice'
            )
            """,
            (op_id, company_id),
        )
        result2 = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()

        assert result2.get("reused_existing") is True, "Second call should return existing"
        assert result2.get("invoice_operation_id") == op_id
        assert result2.get("id") == result1.get("id"), "Should return same DB record"

        # Verify only one record in DB
        cur.execute(
            """
            SELECT COUNT(*) FROM invoice_operations
            WHERE invoice_operation_id = %s
            """,
            (op_id,),
        )
        assert cur.fetchone()[0] == 1, "Should be exactly 1 record"

        _cleanup_company(cur, db_conn, company_id)

    def test_different_operation_ids_create_different_invoices(self, db_conn):
        """Different operation IDs → different invoice records."""
        cur = db_conn.cursor()
        company_id = _create_test_company(cur, db_conn)
        op_id_a = str(uuid.uuid4())
        op_id_b = str(uuid.uuid4())

        # Create A
        cur.execute(
            """
            SELECT * FROM atomic_create_invoice_operation(
                p_invoice_operation_id := %s,
                p_company_id := %s,
                p_amount_cents := 19900,
                p_currency := 'USD',
                p_description := 'Invoice A'
            )
            """,
            (op_id_a, company_id),
        )
        result_a = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()

        # Create B
        cur.execute(
            """
            SELECT * FROM atomic_create_invoice_operation(
                p_invoice_operation_id := %s,
                p_company_id := %s,
                p_amount_cents := 4990,
                p_currency := 'USD',
                p_description := 'Invoice B'
            )
            """,
            (op_id_b, company_id),
        )
        result_b = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()

        assert result_a.get("id") != result_b.get("id"), "Different invoices"
        assert result_a.get("invoice_operation_id") == op_id_a
        assert result_b.get("invoice_operation_id") == op_id_b

        # Verify two records in DB
        cur.execute(
            """
            SELECT COUNT(*) FROM invoice_operations
            WHERE company_id = %s
            """,
            (company_id,),
        )
        assert cur.fetchone()[0] == 2

        _cleanup_company(cur, db_conn, company_id)

    def test_complete_invoice_operation(self, db_conn):
        """complete_invoice_operation: pending → created with stripe_invoice_id."""
        cur = db_conn.cursor()
        company_id = _create_test_company(cur, db_conn)
        op_id = str(uuid.uuid4())

        # Create
        cur.execute(
            """
            SELECT * FROM atomic_create_invoice_operation(
                p_invoice_operation_id := %s,
                p_company_id := %s,
                p_amount_cents := 19900
            )
            """,
            (op_id, company_id),
        )
        db_conn.commit()

        # Complete
        stripe_inv_id = f"in_{uuid.uuid4().hex[:12]}"
        cur.execute(
            """
            SELECT * FROM complete_invoice_operation(
                p_invoice_operation_id := %s,
                p_stripe_invoice_id := %s
            )
            """,
            (op_id, stripe_inv_id),
        )
        result = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()

        assert result.get("completed") is True
        assert result.get("status") == "created"
        assert result.get("stripe_invoice_id") == stripe_inv_id

        # Duplicate complete → idempotent
        cur.execute(
            """
            SELECT * FROM complete_invoice_operation(
                p_invoice_operation_id := %s,
                p_stripe_invoice_id := %s
            )
            """,
            (op_id, stripe_inv_id),
        )
        result2 = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()

        assert result2.get("completed") is False
        assert result2.get("reason") == "already_created"

        _cleanup_company(cur, db_conn, company_id)


# ═══════════════════════════════════════════════════════════════════════════
# 6. RENEWAL IDEMPOTENCY
# ═══════════════════════════════════════════════════════════════════════════


class TestRenewalIdempotency:
    """Test that atomic_renew_buyer_pro is idempotent by stripe_invoice_id.

    INVARIANTS:
    - Same stripe_invoice_id cannot renew twice
    - Concurrent renewal attempts → exactly one renewal
    """

    def test_same_stripe_invoice_id_cannot_renew_twice(self, db_conn):
        """Renewing with the same stripe_invoice_id is idempotent.

        First call: renewed=true. Second call: renewed=false, reason=already_renewed.
        """
        cur = db_conn.cursor()
        company_id = _create_test_company(cur, db_conn)
        sub_id = _create_buyer_pro_subscription(cur, db_conn, company_id)

        # Activate first
        cur.execute(
            """
            SELECT * FROM atomic_activate_buyer_pro(
                p_subscription_id := %s, p_disclosure_allowance := 50
            )
            """,
            (sub_id,),
        )
        db_conn.commit()

        invoice_id = f"in_2x_{uuid.uuid4().hex[:8]}"

        # First renewal
        cur.execute(
            """
            SELECT * FROM atomic_renew_buyer_pro(
                p_subscription_id := %s,
                p_stripe_invoice_id := %s,
                p_duration_days := 365,
                p_disclosure_allowance := 50
            )
            """,
            (sub_id, invoice_id),
        )
        result1 = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()
        assert result1.get("renewed") is True

        # Get period_end after first renewal
        cur.execute(
            "SELECT current_period_end FROM buyer_pro_subscriptions WHERE id = %s",
            (sub_id,),
        )
        period_end_after_first = cur.fetchone()[0]

        # Second renewal with same invoice_id → idempotent
        cur.execute(
            """
            SELECT * FROM atomic_renew_buyer_pro(
                p_subscription_id := %s,
                p_stripe_invoice_id := %s,
                p_duration_days := 365,
                p_disclosure_allowance := 50
            )
            """,
            (sub_id, invoice_id),
        )
        result2 = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()

        assert result2.get("renewed") is False
        assert result2.get("reason") == "already_renewed"

        # Period end should NOT have changed
        cur.execute(
            "SELECT current_period_end FROM buyer_pro_subscriptions WHERE id = %s",
            (sub_id,),
        )
        period_end_after_second = cur.fetchone()[0]
        assert period_end_after_second == period_end_after_first

        # Exactly one effect record
        cur.execute(
            """
            SELECT COUNT(*) FROM buyer_pro_renewal_effects
            WHERE stripe_invoice_id = %s
            """,
            (invoice_id,),
        )
        assert cur.fetchone()[0] == 1

        _cleanup_company(cur, db_conn, company_id)

    def test_concurrent_renewal_exactly_one(self, db_conn):
        """Concurrent renewal attempts with the same invoice_id
        → exactly ONE renewal effect."""
        cur = db_conn.cursor()
        company_id = _create_test_company(cur, db_conn)
        sub_id = _create_buyer_pro_subscription(cur, db_conn, company_id)

        # Activate
        cur.execute(
            """
            SELECT * FROM atomic_activate_buyer_pro(
                p_subscription_id := %s, p_disclosure_allowance := 50
            )
            """,
            (sub_id,),
        )
        db_conn.commit()

        # Get initial period end
        cur.execute(
            "SELECT current_period_end FROM buyer_pro_subscriptions WHERE id = %s",
            (sub_id,),
        )
        initial_period_end = cur.fetchone()[0]
        db_conn.commit()

        invoice_id = f"in_conc_{uuid.uuid4().hex[:8]}"
        dsn = _get_test_dsn()
        results = []
        barrier = Barrier(5)

        def worker(_):
            import psycopg2
            conn = psycopg2.connect(dsn)
            conn.autocommit = True
            c = conn.cursor()
            barrier.wait(timeout=15)
            try:
                c.execute(
                    """
                    SELECT * FROM atomic_renew_buyer_pro(
                        p_subscription_id := %s,
                        p_stripe_invoice_id := %s,
                        p_duration_days := 365,
                        p_disclosure_allowance := 50
                    )
                    """,
                    (sub_id, invoice_id),
                )
                row = c.fetchone()[0]
                results.append(_parse_jsonb(row))
            except Exception as e:
                results.append({"error": str(e)})
            finally:
                c.close()
                conn.close()

        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = [executor.submit(worker, i) for i in range(5)]
            for f in futures:
                f.result(timeout=30)

        # Verify: exactly ONE renewal effect
        cur.execute(
            """
            SELECT COUNT(*) FROM buyer_pro_renewal_effects
            WHERE stripe_invoice_id = %s
            """,
            (invoice_id,),
        )
        effect_count = cur.fetchone()[0]
        assert effect_count == 1, (
            f"Expected exactly 1 renewal effect, got {effect_count}"
        )

        # Verify: exactly one worker got renewed=true
        renewed_count = sum(1 for r in results if r.get("renewed") is True)
        assert renewed_count == 1, (
            f"Expected exactly 1 worker to get renewed=true, got {renewed_count}. "
            f"Results: {results}"
        )

        # Verify: period_end increased by ~365 days
        cur.execute(
            "SELECT current_period_end FROM buyer_pro_subscriptions WHERE id = %s",
            (sub_id,),
        )
        final_period_end = cur.fetchone()[0]
        delta_days = (final_period_end - initial_period_end).days
        assert delta_days == 365, f"Expected 365 day extension, got {delta_days}"

        _cleanup_company(cur, db_conn, company_id)

    def test_unique_constraint_on_renewal_effects_invoice_id(self, db_conn):
        """The UNIQUE constraint on buyer_pro_renewal_effects(stripe_invoice_id)
        prevents duplicate renewal effects at the DB level."""
        cur = db_conn.cursor()
        company_id = _create_test_company(cur, db_conn)
        sub_id = _create_buyer_pro_subscription(cur, db_conn, company_id)
        invoice_id = f"in_uniq_{uuid.uuid4().hex[:8]}"

        # Insert first effect directly
        cur.execute(
            """
            INSERT INTO buyer_pro_renewal_effects
                (subscription_id, stripe_invoice_id, previous_period_end, new_period_end)
            VALUES (%s, %s, now(), now() + interval '365 days')
            """,
            (sub_id, invoice_id),
        )

        # Insert duplicate — MUST fail
        with pytest.raises(Exception) as exc_info:
            cur.execute(
                """
                INSERT INTO buyer_pro_renewal_effects
                    (subscription_id, stripe_invoice_id, previous_period_end, new_period_end)
                VALUES (%s, %s, now(), now() + interval '365 days')
                """,
                (sub_id, invoice_id),
            )

        assert "unique" in str(exc_info.value).lower() or "duplicate" in str(exc_info.value).lower()
        db_conn.rollback()

        _cleanup_company(cur, db_conn, company_id)


# ═══════════════════════════════════════════════════════════════════════════
# 7. CHECKOUT OPERATION — GET BY STRIPE SESSION
# ═══════════════════════════════════════════════════════════════════════════


class TestCheckoutOperationByStripeSession:
    """Test get_checkout_operation_by_stripe_session RPC."""

    def test_lookup_by_stripe_session(self, db_conn):
        """Create operation, attach Stripe session, then look up."""
        cur = db_conn.cursor()
        company_id = _create_test_company(cur, db_conn)

        # Create operation
        cur.execute(
            """
            SELECT * FROM get_or_create_checkout_operation(
                p_company_id := %s, p_user_id := NULL,
                p_product_type := 'buyer_pro', p_amount_cents := 19900
            )
            """,
            (company_id,),
        )
        op = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()
        op_id = op["id"]

        # Attach Stripe session
        session_id = f"cs_test_{uuid.uuid4().hex[:12]}"
        cur.execute(
            """
            SELECT * FROM update_checkout_operation_stripe_session(
                p_operation_id := %s,
                p_stripe_checkout_session_id := %s
            )
            """,
            (op_id, session_id),
        )
        update_result = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()
        assert update_result.get("updated") is True

        # Look up by Stripe session
        cur.execute(
            """
            SELECT * FROM get_checkout_operation_by_stripe_session(
                p_stripe_checkout_session_id := %s
            )
            """,
            (session_id,),
        )
        lookup = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()

        assert lookup.get("id") == op_id
        assert lookup.get("stripe_checkout_session_id") == session_id
        assert lookup.get("product_type") == "buyer_pro"

        _cleanup_company(cur, db_conn, company_id)

    def test_lookup_nonexistent_session(self, db_conn):
        """Look up a non-existent Stripe session → found=false."""
        cur = db_conn.cursor()
        cur.execute(
            """
            SELECT * FROM get_checkout_operation_by_stripe_session(
                p_stripe_checkout_session_id := %s
            )
            """,
            (f"cs_nonexistent_{uuid.uuid4().hex[:8]}",),
        )
        result = _parse_jsonb(cur.fetchone()[0])
        db_conn.commit()
        assert result.get("found") is False


# ═══════════════════════════════════════════════════════════════════════════
# 8. SCHEMA INTEGRITY — Checkout Operations
# ═══════════════════════════════════════════════════════════════════════════


class TestCheckoutSchemaIntegrity:
    """Verify that checkout_operations and related tables/indexes exist."""

    def test_checkout_operations_table_exists(self, db_conn):
        cur = db_conn.cursor()
        cur.execute(
            """
            SELECT tablename FROM pg_tables
            WHERE schemaname = 'public' AND tablename = 'checkout_operations'
            """
        )
        assert cur.fetchone() is not None, "checkout_operations table not found"

    def test_invoice_operations_table_exists(self, db_conn):
        cur = db_conn.cursor()
        cur.execute(
            """
            SELECT tablename FROM pg_tables
            WHERE schemaname = 'public' AND tablename = 'invoice_operations'
            """
        )
        assert cur.fetchone() is not None, "invoice_operations table not found"

    def test_buyer_pro_renewal_effects_table_exists(self, db_conn):
        cur = db_conn.cursor()
        cur.execute(
            """
            SELECT tablename FROM pg_tables
            WHERE schemaname = 'public' AND tablename = 'buyer_pro_renewal_effects'
            """
        )
        assert cur.fetchone() is not None, "buyer_pro_renewal_effects table not found"

    def test_pending_unique_indexes_exist(self, db_conn):
        """Verify the partial unique indexes that enforce at most one pending
        operation per business key."""
        cur = db_conn.cursor()
        expected_indexes = [
            "co_buyer_disclosure_pending_uniq",
            "co_buyer_pro_pending_uniq",
            "co_supplier_membership_pending_uniq",
        ]
        for idx_name in expected_indexes:
            cur.execute(
                """
                SELECT indexname FROM pg_indexes
                WHERE schemaname = 'public' AND indexname = %s
                """,
                (idx_name,),
            )
            assert cur.fetchone() is not None, f"Index {idx_name} not found"

    def test_renewal_effects_stripe_invoice_unique(self, db_conn):
        """Verify the UNIQUE constraint on
        buyer_pro_renewal_effects(stripe_invoice_id)."""
        cur = db_conn.cursor()
        cur.execute(
            """
            SELECT indexname FROM pg_indexes
            WHERE schemaname = 'public' AND indexname = 'bpre_stripe_invoice_uniq'
            """
        )
        assert cur.fetchone() is not None, "bpre_stripe_invoice_uniq index not found"

    def test_checkout_operation_status_enum(self, db_conn):
        """Verify the checkout_operation_status enum has expected values."""
        cur = db_conn.cursor()
        cur.execute(
            """
            SELECT e.enumlabel
            FROM pg_enum e
            JOIN pg_type t ON e.enumtypid = t.oid
            WHERE t.typname = 'checkout_operation_status'
            ORDER BY e.enumsortorder
            """
        )
        values = [row[0] for row in cur.fetchall()]
        expected = ["pending", "completed", "expired", "failed"]
        assert values == expected, f"Expected {expected}, got {values}"

    def test_expected_rpcs_exist(self, db_conn):
        """Verify all checkout/invoice/buyer-pro RPCs exist."""
        cur = db_conn.cursor()
        cur.execute(
            """
            SELECT routine_name FROM information_schema.routines
            WHERE routine_schema = 'public'
            """
        )
        functions = {row[0] for row in cur.fetchall()}
        expected = [
            "get_or_create_checkout_operation",
            "update_checkout_operation_stripe_session",
            "complete_checkout_operation",
            "expire_checkout_operation",
            "fail_checkout_operation",
            "get_checkout_operation_by_stripe_session",
            "atomic_activate_buyer_pro",
            "atomic_renew_buyer_pro",
            "atomic_create_invoice_operation",
            "complete_invoice_operation",
        ]
        for fn in expected:
            assert fn in functions, (
                f"Expected function '{fn}' not found. Available: {sorted(functions)}"
            )
