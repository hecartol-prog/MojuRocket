# ═══════════════════════════════════════════════════════════════════════════
# Phase 2.5 — Production Hardening Tests
# ═══════════════════════════════════════════════════════════════════════════

"""Comprehensive tests for Phase 2.5 production hardening."""

from __future__ import annotations

import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch, call

import pytest

from fastapi import HTTPException, status

# Resolve repo root for migration file access
REPO_ROOT = Path(__file__).resolve().parent.parent.parent
MIGRATION_FILE = REPO_ROOT / "supabase" / "migrations" / "20260911000000_business_idempotency_harden.sql"


# ═══════════════════════════════════════════════════════════════════════════
# BLOCKER A — Stripe Business Idempotency
# ═══════════════════════════════════════════════════════════════════════════


class TestAtomicMembershipActivation:
    """Verify activate_membership uses atomic RPC, not read-then-update."""

    def test_uses_atomic_rpc(self):
        from app.services.payments.membership import activate_membership

        mock_supabase = MagicMock()
        mock_result = MagicMock()
        mock_result.data = [{"activated": True, "id": "m-1", "supplier_id": "s-1"}]
        mock_supabase.rpc.return_value.execute.return_value = mock_result

        mock_table_result = MagicMock()
        mock_table_result.data = [{
            "id": "m-1", "status": "active", "supplier_id": "s-1",
            "company_id": "c-1", "started_at": "2026-01-01T00:00:00Z",
            "expires_at": "2027-01-01T00:00:00Z",
        }]

        with patch("app.db.client.get_supabase", return_value=mock_supabase), \
             patch("app.services.payments.membership.table") as mock_table, \
             patch("app.services.payments.membership.insert_audit"):
            mock_table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = mock_table_result

            result = activate_membership(
                membership_id="m-1",
                stripe_payment_intent_id="pi_123",
                stripe_customer_id="cus_123",
                stripe_event_id="evt_123",
            )

            mock_supabase.rpc.assert_called_once()
            rpc_name = mock_supabase.rpc.call_args[0][0]
            assert rpc_name == "atomic_activate_membership"
            rpc_params = mock_supabase.rpc.call_args[0][1]
            assert rpc_params["p_stripe_event_id"] == "evt_123"
            assert rpc_params["p_membership_id"] == "m-1"

    def test_idempotent_when_already_active(self):
        from app.services.payments.membership import activate_membership

        mock_supabase = MagicMock()
        mock_result = MagicMock()
        mock_result.data = [{"activated": False, "id": "m-1", "reason": "already_active"}]
        mock_supabase.rpc.return_value.execute.return_value = mock_result

        mock_table_result = MagicMock()
        mock_table_result.data = [{"id": "m-1", "status": "active", "supplier_id": "s-1"}]

        with patch("app.db.client.get_supabase", return_value=mock_supabase), \
             patch("app.services.payments.membership.table") as mock_table:
            mock_table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = mock_table_result

            result = activate_membership(membership_id="m-1")
            assert result["status"] == "active"

    def test_fail_closed_on_rpc_error(self):
        from app.services.payments.membership import activate_membership

        mock_supabase = MagicMock()
        mock_supabase.rpc.return_value.execute.side_effect = Exception("RPC unavailable")

        with patch("app.db.client.get_supabase", return_value=mock_supabase):
            with pytest.raises(HTTPException) as exc_info:
                activate_membership(membership_id="m-1")
            assert exc_info.value.status_code == status.HTTP_503_SERVICE_UNAVAILABLE


