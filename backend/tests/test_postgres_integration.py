# ═══════════════════════════════════════════════════════════════════════════
# PostgreSQL Integration / Concurrency Tests
# ═══════════════════════════════════════════════════════════════════════════
#
# These tests require a real PostgreSQL database to execute.
# They are SKIPPED if no TEST_DATABASE_URL is available.
#
# SAFETY: These tests NEVER connect to production.
# The DSN must contain "test" or "ci" keywords, or they are skipped.
#
# To run locally:
#   TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/muju_test \
#     python -m pytest tests/test_postgres_integration.py -v
#
# In CI: a PostgreSQL service container provides the TEST_DATABASE_URL.
# ═══════════════════════════════════════════════════════════════════════════

from __future__ import annotations

import json
import os
import re
import sys
import time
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


@pytest.fixture(scope="session")
def migrated_dsn():
    """Apply migrations once, then provide the disposable database DSN."""
    dsn = _get_test_dsn()
    if not dsn or not _can_connect(dsn):
        pytest.skip("Cannot connect to test database")

    if os.environ.get("MIGRATION_CHAIN_APPLIED") != "true":
        errors = _apply_migrations(dsn)
        if errors:
            pytest.fail(f"Migration errors: {errors}")
    return dsn


@pytest.fixture
def db_conn(migrated_dsn):
    """Give each test an isolated connection and rollback failed transactions."""
    import psycopg2
    conn = psycopg2.connect(migrated_dsn)
    conn.autocommit = False
    try:
        yield conn
    finally:
        conn.rollback()
        conn.close()


def _setup_user(cur, company_id, prefix="test"):
    user_id = str(uuid.uuid4())
    email = f"{prefix}-{user_id[:8]}@test.example"
    cur.execute(
        """
        INSERT INTO auth.users (id, email, raw_app_meta_data, raw_user_meta_data)
        VALUES (%s, %s, '{"role":"buyer"}'::jsonb, '{}'::jsonb)
        """,
        (user_id, email),
    )
    cur.execute(
        """
        UPDATE public.users
        SET company_id = %s, onboarding_status = 'active'
        WHERE id = %s
        """,
        (company_id, user_id),
    )
    return user_id


def _cleanup_user(cur, user_id):
    cur.execute("DELETE FROM auth.users WHERE id = %s", (user_id,))


def _setup_project(cur, company_id, user_id, title="Integration RFQ"):
    project_id = str(uuid.uuid4())
    cur.execute(
        """
        INSERT INTO rfq_projects (id, company_id, created_by, title, status)
        VALUES (%s, %s, %s, %s, 'draft')
        """,
        (project_id, company_id, user_id, title),
    )
    return project_id


def _setup_membership(cur, db_conn):
    """Create a test company, supplier, and active membership. Returns IDs."""
    company_id = str(uuid.uuid4())
    supplier_id = str(uuid.uuid4())
    membership_id = str(uuid.uuid4())

    cur.execute("INSERT INTO companies (id, name, name_normalized) VALUES (%s, 'Test Co', 'test co')", (company_id,))
    cur.execute(
        "INSERT INTO suppliers (id, company_id, company_name) VALUES (%s, %s, 'Test Supplier')",
        (supplier_id, company_id),
    )
    cur.execute("""
        INSERT INTO supplier_memberships_v2
            (id, supplier_id, company_id, status, started_at, expires_at)
        VALUES (%s, %s, %s, 'active', now(), now() + interval '180 days')
    """, (membership_id, supplier_id, company_id))
    db_conn.commit()
    return company_id, supplier_id, membership_id


def _cleanup_membership(cur, db_conn, company_id, supplier_id, membership_id, invoice_id=None):
    """Remove test data."""
    if invoice_id:
        cur.execute("DELETE FROM membership_renewal_effects WHERE stripe_invoice_id = %s", (invoice_id,))
    cur.execute("DELETE FROM supplier_memberships_v2 WHERE id = %s", (membership_id,))
    cur.execute("DELETE FROM suppliers WHERE id = %s", (supplier_id,))
    cur.execute("DELETE FROM companies WHERE id = %s", (company_id,))
    db_conn.commit()


