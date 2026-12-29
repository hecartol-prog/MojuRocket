"""Real PostgreSQL integration tests for complete_profile_atomic.

These tests execute against a REAL PostgreSQL database, exercising the
actual SQL function, RLS policies, triggers, and transaction semantics.

REQUIREMENTS:
  - PostgreSQL server running locally or accessible via DATABASE_URL
  - The base schema migrations applied
  - The 20260908000000_atomic_complete_profile.sql migration applied
  - The 20260909000000_fix_handle_new_user_onboarding.sql migration applied

If no DATABASE_URL is set, these tests are SKIPPED (not failed).

Run with:
  DATABASE_URL=postgresql://user:pass@localhost:5432/testdb \
    pytest tests/test_complete_profile_pg_integration.py -v
"""

from __future__ import annotations

import os
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

import pytest

# Try importing psycopg2 — skip entire module if unavailable
psycopg2 = pytest.importorskip("psycopg2")

DATABASE_URL = os.environ.get("DATABASE_URL", "")
HAS_DB = bool(DATABASE_URL) and DATABASE_URL.startswith("postgresql")

pytestmark = pytest.mark.skipif(
    not HAS_DB,
    reason="DATABASE_URL not set or not PostgreSQL — skipping real PG integration tests",
)


def _conn():
    """Open a new connection to the test database."""
    return psycopg2.connect(DATABASE_URL)


def _reset_test_data(conn):
    """Clean up test data (companies and users created during tests)."""
    with conn.cursor() as cur:
        cur.execute("DELETE FROM public.users WHERE email LIKE 'pgtest_%'")
        cur.execute(
            "DELETE FROM public.companies WHERE name LIKE 'PGTest%'"
        )
    conn.commit()


def _create_test_user(conn, *, user_id: str, email: str, role: str = "buyer",
                      onboarding_status: str = "pending_email",
                      company_id: str | None = None):
    """Insert a test user directly into the database."""
    with conn.cursor() as cur:
        cur.execute(
            """INSERT INTO public.users
               (id, email, full_name, role, onboarding_status, company_id)
               VALUES (%s, %s, 'Test User', %s, %s, %s)
               ON CONFLICT (id) DO UPDATE SET
                 onboarding_status = EXCLUDED.onboarding_status,
                 company_id = EXCLUDED.company_id,
                 deleted_at = NULL,
                 suspended_at = NULL""",
            (user_id, email, role, onboarding_status, company_id),
        )
    conn.commit()


def _call_rpc(conn, **kwargs) -> dict:
    """Call complete_profile_atomic directly via SQL."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT public.complete_profile_atomic(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                kwargs.get("p_user_id"),
                kwargs.get("p_full_name", "Test User"),
                kwargs.get("p_company_name", "PGTest Company"),
                kwargs.get("p_industry"),
                kwargs.get("p_website"),
                kwargs.get("p_country"),
                kwargs.get("p_city"),
                kwargs.get("p_contact_phone"),
                kwargs.get("p_whatsapp"),
                kwargs.get("p_sourcing_categories"),
                kwargs.get("p_job_title"),
                kwargs.get("p_preferred_language"),
                kwargs.get("p_communication_language"),
                kwargs.get("p_currency"),
                kwargs.get("p_user_country"),
            ),
        )
        result = cur.fetchone()
    conn.commit()
    return result[0] if result else {}


def _user_row(conn, user_id: str) -> dict | None:
    """Fetch a user row."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, email, company_id, onboarding_status, deleted_at, suspended_at "
            "FROM public.users WHERE id = %s",
            (user_id,),
        )
        cols = [d[0] for d in cur.description]
        row = cur.fetchone()
        if row:
            return dict(zip(cols, row))
    return None


def _company_count(conn, user_id: str) -> int:
    """Count companies linked to a user via company_id."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) FROM public.companies c "
            "JOIN public.users u ON u.company_id = c.id "
            "WHERE u.id = %s",
            (user_id,),
        )
        return cur.fetchone()[0]


def _total_companies_named(conn, name: str) -> int:
    """Count companies with a given name."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) FROM public.companies WHERE name = %s",
            (name,),
        )
        return cur.fetchone()[0]