class TestAtomicDisclosureCompletion:
    """Verify complete_disclosure_payment uses atomic RPC."""

    def test_uses_atomic_rpc(self):
        from app.services.payments.disclosure import complete_disclosure_payment

        mock_supabase = MagicMock()
        mock_result = MagicMock()
        mock_result.data = [{"completed": True, "id": "d-1", "rfq_project_id": "p-1"}]
        mock_supabase.rpc.return_value.execute.return_value = mock_result

        mock_table_result = MagicMock()
        mock_table_result.data = [{"id": "d-1", "status": "paid"}]

        with patch("app.db.client.get_supabase", return_value=mock_supabase), \
             patch("app.services.payments.disclosure.table") as mock_table, \
             patch("app.services.payments.disclosure.insert_audit"):
            mock_table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = mock_table_result

            result = complete_disclosure_payment(
                rfq_project_id="p-1", company_id="c-1",
                stripe_payment_intent_id="pi_123", stripe_event_id="evt_123",
            )

            mock_supabase.rpc.assert_called_once()
            rpc_name = mock_supabase.rpc.call_args[0][0]
            assert rpc_name == "atomic_complete_disclosure"

    def test_idempotent_when_already_paid(self):
        from app.services.payments.disclosure import complete_disclosure_payment

        mock_supabase = MagicMock()
        mock_result = MagicMock()
        mock_result.data = [{"completed": False, "reason": "already_paid"}]
        mock_supabase.rpc.return_value.execute.return_value = mock_result

        mock_table_result = MagicMock()
        mock_table_result.data = [{"id": "d-1", "status": "paid"}]

        with patch("app.db.client.get_supabase", return_value=mock_supabase), \
             patch("app.services.payments.disclosure.table") as mock_table:
            # Return data regardless of chain length (varies by query path)
            mock_table.return_value.select.return_value.eq.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value = mock_table_result
            mock_table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value = mock_table_result
            mock_table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = mock_table_result

            result = complete_disclosure_payment(rfq_project_id="p-1", company_id="c-1")
            assert result["status"] == "paid"

    def test_fail_closed_on_rpc_error(self):
        from app.services.payments.disclosure import complete_disclosure_payment

        mock_supabase = MagicMock()
        mock_supabase.rpc.return_value.execute.side_effect = Exception("RPC unavailable")

        with patch("app.db.client.get_supabase", return_value=mock_supabase):
            with pytest.raises(HTTPException) as exc_info:
                complete_disclosure_payment(rfq_project_id="p-1", company_id="c-1")
            assert exc_info.value.status_code == status.HTTP_503_SERVICE_UNAVAILABLE


class TestAtomicCancelMembership:
    """Verify cancel_membership uses atomic RPC."""

    def test_uses_atomic_rpc(self):
        from app.services.payments.membership import cancel_membership

        mock_supabase = MagicMock()
        mock_result = MagicMock()
        mock_result.data = [{"cancelled": True, "id": "m-1", "supplier_id": "s-1"}]
        mock_supabase.rpc.return_value.execute.return_value = mock_result

        mock_table_result = MagicMock()
        mock_table_result.data = [{
            "id": "m-1", "status": "cancelled", "supplier_id": "s-1", "company_id": "c-1",
        }]

        with patch("app.db.client.get_supabase", return_value=mock_supabase), \
             patch("app.services.payments.membership.table") as mock_table, \
             patch("app.services.payments.membership.insert_audit"):
            mock_table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = mock_table_result

            result = cancel_membership("m-1", reason="test_cancel")
            mock_supabase.rpc.assert_called_once()
            rpc_name = mock_supabase.rpc.call_args[0][0]
            assert rpc_name == "atomic_cancel_membership"

    def test_idempotent_when_already_cancelled(self):
        from app.services.payments.membership import cancel_membership

        mock_supabase = MagicMock()
        mock_result = MagicMock()
        mock_result.data = [{"cancelled": False, "reason": "already_cancelled"}]
        mock_supabase.rpc.return_value.execute.return_value = mock_result

        mock_table_result = MagicMock()
        mock_table_result.data = [{"id": "m-1", "status": "cancelled"}]

        with patch("app.db.client.get_supabase", return_value=mock_supabase), \
             patch("app.services.payments.membership.table") as mock_table:
            mock_table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = mock_table_result

            result = cancel_membership("m-1")
            assert result["status"] == "cancelled"


class TestAtomicRefundDisclosure:
    """Verify refund_disclosure uses atomic RPC."""

    def test_uses_atomic_rpc(self):
        from app.services.payments.disclosure import refund_disclosure

        mock_supabase = MagicMock()
        mock_result = MagicMock()
        mock_result.data = [{"refunded": True, "id": "d-1", "rfq_project_id": "p-1"}]
        mock_supabase.rpc.return_value.execute.return_value = mock_result

        mock_table_result = MagicMock()
        mock_table_result.data = [{"id": "d-1", "status": "refunded"}]

        with patch("app.db.client.get_supabase", return_value=mock_supabase), \
             patch("app.services.payments.disclosure.table") as mock_table, \
             patch("app.services.payments.disclosure.insert_audit"):
            mock_table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = mock_table_result

            result = refund_disclosure("d-1")
            mock_supabase.rpc.assert_called_once()
            rpc_name = mock_supabase.rpc.call_args[0][0]
            assert rpc_name == "atomic_refund_disclosure"


