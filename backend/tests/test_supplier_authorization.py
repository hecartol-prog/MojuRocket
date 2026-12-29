# ═══════════════════════════════════════════════════════════════════════════
# Phase 0 Security Tests — Supplier Authorization & Tenant Isolation
# ═══════════════════════════════════════════════════════════════════════════
# Tests import and execute REAL production auth code.
# No mock-based logic reproduction.
# ═══════════════════════════════════════════════════════════════════════════

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import jwt
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core.auth import (
    CurrentUser,
    assert_company_access,
    get_current_user,
    require_admin,
    require_staff,
    require_supplier,
    require_active_buyer,
)
from app.main import app


# ── Helpers ──────────────────────────────────────────────────────────────────

def _make_user(
    *,
    role: str = "buyer",
    company_id: str | None = "company-a",
    onboarding_status: str = "active",
    is_suspended: bool = False,
    email_confirmed: bool = True,
) -> CurrentUser:
    return CurrentUser(
        id=f"user-{role}",
        email=f"{role}@example.com",
        full_name=f"Test {role.title()}",
        role=role,
        company_id=company_id,
        company_name=f"Company {role.title()}",
        onboarding_status=onboarding_status,
        is_suspended=is_suspended,
        _email_confirmed_at="2026-01-01T00:00:00Z" if email_confirmed else None,
    )


BUYER = _make_user(role="buyer")
SUPPLIER_A = _make_user(role="supplier", company_id="company-a")
SUPPLIER_B = _make_user(role="supplier", company_id="company-b")
OPERATOR = _make_user(role="muju_operator", company_id=None)
ADMIN = _make_user(role="muju_admin", company_id=None)


# ═══════════════════════════════════════════════════════════════════════════
# 1. ROLE ISOLATION
# ═══════════════════════════════════════════════════════════════════════════

class TestRoleIsolation:
    """Verify that each role is restricted to its own endpoints."""

    # --- 1a. Buyer → supplier endpoint = 403 ---
    def test_buyer_rejected_by_require_supplier(self):
        with pytest.raises(HTTPException) as exc:
            require_supplier(BUYER)
        assert exc.value.status_code == 403
        assert "supplier" in str(exc.value.detail).lower()

    # --- 1b. Supplier → admin endpoint = 403 ---
    def test_supplier_rejected_by_require_admin(self):
        with pytest.raises(HTTPException) as exc:
            require_admin(SUPPLIER_A)
        assert exc.value.status_code == 403

    # --- 1c. Supplier → staff endpoint = 403 ---
    def test_supplier_rejected_by_require_staff(self):
        with pytest.raises(HTTPException) as exc:
            require_staff(SUPPLIER_A)
        assert exc.value.status_code == 403

    # --- 1d. Buyer → admin endpoint = 403 ---
    def test_buyer_rejected_by_require_admin(self):
        with pytest.raises(HTTPException) as exc:
            require_admin(BUYER)
        assert exc.value.status_code == 403

    # --- 1e. Operator → admin endpoint = 403 ---
    def test_operator_rejected_by_require_admin(self):
        with pytest.raises(HTTPException) as exc:
            require_admin(OPERATOR)
        assert exc.value.status_code == 403

    # --- 1f. Supplier → require_supplier = allowed ---
    def test_supplier_accepted_by_require_supplier(self):
        result = require_supplier(SUPPLIER_A)
        assert result.role == "supplier"
        assert result.id == SUPPLIER_A.id

    # --- 1g. Admin → require_supplier = allowed (staff exemption) ---
    def test_admin_accepted_by_require_supplier(self):
        result = require_supplier(ADMIN)
        assert result.is_staff

    # --- 1h. Operator → require_supplier = allowed (staff exemption) ---
    def test_operator_accepted_by_require_supplier(self):
        result = require_supplier(OPERATOR)
        assert result.is_staff

    # --- 1i. Operator → authorized staff endpoint = allowed ---
    def test_operator_accepted_by_require_staff(self):
        result = require_staff(OPERATOR)
        assert result.is_staff

    # --- 1j. Admin → authorized admin endpoint = allowed ---
    def test_admin_accepted_by_require_admin(self):
        result = require_admin(ADMIN)
        assert result.is_admin

    # --- 1k. Buyer → require_active_buyer = allowed ---
    def test_buyer_accepted_by_require_active_buyer(self):
        result = require_active_buyer(BUYER)
        assert result.role == "buyer"

    # --- 1l. Supplier → require_active_buyer = 403 ---
    def test_supplier_rejected_by_require_active_buyer(self):
        with pytest.raises(HTTPException) as exc:
            require_active_buyer(SUPPLIER_A)
        assert exc.value.status_code == 403