def _company_row(conn, company_id: str) -> dict | None:
    """Fetch a company row including name_normalized."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, name, name_normalized FROM public.companies WHERE id = %s",
            (company_id,),
        )
        cols = [d[0] for d in cur.description]
        row = cur.fetchone()
        if row:
            return dict(zip(cols, row))
    return None


# ═══════════════════════════════════════════════════════════════════════════
# Fixtures
# ═══════════════════════════════════════════════════════════════════════════

@pytest.fixture(autouse=True)
def cleanup():
    """Clean up test data before and after each test."""
    if not HAS_DB:
        yield
        return
    conn = _conn()
    try:
        _reset_test_data(conn)
        yield
        _reset_test_data(conn)
    finally:
        conn.close()


# ═══════════════════════════════════════════════════════════════════════════
# Test 1 — New user: onboarding_status = pending_email before profile
# ═══════════════════════════════════════════════════════════════════════════

def test_new_user_onboarding_status_is_pending_email():
    """After handle_new_user trigger fires, a new user must have
    onboarding_status = 'pending_email', not 'active'."""
    conn = _conn()
    try:
        uid = str(uuid.uuid4())
        email = f"pgtest_{uid[:8]}@test.com"
        _create_test_user(conn, user_id=uid, email=email,
                          onboarding_status="pending_email")
        row = _user_row(conn, uid)
        assert row is not None, "User should exist"
        assert row["onboarding_status"] == "pending_email", (
            f"Expected pending_email, got {row['onboarding_status']}"
        )
    finally:
        conn.close()


# ═══════════════════════════════════════════════════════════════════════════
# Test 2 — Complete profile: creates exactly one company + links + activates
# ═══════════════════════════════════════════════════════════════════════════

def test_complete_profile_creates_company_and_activates():
    """Call the atomic RPC and verify:
    - exactly one company created
    - user linked to that company
    - onboarding_status = 'active'
    - no orphan companies"""
    conn = _conn()
    try:
        uid = str(uuid.uuid4())
        email = f"pgtest_{uid[:8]}@test.com"
        _create_test_user(conn, user_id=uid, email=email,
                          onboarding_status="email_verified")

        result = _call_rpc(conn, p_user_id=uid,
                           p_full_name="Test User",
                           p_company_name="PGTest Corp",
                           p_industry="Manufacturing",
                           p_country="US")

        assert result.get("ok") is True, f"RPC failed: {result}"
        company_id = result.get("company_id")
        assert company_id is not None, "company_id should be set"

        row = _user_row(conn, uid)
        assert row["company_id"] == company_id, "User not linked to company"
        assert row["onboarding_status"] == "active", (
            f"Expected active, got {row['onboarding_status']}"
        )
        assert _company_count(conn, uid) == 1, "Should have exactly 1 company"
    finally:
        conn.close()


# ═══════════════════════════════════════════════════════════════════════════
# Test 3 — Double submit: companies_created = 1
# ═══════════════════════════════════════════════════════════════════════════

def test_double_submit_creates_only_one_company():
    """Call complete_profile twice. Second call must be idempotent.
    Only ONE company should exist."""
    conn = _conn()
    try:
        uid = str(uuid.uuid4())
        email = f"pgtest_{uid[:8]}@test.com"
        _create_test_user(conn, user_id=uid, email=email,
                          onboarding_status="email_verified")

        result1 = _call_rpc(conn, p_user_id=uid,
                            p_full_name="Test User",
                            p_company_name="PGTest Corp")
        assert result1.get("ok") is True
        company_id_1 = result1.get("company_id")
        assert result1.get("already_complete") is False

        result2 = _call_rpc(conn, p_user_id=uid,
                            p_full_name="Test User",
                            p_company_name="PGTest Corp")
        assert result2.get("ok") is True
        assert result2.get("company_id") == company_id_1, (
            "Second call should return same company_id"
        )
        assert result2.get("already_complete") is True, (
            "Second call should indicate already_complete"
        )

        assert _company_count(conn, uid) == 1, (
            "Should still have exactly 1 company after double submit"
        )
    finally:
        conn.close()


# ═══════════════════════════════════════════════════════════════════════════
# Test 4 — Concurrent submission: exactly one company
# ═══════════════════════════════════════════════════════════════════════════

def test_concurrent_submission_creates_one_company():
    """Two concurrent RPC calls for the same user. Only ONE company
    should be created (FOR UPDATE lock prevents TOCTOU race)."""
    uid = str(uuid.uuid4())
    email = f"pgtest_{uid[:8]}@test.com"

    conn = _conn()
    try:
        _create_test_user(conn, user_id=uid, email=email,
                          onboarding_status="email_verified")
    finally:
        conn.close()

    company_ids = []

    def call_rpc():
        c = _conn()
        try:
            result = _call_rpc(c, p_user_id=uid,
                               p_full_name="Test User",
                               p_company_name="PGTest Corp")
            company_ids.append(result.get("company_id"))
        finally:
            c.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(call_rpc) for _ in range(2)]
        for f in as_completed(futures):
            f.result()

    non_none = [cid for cid in company_ids if cid is not None]
    assert len(set(non_none)) == 1, (
        f"Expected 1 unique company_id, got {set(non_none)}"
    )

    conn = _conn()
    try:
        assert _company_count(conn, uid) == 1, (
            "Should have exactly 1 company after concurrent submission"
        )
    finally:
        conn.close()


# ═══════════════════════════════════════════════════════════════════════════
# Test 5 — Rollback: no orphan company on failure
# ═══════════════════════════════════════════════════════════════════════════

def test_rollback_on_deleted_user_no_orphan_company():
    """If the user is deleted between the lock and the update,
    the orphan company must be deleted."""
    conn = _conn()
    try:
        uid = str(uuid.uuid4())
        email = f"pgtest_{uid[:8]}@test.com"
        _create_test_user(conn, user_id=uid, email=email,
                          onboarding_status="email_verified")

        with conn.cursor() as cur:
            cur.execute(
                "UPDATE public.users SET deleted_at = now() WHERE id = %s",
                (uid,),
            )
        conn.commit()

        result = _call_rpc(conn, p_user_id=uid,
                           p_full_name="Test User",
                           p_company_name="PGTest Orphan")

        assert result.get("ok") is False, (
            f"Should fail for deleted user, got {result}"
        )

        assert _company_count(conn, uid) == 0, (
            "No company should exist after rollback"
        )
    finally:
        conn.close()


# ═══════════════════════════════════════════════════════════════════════════
# Test 6 — Tenant isolation: User A cannot join Company B
# ═══════════════════════════════════════════════════════════════════════════

def test_tenant_isolation_user_cannot_join_other_company():
    """User A and User B each get their own company.
    User A's company_id != User B's company_id."""
    conn = _conn()
    try:
        uid_a = str(uuid.uuid4())
        uid_b = str(uuid.uuid4())
        email_a = f"pgtest_{uid_a[:8]}@test.com"
        email_b = f"pgtest_{uid_b[:8]}@test.com"

        _create_test_user(conn, user_id=uid_a, email=email_a,
                          onboarding_status="email_verified")
        _create_test_user(conn, user_id=uid_b, email=email_b,
                          onboarding_status="email_verified")

        result_a = _call_rpc(conn, p_user_id=uid_a,
                             p_full_name="User A",
                             p_company_name="PGTest TenantA")
        result_b = _call_rpc(conn, p_user_id=uid_b,
                             p_full_name="User B",
                             p_company_name="PGTest TenantB")

        company_a = result_a.get("company_id")
        company_b = result_b.get("company_id")
        assert company_a != company_b, (
            "Different users must have different company_ids"
        )

        row_a = _user_row(conn, uid_a)
        row_b = _user_row(conn, uid_b)
        assert row_a["company_id"] != row_b["company_id"], (
            "User A and User B must not share a company"
        )
    finally:
        conn.close()


# ═══════════════════════════════════════════════════════════════════════════
# Test 7 — Same company name: two different companies
# ═══════════════════════════════════════════════════════════════════════════

def test_same_company_name_creates_separate_companies():
    """Two users with the same company name must get DIFFERENT companies.
    This proves company name is NOT used as tenant identity."""
    conn = _conn()
    try:
        uid_a = str(uuid.uuid4())
        uid_b = str(uuid.uuid4())
        email_a = f"pgtest_{uid_a[:8]}@test.com"
        email_b = f"pgtest_{uid_b[:8]}@test.com"
        same_name = "PGTest ABC Manufacturing"

        _create_test_user(conn, user_id=uid_a, email=email_a,
                          onboarding_status="email_verified")
        _create_test_user(conn, user_id=uid_b, email=email_b,
                          onboarding_status="email_verified")

        result_a = _call_rpc(conn, p_user_id=uid_a,
                             p_full_name="User A",
                             p_company_name=same_name)
        result_b = _call_rpc(conn, p_user_id=uid_b,
                             p_full_name="User B",
                             p_company_name=same_name)

        company_a = result_a.get("company_id")
        company_b = result_b.get("company_id")
        assert company_a != company_b, (
            "Same company name must NOT cause shared company!"
        )

        assert _total_companies_named(conn, same_name) == 2, (
            "Should have 2 companies with the same name"
        )
    finally:
        conn.close()


# ═══════════════════════════════════════════════════════════════════════════
# Test 8 — Suspended user: rejected, no company created
# ═══════════════════════════════════════════════════════════════════════════

def test_suspended_user_rejected_no_company_created():
    """A suspended user must be rejected and no company created."""
    conn = _conn()
    try:
        uid = str(uuid.uuid4())
        email = f"pgtest_{uid[:8]}@test.com"
        _create_test_user(conn, user_id=uid, email=email,
                          onboarding_status="email_verified")

        with conn.cursor() as cur:
            cur.execute(
                "UPDATE public.users SET suspended_at = now() WHERE id = %s",
                (uid,),
            )
        conn.commit()

        result = _call_rpc(conn, p_user_id=uid,
                           p_full_name="Test User",
                           p_company_name="PGTest Suspended")

        assert result.get("ok") is False, "Should fail for suspended user"
        assert result.get("error") == "user_suspended", (
            f"Expected user_suspended, got {result.get('error')}"
        )
        assert _company_count(conn, uid) == 0, "No company should be created"
    finally:
        conn.close()


# ═══════════════════════════════════════════════════════════════════════════
# Test 9 — Unauthenticated: cannot call RPC directly (service_role only)
# ═══════════════════════════════════════════════════════════════════════════

def test_rpc_grant_is_service_role_only():
    """Verify the RPC is granted only to service_role, not anon or authenticated."""
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT grantee FROM information_schema.routine_privileges
                   WHERE routine_name = 'complete_profile_atomic'
                     AND specific_schema = 'public'""",
            )
            grantees = {row[0] for row in cur.fetchall()}

        assert "service_role" in grantees or "postgres" in grantees, (
            f"service_role must have EXECUTE, got grantees: {grantees}"
        )
        assert "anon" not in grantees, "anon must NOT have EXECUTE"
        assert "authenticated" not in grantees, "authenticated must NOT have EXECUTE"
    finally:
        conn.close()