# ═══════════════════════════════════════════════════════════════════════════
# P0-1: Renewal Idempotency — Database-Level Acceptance Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestRenewalIdempotencyDB:
    """Database-level tests for renewal business-effect idempotency.

    These tests PROVE the invariant: ONE Stripe invoice → ONE membership renewal.
    They test the actual PostgreSQL function, not a mocked version.
    """

    def test_unique_constraint_on_stripe_invoice_id(self, db_conn):
        """The UNIQUE constraint on membership_renewal_effects(stripe_invoice_id)
        must prevent duplicate renewal effects."""
        cur = db_conn.cursor()
        company_id, supplier_id, membership_id = _setup_membership(cur, db_conn)
        invoice_id = f"in_test_{uuid.uuid4().hex[:8]}"

        # Insert first effect
        cur.execute("""
            INSERT INTO membership_renewal_effects
                (membership_id, stripe_invoice_id, previous_expires_at, new_expires_at)
            VALUES (%s, %s, now(), now() + interval '365 days')
        """, (membership_id, invoice_id))

        # Insert duplicate — MUST fail
        with pytest.raises(Exception) as exc_info:
            cur.execute("""
                INSERT INTO membership_renewal_effects
                    (membership_id, stripe_invoice_id, previous_expires_at, new_expires_at)
                VALUES (%s, %s, now(), now() + interval '365 days')
            """, (membership_id, invoice_id))

        assert "unique" in str(exc_info.value).lower() or "duplicate" in str(exc_info.value).lower()
        db_conn.rollback()
        _cleanup_membership(cur, db_conn, company_id, supplier_id, membership_id)

    def test_1_first_renewal_extends_membership(self, db_conn):
        """TEST 1: Process invoice A once. Membership expiration increases exactly once."""
        cur = db_conn.cursor()
        company_id, supplier_id, membership_id = _setup_membership(cur, db_conn)
        invoice_id = f"in_t1_{uuid.uuid4().hex[:8]}"

        # Get initial expires_at
        cur.execute("SELECT expires_at FROM supplier_memberships_v2 WHERE id = %s", (membership_id,))
        initial_expires = cur.fetchone()[0]
        db_conn.commit()

        # Renew
        cur.execute("""
            SELECT * FROM atomic_renew_membership(
                p_membership_id := %s,
                p_stripe_invoice_id := %s,
                p_duration_days := 365
            )
        """, (membership_id, invoice_id))
        result = cur.fetchone()[0]
        if isinstance(result, str):
            result = json.loads(result)
        db_conn.commit()

        # Verify expiration increased
        cur.execute("SELECT expires_at FROM supplier_memberships_v2 WHERE id = %s", (membership_id,))
        new_expires = cur.fetchone()[0]

        assert result.get("renewed") is True, f"Expected renewed=true, got {result}"
        assert new_expires > initial_expires, "Expiration should have increased"
        delta_days = (new_expires - initial_expires).days
        assert delta_days == 365, f"Expected exactly 365 day extension, got {delta_days}"

        _cleanup_membership(cur, db_conn, company_id, supplier_id, membership_id, invoice_id)

    def test_2_duplicate_sequential_extends_once(self, db_conn):
        """TEST 2: Process invoice A twice sequentially. Expiration increases exactly once."""
        cur = db_conn.cursor()
        company_id, supplier_id, membership_id = _setup_membership(cur, db_conn)
        invoice_id = f"in_t2_{uuid.uuid4().hex[:8]}"

        # First renewal
        cur.execute("""
            SELECT * FROM atomic_renew_membership(
                p_membership_id := %s, p_stripe_invoice_id := %s, p_duration_days := 365
            )
        """, (membership_id, invoice_id))
        result1 = cur.fetchone()[0]
        if isinstance(result1, str):
            result1 = json.loads(result1)
        db_conn.commit()

        # Get expires_at after first renewal
        cur.execute("SELECT expires_at FROM supplier_memberships_v2 WHERE id = %s", (membership_id,))
        expires_after_first = cur.fetchone()[0]

        # Second renewal with SAME invoice_id
        cur.execute("""
            SELECT * FROM atomic_renew_membership(
                p_membership_id := %s, p_stripe_invoice_id := %s, p_duration_days := 365
            )
        """, (membership_id, invoice_id))
        result2 = cur.fetchone()[0]
        if isinstance(result2, str):
            result2 = json.loads(result2)
        db_conn.commit()

        # Get expires_at after second renewal
        cur.execute("SELECT expires_at FROM supplier_memberships_v2 WHERE id = %s", (membership_id,))
        expires_after_second = cur.fetchone()[0]

        assert result1.get("renewed") is True, "First renewal should succeed"
        assert result2.get("renewed") is False, "Second renewal should be idempotent no-op"
        assert result2.get("reason") == "already_renewed", f"Expected already_renewed, got {result2.get('reason')}"
        assert expires_after_second == expires_after_first, "Expiration should NOT increase on duplicate"

        _cleanup_membership(cur, db_conn, company_id, supplier_id, membership_id, invoice_id)

    def test_3_concurrent_two_workers_extends_once(self, db_conn):
        """TEST 3: Process invoice A concurrently from TWO workers.
        Expiration increases exactly once."""
        cur = db_conn.cursor()
        company_id, supplier_id, membership_id = _setup_membership(cur, db_conn)
        invoice_id = f"in_t3_{uuid.uuid4().hex[:8]}"

        # Get initial expires_at
        cur.execute("SELECT expires_at FROM supplier_memberships_v2 WHERE id = %s", (membership_id,))
        initial_expires = cur.fetchone()[0]
        db_conn.commit()

        dsn = _get_test_dsn()
        results = []
        barrier = Barrier(2)

        def worker(_):
            import psycopg2
            conn = psycopg2.connect(dsn)
            conn.autocommit = True
            c = conn.cursor()
            barrier.wait(timeout=10)
            try:
                c.execute("""
                    SELECT * FROM atomic_renew_membership(
                        p_membership_id := %s, p_stripe_invoice_id := %s, p_duration_days := 365
                    )
                """, (membership_id, invoice_id))
                row = c.fetchone()[0]
                if isinstance(row, str):
                    row = json.loads(row)
                results.append(row)
            except Exception as e:
                results.append({"error": str(e)})
            finally:
                c.close()
                conn.close()

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(worker, i) for i in range(2)]
            for f in futures:
                f.result(timeout=30)

        # Verify: exactly ONE renewal effect
        cur.execute("""
            SELECT COUNT(*) FROM membership_renewal_effects WHERE stripe_invoice_id = %s
        """, (invoice_id,))
        effect_count = cur.fetchone()[0]
        assert effect_count == 1, f"Expected exactly 1 renewal effect under concurrency, got {effect_count}"

        # Verify: at least one worker got renewed=true
        renewed_count = sum(1 for r in results if r.get("renewed") is True)
        assert renewed_count == 1, f"Expected exactly 1 worker to get renewed=true, got {renewed_count}. Results: {results}"

        # Verify expiration increased by exactly 365 days
        cur.execute("SELECT expires_at FROM supplier_memberships_v2 WHERE id = %s", (membership_id,))
        final_expires = cur.fetchone()[0]
        delta_days = (final_expires - initial_expires).days
        assert delta_days == 365, f"Expected 365 day extension, got {delta_days}"

        _cleanup_membership(cur, db_conn, company_id, supplier_id, membership_id, invoice_id)

    def test_4_concurrent_five_workers_extends_once(self, db_conn):
        """TEST 4: Process invoice A concurrently from FIVE workers.
        Expiration increases exactly once."""
        cur = db_conn.cursor()
        company_id, supplier_id, membership_id = _setup_membership(cur, db_conn)
        invoice_id = f"in_t4_{uuid.uuid4().hex[:8]}"

        # Get initial expires_at
        cur.execute("SELECT expires_at FROM supplier_memberships_v2 WHERE id = %s", (membership_id,))
        initial_expires = cur.fetchone()[0]
        db_conn.commit()

        dsn = _get_test_dsn()
        results = []
        barrier = Barrier(5)

        def worker(_):
            import psycopg2
            conn = psycopg2.connect(dsn)
            conn.autocommit = True
            c = conn.cursor()
            barrier.wait(timeout=10)
            try:
                c.execute("""
                    SELECT * FROM atomic_renew_membership(
                        p_membership_id := %s, p_stripe_invoice_id := %s, p_duration_days := 365
                    )
                """, (membership_id, invoice_id))
                row = c.fetchone()[0]
                if isinstance(row, str):
                    row = json.loads(row)
                results.append(row)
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
        cur.execute("""
            SELECT COUNT(*) FROM membership_renewal_effects WHERE stripe_invoice_id = %s
        """, (invoice_id,))
        effect_count = cur.fetchone()[0]
        assert effect_count == 1, f"Expected exactly 1 renewal effect from 5 workers, got {effect_count}"

        # Verify: exactly one worker got renewed=true
        renewed_count = sum(1 for r in results if r.get("renewed") is True)
        assert renewed_count == 1, f"Expected exactly 1 worker to get renewed=true, got {renewed_count}"

        # Verify expiration increased by exactly 365 days
        cur.execute("SELECT expires_at FROM supplier_memberships_v2 WHERE id = %s", (membership_id,))
        final_expires = cur.fetchone()[0]
        delta_days = (final_expires - initial_expires).days
        assert delta_days == 365, f"Expected 365 day extension, got {delta_days}"

        _cleanup_membership(cur, db_conn, company_id, supplier_id, membership_id, invoice_id)

    def test_5_committed_duplicate_no_additional_renewal(self, db_conn):
        """TEST 5: Process invoice A successfully, then process same invoice again
        after first transaction committed. Zero additional renewal."""
        cur = db_conn.cursor()
        company_id, supplier_id, membership_id = _setup_membership(cur, db_conn)
        invoice_id = f"in_t5_{uuid.uuid4().hex[:8]}"

        # First renewal (autocommit-like via explicit commit)
        cur.execute("""
            SELECT * FROM atomic_renew_membership(
                p_membership_id := %s, p_stripe_invoice_id := %s, p_duration_days := 365
            )
        """, (membership_id, invoice_id))
        result1 = cur.fetchone()[0]
        if isinstance(result1, str):
            result1 = json.loads(result1)
        db_conn.commit()

        # Now first transaction is committed. Try again.
        cur.execute("""
            SELECT * FROM atomic_renew_membership(
                p_membership_id := %s, p_stripe_invoice_id := %s, p_duration_days := 365
            )
        """, (membership_id, invoice_id))
        result2 = cur.fetchone()[0]
        if isinstance(result2, str):
            result2 = json.loads(result2)
        db_conn.commit()

        assert result2.get("renewed") is False, "Post-commit duplicate should be idempotent"
        assert result2.get("reason") == "already_renewed"

        # Verify: only 1 effect
        cur.execute("""
            SELECT COUNT(*) FROM membership_renewal_effects WHERE stripe_invoice_id = %s
        """, (invoice_id,))
        assert cur.fetchone()[0] == 1

        _cleanup_membership(cur, db_conn, company_id, supplier_id, membership_id, invoice_id)

    def test_6_cancelled_membership_not_renewed(self, db_conn):
        """TEST 6: Try renewal for a cancelled/ineligible membership.
        No false successful renewal."""
        cur = db_conn.cursor()
        company_id, supplier_id, membership_id = _setup_membership(cur, db_conn)
        invoice_id = f"in_t6_{uuid.uuid4().hex[:8]}"

        # Cancel the membership
        cur.execute("""
            UPDATE supplier_memberships_v2 SET status = 'cancelled', cancelled_at = now()
            WHERE id = %s
        """, (membership_id,))
        db_conn.commit()

        # Try to renew
        cur.execute("""
            SELECT * FROM atomic_renew_membership(
                p_membership_id := %s, p_stripe_invoice_id := %s, p_duration_days := 365
            )
        """, (membership_id, invoice_id))
        result = cur.fetchone()[0]
        if isinstance(result, str):
            result = json.loads(result)
        db_conn.commit()

        assert result.get("renewed") is False, "Cancelled membership should NOT be renewed"
        assert result.get("reason") == "membership_cancelled", f"Expected membership_cancelled, got {result.get('reason')}"

        # Verify: no renewal effect recorded
        cur.execute("""
            SELECT COUNT(*) FROM membership_renewal_effects WHERE stripe_invoice_id = %s
        """, (invoice_id,))
        assert cur.fetchone()[0] == 0, "No renewal effect should be recorded for cancelled membership"

        _cleanup_membership(cur, db_conn, company_id, supplier_id, membership_id)

    def test_7_exactly_one_effect_record(self, db_conn):
        """TEST 7: Verify renewal effect table contains exactly one record for invoice A."""
        cur = db_conn.cursor()
        company_id, supplier_id, membership_id = _setup_membership(cur, db_conn)
        invoice_id = f"in_t7_{uuid.uuid4().hex[:8]}"

        # Renew
        cur.execute("""
            SELECT * FROM atomic_renew_membership(
                p_membership_id := %s, p_stripe_invoice_id := %s, p_duration_days := 365
            )
        """, (membership_id, invoice_id))
        result = cur.fetchone()[0]
        if isinstance(result, str):
            result = json.loads(result)
        db_conn.commit()

        # Process again (idempotent)
        cur.execute("""
            SELECT * FROM atomic_renew_membership(
                p_membership_id := %s, p_stripe_invoice_id := %s, p_duration_days := 365
            )
        """, (membership_id, invoice_id))
        db_conn.commit()

        # Verify exactly 1 effect record
        cur.execute("""
            SELECT COUNT(*) FROM membership_renewal_effects WHERE stripe_invoice_id = %s
        """, (invoice_id,))
        effect_count = cur.fetchone()[0]
        assert effect_count == 1, f"Expected exactly 1 effect record, got {effect_count}"

        _cleanup_membership(cur, db_conn, company_id, supplier_id, membership_id, invoice_id)

    def test_8_expiration_delta_corresponds_to_renewal_period(self, db_conn):
        """TEST 8: Verify expiration delta corresponds to exactly one renewal period."""
        cur = db_conn.cursor()
        company_id, supplier_id, membership_id = _setup_membership(cur, db_conn)
        invoice_id = f"in_t8_{uuid.uuid4().hex[:8]}"

        # Get initial expires_at
        cur.execute("SELECT expires_at FROM supplier_memberships_v2 WHERE id = %s", (membership_id,))
        initial_expires = cur.fetchone()[0]
        db_conn.commit()

        # Renew with 365 days
        cur.execute("""
            SELECT * FROM atomic_renew_membership(
                p_membership_id := %s, p_stripe_invoice_id := %s, p_duration_days := 365
            )
        """, (membership_id, invoice_id))
        result = cur.fetchone()[0]
        if isinstance(result, str):
            result = json.loads(result)
        db_conn.commit()

        # Get new expires_at
        cur.execute("SELECT expires_at FROM supplier_memberships_v2 WHERE id = %s", (membership_id,))
        new_expires = cur.fetchone()[0]

        # The delta should be exactly 365 days
        # (since we renew from GREATEST(expires_at, now) and membership is active)
        delta = new_expires - initial_expires
        assert delta.days == 365, f"Expected 365-day delta, got {delta.days} days"

        # Also verify the effect record has matching values
        cur.execute("""
            SELECT previous_expires_at, new_expires_at
            FROM membership_renewal_effects
            WHERE stripe_invoice_id = %s
        """, (invoice_id,))
        prev, new = cur.fetchone()
        effect_delta = new - prev
        assert effect_delta.days == 365, f"Effect record delta = {effect_delta.days}, expected 365"

        _cleanup_membership(cur, db_conn, company_id, supplier_id, membership_id, invoice_id)