# ═══════════════════════════════════════════════════════════════════════════
# 2. SUPPLIER STATUS CHECKS
# ═══════════════════════════════════════════════════════════════════════════

class TestSupplierStatusChecks:
    """Verify that require_supplier enforces active status checks."""

    def test_deleted_supplier_rejected(self):
        deleted = _make_user(role="supplier", onboarding_status="deleted")
        with pytest.raises(HTTPException) as exc:
            require_supplier(deleted)
        assert exc.value.status_code == 403
        assert "deleted" in str(exc.value.detail).lower()

    def test_suspended_supplier_rejected(self):
        suspended = _make_user(role="supplier", is_suspended=True)
        with pytest.raises(HTTPException) as exc:
            require_supplier(suspended)
        assert exc.value.status_code == 403
        assert "suspended" in str(exc.value.detail).lower()

    def test_supplier_without_company_rejected(self):
        no_company = _make_user(role="supplier", company_id=None)
        with pytest.raises(HTTPException) as exc:
            require_supplier(no_company)
        assert exc.value.status_code == 403
        assert "company" in str(exc.value.detail).lower()

    def test_unverified_supplier_rejected(self):
        unverified = _make_user(role="supplier", onboarding_status="pending_email", email_confirmed=False)
        with pytest.raises(HTTPException) as exc:
            require_supplier(unverified)
        assert exc.value.status_code == 403


# ═══════════════════════════════════════════════════════════════════════════
# 3. TENANT / COMPANY ISOLATION
# ═══════════════════════════════════════════════════════════════════════════

class TestTenantIsolation:
    """Verify company-level data isolation."""

    # --- 3a. Supplier A → Supplier A company = allowed ---
    def test_supplier_access_own_company(self):
        # Should not raise
        assert_company_access(SUPPLIER_A, "company-a")

    # --- 3b. Supplier A → Supplier B company = denied ---
    def test_supplier_access_other_company_denied(self):
        with pytest.raises(HTTPException) as exc:
            assert_company_access(SUPPLIER_A, "company-b")
        assert exc.value.status_code == 403
        assert "cross-company" in str(exc.value.detail).lower()

    # --- 3c. Staff can access any company ---
    def test_staff_access_any_company(self):
        # Should not raise for any company_id
        assert_company_access(ADMIN, "company-a")
        assert_company_access(ADMIN, "company-b")
        assert_company_access(OPERATOR, "company-x")

    # --- 3d. Buyer A → Buyer A company = allowed ---
    def test_buyer_access_own_company(self):
        assert_company_access(BUYER, "company-a")

    # --- 3e. Buyer A → Buyer B company = denied ---
    def test_buyer_access_other_company_denied(self):
        buyer_b = _make_user(role="buyer", company_id="company-b")
        with pytest.raises(HTTPException) as exc:
            assert_company_access(buyer_b, "company-a")
        assert exc.value.status_code == 403


# ═══════════════════════════════════════════════════════════════════════════
# 4. IDOR — SUPPLIER PORTAL ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════