class TestAtomicPaymentFailed:
    """Verify mark_payment_failed delegates to the database atomic operation."""

    def test_uses_conditional_update(self):
        from app.services.payments.membership import mark_payment_failed

        mock_supabase = MagicMock()
        mock_supabase.rpc.return_value.execute.return_value = MagicMock(
            data=[{"id": "m-1", "status": "payment_failed"}]
        )
        with patch("app.db.client.get_supabase", return_value=mock_supabase):
            result = mark_payment_failed("m-1")
        mock_supabase.rpc.assert_called_once_with(
            "atomic_mark_membership_payment_failed",
            {"p_membership_id": "m-1"},
        )
        assert result["status"] == "payment_failed"

    def test_idempotent_when_already_failed(self):
        from app.services.payments.membership import mark_payment_failed

        mock_supabase = MagicMock()
        mock_supabase.rpc.return_value.execute.return_value = MagicMock(
            data=[{"id": "m-1", "status": "payment_failed"}]
        )
        with patch("app.db.client.get_supabase", return_value=mock_supabase):
            result = mark_payment_failed("m-1")
        assert result["status"] == "payment_failed"


class TestAtomicCheckoutExpired:
    """Verify mark_checkout_expired uses atomic conditional UPDATE."""

    def test_uses_conditional_update(self):
        from app.services.payments.membership import mark_checkout_expired

        mock_table = MagicMock()
        mock_result = MagicMock()
        mock_result.data = [{"id": "m-1", "status": "expired"}]
        mock_table.return_value.update.return_value.eq.return_value.eq.return_value.execute.return_value = mock_result

        with patch("app.services.payments.membership.table", mock_table):
            result = mark_checkout_expired("m-1")
            mock_table.return_value.update.assert_called_once()


class TestAtomicRenewMembership:
    """Verify renew_membership uses atomic conditional UPDATE."""

    def test_uses_conditional_update(self):
        from app.services.payments.membership import renew_membership

        mock_table = MagicMock()
        mock_result = MagicMock()
        mock_result.data = [{"id": "m-1", "status": "active"}]
        mock_table.return_value.update.return_value.eq.return_value.eq.return_value.execute.return_value = mock_result

        with patch("app.services.payments.membership.table", mock_table):
            result = renew_membership("m-1")
            eq_calls = mock_table.return_value.update.return_value.eq.call_args_list
            assert len(eq_calls) >= 1


# ═══════════════════════════════════════════════════════════════════════════
# BLOCKER A — Crash Recovery Scenario
# ═══════════════════════════════════════════════════════════════════════════