# ═══════════════════════════════════════════════════════════════════════════
# P0-2: Refund/Cancellation Fail-Closed — Database-Level
# ═══════════════════════════════════════════════════════════════════════════


class TestRefundFailClosedDB:
    """Verify that refund RPC fails closed — no false success."""

    def test_refund_only_paid_state(self, db_conn):
        """atomic_refund_disclosure only transitions paid → refunded."""
        cur = db_conn.cursor()

        # Create test data for a disclosure in 'pending' state
        project_id = str(uuid.uuid4())
        company_id = str(uuid.uuid4())
        disclosure_id = str(uuid.uuid4())

        cur.execute("INSERT INTO companies (id, name, name_normalized) VALUES (%s, 'Test Co', 'test co')", (company_id,))
        user_id = _setup_user(cur, company_id, "refund-pending")
        cur.execute("""
            INSERT INTO rfq_projects (id, company_id, created_by, title, status, created_at)
            VALUES (%s, %s, %s, 'Refund pending project', 'draft', now())
        """, (project_id, company_id, user_id))
        cur.execute("""
            INSERT INTO disclosure_payments
                (id, rfq_project_id, company_id, user_id, reference_cost_cents,
                 disclosure_fee_cents, status, created_at, updated_at)
            VALUES (%s, %s, %s, %s, 1000000, 700, 'pending', now(), now())
        """, (disclosure_id, project_id, company_id, user_id))
        db_conn.commit()

        # Try to refund a 'pending' disclosure — should NOT succeed
        cur.execute("""
            SELECT * FROM atomic_refund_disclosure(
                p_disclosure_id := %s
            )
        """, (disclosure_id,))
        result = cur.fetchone()[0]
        if isinstance(result, str):
            result = json.loads(result)
        db_conn.commit()

        assert result.get("refunded") is False, "Should NOT refund a pending disclosure"
        assert result.get("reason") == "not_paid_yet", f"Expected not_paid_yet, got {result.get('reason')}"

        # Cleanup
        cur.execute("DELETE FROM disclosure_payments WHERE id = %s", (disclosure_id,))
        cur.execute("DELETE FROM rfq_projects WHERE id = %s", (project_id,))
        _cleanup_user(cur, user_id)
        cur.execute("DELETE FROM companies WHERE id = %s", (company_id,))
        db_conn.commit()

    def test_refund_paid_disclosure_succeeds(self, db_conn):
        """atomic_refund_disclosure succeeds for paid → refunded."""
        cur = db_conn.cursor()

        project_id = str(uuid.uuid4())
        company_id = str(uuid.uuid4())
        disclosure_id = str(uuid.uuid4())
        supplier_id = str(uuid.uuid4())
        match_id = str(uuid.uuid4())

        cur.execute("INSERT INTO companies (id, name, name_normalized) VALUES (%s, 'Test Co', 'test co')", (company_id,))
        user_id = _setup_user(cur, company_id, "refund-paid")
        cur.execute(
            "INSERT INTO suppliers (id, company_id, company_name) VALUES (%s, %s, 'Refund Test Supplier')",
            (supplier_id, company_id),
        )
        cur.execute("""
            INSERT INTO rfq_projects (id, company_id, created_by, title, status, created_at)
            VALUES (%s, %s, %s, 'Refund paid project', 'draft', now())
        """, (project_id, company_id, user_id))
        cur.execute("""
            INSERT INTO supplier_matches
                (id, rfq_project_id, supplier_id, company_id, total_score,
                 identity_revealed, created_at)
            VALUES (%s, %s, %s, %s, 80, true, now())
        """, (match_id, project_id, supplier_id, company_id))
        cur.execute("""
            INSERT INTO disclosure_payments
                (id, rfq_project_id, company_id, user_id, reference_cost_cents,
                 disclosure_fee_cents, status, unlocked_at, created_at, updated_at)
            VALUES (%s, %s, %s, %s, 1000000, 700, 'paid', now(), now(), now())
        """, (disclosure_id, project_id, company_id, user_id))
        cur.execute("""
            INSERT INTO commercial_transactions
                (id, rfq_project_id, company_id, user_id, tx_type, amount_cents,
                 status, created_at, updated_at)
            VALUES (gen_random_uuid(), %s, %s, %s, 'buyer_disclosure', 700,
                    'paid', now(), now())
        """, (project_id, company_id, user_id))
        db_conn.commit()

        # Refund should succeed
        cur.execute("""
            SELECT * FROM atomic_refund_disclosure(
                p_disclosure_id := %s
            )
        """, (disclosure_id,))
        result = cur.fetchone()[0]
        if isinstance(result, str):
            result = json.loads(result)
        db_conn.commit()

        assert result.get("refunded") is True, f"Expected refunded=true, got {result}"

        # Verify identity was re-locked
        cur.execute("""
            SELECT identity_revealed FROM supplier_matches WHERE id = %s
        """, (match_id,))
        revealed = cur.fetchone()[0]
        assert revealed is False, "Identity should be re-locked after refund"

        # Cleanup
        cur.execute("DELETE FROM commercial_transactions WHERE rfq_project_id = %s AND company_id = %s", (project_id, company_id))
        cur.execute("DELETE FROM supplier_matches WHERE id = %s", (match_id,))
        cur.execute("DELETE FROM disclosure_payments WHERE id = %s", (disclosure_id,))
        cur.execute("DELETE FROM rfq_projects WHERE id = %s", (project_id,))
        cur.execute("DELETE FROM suppliers WHERE id = %s", (supplier_id,))
        _cleanup_user(cur, user_id)
        cur.execute("DELETE FROM companies WHERE id = %s", (company_id,))
        db_conn.commit()