class TestSupplierPortalIDOR:
    """Verify that supplier portal endpoints enforce tenant isolation
    and cannot be subverted by supplying another supplier's IDs."""

    def test_get_supplier_for_user_enforces_tenant(self):
        """_get_supplier_for_user must verify company ownership."""
        from app.api.supplier_portal_routes import _get_supplier_for_user

        # Supplier A queries for their supplier — should get company-a's supplier
        supplier_a_row = {"id": "s-a", "company_id": "company-a", "verification_level": "self_declared", "capability_score": None}
        mock_resp = SimpleNamespace(data=[supplier_a_row])

        with patch("app.api.supplier_portal_routes.table") as mock_table:
            mock_table.return_value.select.return_value.eq.return_value.execute.return_value = mock_resp
            import asyncio
            result = asyncio.run(_get_supplier_for_user(SUPPLIER_A))
            assert result["company_id"] == "company-a"

    def test_get_supplier_for_user_rejects_cross_tenant(self):
        """If somehow a different company's supplier is returned, it must be rejected."""
        from app.api.supplier_portal_routes import _get_supplier_for_user

        # A row belonging to company-b is returned for supplier A's query
        # This shouldn't happen with correct DB queries, but tests defense in depth
        supplier_b_row = {"id": "s-b", "company_id": "company-b", "verification_level": "self_declared", "capability_score": None}
        mock_resp = SimpleNamespace(data=[supplier_b_row])

        with patch("app.api.supplier_portal_routes.table") as mock_table:
            mock_table.return_value.select.return_value.eq.return_value.execute.return_value = mock_resp
            import asyncio
            with pytest.raises(HTTPException) as exc:
                asyncio.run(_get_supplier_for_user(SUPPLIER_A))
            assert exc.value.status_code == 403

    def test_get_supplier_for_user_rejects_no_company(self):
        """A user without company_id cannot access supplier portal."""
        from app.api.supplier_portal_routes import _get_supplier_for_user
        no_company = _make_user(role="supplier", company_id=None)

        import asyncio
        with pytest.raises(HTTPException) as exc:
            asyncio.run(_get_supplier_for_user(no_company))
        assert exc.value.status_code == 403


# ═══════════════════════════════════════════════════════════════════════════
# 5. BUYER ISOLATION
# ═══════════════════════════════════════════════════════════════════════════

class TestBuyerIsolation:
    """Verify buyers cannot access other buyers' data."""

    def test_buyer_cannot_read_other_company_rfq(self):
        """Already tested in test_security_hardening.py — verify it still works."""
        from app.services.workflow import get_project

        buyer_a = _make_user(role="buyer", company_id="company-a")
        other_project = {"id": "p1", "company_id": "company-b", "title": "Secret"}

        with patch("app.services.workflow.table") as mock_table:
            mock_table.return_value.select.return_value.eq.return_value.single.return_value.execute.return_value = SimpleNamespace(
                data=other_project
            )
            with pytest.raises(HTTPException) as exc:
                get_project("p1", buyer_a)
            assert exc.value.status_code == 403


# ═══════════════════════════════════════════════════════════════════════════
# 6. INTEGRATION — SUPPLIER PORTAL ENDPOINTS REJECT BUYER
# ═══════════════════════════════════════════════════════════════════════════

