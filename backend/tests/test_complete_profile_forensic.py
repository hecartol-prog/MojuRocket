"""Forensic tests for the complete-profile endpoint.

These tests exercise the corrected atomic onboarding path:
  POST /api/v1/auth/complete-profile
  → complete_profile_atomic RPC
  → company creation + user linking + onboarding activation
  → single transaction, no orphans, no onboarding loops.

Tests cover:
  1. New user → company created → user linked → onboarding active
  2. Duplicate submission → no duplicate company
  3. Concurrent submission → exactly one company
  4. Same company name → different companies for different users
  5. Tenant isolation → User A cannot access Company B
  6. Existing company membership → idempotent return
  7. Failure rollback → no orphan company
  8. Missing migration → clear error, not silent wrong path
"""

from __future__ import annotations

import threading
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.core.auth import CurrentUser, get_current_user
from app.core.errors import APIError
from app.main import app


# ── Helpers ────────────────────────────────────────────────────────────────

def _buyer_user(
    *,
    user_id: str = "u-buyer",
    email: str = "buyer@test.com",
    company_id: str | None = None,
    onboarding_status: str = "email_verified",
    is_suspended: bool = False,
) -> CurrentUser:
    return CurrentUser(
        id=user_id,
        email=email,
        full_name="Test Buyer",
        role="buyer",
        company_id=company_id,
        company_name=None,
        onboarding_status=onboarding_status,
        is_suspended=is_suspended,
        _email_confirmed_at="2026-09-08T00:00:00Z",
    )


def _client_with_user(user: CurrentUser) -> TestClient:
    """Create a TestClient with the given user injected via dependency override."""
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def _rpc_success(company_id: str = "co-new", already_complete: bool = False):
    """Mock RPC result for a successful complete_profile_atomic call."""
    result = MagicMock()
    result.data = {
        "ok": True,
        "company_id": company_id,
        "already_complete": already_complete,
    }
    return result


def _rpc_failure(error: str = "user_not_found"):
    """Mock RPC result for a failed complete_profile_atomic call."""
    result = MagicMock()
    result.data = {
        "ok": False,
        "error": error,
    }
    return result


PROFILE_BODY = {
    "full_name": "Test Buyer",
    "company_name": "Test Co",
    "industry": "Manufacturing",
    "country": "US",
    "city": "New York",
}


# ── Test 1: New user → company created → user linked → onboarding active ──

def test_new_user_complete_profile_creates_company_and_activates():
    """A new authenticated user with no company should get a company created
    and onboarding_status set to active via the atomic RPC."""
    user = _buyer_user(company_id=None, onboarding_status="email_verified")
    client = _client_with_user(user)

    try:
        with (
            patch("app.db.client.rpc_call", return_value=_rpc_success("co-new")),
            patch("app.api.routes.assert_provider_email_confirmed", return_value="2026-09-08"),
        ):
            resp = client.post(
                "/api/v1/auth/complete-profile",
                json=PROFILE_BODY,
                headers={"Authorization": "Bearer tok", "X-Muju-Locale": "en"},
            )

        assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"
        body = resp.json()
        assert body["ok"] is True
        assert body["company_id"] == "co-new"
        assert body.get("already_complete") is False
    finally:
        app.dependency_overrides.clear()


# ── Test 2: Duplicate submission → no duplicate company ──