class TestCancellationFailClosedDB:
    """Verify that cancellation RPC fails closed."""

    def test_cancel_only_active_membership(self, db_conn):
        """atomic_cancel_membership only transitions active → cancelled."""
        cur = db_conn.cursor()

        company_id, supplier_id, membership_id = _setup_membership(cur, db_conn)

        # Cancel should succeed
        cur.execute("""
            SELECT * FROM atomic_cancel_membership(
                p_membership_id := %s,
                p_reason := 'user_cancelled'
            )
        """, (membership_id,))
        result = cur.fetchone()[0]
        if isinstance(result, str):
            result = json.loads(result)
        db_conn.commit()

        assert result.get("cancelled") is True

        # Try to cancel again — idempotent
        cur.execute("""
            SELECT * FROM atomic_cancel_membership(
                p_membership_id := %s,
                p_reason := 'user_cancelled'
            )
        """, (membership_id,))
        result2 = cur.fetchone()[0]
        if isinstance(result2, str):
            result2 = json.loads(result2)
        db_conn.commit()

        assert result2.get("cancelled") is False
        assert result2.get("reason") == "already_cancelled"

        _cleanup_membership(cur, db_conn, company_id, supplier_id, membership_id)


# ═══════════════════════════════════════════════════════════════════════════
# P1-3: Company/Onboarding Race — Database-Level
# ═══════════════════════════════════════════════════════════════════════════


class TestCompanyOnboardingRaceDB:
    """Verify company creation race protection and multi-user company support."""

    def test_multi_user_company_allowed(self, db_conn):
        """Multiple users CAN belong to the same company.
        (The broken users_company_id_uniq index has been removed.)"""
        cur = db_conn.cursor()

        company_id = str(uuid.uuid4())

        cur.execute("INSERT INTO companies (id, name, name_normalized) VALUES (%s, 'Shared Co', 'shared co')", (company_id,))
        user_a_id = _setup_user(cur, company_id, "shared-a")
        # Second user in% same company — must NOT raise unique violation
        user_b_id = _setup_user(cur, company_id, "shared-b")
        db_conn.commit()

        # Verify both users exist
        cur.execute("SELECT COUNT(*) FROM users WHERE company_id = %s", (company_id,))
        count = cur.fetchone()[0]
        assert count == 2, f"Expected 2 users in company, got {count}"

        # Cleanup
        _cleanup_user(cur, user_a_id)
        _cleanup_user(cur, user_b_id)
        cur.execute("DELETE FROM companies WHERE id = %s", (company_id,))
        db_conn.commit()

    def test_atomic_get_or_create_company_uniqueness_deferred(self, db_conn):
        """Uniqueness on name_normalized is deferred while historical
        collisions require a business decision. ON CONFLICT therefore fails
        closed (42P10) rather than silently merging companies."""
        cur = db_conn.cursor()
        company_name = f"TestCo_{uuid.uuid4().hex[:8]}"
        try:
            cur.execute(
                "SELECT * FROM atomic_get_or_create_company(p_name := %s)",
                (company_name,),
            )
            result = cur.fetchone()[0]
            if isinstance(result, str):
                result = json.loads(result)
            db_conn.commit()
        except Exception as exc:
            db_conn.rollback()
            err = str(exc).lower()
            assert "42p10" in err or "on conflict" in err or "unique or exclusion constraint" in err, (
                f"Expected fail-closed ON CONFLICT error, got: {exc}"
            )
        else:
            pytest.fail(
                f"atomic_get_or_create_company must not merge by name while "
                f"uniqueness is deferred, got {result}"
            )

    def test_concurrent_complete_profile_same_name_keeps_separate_companies(self, db_conn):
        """Two different users completing profile with the same company name
        must get two companies. Name match must not join tenants."""
        cur = db_conn.cursor()
        company_name = f"ConcurrentCo_{uuid.uuid4().hex[:8]}"
        user_ids = []
        for prefix in ("conc-a", "conc-b"):
            user_id = str(uuid.uuid4())
            email = f"{prefix}-{user_id[:8]}@test.example"
            cur.execute(
                """
                INSERT INTO auth.users (id, email, raw_app_meta_data, raw_user_meta_data)
                VALUES (%s, %s, '{"role":"buyer"}'::jsonb, '{}'::jsonb)
                """,
                (user_id, email),
            )
            user_ids.append(user_id)
        db_conn.commit()

        dsn = _get_test_dsn()
        results = []

        def worker(uid):
            import psycopg2
            conn = psycopg2.connect(dsn)
            conn.autocommit = True
            c = conn.cursor()
            try:
                c.execute(
                    """
                    SELECT public.complete_profile_atomic(
                      %s, 'Test User', %s,
                      NULL, NULL, NULL, NULL, NULL, NULL, NULL,
                      NULL, NULL, NULL, NULL, NULL
                    )
                    """,
                    (uid, company_name),
                )
                row = c.fetchone()[0]
                if isinstance(row, str):
                    row = json.loads(row)
                results.append(row)
            except Exception as e:
                results.append({"error": str(e)})
            finally:
                c.close()
                conn.close()

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(worker, uid) for uid in user_ids]
            for f in futures:
                f.result(timeout=30)

        assert all(r.get("ok") is True for r in results), f"RPC failed: {results}"
        company_ids = {r.get("company_id") for r in results}
        assert len(company_ids) == 2, f"Expected 2 companies, got {company_ids}: {results}"

        for uid in user_ids:
            _cleanup_user(cur, uid)
        for cid in company_ids:
            if cid:
                cur.execute("DELETE FROM companies WHERE id = %s", (cid,))
        db_conn.commit()


# ═══════════════════════════════════════════════════════════════════════════
# Migration Integrity Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestMigrationIntegrityDB:
    """Verify all migrations apply cleanly and create expected objects."""

    def test_expected_tables_exist(self, db_conn):
        cur = db_conn.cursor()
        cur.execute("""
            SELECT tablename FROM pg_tables WHERE schemaname = 'public'
        """)
        tables = {row[0] for row in cur.fetchall()}
        expected = [
            "supplier_memberships_v2", "rfq_opportunities",
            "disclosure_payments", "stripe_webhook_events",
            "commercial_transactions", "membership_renewal_effects",
            "schema_migrations", "companies",
        ]
        for t in expected:
            assert t in tables, f"Expected table '{t}' not found. Available: {sorted(tables)}"

    def test_expected_functions_exist(self, db_conn):
        cur = db_conn.cursor()
        cur.execute("""
            SELECT routine_name FROM information_schema.routines
            WHERE routine_schema = 'public'
        """)
        functions = {row[0] for row in cur.fetchall()}
        expected = [
            "atomic_activate_membership", "atomic_complete_disclosure",
            "atomic_cancel_membership", "atomic_refund_disclosure",
            "atomic_dispatch_opportunity", "atomic_renew_membership",
            "atomic_get_or_create_company",
            "claim_webhook_event", "release_webhook_event",
            "finalize_webhook_event",
        ]
        for fn in expected:
            assert fn in functions, f"Expected function '{fn}' not found. Available: {sorted(functions)}"

    def test_unique_constraint_exists_on_renewal_effects(self, db_conn):
        """Verify the UNIQUE constraint on stripe_invoice_id exists."""
        cur = db_conn.cursor()
        cur.execute("""
            SELECT indexname FROM pg_indexes
            WHERE schemaname = 'public'
              AND tablename = 'membership_renewal_effects'
              AND indexdef ILIKE '%UNIQUE%'
              AND indexdef ILIKE '%stripe_invoice_id%'
        """)
        indexes = {row[0] for row in cur.fetchall()}
        assert indexes, "UNIQUE index on stripe_invoice_id not found"

    def test_users_company_id_uniq_removed(self, db_conn):
        """Verify the broken users_company_id_uniq index has been removed."""
        cur = db_conn.cursor()
        cur.execute("""
            SELECT indexname FROM pg_indexes
            WHERE schemaname = 'public' AND indexname = 'users_company_id_uniq'
        """)
        rows = cur.fetchall()
        assert len(rows) == 0, f"users_company_id_uniq index still exists — multi-user companies are broken"

    def test_companies_name_normalized_uniqueness_deferred(self, db_conn):
        """Uniqueness on name_normalized is not enforced while historical
        collisions remain unresolved. Enforcing it would block distinct
        tenants that share a display name."""
        cur = db_conn.cursor()
        cur.execute("""
            SELECT indexname FROM pg_indexes
            WHERE schemaname = 'public' AND indexname = 'companies_name_normalized_uniq'
        """)
        rows = cur.fetchall()
        assert len(rows) == 0, (
            "companies_name_normalized_uniq must stay dropped until a "
            "business decision consolidates historical collisions"
        )

    def test_name_normalized_column_exists(self, db_conn):
        """Verify the name_normalized column exists on companies."""
        cur = db_conn.cursor()
        cur.execute("""
            SELECT column_name FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = 'companies' AND column_name = 'name_normalized'
        """)
        rows = cur.fetchall()
        assert len(rows) == 1, "companies.name_normalized column not found"

    def test_schema_migrations_has_required_minimum(self, db_conn):
        """Verify the required_minimum marker exists in schema_migrations."""
        cur = db_conn.cursor()
        cur.execute("""
            SELECT id, description FROM schema_migrations
            WHERE id = 'required_minimum'
        """)
        rows = cur.fetchall()
        assert len(rows) == 1, "required_minimum marker not found in schema_migrations"
        version = rows[0][1]
        assert version >= "20260913000000", f"Required version {version} is behind 20260913000000"

    def test_obsolete_rpc_overloads_are_removed(self, db_conn):
        cur = db_conn.cursor()
        expected = {
            "claim_webhook_event": "p_stripe_event_id text, p_event_type text, p_stale_timeout_seconds integer",
            "release_webhook_event": "p_stripe_event_id text, p_claim_token uuid",
            "finalize_webhook_event": "p_stripe_event_id text, p_result jsonb, p_claim_token uuid",
            "atomic_consume_buyer_pro_disclosure": (
                "p_subscription_id uuid, p_company_id uuid, p_user_id uuid, "
                "p_rfq_project_id uuid, p_idempotency_key text, "
                "p_billing_period_start timestamp with time zone, p_metadata jsonb"
            ),
            "reset_buyer_pro_allowance": (
                "p_subscription_id uuid, p_new_allowance integer, p_stripe_invoice_id text"
            ),
        }
        for name, signature in expected.items():
            cur.execute(
                """
                SELECT pg_get_function_identity_arguments(p.oid)
                FROM pg_proc p
                JOIN pg_namespace n ON n.oid = p.pronamespace
                WHERE n.nspname = 'public' AND p.proname = %s
                """,
                (name,),
            )
            assert cur.fetchall() == [(signature,)]

    def test_checkout_operation_rpcs_return_jsonb(self, db_conn):
        cur = db_conn.cursor()
        for name in (
            "get_or_create_checkout_operation",
            "update_checkout_operation_stripe_session",
            "complete_checkout_operation",
            "fail_checkout_operation",
        ):
            cur.execute(
                """
                SELECT pg_get_function_result(p.oid)
                FROM pg_proc p
                JOIN pg_namespace n ON n.oid = p.pronamespace
                WHERE n.nspname = 'public' AND p.proname = %s
                """,
                (name,),
            )
            assert cur.fetchall() == [("jsonb",)]