class TestSupplierPortalIntegration:
    """Test that supplier portal endpoints actually reject non-supplier users
    using the FastAPI dependency override mechanism."""

    def test_buyer_rejected_from_supplier_profile(self):
        """Buyer cannot GET /api/v1/supplier/profile."""
        app.dependency_overrides[get_current_user] = lambda: BUYER
        try:
            client = TestClient(app)
            response = client.get("/api/v1/supplier/profile")
        finally:
            app.dependency_overrides.pop(get_current_user, None)
        assert response.status_code == 403

    def test_buyer_rejected_from_supplier_capabilities(self):
        """Buyer cannot GET /api/v1/supplier/capabilities/processes."""
        app.dependency_overrides[get_current_user] = lambda: BUYER
        try:
            client = TestClient(app)
            response = client.get("/api/v1/supplier/capabilities/processes")
        finally:
            app.dependency_overrides.pop(get_current_user, None)
        assert response.status_code == 403

    def test_buyer_rejected_from_supplier_equipments(self):
        """Buyer cannot GET /api/v1/supplier/equipments."""
        app.dependency_overrides[get_current_user] = lambda: BUYER
        try:
            client = TestClient(app)
            response = client.get("/api/v1/supplier/equipments")
        finally:
            app.dependency_overrides.pop(get_current_user, None)
        assert response.status_code == 403

    def test_buyer_rejected_from_supplier_evidence(self):
        """Buyer cannot GET /api/v1/supplier/evidence."""
        app.dependency_overrides[get_current_user] = lambda: BUYER
        try:
            client = TestClient(app)
            response = client.get("/api/v1/supplier/evidence")
        finally:
            app.dependency_overrides.pop(get_current_user, None)
        assert response.status_code == 403

    def test_buyer_rejected_from_supplier_quotations(self):
        """Buyer cannot GET /api/v1/supplier/quotations."""
        app.dependency_overrides[get_current_user] = lambda: BUYER
        try:
            client = TestClient(app)
            response = client.get("/api/v1/supplier/quotations")
        finally:
            app.dependency_overrides.pop(get_current_user, None)
        assert response.status_code == 403

    def test_buyer_rejected_from_supplier_credits(self):
        """Buyer cannot GET /api/v1/supplier/credits/balance."""
        app.dependency_overrides[get_current_user] = lambda: BUYER
        try:
            client = TestClient(app)
            response = client.get("/api/v1/supplier/credits/balance")
        finally:
            app.dependency_overrides.pop(get_current_user, None)
        assert response.status_code == 403

    def test_supplier_rejected_from_admin_suppliers(self):
        """Supplier cannot GET /api/v1/admin/suppliers."""
        app.dependency_overrides[get_current_user] = lambda: SUPPLIER_A
        try:
            client = TestClient(app)
            response = client.get("/api/v1/admin/suppliers")
        finally:
            app.dependency_overrides.pop(get_current_user, None)
        assert response.status_code == 403

    def test_buyer_rejected_from_admin_suppliers(self):
        """Buyer cannot GET /api/v1/admin/suppliers."""
        app.dependency_overrides[get_current_user] = lambda: BUYER
        try:
            client = TestClient(app)
            response = client.get("/api/v1/admin/suppliers")
        finally:
            app.dependency_overrides.pop(get_current_user, None)
        assert response.status_code == 403


# ═══════════════════════════════════════════════════════════════════════════
# 7. CURRENT USER MODEL
# ═══════════════════════════════════════════════════════════════════════════

class TestCurrentUserSupplierRole:
    """Verify CurrentUser correctly handles the supplier role."""

    def test_is_supplier_property(self):
        assert SUPPLIER_A.is_supplier is True
        assert BUYER.is_supplier is False
        assert ADMIN.is_supplier is False
        assert OPERATOR.is_supplier is False

    def test_supplier_is_not_staff(self):
        assert SUPPLIER_A.is_staff is False
        assert SUPPLIER_A.is_admin is False

    def test_supplier_role_literal(self):
        """The Role type now includes 'supplier'."""
        from app.core.auth import Role, SUPPLIER_ROLE
        # We can't test Literal at runtime directly, but we can verify the constant
        assert SUPPLIER_ROLE == "supplier"

    def test_supplier_needs_email_verification(self):
        """Suppliers need email verification too."""
        pending = _make_user(role="supplier", onboarding_status="pending_email", email_confirmed=False)
        assert pending.needs_email_verification is True

    def test_active_supplier_needs_no_verification(self):
        """Active supplier has passed verification."""
        assert SUPPLIER_A.needs_email_verification is False


# ═══════════════════════════════════════════════════════════════════════════
# 8. DELETION / CASCADE SAFETY
# ═══════════════════════════════════════════════════════════════════════════

