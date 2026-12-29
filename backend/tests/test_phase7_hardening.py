"""Part 7 — Security & Integrity Hardening Tests.

Covers all P0/P1/P2 fixes implemented in Phase 7.
"""
from __future__ import annotations

import pytest
from unittest.mock import patch, MagicMock

# Import modules at test time to avoid mock path resolution issues
from app.services import admin_extended
from app.core import auth as auth_module
from app.api import admin_extended_routes, routes
from app.db import client as db_client
from app.services import customer_deletion
from app import main as main_module


# ═══════════════════════════════════════════════════════════════════════════
# P0: Admin Role Escalation Protection
# ═══════════════════════════════════════════════════════════════════════════

class TestRoleEscalationProtection:
    """P0 FIX: Only muju_admin can assign the muju_admin role."""

    def test_operator_cannot_promote_to_admin(self):
        """An operator (actor_is_admin=False) cannot set any user's role to muju_admin."""
        with patch.object(admin_extended, "table") as mock_table:
            mock_table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = MagicMock(
                data=[{"id": "user-1", "role": "buyer"}]
            )
            result = admin_extended.update_staff_role("user-1", "muju_admin", actor_id="operator-1", actor_is_admin=False)
            assert "error" in result
            assert "admin role" in result["error"].lower()

    def test_admin_can_promote_to_admin(self):
        """An admin (actor_is_admin=True) can set a user's role to muju_admin."""
        with patch.object(admin_extended, "table") as mock_table:
            mock_table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = MagicMock(
                data=[{"id": "user-1", "role": "muju_operator"}]
            )
            mock_table.return_value.update.return_value.eq.return_value.execute.return_value = MagicMock(data=[{"id": "user-1"}])
            result = admin_extended.update_staff_role("user-1", "muju_admin", actor_id="admin-1", actor_is_admin=True)
            assert result.get("status") == "updated"
            assert result["new_role"] == "muju_admin"

    def test_operator_can_assign_operator_role(self):
        """An operator can assign the muju_operator role (not escalation)."""
        with patch.object(admin_extended, "table") as mock_table:
            mock_table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = MagicMock(
                data=[{"id": "user-1", "role": "buyer"}]
            )
            mock_table.return_value.update.return_value.eq.return_value.execute.return_value = MagicMock(data=[{"id": "user-1"}])
            result = admin_extended.update_staff_role("user-1", "muju_operator", actor_id="operator-1", actor_is_admin=False)
            assert result.get("status") == "updated"

    def test_operator_can_assign_buyer_role(self):
        """An operator can demote to buyer (not escalation)."""
        with patch.object(admin_extended, "table") as mock_table:
            mock_table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = MagicMock(
                data=[{"id": "user-1", "role": "muju_operator"}]
            )
            mock_table.return_value.update.return_value.eq.return_value.execute.return_value = MagicMock(data=[{"id": "user-1"}])
            result = admin_extended.update_staff_role("user-1", "buyer", actor_id="operator-1", actor_is_admin=False)
            assert result.get("status") == "updated"


# ═══════════════════════════════════════════════════════════════════════════
# P0: Auto-Provisioning Error Surfacing
# ═══════════════════════════════════════════════════════════════════════════

class TestAutoProvisioning:
    """P0 FIX: Auto-provisioning surfaces unexpected errors."""

    def test_duplicate_key_does_not_raise(self):
        """Duplicate key errors (race condition) are handled gracefully."""
        with patch.object(auth_module, "table") as mock_table:
            exc = Exception("duplicate key value violates unique constraint 23505")
            mock_table.return_value.insert.return_value.execute.side_effect = exc
            mock_table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = MagicMock(
                data=[{"id": "user-1", "email": "test@example.com", "role": "buyer"}]
            )
            result = auth_module._provision_user_row("user-1", "test@example.com", "Test")
            assert result is not None

    def test_unexpected_error_is_raised(self):
        """Unexpected provisioning errors are surfaced (not swallowed)."""
        with patch.object(auth_module, "table") as mock_table:
            exc = Exception("Connection refused: database unavailable")
            mock_table.return_value.insert.return_value.execute.side_effect = exc
            with pytest.raises(Exception, match="Connection refused"):
                auth_module._provision_user_row("user-1", "test@example.com", "Test")


# ═══════════════════════════════════════════════════════════════════════════
# P1: CustomerPatchIn Validation
# ═══════════════════════════════════════════════════════════════════════════