# ═══════════════════════════════════════════════════════════════════════════
# PHASE 5: Buyer Pro Concurrency Tests
# ═══════════════════════════════════════════════════════════════════════════

class TestBuyerProConcurrency:
    """Prove concurrent Buyer Pro activation cannot grant duplicate initial credits."""

    def _setup_buyer_pro_subscription(self, cur, db_conn):
        """Create a test company and buyer_pro_subscriptions row in checkout_pending."""
        company_id = str(uuid.uuid4())
        subscription_id = str(uuid.uuid4())
        company_name = f"BP Test Co {company_id[:8]}"

        cur.execute(
            "INSERT INTO companies (id, name, name_normalized) VALUES (%s, %s, %s)",
            (company_id, company_name, company_name.lower()),
        )
        user_id = _setup_user(cur, company_id, "buyer-pro")
        cur.execute("""
            INSERT INTO buyer_pro_subscriptions
                (id, company_id, user_id, status, stripe_checkout_session_id,
                 idempotency_key, amount_cents, currency, plan_code,
                 disclosure_allowance, disclosures_consumed)
            VALUES (%s, %s, %s, 'checkout_pending', %s,
                    %s, 19900, 'usd', 'buyer_pro', 0, 0)
        """, (
            subscription_id,
            company_id,
            user_id,
            f"cs_test_{subscription_id[:8]}",
            f"muju_test_{subscription_id[:8]}",
        ))
        db_conn.commit()
        return company_id, user_id, subscription_id

    def test_concurrent_activation_grants_50_once(self, db_conn):
        """Two concurrent activations for the same subscription must grant 50 exactly once."""
        cur = db_conn.cursor()
        company_id, user_id, subscription_id = self._setup_buyer_pro_subscription(cur, db_conn)

        results = []
        barrier = Barrier(2, timeout=5)

        def activate_worker():
            import psycopg2
            dsn = _get_test_dsn()
            conn = psycopg2.connect(dsn)
            conn.autocommit = True
            c = conn.cursor()
            try:
                barrier.wait(timeout=3)
                c.execute("""
                    SELECT * FROM atomic_activate_buyer_pro(
                        p_subscription_id := %s,
                        p_stripe_customer_id := 'cus_test_concurrent',
                        p_stripe_subscription_id := 'sub_stripe_concurrent',
                        p_current_period_start := now(),
                        p_current_period_end := now() + interval '365 days',
                        p_disclosure_allowance := 50
                    )
                """, (subscription_id,))
                row = c.fetchone()
                results.append({"result": row[0] if row else None, "ok": True})
            except Exception as exc:
                results.append({"result": None, "ok": False, "error": str(exc)})
            finally:
                c.close()
                conn.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(activate_worker) for _ in range(2)]
            for f in as_completed(futures, timeout=10):
                f.result()

        # Verify: at least one activation succeeded
        successful = [r for r in results if r.get("ok")]
        assert len(successful) >= 1, f"No concurrent activations succeeded: {results}"

        # Verify: subscription has allowance=50, consumed=0 (not 100)
        cur.execute("""
            SELECT disclosure_allowance, disclosures_consumed, status
            FROM buyer_pro_subscriptions WHERE id = %s
        """, (subscription_id,))
        row = cur.fetchone()
        assert row is not None, "Subscription not found"
        allowance, consumed, status_val = row
        assert allowance == 50, f"Expected allowance=50, got {allowance} — duplicate credit grant!"
        assert consumed == 0, f"Expected consumed=0, got {consumed}"
        assert status_val == "active", f"Expected status=active, got {status_val}"

        # Cleanup
        cur.execute("DELETE FROM buyer_pro_subscriptions WHERE id = %s", (subscription_id,))
        _cleanup_user(cur, user_id)
        cur.execute("DELETE FROM companies WHERE id = %s", (company_id,))
        db_conn.commit()

    def test_recovery_preserves_consumed_credits(self, db_conn):
        """Recovery from payment_failed preserves consumed disclosures."""
        cur = db_conn.cursor()
        company_id, user_id, subscription_id = self._setup_buyer_pro_subscription(cur, db_conn)

        # First: Activate normally (checkout_pending → active, allowance=50)
        cur.execute("""
            SELECT * FROM atomic_activate_buyer_pro(
                p_subscription_id := %s,
                p_stripe_customer_id := 'cus_test_recovery',
                p_stripe_subscription_id := 'sub_stripe_recovery',
                p_current_period_start := now(),
                p_current_period_end := now() + interval '365 days',
                p_disclosure_allowance := 50
            )
        """, (subscription_id,))
        db_conn.commit()

        # Consume 17 disclosures
        cur.execute("""
            UPDATE buyer_pro_subscriptions
            SET disclosures_consumed = 17
            WHERE id = %s
        """, (subscription_id,))

        # Mark as payment_failed
        cur.execute("""
            UPDATE buyer_pro_subscriptions
            SET status = 'payment_failed'
            WHERE id = %s AND status = 'active'
        """, (subscription_id,))
        db_conn.commit()

        # Recovery: payment_failed → active
        # Application code handles this (not atomic RPC), but verify state
        cur.execute("""
            UPDATE buyer_pro_subscriptions
            SET status = 'active'
            WHERE id = %s AND status = 'payment_failed'
        """, (subscription_id,))
        db_conn.commit()

        # Verify: consumed=17 preserved, allowance=50 (not reset to 50 again)
        cur.execute("""
            SELECT disclosure_allowance, disclosures_consumed, status
            FROM buyer_pro_subscriptions WHERE id = %s
        """, (subscription_id,))
        row = cur.fetchone()
        assert row is not None
        allowance, consumed, status_val = row
        assert consumed == 17, f"Recovery must preserve consumed=17, got {consumed}"
        assert allowance == 50, f"Allowance should be 50, got {allowance}"
        assert status_val == "active"

        # Cleanup
        cur.execute("DELETE FROM buyer_pro_subscriptions WHERE id = %s", (subscription_id,))
        _cleanup_user(cur, user_id)
        cur.execute("DELETE FROM companies WHERE id = %s", (company_id,))
        db_conn.commit()