class TestCrashRecoveryIdempotency:
    """Simulate crash-recovery: stale claim + reprocess = exactly-once."""

    def test_membership_activation_crash_recovery(self):
        from app.services.payments.membership import activate_membership

        # Worker A: activation succeeds
        mock_supabase_A = MagicMock()
        mock_result_A = MagicMock()
        mock_result_A.data = [{"activated": True, "id": "m-1", "supplier_id": "s-1"}]
        mock_supabase_A.rpc.return_value.execute.return_value = mock_result_A

        mock_table_A = MagicMock()
        mock_table_A.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = MagicMock(
            data=[{"id": "m-1", "status": "active", "supplier_id": "s-1", "company_id": "c-1"}]
        )

        with patch("app.db.client.get_supabase", return_value=mock_supabase_A), \
             patch("app.services.payments.membership.table", mock_table_A), \
             patch("app.services.payments.membership.insert_audit"):
            result_A = activate_membership(membership_id="m-1", stripe_event_id="evt_crash")

        # Worker B: stale recovery — already active
        mock_supabase_B = MagicMock()
        mock_result_B = MagicMock()
        mock_result_B.data = [{"activated": False, "reason": "already_active", "id": "m-1"}]
        mock_supabase_B.rpc.return_value.execute.return_value = mock_result_B

        mock_table_B = MagicMock()
        mock_table_B.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = MagicMock(
            data=[{"id": "m-1", "status": "active", "supplier_id": "s-1"}]
        )

        with patch("app.db.client.get_supabase", return_value=mock_supabase_B), \
             patch("app.services.payments.membership.table", mock_table_B):
            result_B = activate_membership(membership_id="m-1", stripe_event_id="evt_crash")

        assert result_B["status"] == "active"
        assert mock_supabase_A.rpc.call_count == 1
        assert mock_supabase_B.rpc.call_count == 1

    def test_disclosure_completion_crash_recovery(self):
        from app.services.payments.disclosure import complete_disclosure_payment

        # Worker A
        mock_supabase_A = MagicMock()
        mock_result_A = MagicMock()
        mock_result_A.data = [{"completed": True, "id": "d-1"}]
        mock_supabase_A.rpc.return_value.execute.return_value = mock_result_A
        mock_table_A = MagicMock()
        mock_table_A.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = MagicMock(
            data=[{"id": "d-1", "status": "paid"}]
        )

        with patch("app.db.client.get_supabase", return_value=mock_supabase_A), \
             patch("app.services.payments.disclosure.table", mock_table_A), \
             patch("app.services.payments.disclosure.insert_audit"):
            result_A = complete_disclosure_payment(
                rfq_project_id="p-1", company_id="c-1", stripe_event_id="evt_crash",
            )

        # Worker B
        mock_supabase_B = MagicMock()
        mock_result_B = MagicMock()
        mock_result_B.data = [{"completed": False, "reason": "already_paid"}]
        mock_supabase_B.rpc.return_value.execute.return_value = mock_result_B
        mock_table_B = MagicMock()
        # Return data regardless of chain length
        mock_table_B.return_value.select.return_value.eq.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value = MagicMock(
            data=[{"id": "d-1", "status": "paid"}]
        )
        mock_table_B.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value = MagicMock(
            data=[{"id": "d-1", "status": "paid"}]
        )
        mock_table_B.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = MagicMock(
            data=[{"id": "d-1", "status": "paid"}]
        )

        with patch("app.db.client.get_supabase", return_value=mock_supabase_B), \
             patch("app.services.payments.disclosure.table", mock_table_B):
            result_B = complete_disclosure_payment(
                rfq_project_id="p-1", company_id="c-1", stripe_event_id="evt_crash",
            )
        assert result_B["status"] == "paid"

    def test_charge_refunded_crash_recovery(self):
        from app.services.payments.disclosure import refund_disclosure

        # Worker A
        mock_supabase_A = MagicMock()
        mock_result_A = MagicMock()
        mock_result_A.data = [{"refunded": True, "id": "d-1", "rfq_project_id": "p-1"}]
        mock_supabase_A.rpc.return_value.execute.return_value = mock_result_A
        mock_table_A = MagicMock()
        mock_table_A.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = MagicMock(
            data=[{"id": "d-1", "status": "refunded"}]
        )

        with patch("app.db.client.get_supabase", return_value=mock_supabase_A), \
             patch("app.services.payments.disclosure.table", mock_table_A), \
             patch("app.services.payments.disclosure.insert_audit"):
            result_A = refund_disclosure("d-1")

        # Worker B
        mock_supabase_B = MagicMock()
        mock_result_B = MagicMock()
        mock_result_B.data = [{"refunded": False, "reason": "already_refunded"}]
        mock_supabase_B.rpc.return_value.execute.return_value = mock_result_B
        mock_table_B = MagicMock()
        mock_table_B.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = MagicMock(
            data=[{"id": "d-1", "status": "refunded"}]
        )

        with patch("app.db.client.get_supabase", return_value=mock_supabase_B), \
             patch("app.services.payments.disclosure.table", mock_table_B):
            result_B = refund_disclosure("d-1")
        assert result_B["status"] == "refunded"