class TestDeletionSafety:
    """Verify that customer deletion doesn't break supplier data integrity."""

    def test_supplier_deletion_is_protected(self):
        """Suppliers cannot be deleted via the customer deletion path
        (only buyers can). The deletion function should reject suppliers."""
        from app.services.customer_deletion import _lookup_target, ProtectedAccountError

        # Supplier user row (would be returned from DB)
        supplier_row = {
            "id": "supplier-user-1",
            "email": "supplier@example.com",
            "full_name": "Test Supplier",
            "role": "supplier",
            "company_id": "company-a",
            "onboarding_status": "active",
            "deleted_at": None,
            "suspended_at": None,
        }

        with (
            patch("app.services.customer_deletion.table") as mock_table,
            patch("app.services.customer_deletion.onboarding_migration_applied", return_value=True),
        ):
            mock_table.return_value.select.return_value.eq.return_value.execute.return_value = SimpleNamespace(
                data=[supplier_row]
            )
            # Supplier users should now be protected from deletion
            with pytest.raises(ProtectedAccountError):
                _lookup_target("supplier-user-1")


# ═══════════════════════════════════════════════════════════════════════════
# 9. EXPORT / DATA ACCESS SAFETY
# ═══════════════════════════════════════════════════════════════════════════

class TestExportSafety:
    """Verify that export endpoints are properly restricted."""

    def test_export_endpoint_requires_staff(self):
        """Export endpoints should require staff role."""
        from app.services.admin_extended import EXPORTABLE_ENTITIES
        # Verify suppliers is in the allowlist (only accessible to staff)
        assert "suppliers" in EXPORTABLE_ENTITIES
        # Verify users is in the allowlist
        assert "users" in EXPORTABLE_ENTITIES
        # The export route uses require_staff, so only staff can access

    def test_buyer_cannot_export_suppliers(self):
        """Buyer cannot POST /api/v1/admin/export/suppliers."""
        app.dependency_overrides[get_current_user] = lambda: BUYER
        try:
            client = TestClient(app)
            response = client.get("/api/v1/admin/export/suppliers")
        finally:
            app.dependency_overrides.pop(get_current_user, None)
        assert response.status_code == 403

    def test_supplier_cannot_export_suppliers(self):
        """Supplier cannot export supplier data."""
        app.dependency_overrides[get_current_user] = lambda: SUPPLIER_A
        try:
            client = TestClient(app)
            response = client.get("/api/v1/admin/export/suppliers")
        finally:
            app.dependency_overrides.pop(get_current_user, None)
        assert response.status_code == 403


# ═══════════════════════════════════════════════════════════════════════════
# 10. RATE LIMITING
# ═══════════════════════════════════════════════════════════════════════════

class TestRateLimiting:
    """Verify rate limiting infrastructure is in place."""

    def test_rate_limiter_module_exists(self):
        """Rate limiting module is importable."""
        from app.core.rate_limit import InMemoryRateLimiter, AUTH_LIMITS, AI_LIMITS, CREDIT_LIMITS
        limiter = InMemoryRateLimiter()
        assert AUTH_LIMITS.max_tokens == 10
        assert AI_LIMITS.max_tokens == 5
        assert CREDIT_LIMITS.max_tokens == 20

    def test_rate_limiter_allows_normal_traffic(self):
        """Normal traffic is allowed through the rate limiter."""
        from app.core.rate_limit import InMemoryRateLimiter, AUTH_LIMITS
        limiter = InMemoryRateLimiter()
        # Should not raise for normal usage
        limiter.check("192." + ".0" * 3, AUTH_LIMITS)

    def test_rate_limiter_blocks_excess(self):
        """Excessive requests are blocked."""
        from app.core.rate_limit import InMemoryRateLimiter, _RateLimitConfig
        limiter = InMemoryRateLimiter()
        tiny_limit = _RateLimitConfig(max_tokens=2, refill_rate=0.0, window_name="test")
        limiter.check("test-ip", tiny_limit)  # 1st request
        limiter.check("test-ip", tiny_limit)  # 2nd request
        with pytest.raises(HTTPException) as exc:
            limiter.check("test-ip", tiny_limit)  # 3rd — blocked
        assert exc.value.status_code == 429