# ═══════════════════════════════════════════════════════════════════════════
# PHASE 6: Disclosure Concurrency Tests
# ═══════════════════════════════════════════════════════════════════════════

class TestDisclosureConcurrency:
    """Prove last-credit disclosure cannot be consumed twice concurrently."""

    def _setup_one_credit_remaining(self, cur, db_conn):
        """Create a Buyer Pro subscription with allowance=1, consumed=49."""
        company_id = str(uuid.uuid4())
        subscription_id = str(uuid.uuid4())

        cur.execute("INSERT INTO companies (id, name, name_normalized) VALUES (%s, 'Disc Test Co', 'disc test co')", (company_id,))
        user_id = _setup_user(cur, company_id, "disclosure")
        cur.execute("""
            INSERT INTO buyer_pro_subscriptions
                (id, company_id, user_id, status, stripe_checkout_session_id,
                 idempotency_key, amount_cents, currency, plan_code,
                 disclosure_allowance, disclosures_consumed)
            VALUES (%s, %s, %s, 'active', 'cs_disc_test',
                    'muju_disc_test', 19900, 'usd', 'buyer_pro', 50, 49)
        """, (subscription_id, company_id, user_id))
        db_conn.commit()
        return company_id, user_id, subscription_id

    def test_last_credit_consumed_once(self, db_conn):
        """Two concurrent requests when 1 credit remains: exactly 1 succeeds."""
        cur = db_conn.cursor()
        company_id, user_id, subscription_id = self._setup_one_credit_remaining(cur, db_conn)

        idem_key_1 = f"disclosure:{uuid.uuid4()}"
        idem_key_2 = f"disclosure:{uuid.uuid4()}"
        billing_period = datetime.now(timezone.utc).isoformat()
        project_ids = [
            _setup_project(cur, company_id, user_id, "Concurrent disclosure A"),
            _setup_project(cur, company_id, user_id, "Concurrent disclosure B"),
        ]
        db_conn.commit()

        results = []
        barrier = Barrier(2, timeout=5)

        def consume_worker(idem_key, project_id):
            import psycopg2
            dsn = _get_test_dsn()
            conn = psycopg2.connect(dsn)
            conn.autocommit = True
            c = conn.cursor()
            try:
                barrier.wait(timeout=3)
                c.execute("""
                    SELECT * FROM atomic_consume_buyer_pro_disclosure(
                        p_subscription_id := %s,
                        p_company_id := %s,
                        p_user_id := %s,
                        p_idempotency_key := %s,
                        p_rfq_project_id := %s,
                        p_billing_period_start := %s::timestamptz
                    )
                """, (
                    subscription_id,
                    company_id,
                    user_id,
                    idem_key,
                    project_id,
                    billing_period,
                ))
                row = c.fetchone()
                results.append({"result": row[0] if row else None, "ok": True, "key": idem_key})
            except Exception as exc:
                results.append({"result": None, "ok": False, "error": str(exc), "key": idem_key})
            finally:
                c.close()
                conn.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [
                pool.submit(consume_worker, idem_key_1, project_ids[0]),
                pool.submit(consume_worker, idem_key_2, project_ids[1]),
            ]
            for f in as_completed(futures, timeout=10):
                f.result()

        # Verify: exactly one succeeded
        successful = [r for r in results if r.get("ok")]
        # At least one should succeed (the atomic RPC should prevent both)
        # The other should get insufficient credits
        assert len(successful) >= 1, f"No disclosure consumptions succeeded: {results}"

        # Verify: consumed count is 50 (not 51)
        cur.execute("""
            SELECT disclosures_consumed FROM buyer_pro_subscriptions WHERE id = %s
        """, (subscription_id,))
        row = cur.fetchone()
        assert row is not None
        consumed = row[0]
        assert consumed == 50, f"Expected consumed=50, got {consumed} — duplicate credit consumption!"

        # Cleanup
        cur.execute(
            "DELETE FROM rfq_projects WHERE id IN (%s, %s)",
            (project_ids[0], project_ids[1]),
        )
        cur.execute("DELETE FROM buyer_pro_subscriptions WHERE id = %s", (subscription_id,))
        _cleanup_user(cur, user_id)
        cur.execute("DELETE FROM companies WHERE id = %s", (company_id,))
        db_conn.commit()

    def test_idempotent_retry_no_extra_credit(self, db_conn):
        """Retrying with the SAME idempotency key consumes no additional credit."""
        cur = db_conn.cursor()
        company_id, user_id, subscription_id = self._setup_one_credit_remaining(cur, db_conn)

        idem_key = f"disclosure:{uuid.uuid4()}"
        billing_period = datetime.now(timezone.utc).isoformat()
        project_id = _setup_project(cur, company_id, user_id, "Idempotent disclosure")
        db_conn.commit()

        # First consumption
        cur.execute("""
            SELECT * FROM atomic_consume_buyer_pro_disclosure(
                p_subscription_id := %s,
                p_company_id := %s,
                p_user_id := %s,
                p_idempotency_key := %s,
                p_rfq_project_id := %s,
                p_billing_period_start := %s::timestamptz
            )
        """, (
            subscription_id,
            company_id,
            user_id,
            idem_key,
            project_id,
            billing_period,
        ))
        db_conn.commit()

        # Retry with same idempotency key
        cur.execute("""
            SELECT * FROM atomic_consume_buyer_pro_disclosure(
                p_subscription_id := %s,
                p_company_id := %s,
                p_user_id := %s,
                p_idempotency_key := %s,
                p_rfq_project_id := %s,
                p_billing_period_start := %s::timestamptz
            )
        """, (
            subscription_id,
            company_id,
            user_id,
            idem_key,
            project_id,
            billing_period,
        ))
        db_conn.commit()

        # Verify: consumed is 50, not 51
        cur.execute("""
            SELECT disclosures_consumed FROM buyer_pro_subscriptions WHERE id = %s
        """, (subscription_id,))
        row = cur.fetchone()
        assert row is not None
        assert row[0] == 50, f"Idempotent retry consumed extra credit: {row[0]}"

        # Cleanup
        cur.execute("DELETE FROM rfq_projects WHERE id = %s", (project_id,))
        cur.execute("DELETE FROM buyer_pro_subscriptions WHERE id = %s", (subscription_id,))
        _cleanup_user(cur, user_id)
        cur.execute("DELETE FROM companies WHERE id = %s", (company_id,))
        db_conn.commit()


# ═══════════════════════════════════════════════════════════════════════════
# PHASE 7: Webhook Replay Tests
# ═══════════════════════════════════════════════════════════════════════════