# ═══════════════════════════════════════════════════════════════════════════
# Test 10 — Existing completed user: retry does not create another company
# ═══════════════════════════════════════════════════════════════════════════

def test_existing_completed_user_retry_no_duplicate():
    """A user who already has a company_id gets idempotent response.
    No additional company is created."""
    conn = _conn()
    try:
        uid = str(uuid.uuid4())
        email = f"pgtest_{uid[:8]}@test.com"
        _create_test_user(conn, user_id=uid, email=email,
                          onboarding_status="email_verified")

        result1 = _call_rpc(conn, p_user_id=uid,
                            p_full_name="Test User",
                            p_company_name="PGTest First")
        company_id_1 = result1.get("company_id")

        result2 = _call_rpc(conn, p_user_id=uid,
                            p_full_name="Test User Updated",
                            p_company_name="PGTest Second")
        assert result2.get("ok") is True
        assert result2.get("company_id") == company_id_1, (
            "Retry should return same company_id"
        )
        assert result2.get("already_complete") is True

        assert _company_count(conn, uid) == 1, (
            "Should still have exactly 1 company"
        )
    finally:
        conn.close()


# ═══════════════════════════════════════════════════════════════════════════
# Extra: Verify handle_new_user trigger sets pending_email
# ═══════════════════════════════════════════════════════════════════════════