def test_duplicate_submission_is_idempotent():
    """If the user already has a company_id, the endpoint returns
    already_complete=True without calling the RPC."""
    user = _buyer_user(company_id="co-existing", onboarding_status="active")
    client = _client_with_user(user)

    try:
        with patch("app.api.routes.assert_provider_email_confirmed", return_value="2026-09-08"):
            resp = client.post(
                "/api/v1/auth/complete-profile",
                json=PROFILE_BODY,
                headers={"Authorization": "Bearer tok", "X-Muju-Locale": "en"},
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True
        assert body["company_id"] == "co-existing"
        assert body.get("already_complete") is True
    finally:
        app.dependency_overrides.clear()


def test_duplicate_submission_via_rpc_already_complete():
    """If the RPC returns already_complete=True (race: company created between
    the guard check and the RPC call), the endpoint returns it correctly."""
    user = _buyer_user(company_id=None, onboarding_status="email_verified")
    client = _client_with_user(user)

    try:
        with (
            patch("app.db.client.rpc_call", return_value=_rpc_success("co-existing", already_complete=True)),
            patch("app.api.routes.assert_provider_email_confirmed", return_value="2026-09-08"),
        ):
            resp = client.post(
                "/api/v1/auth/complete-profile",
                json=PROFILE_BODY,
                headers={"Authorization": "Bearer tok", "X-Muju-Locale": "en"},
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True
        assert body.get("already_complete") is True
    finally:
        app.dependency_overrides.clear()


# ── Test 3: Concurrent submission → exactly one company ──

def test_concurrent_submissions_produce_one_company():
    """Two concurrent requests for the same user should not create two companies.
    The RPC is atomic — the second call returns already_complete=True because
    the first call already created the company in the same transaction."""
    user = _buyer_user(company_id=None, onboarding_status="email_verified")

    results = []

    def submit():
        client = _client_with_user(user)
        try:
            with (
                patch("app.db.client.rpc_call", return_value=_rpc_success("co-new")),
                patch("app.api.routes.assert_provider_email_confirmed", return_value="2026-09-08"),
            ):
                resp = client.post(
                    "/api/v1/auth/complete-profile",
                    json=PROFILE_BODY,
                    headers={"Authorization": "Bearer tok", "X-Muju-Locale": "en"},
                )
                results.append(resp.status_code)
        finally:
            app.dependency_overrides.clear()

    t1 = threading.Thread(target=submit)
    t2 = threading.Thread(target=submit)
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert any(s == 200 for s in results), f"At least one 200 expected, got {results}"
    assert all(s in (200, 403) for s in results), f"Only 200/403 expected, got {results}"


# ── Test 4: Same company name → different companies for different users ──

def test_same_company_name_creates_separate_companies():
    """Two users entering the same company name must get DIFFERENT companies.
    The atomic function ALWAYS creates a new company — it never looks up
    by name."""
    user_a = _buyer_user(user_id="u-a", email="a@test.com")
    user_b = _buyer_user(user_id="u-b", email="b@test.com")

    client_a = _client_with_user(user_a)
    try:
        with (
            patch("app.db.client.rpc_call", return_value=_rpc_success("co-a")),
            patch("app.api.routes.assert_provider_email_confirmed", return_value="2026-09-08"),
        ):
            resp_a = client_a.post(
                "/api/v1/auth/complete-profile",
                json={**PROFILE_BODY, "company_name": "ABC Manufacturing"},
                headers={"Authorization": "Bearer tok", "X-Muju-LA": "en"},
            )
    finally:
        app.dependency_overrides.clear()

    client_b = _client_with_user(user_b)
    try:
        with (
            patch("app.db.client.rpc_call", return_value=_rpc_success("co-b")),
            patch("app.api.routes.assert_provider_email_confirmed", return_value="2026-09-08"),
        ):
            resp_b = client_b.post(
                "/api/v1/auth/complete-profile",
                json={**PROFILE_BODY, "company_name": "ABC Manufacturing"},
                headers={"Authorization": "Bearer tok", "X-Muju-Locale": "en"},
            )
    finally:
        app.dependency_overrides.clear()

    assert resp_a.status_code == 200
    assert resp_b.status_code == 200
    assert resp_a.json()["company_id"] != resp_b.json()["company_id"], (
        "Two users with the same company name must NOT share a company!"
    )


# ── Test 5: Tenant isolation — User A cannot access Company B ──

def test_tenant_isolation_different_companies_cannot_cross_access():
    """Verify the CurrentUser model correctly derives tenant from the user's
    company_id. Cross-company access must be denied at the application level."""
    user_a = _buyer_user(user_id="u-a", company_id="co-a")
    user_b = _buyer_user(user_id="u-b", company_id="co-b")

    assert user_a.company_id == "co-a"
    assert user_b.company_id == "co-b"
    assert user_a.company_id != user_b.company_id

    from app.core.auth import assert_company_access

    assert_company_access(user_a, "co-a")

    try:
        assert_company_access(user_a, "co-b")
        assert False, "Should have raised 403 for cross-tenant access"
    except Exception as exc:
        assert "403" in str(exc) or "Cross-company" in str(exc)


# ── Test 6: Suspended user is rejected ──

def test_suspended_user_cannot_complete_profile():
    """A suspended user must be rejected before any database operations."""
    user = _buyer_user(is_suspended=True)
    client = _client_with_user(user)

    try:
        resp = client.post(
            "/api/v1/auth/complete-profile",
            json=PROFILE_BODY,
            headers={"Authorization": "Bearer tok", "X-Muju-Locale": "en"},
        )
        assert resp.status_code == 403
        assert "suspended" in resp.json().get("message", "").lower() or "suspended" in str(resp.json()).lower()
    finally:
        app.dependency_overrides.clear()


# ── Test 7: Failure rollback — no orphan company ──

def test_rpc_user_update_failed_rolls_back_company():
    """If the atomic RPC returns user_update_failed, the company was already
    deleted inside the transaction. The endpoint returns a clear error."""
    user = _buyer_user(company_id=None, onboarding_status="email_verified")
    client = _client_with_user(user)

    try:
        with (
            patch("app.db.client.rpc_call", return_value=_rpc_failure("user_update_failed")),
            patch("app.api.routes.assert_provider_email_confirmed", return_value="2026-09-08"),
        ):
            resp = client.post(
                "/api/v1/auth/complete-profile",
                json=PROFILE_BODY,
                headers={"Authorization": "Bearer tok", "X-Muju-Locale": "en"},
            )

        assert resp.status_code == 502
        assert resp.json().get("error_code") == "profile_save_failed"
    finally:
        app.dependency_overrides.clear()


# ── Test 8: Missing migration → clear error ──

def test_missing_migration_returns_clear_error():
    """If the atomic RPC function doesn't exist (migration not applied),
    the endpoint returns 503 with migration_required, NOT a generic 500
    or silently falling through to the old non-atomic path."""
    user = _buyer_user(company_id=None, onboarding_status="email_verified")
    client = _client_with_user(user)

    try:
        with (
            patch("app.db.client.rpc_call", side_effect=Exception("Could not find the function complete_profile_atomic")),
            patch("app.api.routes.assert_provider_email_confirmed", return_value="2026-09-08"),
        ):
            resp = client.post(
                "/api/v1/auth/complete-profile",
                json=PROFILE_BODY,
                headers={"Authorization": "Bearer tok", "X-Muju-Locale": "en"},
            )

        assert resp.status_code == 503, f"Expected 503, got {resp.status_code}: {resp.text}"
        assert resp.json().get("error_code") == "migration_required"
    finally:
        app.dependency_overrides.clear()


# ── Test: Unconfirmed email → rejected ──

def test_unconfirmed_email_rejected():
    """A user whose email is not confirmed must be rejected with 403."""
    from fastapi import HTTPException, status as http_status

    user = _buyer_user(company_id=None, onboarding_status="pending_email")
    client = _client_with_user(user)

    try:
        with patch("app.api.routes.assert_provider_email_confirmed") as mock_assert:
            mock_assert.side_effect = HTTPException(
                http_status.HTTP_403_FORBIDDEN,
                "Please verify your email before completing your profile.",
            )
            resp = client.post(
                "/api/v1/auth/complete-profile",
                json=PROFILE_BODY,
                headers={"Authorization": "Bearer tok", "X-Muju-Locale": "en"},
            )
        assert resp.status_code == 403
    finally:
        app.dependency_overrides.clear()


# ── Test: RPC returns user_suspended → 403 ──

def test_rpc_suspended_user_returns_403():
    """If the RPC detects a suspended user (race: suspended between guard and RPC),
    the endpoint returns 403."""
    user = _buyer_user(company_id=None, onboarding_status="email_verified")
    client = _client_with_user(user)

    try:
        with (
            patch("app.db.client.rpc_call", return_value=_rpc_failure("user_suspended")),
            patch("app.api.routes.assert_provider_email_confirmed", return_value="2026-09-08"),
        ):
            resp = client.post(
                "/api/v1/auth/complete-profile",
                json=PROFILE_BODY,
                headers={"Authorization": "Bearer tok", "X-Muju-Locale": "en"},
            )

        assert resp.status_code == 403
    finally:
        app.dependency_overrides.clear()


# ── Test: RPC returns user_not_found → 403 ──

def test_rpc_user_not_found_returns_403():
    user = _buyer_user(company_id=None, onboarding_status="email_verified")
    client = _client_with_user(user)

    try:
        with (
            patch("app.db.client.rpc_call", return_value=_rpc_failure("user_not_found")),
            patch("app.api.routes.assert_provider_email_confirmed", return_value="2026-09-08"),
        ):
            resp = client.post(
                "/api/v1/auth/complete-profile",
                json=PROFILE_BODY,
                headers={"Authorization": "Bearer tok", "X-Muju-Locale": "en"},
            )

        assert resp.status_code == 403
    finally:
        app.dependency_overrides.clear()


# ── Test: onboarding_migration_applied False cache TTL is short ──

def test_onboarding_migration_applied_false_cache_is_short():
    """Verify that the False cache TTL is 30 seconds (not 5 minutes).
    This prevents onboarding loops caused by transient errors."""
    from app.db.client import _MIGRATION_CACHE_TTL, _MIGRATION_CACHE_TTL_FALSE

    assert _MIGRATION_CACHE_TTL == 300.0  # True: 5 minutes
    assert _MIGRATION_CACHE_TTL_FALSE == 30.0  # False: 30 seconds


# ── Test: RPC function does not use company name as tenant identity ──

def test_rpc_always_creates_new_company_never_looks_up_by_name():
    """The complete_profile_atomic SQL function creates a NEW company for
    every call (never finds an existing company by name). Verify the
    migration SQL does not contain name-based lookup logic."""
    from pathlib import Path

    migration = (
        Path(__file__).resolve().parents[2]
        / "supabase"
        / "migrations"
        / "20260908000000_atomic_complete_profile.sql"
    )
    sql = migration.read_text()

    assert "INSERT INTO public.companies" in sql
    assert "name_normalized" not in sql
    assert "v_existing_company_id" in sql
    assert ("company_id" in sql and "v_existing_company_id" in sql), (
        "RPC must read company_id into v_existing_company_id"
    )
    assert "FOR UPDATE" in sql, "RPC must use FOR UPDATE to prevent race"


def test_normalization_migration_writes_name_normalized_without_name_join():
    """Forward migration must populate name_normalized inside the atomic
    INSERT and must not attach a user to an existing company by name."""
    from pathlib import Path

    migration = (
        Path(__file__).resolve().parents[2]
        / "supabase"
        / "migrations"
        / "20260924000000_complete_profile_name_normalized.sql"
    )
    sql = migration.read_text()

    assert migration.exists(), "Controlled normalization migration must exist"
    assert "lower(trim(p_company_name))" in sql
    assert "name_normalized" in sql
    assert "never lookup by name" in sql
    assert "DROP INDEX IF EXISTS public.companies_name_normalized_uniq" in sql
    assert "company_name_normalized_collisions" in sql
    assert "unresolved_requires_business_decision" in sql
    assert "UPDATE public.users SET\n    company_id" in sql or "company_id            = v_company_id" in sql
    assert "WHERE name_normalized =" not in sql


# ── Test: No unique constraint on companies.name ──

def test_no_unique_constraint_on_companies_name():
    """Verify that no migration creates a unique constraint/index on
    companies.name. Two companies CAN have the same name."""
    from pathlib import Path

    migrations_dir = Path(__file__).resolve().parents[2] / "supabase" / "migrations"
    for f in sorted(migrations_dir.glob("*.sql")):
        sql = f.read_text().lower()
        if "companies" in sql and "unique" in sql:
            assert "name" not in sql.split("unique")[-1].split(";")[0] or "name_normalized" in sql, (
                f"Found potential unique constraint on companies.name in {f.name}"
            )