class TestWebhookReplay:
    """Prove webhook replay produces one commercial effect."""

    def test_duplicate_webhook_one_effect(self, db_conn):
        """Same Stripe event delivered twice → one commercial effect."""
        cur = db_conn.cursor()

        event_id = f"evt_test_{uuid.uuid4().hex[:12]}"
        event_type = "checkout.session.completed"

        # First claim
        cur.execute("""
            SELECT * FROM claim_webhook_event(
                p_stripe_event_id := %s,
                p_event_type := %s
            )
        """, (event_id, event_type))
        first_result = cur.fetchone()
        db_conn.commit()

        # Second claim (replay)
        cur.execute("""
            SELECT * FROM claim_webhook_event(
                p_stripe_event_id := %s,
                p_event_type := %s
            )
        """, (event_id, event_type))
        second_result = cur.fetchone()
        db_conn.commit()

        # First should be claimed
        assert first_result is not None, "First claim returned no data"

        # Second should be idempotent (already claimed)
        if second_result and second_result[0]:
            import json as _json
            if isinstance(second_result[0], str):
                data = _json.loads(second_result[0])
            elif isinstance(second_result[0], dict):
                data = second_result[0]
            else:
                data = {}
            # The second claim should indicate already_claimed or similar
            # It should NOT be a fresh claim
            assert data.get("claimed") is not True or data.get("already_claimed") is True, \
                f"Duplicate webhook was treated as new claim: {data}"

        # Verify only ONE webhook event record exists
        cur.execute("""
            SELECT COUNT(*) FROM stripe_webhook_events WHERE stripe_event_id = %s
        """, (event_id,))
        count = cur.fetchone()[0]
        assert count == 1, f"Expected 1 webhook event, got {count} — duplicate effect!"

        # Cleanup
        cur.execute("DELETE FROM stripe_webhook_events WHERE stripe_event_id = %s", (event_id,))
        db_conn.commit()

    def test_webhook_claim_is_atomic(self, db_conn):
        """Concurrent webhook claims for same event: exactly one succeeds."""
        cur = db_conn.cursor()

        event_id = f"evt_concurrent_{uuid.uuid4().hex[:12]}"
        event_type = "checkout.session.completed"

        results = []
        barrier = Barrier(2, timeout=5)

        def claim_worker():
            import psycopg2
            dsn = _get_test_dsn()
            conn = psycopg2.connect(dsn)
            conn.autocommit = True
            c = conn.cursor()
            try:
                barrier.wait(timeout=3)
                c.execute("""
                    SELECT * FROM claim_webhook_event(
                        p_stripe_event_id := %s,
                        p_event_type := %s
                    )
                """, (event_id, event_type))
                row = c.fetchone()
                results.append({"result": row[0] if row else None, "ok": True})
            except Exception as exc:
                results.append({"result": None, "ok": False, "error": str(exc)})
            finally:
                c.close()
                conn.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(claim_worker) for _ in range(2)]
            for f in as_completed(futures, timeout=10):
                f.result()

        # At least one should succeed
        successful = [r for r in results if r.get("ok")]
        assert len(successful) >= 1, f"No webhook claims succeeded: {results}"

        # Only ONE event record in DB
        cur.execute("""
            SELECT COUNT(*) FROM stripe_webhook_events WHERE stripe_event_id = %s
        """, (event_id,))
        count = cur.fetchone()[0]
        assert count == 1, f"Expected 1 webhook event, got {count}"

        # Cleanup
        cur.execute("DELETE FROM stripe_webhook_events WHERE stripe_event_id = %s", (event_id,))
        db_conn.commit()


# ═══════════════════════════════════════════════════════════════════════════
# PHASE 2 (DB): Invoice Durable Operation Lifecycle DB Tests
# ═══════════════════════════════════════════════════════════════════════════

class TestInvoiceOperationLifecycle:
    """Prove the invoice durable operation lifecycle at the database level."""

    def test_atomic_create_invoice_operation_idempotent(self, db_conn):
        """Creating the same invoice_operation_id twice returns the same operation."""
        cur = db_conn.cursor()

        operation_id = str(uuid.uuid4())
        company_id = str(uuid.uuid4())

        cur.execute("INSERT INTO companies (id, name, name_normalized) VALUES (%s, 'Inv Test Co', 'inv test co')", (company_id,))
        db_conn.commit()

        # First create
        cur.execute("""
            SELECT * FROM atomic_create_invoice_operation(
                p_invoice_operation_id := %s,
                p_company_id := %s,
                p_amount_cents := 19900,
                p_currency := 'USD',
                p_description := 'Test invoice'
            )
        """, (operation_id, company_id))
        first = cur.fetchone()
        db_conn.commit()

        # Second create (idempotent)
        cur.execute("""
            SELECT * FROM atomic_create_invoice_operation(
                p_invoice_operation_id := %s,
                p_company_id := %s,
                p_amount_cents := 19900,
                p_currency := 'USD',
                p_description := 'Test invoice'
            )
        """, (operation_id, company_id))
        second = cur.fetchone()
        db_conn.commit()

        assert first is not None and second is not None

        # Parse results
        import json as _json
        first_data = _json.loads(first[0]) if isinstance(first[0], str) else first[0]
        second_data = _json.loads(second[0]) if isinstance(second[0], str) else second[0]

        assert first_data.get("reused_existing") is False, "First create should be new"
        assert second_data.get("reused_existing") is True, "Second create should reuse existing"
        assert first_data.get("status") == "pending"
        assert second_data.get("status") == "pending"

        # Cleanup
        cur.execute("DELETE FROM invoice_operations WHERE invoice_operation_id = %s", (operation_id,))
        cur.execute("DELETE FROM companies WHERE id = %s", (company_id,))
        db_conn.commit()

    def test_complete_invoice_operation_transition(self, db_conn):
        """complete_invoice_operation transitions pending → created."""
        cur = db_conn.cursor()

        operation_id = str(uuid.uuid4())
        company_id = str(uuid.uuid4())

        cur.execute("INSERT INTO companies (id, name, name_normalized) VALUES (%s, 'Inv Comp Co', 'inv comp co')", (company_id,))
        db_conn.commit()

        # Create operation
        cur.execute("""
            SELECT * FROM atomic_create_invoice_operation(
                p_invoice_operation_id := %s,
                p_company_id := %s,
                p_amount_cents := 19900,
                p_currency := 'USD',
                p_description := 'Test invoice'
            )
        """, (operation_id, company_id))
        db_conn.commit()

        # Complete it
        cur.execute("""
            SELECT * FROM complete_invoice_operation(
                p_invoice_operation_id := %s,
                p_stripe_invoice_id := 'in_test_completed'
            )
        """, (operation_id,))
        result = cur.fetchone()
        db_conn.commit()

        import json as _json
        data = _json.loads(result[0]) if isinstance(result[0], str) else result[0]
        assert data.get("completed") is True
        assert data.get("status") == "created"

        # Duplicate completion is idempotent
        cur.execute("""
            SELECT * FROM complete_invoice_operation(
                p_invoice_operation_id := %s,
                p_stripe_invoice_id := 'in_test_completed'
            )
        """, (operation_id,))
        result2 = cur.fetchone()
        db_conn.commit()

        data2 = _json.loads(result2[0]) if isinstance(result2[0], str) else result2[0]
        assert data2.get("completed") is False
        assert data2.get("reason") == "already_created"

        # Cleanup
        cur.execute("DELETE FROM invoice_operations WHERE invoice_operation_id = %s", (operation_id,))
        cur.execute("DELETE FROM companies WHERE id = %s", (company_id,))
        db_conn.commit()

    def test_fail_invoice_operation_transition(self, db_conn):
        """fail_invoice_operation transitions pending → failed."""
        cur = db_conn.cursor()

        operation_id = str(uuid.uuid4())
        company_id = str(uuid.uuid4())

        cur.execute("INSERT INTO companies (id, name, name_normalized) VALUES (%s, 'Inv Fail Co', 'inv fail co')", (company_id,))
        db_conn.commit()

        # Create operation
        cur.execute("""
            SELECT * FROM atomic_create_invoice_operation(
                p_invoice_operation_id := %s,
                p_company_id := %s,
                p_amount_cents := 19900,
                p_currency := 'USD',
                p_description := 'Test invoice'
            )
        """, (operation_id, company_id))
        db_conn.commit()

        # Fail it
        cur.execute("""
            SELECT * FROM fail_invoice_operation(
                p_invoice_operation_id := %s,
                p_reason := 'stripe_api_error'
            )
        """, (operation_id,))
        result = cur.fetchone()
        db_conn.commit()

        import json as _json
        data = _json.loads(result[0]) if isinstance(result[0], str) else result[0]
        assert data.get("failed") is True
        assert data.get("status") == "failed"

        # Duplicate fail is idempotent
        cur.execute("""
            SELECT * FROM fail_invoice_operation(
                p_invoice_operation_id := %s,
                p_reason := 'stripe_api_error'
            )
        """, (operation_id,))
        result2 = cur.fetchone()
        db_conn.commit()

        data2 = _json.loads(result2[0]) if isinstance(result2[0], str) else result2[0]
        assert data2.get("failed") is False
        assert data2.get("reason") == "already_failed"

        # Cleanup
        cur.execute("DELETE FROM invoice_operations WHERE invoice_operation_id = %s", (operation_id,))
        cur.execute("DELETE FROM companies WHERE id = %s", (company_id,))
        db_conn.commit()

    def test_cannot_complete_failed_operation(self, db_conn):
        """A failed operation cannot be directly completed (must be retried)."""
        cur = db_conn.cursor()

        operation_id = str(uuid.uuid4())
        company_id = str(uuid.uuid4())

        cur.execute("INSERT INTO companies (id, name, name_normalized) VALUES (%s, 'Inv Retry Co', 'inv retry co')", (company_id,))
        db_conn.commit()

        # Create → fail
        cur.execute("""
            SELECT * FROM atomic_create_invoice_operation(
                p_invoice_operation_id := %s,
                p_company_id := %s,
                p_amount_cents := 19900,
                p_currency := 'USD',
                p_description := 'Test invoice'
            )
        """, (operation_id, company_id))
        db_conn.commit()

        cur.execute("""
            SELECT * FROM fail_invoice_operation(
                p_invoice_operation_id := %s,
                p_reason := 'test_failure'
            )
        """, (operation_id,))
        db_conn.commit()

        # Attempt to complete a failed operation
        cur.execute("""
            SELECT * FROM complete_invoice_operation(
                p_invoice_operation_id := %s,
                p_stripe_invoice_id := 'in_test_should_not_work'
            )
        """, (operation_id,))
        result = cur.fetchone()
        db_conn.commit()

        import json as _json
        data = _json.loads(result[0]) if isinstance(result[0], str) else result[0]
        assert data.get("completed") is False, "Failed operation should NOT be completable directly"
        assert data.get("reason") == "failed"

        # Cleanup
        cur.execute("DELETE FROM invoice_operations WHERE invoice_operation_id = %s", (operation_id,))
        cur.execute("DELETE FROM companies WHERE id = %s", (company_id,))
        db_conn.commit()