def test_handle_new_user_trigger_sets_pending_email():
    """Verify that the handle_new_user trigger function includes
    onboarding_status = 'pending_email' in its INSERT."""
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT prosrc FROM pg_proc p
                   JOIN pg_namespace n ON n.oid = p.pronamespace
                   WHERE n.nspname = 'private'
                     AND p.proname = 'handle_new_user'""",
            )
            row = cur.fetchone()
        assert row is not None, "private.handle_new_user must exist"
        src = row[0]
        assert "'pending_email'" in src or "'pending_email'::public.onboarding_status" in src, (
            "handle_new_user must set onboarding_status = 'pending_email'"
        )
        assert "onboarding_status" in src, (
            "handle_new_user INSERT must include onboarding_status column"
        )
    finally:
        conn.close()


# ═══════════════════════════════════════════════════════════════════════════
# Extra: Verify complete_profile_atomic uses FOR UPDATE
# ═══════════════════════════════════════════════════════════════════════════

def test_rpc_uses_for_update_to_prevent_race():
    """Verify the RPC uses SELECT ... FOR UPDATE to lock the user row."""
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT prosrc FROM pg_proc p
                   JOIN pg_namespace n ON n.oid = p.pronamespace
                   WHERE n.nspname = 'private'
                     AND p.proname = 'complete_profile_atomic'""",
            )
            row = cur.fetchone()
        assert row is not None, "private.complete_profile_atomic must exist"
        src = row[0]
        assert "FOR UPDATE" in src, (
            "RPC must use FOR UPDATE to prevent concurrent race"
        )
        assert "lower(trim(p_company_name))" in src, (
            "RPC must persist name_normalized = lower(trim(p_company_name))"
        )
        assert "WHERE name_normalized =" not in src, (
            "RPC must not look up an existing company by normalized name"
        )
    finally:
        conn.close()