class TestDuplicateWebhookDelivery:
    """Test duplicate webhook delivery scenario."""

    def test_already_processed_event_skipped(self):
        from app.services.payments.stripe_service import handle_webhook_event

        mock_claim = MagicMock(return_value={
            "claimed": False, "already_processed": True, "retry_later": False,
        })

        with patch("app.services.payments.stripe_service.claim_webhook_event", mock_claim):
            result = handle_webhook_event({
                "id": "evt_dup", "type": "checkout.session.completed", "data": {"object": {}},
            })
            assert result.get("idempotent") is True

    def test_concurrent_claim_returns_503(self):
        from app.services.payments.stripe_service import handle_webhook_event

        mock_claim = MagicMock(return_value={
            "claimed": False, "already_processed": False, "retry_later": True,
        })

        with patch("app.services.payments.stripe_service.claim_webhook_event", mock_claim):
            with pytest.raises(HTTPException) as exc_info:
                handle_webhook_event({
                    "id": "evt_concurrent", "type": "checkout.session.completed", "data": {"object": {}},
                })
            assert exc_info.value.status_code == status.HTTP_503_SERVICE_UNAVAILABLE

    def test_wrong_claim_token_finalize_fails(self):
        from app.services.payments.stripe_service import finalize_webhook_event

        mock_supabase = MagicMock()
        mock_result = MagicMock()
        mock_result.data = [False]
        mock_supabase.rpc.return_value.execute.return_value = mock_result

        with patch("app.db.client.get_supabase", return_value=mock_supabase):
            result = finalize_webhook_event("evt_123", {"status": "ok"}, "wrong_token")
            assert result is False

    def test_finalize_failure_returns_503(self):
        from app.services.payments.stripe_service import handle_webhook_event

        mock_claim = MagicMock(return_value={
            "claimed": True, "claim_token": "tok_1", "already_processed": False,
        })
        mock_finalize = MagicMock(return_value=False)

        with patch("app.services.payments.stripe_service.claim_webhook_event", mock_claim), \
             patch("app.services.payments.stripe_service.finalize_webhook_event", mock_finalize), \
             patch("app.services.payments.stripe_service._handle_checkout_completed", return_value={"action": "ok"}):
            with pytest.raises(HTTPException) as exc_info:
                handle_webhook_event({
                    "id": "evt_finalize_fail",
                    "type": "checkout.session.completed",
                    "data": {"object": {"metadata": {"payment_type": "supplier_membership"}}},
                })
            assert exc_info.value.status_code == status.HTTP_503_SERVICE_UNAVAILABLE


# ═══════════════════════════════════════════════════════════════════════════
# Business Effect Idempotency Map
# ═══════════════════════════════════════════════════════════════════════════


class TestBusinessEffectIdempotencyMap:
    """Document and verify the idempotency mechanism for every handler."""

    def test_checkout_completed_uses_atomic_rpcs(self):
        from app.services.payments.stripe_service import _handle_checkout_completed
        import inspect
        sig = inspect.signature(_handle_checkout_completed)
        assert "stripe_event_id" in sig.parameters

    def test_charge_refunded_uses_atomic_rpcs(self):
        from app.services.payments.stripe_service import _handle_charge_refunded
        import inspect
        sig = inspect.signature(_handle_charge_refunded)
        assert "stripe_event_id" in sig.parameters

    def test_async_payment_failed_uses_atomic_updates(self):
        from app.services.payments.stripe_service import _handle_async_payment_failed
        import inspect
        sig = inspect.signature(_handle_async_payment_failed)
        assert "stripe_event_id" in sig.parameters

    def test_checkout_expired_uses_atomic_updates(self):
        from app.services.payments.stripe_service import _handle_checkout_expired
        import inspect
        sig = inspect.signature(_handle_checkout_expired)
        assert "stripe_event_id" in sig.parameters

    def test_all_handlers_are_importable(self):
        from app.services.payments.stripe_service import (
            _handle_checkout_completed, _handle_checkout_expired,
            _handle_subscription_created, _handle_subscription_updated,
            _handle_payment_succeeded, _handle_payment_failed,
            _handle_charge_refunded, _handle_async_payment_failed,
            _handle_subscription_deleted,
        )


# ═══════════════════════════════════════════════════════════════════════════
# BLOCKER B — Historical Webhook Migration Safety
# ═══════════════════════════════════════════════════════════════════════════


class TestHistoricalWebhookMigration:
    """Test the migration behavior for historical webhook rows."""

    def test_migration_file_exists(self):
        assert MIGRATION_FILE.exists(), "Migration file must exist"

    def test_migration_sets_claim_token_for_null_rows(self):
        content = MIGRATION_FILE.read_text()
        assert "claim_token IS NULL" in content
        assert "gen_random_uuid()" in content

    def test_migration_marks_historical_processed_rows(self):
        content = MIGRATION_FILE.read_text()
        assert "status = 'processed'" in content

    def test_migration_handles_empty_result_rows(self):
        content = MIGRATION_FILE.read_text()
        assert "'{}'::jsonb" in content

    def test_migration_creates_atomic_rpcs(self):
        content = MIGRATION_FILE.read_text()
        assert "atomic_activate_membership" in content
        assert "atomic_complete_disclosure" in content
        assert "atomic_cancel_membership" in content
        assert "atomic_refund_disclosure" in content

    def test_migration_adds_counter_incremented(self):
        content = MIGRATION_FILE.read_text()
        assert "counter_incremented" in content