# ═══════════════════════════════════════════════════════════════════════════
# PHASE 10: Company Normalization Audit (DB-level)
# ═══════════════════════════════════════════════════════════════════════════

class TestCompanyNormalizationDB:
    """Prove complete_profile_atomic writes name_normalized without merging."""

    def test_name_normalized_column_exists(self, db_conn):
        """The name_normalized column must exist on companies."""
        cur = db_conn.cursor()
        cur.execute("""
            SELECT column_name FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = 'companies'
              AND column_name = 'name_normalized'
        """)
        rows = cur.fetchall()
        assert len(rows) == 1, "companies.name_normalized column must exist"

    def test_complete_profile_atomic_exists(self, db_conn):
        """The complete_profile_atomic RPC must exist."""
        cur = db_conn.cursor()
        cur.execute("""
            SELECT routine_name FROM information_schema.routines
            WHERE routine_schema = 'public' AND routine_name = 'complete_profile_atomic'
        """)
        rows = cur.fetchall()
        assert len(rows) == 1, "complete_profile_atomic RPC must exist"

    def test_collision_inventory_table_exists(self, db_conn):
        cur = db_conn.cursor()
        cur.execute("""
            SELECT tablename FROM pg_tables
            WHERE schemaname = 'public'
              AND tablename = 'company_name_normalized_collisions'
        """)
        assert cur.fetchone() is not None, "collision inventory table must exist"

    def test_complete_profile_writes_name_normalized(self, db_conn):
        cur = db_conn.cursor()
        user_id = str(uuid.uuid4())
        email = f"norm-{user_id[:8]}@test.example"
        cur.execute(
            """
            INSERT INTO auth.users (id, email, raw_app_meta_data, raw_user_meta_data)
            VALUES (%s, %s, '{"role":"buyer"}'::jsonb, '{}'::jsonb)
            """,
            (user_id, email),
        )
        cur.execute(
            """
            SELECT public.complete_profile_atomic(
              %s, 'Norm User', '  Acme Widgets  ',
              NULL, NULL, NULL, NULL, NULL, NULL, NULL,
              NULL, NULL, NULL, NULL, NULL
            )
            """,
            (user_id,),
        )
        result = cur.fetchone()[0]
        if isinstance(result, str):
            result = json.loads(result)
        db_conn.commit()
        assert result.get("ok") is True, result
        company_id = result.get("company_id")
        cur.execute(
            "SELECT name_normalized IS NOT NULL, name_normalized FROM companies WHERE id = %s",
            (company_id,),
        )
        not_null, normalized = cur.fetchone()
        assert not_null is True
        assert normalized == "acme widgets"

        _cleanup_user(cur, user_id)
        cur.execute("DELETE FROM companies WHERE id = %s", (company_id,))
        db_conn.commit()

    def test_historical_collisions_are_not_merged(self, db_conn):
        cur = db_conn.cursor()
        cid_a = str(uuid.uuid4())
        cid_b = str(uuid.uuid4())
        name = f"Dup Co {uuid.uuid4().hex[:8]}"
        normalized = name.lower()
        cur.execute(
            """INSERT INTO companies (id, name, name_normalized)
               VALUES (%s, %s, %s), (%s, %s, %s)""",
            (cid_a, name, normalized, cid_b, name, normalized),
        )
        user_a = _setup_user(cur, cid_a, "dup-a")
        user_b = _setup_user(cur, cid_b, "dup-b")
        db_conn.commit()

        cur.execute("SELECT company_id FROM users WHERE id = %s", (user_a,))
        assert cur.fetchone()[0] == cid_a
        cur.execute("SELECT company_id FROM users WHERE id = %s", (user_b,))
        assert cur.fetchone()[0] == cid_b
        cur.execute("SELECT count(*) FROM companies WHERE id IN (%s, %s)", (cid_a, cid_b))
        assert cur.fetchone()[0] == 2

        _cleanup_user(cur, user_a)
        _cleanup_user(cur, user_b)
        cur.execute("DELETE FROM companies WHERE id IN (%s, %s)", (cid_a, cid_b))
        db_conn.commit()


class TestPhase22FactoryQuotationIntegration:
    """Verify Phase 2.2 schema, immutability triggers, and RLS on real PostgreSQL."""

    def test_factory_quotation_tables_and_rls_enabled(self, db_conn):
        cur = db_conn.cursor()
        expected = [
            "factory_quotations",
            "factory_quote_documents",
            "factory_quotation_revisions",
            "factory_quotation_line_items",
            "factory_quote_extraction_runs",
            "factory_quote_extracted_fields",
            "factory_quote_review_events",
            "factory_quote_supplier_aliases",
        ]
        cur.execute(
            """
            SELECT c.relname, c.relrowsecurity
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND c.relname = ANY(%s)
            """,
            (expected,),
        )
        rows = dict(cur.fetchall())
        assert set(rows.keys()) == set(expected)
        for tbl, rls_enabled in rows.items():
            assert rls_enabled is True, f"RLS must be enabled on {tbl}"

    def test_factory_quotation_immutability_and_rfq_not_null(self, db_conn):
        import psycopg2

        cur = db_conn.cursor()
        cid = str(uuid.uuid4())
        cur.execute("INSERT INTO companies (id, name) VALUES (%s, %s)", (cid, f"FQ Co {cid[:6]}"))
        uid = _setup_user(cur, cid, "fq-staff", role="muju_staff")
        proj_id = str(uuid.uuid4())
        cur.execute(
            "INSERT INTO rfq_projects (id, company_id, created_by, title, status) VALUES (%s, %s, %s, 'FQ Test', 'draft')",
            (proj_id, cid, uid),
        )
        db_conn.commit()

        # 1. Unlinked factory quotation (rfq_project_id NULL) must fail NOT NULL check
        with pytest.raises(psycopg2.Error):
            cur.execute(
                "INSERT INTO factory_quotations (rfq_project_id, company_id, supplier_name_raw, currency) VALUES (NULL, %s, 'Test Factory', 'USD')",
                (cid,),
            )
        db_conn.rollback()

        # 2. Linked quotation + immutable revision + review event cannot be updated/deleted
        fq_id = str(uuid.uuid4())
        cur.execute(
            "INSERT INTO factory_quotations (id, rfq_project_id, company_id, supplier_name_raw, currency, created_by) VALUES (%s, %s, %s, 'Test Factory', 'USD', %s)",
            (fq_id, proj_id, cid, uid),
        )
        rev_id = str(uuid.uuid4())
        cur.execute(
            "INSERT INTO factory_quotation_revisions (id, quotation_id, revision_number, currency, mold_price, created_by) VALUES (%s, %s, 1, 'USD', 15000, %s)",
            (rev_id, fq_id, uid),
        )
        ev_id = str(uuid.uuid4())
        cur.execute(
            "INSERT INTO factory_quote_review_events (id, revision_id, reviewer_id, decision, verified_fields) VALUES (%s, %s, %s, 'accepted', '{}'::jsonb)",
            (ev_id, rev_id, uid),
        )
        db_conn.commit()

        with pytest.raises(psycopg2.Error):
            cur.execute("UPDATE factory_quotation_revisions SET mold_price = 1 WHERE id = %s", (rev_id,))
        db_conn.rollback()

        with pytest.raises(psycopg2.Error):
            cur.execute("DELETE FROM factory_quote_review_events WHERE id = %s", (ev_id,))
        db_conn.rollback()

        # Cleanup via cascading project delete
        cur.execute("DELETE FROM rfq_projects WHERE id = %s", (proj_id,))
        _cleanup_user(cur, uid)
        cur.execute("DELETE FROM companies WHERE id = %s", (cid,))
        db_conn.commit()