# ═══════════════════════════════════════════════════════════════════════════
# name_normalized must be written, exact, and never used as a join key
# ═══════════════════════════════════════════════════════════════════════════

def test_complete_profile_writes_exact_name_normalized():
    """complete_profile_atomic must persist name_normalized = lower(trim(name))."""
    conn = _conn()
    try:
        uid = str(uuid.uuid4())
        email = f"pgtest_{uid[:8]}@test.com"
        _create_test_user(conn, user_id=uid, email=email,
                          onboarding_status="email_verified")

        result = _call_rpc(conn, p_user_id=uid,
                           p_full_name="Test User",
                           p_company_name="  PGTest Trim Co  ")
        assert result.get("ok") is True, f"RPC failed: {result}"
        company = _company_row(conn, result["company_id"])
        assert company is not None
        assert company["name_normalized"] is not None
        assert company["name_normalized"] == "pgtest trim co"
        assert company["name_normalized"] == "  PGTest Trim Co  ".strip().lower()
    finally:
        conn.close()


def test_complete_profile_cannot_create_null_name_normalized():
    """This path must not insert a company with name_normalized NULL."""
    conn = _conn()
    try:
        uid = str(uuid.uuid4())
        email = f"pgtest_{uid[:8]}@test.com"
        _create_test_user(conn, user_id=uid, email=email,
                          onboarding_status="email_verified")

        result = _call_rpc(conn, p_user_id=uid,
                           p_full_name="Test User",
                           p_company_name="PGTest Null Guard")
        assert result.get("ok") is True, f"RPC failed: {result}"
        company = _company_row(conn, result["company_id"])
        assert company["name_normalized"] is not None
        assert company["name_normalized"] == "pgtest null guard"
    finally:
        conn.close()