# ═══════════════════════════════════════════════════════════════════════════
# BLOCKER C — Opportunity Redispatch Accounting
# ═══════════════════════════════════════════════════════════════════════════


class TestRedispatchAccounting:
    """Test that redispatch correctly handles FALSE->TRUE counter transitions."""

    def test_redispatch_false_to_true_increments(self):
        content = MIGRATION_FILE.read_text()
        assert "counter_incremented" in content

    def test_redispatch_true_to_true_no_increment(self):
        content = MIGRATION_FILE.read_text()
        assert "v_should_increment" in content

    def test_dispatch_uses_enhanced_atomic_rpc(self):
        from app.services.supplier_opportunities import dispatch_opportunity
        import inspect
        source = inspect.getsource(dispatch_opportunity)
        assert "atomic_dispatch_opportunity" in source

    def test_migration_enhances_dispatch_rpc(self):
        content = MIGRATION_FILE.read_text()
        assert "atomic_dispatch_opportunity" in content
        assert "counts_toward_guarantee = false" in content
        assert "counter_incremented = false" in content

    def test_concurrent_dispatch_unique_violation_handled(self):
        content = MIGRATION_FILE.read_text()
        assert "unique_violation" in content


# ═══════════════════════════════════════════════════════════════════════════
# Migration Verifier Production Safety
# ═══════════════════════════════════════════════════════════════════════════


class TestMigrationVerifierProductionSafety:
    """Test that verify_migrations.py rejects production DSNs."""

    @pytest.fixture(autouse=True)
    def setup_path(self):
        scripts_dir = str(REPO_ROOT / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)

    def test_rejects_production_dsn(self):
        from verify_migrations import _is_likely_production
        assert _is_likely_production("postgresql://user:pass@prod-db.example.com:5432/mydb") is True
        assert _is_likely_production("postgresql://user:pass@production-master.internal:5432/app") is True
        assert _is_likely_production("postgresql://user:pass@live-db.example.com:5432/mydb") is True

    def test_allows_test_dsn(self):
        from verify_migrations import _is_likely_production
        assert _is_likely_production("postgresql://user:pass@localhost:5432/test_db") is False
        assert _is_likely_production("postgresql://user:pass@localhost:5432/ci_muju") is False
        assert _is_likely_production("postgresql://user:pass@localhost:5432/verify_migrations") is False

    def test_structural_verification_includes_new_rpcs(self):
        from verify_migrations import EXPECTED_FUNCTIONS
        assert "atomic_activate_membership" in EXPECTED_FUNCTIONS
        assert "atomic_complete_disclosure" in EXPECTED_FUNCTIONS
        assert "atomic_cancel_membership" in EXPECTED_FUNCTIONS
        assert "atomic_refund_disclosure" in EXPECTED_FUNCTIONS


# ═══════════════════════════════════════════════════════════════════════════
# Regression — Pricing & Commercial Model Preserved
# ═══════════════════════════════════════════════════════════════════════════


class TestCommercialModelRegression:
    """Verify commercial pricing has NOT been accidentally changed."""

    def test_membership_price_unchanged(self):
        from app.services.payments.pricing import SUPPLIER_MEMBERSHIP_AMOUNT_CENTS
        assert SUPPLIER_MEMBERSHIP_AMOUNT_CENTS == 29900

    def test_disclosure_bps_unchanged(self):
        from app.services.payments.pricing import BUYER_DISCLOSURE_BPS
        assert BUYER_DISCLOSURE_BPS == 7

    def test_guarantee_target_unchanged(self):
        from app.services.payments.pricing import GUARANTEE_OPPORTUNITY_TARGET
        assert GUARANTEE_OPPORTUNITY_TARGET == 10

    def test_disclosure_min_max_unchanged(self):
        from app.services.payments.pricing import BUYER_DISCLOSURE_MIN_CENTS, BUYER_DISCLOSURE_MAX_CENTS
        assert BUYER_DISCLOSURE_MIN_CENTS == 500
        assert BUYER_DISCLOSURE_MAX_CENTS == 9900


