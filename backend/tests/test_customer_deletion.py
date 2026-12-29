from __future__ import annotations

"""Tests for the safe customer deletion service (Option B: Anonymize + Revoke)."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.services.customer_deletion import (
    DeletionError,
    UserNotFoundError,
    ProtectedAccountError,
    AlreadyDeletedError,
    SelfDeleteError,
    _anonymized_email,
    delete_customer,
)


def _mock_target(**overrides):
    base = {
        "id": "user-abc-123",
        "email": "buyer@example.com",
        "full_name": "Test Buyer",
        "role": "buyer",
        "company_id": "company-1",
        "onboarding_status": "active",
        "deleted_at": None,
        "suspended_at": None,
    }
    base.update(overrides)
    return base


def _mock_settings():
    return SimpleNamespace(
        supabase_rest_url="https://example.supabase.co",
        supabase_service_role_key="service-role-key",
        supabase_jwt_secret="",
        next_public_supabase_anon_key="",
        app_env="production",
    )


class TestAnonymizedEmail:
    """Tests for the deterministic email generation."""

    def test_uses_full_user_id(self):
        result = _anonymized_email("12345678-1234-1234-1234-123456789012")
        assert result == "deleted_12345678-1234-1234-1234-123456789012@removed.com"

    def test_is_deterministic(self):
        a = _anonymized_email("aaa")
        b = _anonymized_email("aaa")
        assert a == b

    def test_different_users_differ(self):
        a = _anonymized_email("user-1")
        b = _anonymized_email("user-2")
        assert a != b

    def test_never_matches_real_email(self):
        result = _anonymized_email("test")
        assert "@removed.com" in result
        assert not result.startswith("test@")


class TestDeleteCustomerValidation:
    """Tests for input validation before any side effects."""

    @patch("app.services.customer_deletion.onboarding_migration_applied", return_value=False)
    def test_requires_migration(self, mock_migration):
        with pytest.raises(DeletionError, match="onboarding migration"):
            delete_customer(
                target_user_id="x",
                admin_user_id="admin",
                confirm_email="x",
            )

    @patch("app.services.customer_deletion.onboarding_migration_applied", return_value=True)
    @patch("app.services.customer_deletion.table")
    def test_user_not_found(self, mock_table, mock_migration):
        mock_table.return_value.select.return_value.eq.return_value.execute.return_value.data = []
        with pytest.raises(UserNotFoundError):
            delete_customer(
                target_user_id="nonexistent",
                admin_user_id="admin",
                confirm_email="x",
            )

    @patch("app.services.customer_deletion.onboarding_migration_applied", return_value=True)
    @patch("app.services.customer_deletion.table")
    def test_cannot_delete_staff(self, mock_table, mock_migration):
        mock_table.return_value.select.return_value.eq.return_value.execute.return_value.data = [
            _mock_target(role="muju_admin"),
        ]
        with pytest.raises(ProtectedAccountError):
            delete_customer(
                target_user_id="admin-id",
                admin_user_id="other-admin",
                confirm_email="admin@test.com",
            )

    @patch("app.services.customer_deletion.onboarding_migration_applied", return_value=True)
    @patch("app.services.customer_deletion.table")
    def test_cannot_delete_operator(self, mock_table, mock_migration):
        mock_table.return_value.select.return_value.eq.return_value.execute.return_value.data = [
            _mock_target(role="muju_operator"),
        ]
        with pytest.raises(ProtectedAccountError):
            delete_customer(
                target_user_id="op-id",
                admin_user_id="admin",
                confirm_email="op@test.com",
            )

    @patch("app.services.customer_deletion.onboarding_migration_applied", return_value=True)
    @patch("app.services.customer_deletion.table")
    def test_already_deleted(self, mock_table, mock_migration):
        mock_table.return_value.select.return_value.eq.return_value.execute.return_value.data = [
            _mock_target(deleted_at="2026-08-29T00:00:00Z"),
        ]
        with pytest.raises(AlreadyDeletedError):
            delete_customer(
                target_user_id="already-gone",
                admin_user_id="admin",
                confirm_email="x",
            )

    @patch("app.services.customer_deletion.onboarding_migration_applied", return_value=True)
    @patch("app.services.customer_deletion.table")
    def test_self_delete_blocked(self, mock_table, mock_migration):
        mock_table.return_value.select.return_value.eq.return_value.execute.return_value.data = [
            _mock_target(id="admin-id"),
        ]
        with pytest.raises(SelfDeleteError, match="own account"):
            delete_customer(
                target_user_id="admin-id",
                admin_user_id="admin-id",
                confirm_email="admin@test.com",
            )

    @patch("app.services.customer_deletion.onboarding_migration_applied", return_value=True)
    @patch("app.services.customer_deletion.table")
    def test_email_mismatch(self, mock_table, mock_migration):
        mock_table.return_value.select.return_value.eq.return_value.execute.return_value.data = [
            _mock_target(email="real@example.com"),
        ]
        with pytest.raises(DeletionError, match="Confirmation email"):
            delete_customer(
                target_user_id="user-1",
                admin_user_id="admin",
                confirm_email="wrong@example.com",
            )

    @patch("app.services.customer_deletion.onboarding_migration_applied", return_value=True)
    @patch("app.services.customer_deletion.table")
    def test_email_mismatch_case_insensitive(self, mock_table, mock_migration):
        mock_table.return_value.select.return_value.eq.return_value.execute.return_value.data = [
            _mock_target(email="Real@Example.COM"),
        ]
        # Should succeed (case-insensitive match)
        with pytest.raises(DeletionError, match="Confirmation email"):
            delete_customer(
                target_user_id="user-1",
                admin_user_id="admin",
                confirm_email="not-real@example.com",
            )


    @patch("app.services.customer_deletion.onboarding_migration_applied", return_value=True)
    @patch("app.services.customer_deletion.table")
    def test_email_match_case_insensitive_passes(self, mock_table, mock_migration):
        mock_table.return_value.select.return_value.eq.return_value.execute.return_value.data = [
            _mock_target(email="Real@Example.COM"),
        ]
        mock_update = MagicMock()
        mock_table.return_value.update.return_value.eq.return_value.execute = mock_update
        mock_count_result = MagicMock()
        mock_count_result.data = []
        mock_table.return_value.select.return_value.eq.return_value.neq.return_value.is_.return_value.execute.return_value = mock_count_result
        with (
            patch("app.services.customer_deletion._anonymize_auth_email", return_value=True),
            patch("app.services.customer_deletion._revoke_user_sessions", return_value=True),
            patch("app.services.customer_deletion.insert_audit"),
        ):
            # Should NOT raise
            result = delete_customer(
                target_user_id="user-1",
                admin_user_id="admin",
                confirm_email="real@example.com",
            )
        assert result["ok"] is True


class TestDeleteCustomerNoAuthDelete:
    """Verify admin.delete_user() is NEVER called."""

    @patch("app.services.customer_deletion.onboarding_migration_applied", return_value=True)
    @patch("app.services.customer_deletion.table")
    @patch("app.services.customer_deletion.get_supabase")
    def test_never_calls_admin_delete_user(self, mock_get_supabase, mock_table, mock_migration):
        target = _mock_target(id="user-1")
        mock_table.return_value.select.return_value.eq.return_value.execute.return_value.data = [target]

        mock_admin = MagicMock()
        mock_get_supabase.return_value.auth.admin = mock_admin

        with (
            # Do NOT patch _anonymize_auth_email — let it call through to
            # mock_admin.update_user_by_id so we can verify it was called.
            patch("app.services.customer_deletion._count_company_active_users", return_value=0),
            patch("app.services.customer_deletion._revoke_user_sessions", return_value=True),
            patch("app.services.customer_deletion.insert_audit"),
        ):
            delete_customer(
                target_user_id="user-1",
                admin_user_id="admin",
                confirm_email="buyer@example.com",
            )

        # admin.delete_user should NEVER be called
        mock_admin.delete_user.assert_not_called()

        # But update_user_by_id SHOULD be called (for email anonymization)
        mock_admin.update_user_by_id.assert_called_once()
        call_kwargs = mock_admin.update_user_by_id.call_args
        assert call_kwargs.kwargs["uid"] == "user-1"


class TestSharedCompanyProtection:
    """Verify company is only deactivated when ALL users are deleted."""

    @patch("app.services.customer_deletion.onboarding_migration_applied", return_value=True)
    @patch("app.services.customer_deletion.table")
    @patch("app.services.customer_deletion.get_supabase")
    def test_company_deactivated_when_no_active_users(self, mock_get_supabase, mock_table, mock_migration):
        target = _mock_target(id="user-1", company_id="co-1")
        mock_table.return_value.select.return_value.eq.return_value.execute.return_value.data = [target]

        mock_admin = MagicMock()
        mock_get_supabase.return_value.auth.admin = mock_admin

        with (
            patch("app.services.customer_deletion._anonymize_auth_email", return_value=True),
            patch("app.services.customer_deletion._revoke_user_sessions", return_value=True),
            patch("app.services.customer_deletion._count_company_active_users", return_value=0),
            patch("app.services.customer_deletion.insert_audit"),
        ):
            result = delete_customer(
                target_user_id="user-1",
                admin_user_id="admin",
                confirm_email="buyer@example.com",
            )

        assert result["company_deactivated"] is True
        # Verify companies table was updated with is_active=False
        update_calls = [
            c for c in mock_table.return_value.update.call_args_list
            if len(c.args) > 0 and isinstance(c.args[0], dict) and c.args[0].get("is_active") is False
        ]
        assert len(update_calls) > 0

    @patch("app.services.customer_deletion.onboarding_migration_applied", return_value=True)
    @patch("app.services.customer_deletion.table")
    @patch("app.services.customer_deletion.get_supabase")
    def test_company_kept_active_when_other_users_exist(self, mock_get_supabase, mock_table, mock_migration):
        target = _mock_target(id="user-1", company_id="co-shared")
        mock_table.return_value.select.return_value.eq.return_value.execute.return_value.data = [target]

        mock_admin = MagicMock()
        mock_get_supabase.return_value.auth.admin = mock_admin

        with (
            patch("app.services.customer_deletion._anonymize_auth_email", return_value=True),
            patch("app.services.customer_deletion._revoke_user_sessions", return_value=True),
            # 2 other active users in the company — count returns 2
            patch("app.services.customer_deletion._count_company_active_users", return_value=2),
            patch("app.services.customer_deletion.insert_audit"),
        ):
            result = delete_customer(
                target_user_id="user-1",
                admin_user_id="admin",
                confirm_email="buyer@example.com",
            )

        assert result["company_deactivated"] is False
        # companies.update should NOT have been called with is_active=False for this company
        for call in mock_table.return_value.update.call_args_list:
            if len(call.args) > 0 and isinstance(call.args[0], dict):
                if call.args[0].get("is_active") is False:
                    assert False, "Company should NOT have been deactivated"