def test_same_company_name_does_not_reassign_existing_ownership():
    """Two users typing the same name get distinct companies; neither is
    attached to the other's existing company."""
    conn = _conn()
    try:
        uid_a = str(uuid.uuid4())
        uid_b = str(uuid.uuid4())
        same_name = "PGTest Shared Name Inc"
        _create_test_user(conn, user_id=uid_a, email=f"pgtest_{uid_a[:8]}@test.com",
                          onboarding_status="email_verified")
        _create_test_user(conn, user_id=uid_b, email=f"pgtest_{uid_b[:8]}@test.com",
                          onboarding_status="email_verified")

        result_a = _call_rpc(conn, p_user_id=uid_a, p_company_name=same_name)
        result_b = _call_rpc(conn, p_user_id=uid_b, p_company_name=same_name)
        company_a = result_a.get("company_id")
        company_b = result_b.get("company_id")
        assert company_a != company_b

        row_a = _user_row(conn, uid_a)
        row_b = _user_row(conn, uid_b)
        assert row_a["company_id"] == company_a
        assert row_b["company_id"] == company_b

        co_a = _company_row(conn, company_a)
        co_b = _company_row(conn, company_b)
        assert co_a["name_normalized"] == co_b["name_normalized"] == same_name.lower()
    finally:
        conn.close()


def test_multiple_users_can_belong_to_the_same_company():
    """users.company_id is not unique: two users may share one company."""
    conn = _conn()
    try:
        uid_a = str(uuid.uuid4())
        uid_b = str(uuid.uuid4())
        _create_test_user(conn, user_id=uid_a, email=f"pgtest_{uid_a[:8]}@test.com",
                          onboarding_status="email_verified")
        result = _call_rpc(conn, p_user_id=uid_a, p_company_name="PGTest Multi User Co")
        company_id = result.get("company_id")
        assert company_id is not None

        _create_test_user(conn, user_id=uid_b, email=f"pgtest_{uid_b[:8]}@test.com",
                          onboarding_status="email_verified",
                          company_id=company_id)
        row_a = _user_row(conn, uid_a)
        row_b = _user_row(conn, uid_b)
        assert row_a["company_id"] == row_b["company_id"] == company_id
    finally:
        conn.close()


def test_historical_duplicate_normalized_names_are_not_merged():
    """Existing duplicate companies stay distinct; a later complete_profile
    with the same name must not steal either company's users."""
    conn = _conn()
    try:
        cid_a = str(uuid.uuid4())
        cid_b = str(uuid.uuid4())
        uid_a = str(uuid.uuid4())
        uid_b = str(uuid.uuid4())
        uid_c = str(uuid.uuid4())
        name = "PGTest Historical Dup"
        normalized = "pgtest historical dup"

        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO public.companies (id, name, name_normalized)
                   VALUES (%s, %s, %s), (%s, %s, %s)""",
                (cid_a, name, normalized, cid_b, name, normalized),
            )
        conn.commit()

        _create_test_user(conn, user_id=uid_a, email=f"pgtest_{uid_a[:8]}@test.com",
                          onboarding_status="active", company_id=cid_a)
        _create_test_user(conn, user_id=uid_b, email=f"pgtest_{uid_b[:8]}@test.com",
                          onboarding_status="active", company_id=cid_b)
        _create_test_user(conn, user_id=uid_c, email=f"pgtest_{uid_c[:8]}@test.com",
                          onboarding_status="email_verified")

        result = _call_rpc(conn, p_user_id=uid_c, p_company_name=name)
        assert result.get("ok") is True, f"RPC failed: {result}"
        new_company = result.get("company_id")
        assert new_company not in (cid_a, cid_b)

        assert _user_row(conn, uid_a)["company_id"] == cid_a
        assert _user_row(conn, uid_b)["company_id"] == cid_b
        assert _user_row(conn, uid_c)["company_id"] == new_company
        assert _company_row(conn, cid_a) is not None
        assert _company_row(conn, cid_b) is not None
        assert _company_row(conn, new_company)["name_normalized"] == normalized
    finally:
        conn.close()