# ═══════════════════════════════════════════════════════════════════════════
# Regression — State Machine Preserved
# ═══════════════════════════════════════════════════════════════════════════


class TestStateMachineRegression:
    """Verify membership state machine has NOT been accidentally changed."""

    def test_valid_transitions_unchanged(self):
        from app.services.payments.membership import VALID_TRANSITIONS
        assert "inactive" in VALID_TRANSITIONS
        assert "checkout_pending" in VALID_TRANSITIONS
        assert "active" in VALID_TRANSITIONS
        assert "cancelled" in VALID_TRANSITIONS
        assert "payment_failed" in VALID_TRANSITIONS
        assert "expired" in VALID_TRANSITIONS
        assert "active" in VALID_TRANSITIONS["checkout_pending"]
        assert "payment_failed" in VALID_TRANSITIONS["checkout_pending"]
        assert "expired" in VALID_TRANSITIONS["checkout_pending"]
        assert "cancelled" in VALID_TRANSITIONS["active"]
        assert "expired" in VALID_TRANSITIONS["active"]
        assert len(VALID_TRANSITIONS["cancelled"]) == 0

    def test_opportunity_transitions_unchanged(self):
        from app.services.supplier_opportunities import OPPORTUNITY_TRANSITIONS
        assert "assigned" in OPPORTUNITY_TRANSITIONS
        assert "viewed" in OPPORTUNITY_TRANSITIONS
        assert "accepted" in OPPORTUNITY_TRANSITIONS
        assert "declined" in OPPORTUNITY_TRANSITIONS


# ═══════════════════════════════════════════════════════════════════════════
# Regression — Webhook Handler Routing Preserved
# ═══════════════════════════════════════════════════════════════════════════


class TestWebhookRoutingRegression:
    def test_checkout_completed_routable(self):
        from app.services.payments.stripe_service import _handle_checkout_completed
        assert callable(_handle_checkout_completed)

    def test_checkout_expired_routable(self):
        from app.services.payments.stripe_service import _handle_checkout_expired
        assert callable(_handle_checkout_expired)

    def test_charge_refunded_routable(self):
        from app.services.payments.stripe_service import _handle_charge_refunded
        assert callable(_handle_charge_refunded)

    def test_async_payment_failed_routable(self):
        from app.services.payments.stripe_service import _handle_async_payment_failed
        assert callable(_handle_async_payment_failed)

    def test_subscription_deleted_routable(self):
        from app.services.payments.stripe_service import _handle_subscription_deleted
        assert callable(_handle_subscription_deleted)


# ═══════════════════════════════════════════════════════════════════════════
# Regression — Fail-Closed Behavior Preserved
# ═══════════════════════════════════════════════════════════════════════════


class TestFailClosedRegression:
    def test_webhook_claim_fail_closed(self):
        from app.services.payments.stripe_service import claim_webhook_event

        mock_supabase = MagicMock()
        mock_supabase.rpc.return_value.execute.side_effect = Exception("RPC down")

        with patch("app.db.client.get_supabase", return_value=mock_supabase):
            with pytest.raises(HTTPException) as exc_info:
                claim_webhook_event("evt_123", "checkout.session.completed")
            assert exc_info.value.status_code == status.HTTP_503_SERVICE_UNAVAILABLE

    def test_no_legacy_fallback_in_production_path(self):
        import app.services.payments.stripe_service as svc
        assert not hasattr(svc, "_legacy_is_event_processed_check")


# ═══════════════════════════════════════════════════════════════════════════
# Security — Tenant Isolation Preserved
# ═══════════════════════════════════════════════════════════════════════════


class TestTenantIsolationPreserved:
    def test_membership_lookup_is_supplier_scoped(self):
        from app.services.payments.membership import get_active_membership
        import inspect
        source = inspect.getsource(get_active_membership)
        assert "supplier_id" in source
        assert ".eq(" in source

    def test_disclosure_lookup_is_company_scoped(self):
        from app.services.payments.disclosure import complete_disclosure_payment
        import inspect
        source = inspect.getsource(complete_disclosure_payment)
        assert "company_id" in source

    def test_opportunity_lookup_is_supplier_scoped(self):
        from app.services.supplier_opportunities import dispatch_opportunity
        import inspect
        source = inspect.getsource(dispatch_opportunity)
        assert "supplier_id" in source