class TestCustomerPatchInValidation:
    """P1 FIX: Input length validation and missing fields on CustomerPatchIn."""

    def test_full_name_max_length(self):
        body = admin_extended_routes.CustomerPatchIn(full_name="A" * 200)
        assert len(body.full_name) == 200

    def test_full_name_exceeds_max_length(self):
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            admin_extended_routes.CustomerPatchIn(full_name="A" * 201)

    def test_industry_max_length(self):
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            admin_extended_routes.CustomerPatchIn(industry="A" * 101)

    def test_website_max_length(self):
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            admin_extended_routes.CustomerPatchIn(website="A" * 501)

    def test_suspension_reason_max_length(self):
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            admin_extended_routes.CustomerPatchIn(suspension_reason="A" * 501)

    def test_missing_fields_exist(self):
        """P1: New fields are present on CustomerPatchIn."""
        body = admin_extended_routes.CustomerPatchIn(
            contact_phone="+1-555-0100",
            whatsapp="+1-555-0101",
            city="Shenzhen",
            employee_count=500,
            job_title="Procurement Manager",
        )
        assert body.contact_phone == "+1-555-0100"
        assert body.whatsapp == "+1-555-0101"
        assert body.city == "Shenzhen"
        assert body.employee_count == 500
        assert body.job_title == "Procurement Manager"

    def test_employee_count_negative_rejected(self):
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            admin_extended_routes.CustomerPatchIn(employee_count=-1)

    def test_employee_count_too_large_rejected(self):
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            admin_extended_routes.CustomerPatchIn(employee_count=1000001)

    def test_contact_phone_max_length(self):
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            admin_extended_routes.CustomerPatchIn(contact_phone="A" * 51)

    def test_job_title_max_length(self):
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            admin_extended_routes.CustomerPatchIn(job_title="A" * 101)


# ═══════════════════════════════════════════════════════════════════════════
# P1: Admin Settings Key Allowlist
# ═══════════════════════════════════════════════════════════════════════════

class TestSettingsAllowlist:
    """P1 FIX: Only allowed setting keys can be updated."""

    def test_allowed_keys_exist(self):
        assert "ml_model_active" in admin_extended_routes.ALLOWED_SETTING_KEYS
        assert "ml_blend_alpha" in admin_extended_routes.ALLOWED_SETTING_KEYS
        assert "cost_engine_version" in admin_extended_routes.ALLOWED_SETTING_KEYS

    def test_unknown_key_rejected(self):
        assert "malicious_key" not in admin_extended_routes.ALLOWED_SETTING_KEYS
        assert "inject_sql" not in admin_extended_routes.ALLOWED_SETTING_KEYS

    def test_allowlist_is_frozenset(self):
        """Ensure the allowlist is immutable."""
        assert isinstance(admin_extended_routes.ALLOWED_SETTING_KEYS, frozenset)


# ═══════════════════════════════════════════════════════════════════════════
# P1: /me Endpoint Response Model
# ═══════════════════════════════════════════════════════════════════════════

class TestMeResponseModel:
    """P1 FIX: /me endpoint uses explicit response model, no __dict__ leakage."""

    def test_me_response_no_private_fields(self):
        schema = routes.MeResponse.model_json_schema()
        properties = schema.get("properties", {})
        for key in properties:
            assert not key.startswith("_"), f"Private field {key} leaked into MeResponse"

    def test_me_response_has_expected_fields(self):
        schema = routes.MeResponse.model_json_schema()
        properties = schema.get("properties", {})
        expected = {"id", "email", "full_name", "role", "company_id", "company_name",
                    "preferred_language", "communication_language", "country", "currency",
                    "timezone", "onboarding_status", "is_suspended", "is_staff",
                    "is_admin", "is_supplier", "is_active_buyer",
                    "needs_email_verification", "needs_profile_completion"}
        assert expected.issubset(set(properties.keys()))

    def test_me_response_builds_from_current_user(self):
        """Verify _me_response function works correctly."""
        from app.core.auth import CurrentUser
        user = CurrentUser(
            id="test-id", email="test@example.com", full_name="Test User",
            role="buyer", company_id="co-1", company_name="Test Co",
            preferred_language="en", communication_language="en",
            onboarding_status="active", is_suspended=False,
        )
        resp = routes._me_response(user)
        assert resp.id == "test-id"
        assert resp.email == "test@example.com"
        assert resp.role == "buyer"
        assert resp.is_active_buyer is True  # buyer + active + company_id


# ═══════════════════════════════════════════════════════════════════════════
# P1: Migration Cache TTL
# ═══════════════════════════════════════════════════════════════════════════

class TestMigrationCacheTTL:
    """P1 FIX: Migration cache has TTL to prevent stale state."""

    def test_ttl_constant_defined(self):
        assert db_client._MIGRATION_CACHE_TTL > 0
        assert db_client._MIGRATION_CACHE_TTL <= 600  # Max 10 minutes

    def test_cache_time_variable_exists(self):
        assert isinstance(db_client._MIGRATION_CACHE_TIME, float)


# ═══════════════════════════════════════════════════════════════════════════
# P2: CORS Methods/Headers Restriction
# ═══════════════════════════════════════════════════════════════════════════

class TestCORSRestriction:
    """P2 FIX: CORS no longer uses wildcard methods/headers."""

    def test_cors_not_wildcard_in_source(self):
        """Verify the main.py source doesn't use wildcard methods/headers."""
        import inspect
        main_source = inspect.getsource(main_module)
        assert 'allow_methods=["*"]' not in main_source, "CORS methods should not be wildcard"
        assert 'allow_headers=["*"]' not in main_source, "CORS headers should not be wildcard"


# ═══════════════════════════════════════════════════════════════════════════
# P1: Audit required=True on Delete
# ═══════════════════════════════════════════════════════════════════════════

class TestAuditRequiredOnDelete:
    """P1 FIX: Destructive operations use required=True for audit logs."""

    def test_delete_customer_uses_required_audit(self):
        """Verify that the delete_customer function passes required=True."""
        import inspect
        source = inspect.getsource(customer_deletion.delete_customer)
        assert "required=True" in source, "delete_customer must pass required=True to insert_audit"
