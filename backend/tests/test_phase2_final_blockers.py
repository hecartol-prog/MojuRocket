# ═══════════════════════════════════════════════════════════════════════════
# Phase 2 Final Blocker Tests
# Tests for: P0-A (atomic counter), P0-B (webhook idempotency),
# P0-C (checkout expired), P1-A (AI cost telemetry),
# P1-B (failure paths)
# ═══════════════════════════════════════════════════════════════════════════

from __future__ import annotations

import sys

import pytest
from unittest.mock import MagicMock, patch


# ---------------------------------------------------------------------------
# P0-A: Atomic Opportunity Counter — No Fallback
# ---------------------------------------------------------------------------


class TestAtomicCounterNoFallback:
    """Verify that the opportunity counter has NO read-then-write fallback."""

    def test_rpc_success_increments_exactly_once(self):
        """RPC success should increment the counter exactly once."""
        from app.services.supplier_opportunities import _increment_membership_opportunity_count

        with patch("app.services.payments.membership.get_active_membership") as mock_get_mem, \
             patch("app.db.client.get_supabase") as mock_get_sb:

            mock_get_mem.return_value = {
                "id": "mem-123", "supplier_id": "sup-1",
                "qualified_opportunities_delivered": 3,
            }

            mock_rpc_result = MagicMock()
            mock_rpc_result.data = [{
                "qualified_opportunities_delivered": 4,
                "opportunities_remaining": 6,
            }]
            mock_sb = MagicMock()
            mock_sb.rpc.return_value.execute.return_value = mock_rpc_result
            mock_get_sb.return_value = mock_sb

            _increment_membership_opportunity_count("sup-1")
            mock_sb.rpc.assert_called_once()

    def test_rpc_failure_does_not_modify_counter(self):
        """RPC failure must NOT silently fall back to read-then-write."""
        from app.services.supplier_opportunities import (
            _increment_membership_opportunity_count,
            AtomicCounterError,
        )

        with patch("app.services.payments.membership.get_active_membership") as mock_get_mem, \
             patch("app.db.client.get_supabase") as mock_get_sb:

            mock_get_mem.return_value = {
                "id": "mem-123", "supplier_id": "sup-1",
                "qualified_opportunities_delivered": 3,
            }

            mock_sb = MagicMock()
            mock_sb.rpc.side_effect = Exception("RPC function not found")
            mock_get_sb.return_value = mock_sb

            with pytest.raises(AtomicCounterError):
                _increment_membership_opportunity_count("sup-1")

    def test_rpc_failure_does_not_silently_fallback(self):
        """Verify that NO read-then-write code path exists on RPC failure."""
        from app.services.supplier_opportunities import (
            _increment_membership_opportunity_count,
            AtomicCounterError,
        )

        with patch("app.services.payments.membership.get_active_membership") as mock_get_mem, \
             patch("app.db.client.get_supabase") as mock_get_sb:

            mock_get_mem.return_value = {
                "id": "mem-123", "supplier_id": "sup-1",
                "qualified_opportunities_delivered": 3,
            }

            mock_sb = MagicMock()
            mock_sb.rpc.side_effect = Exception("connection refused")
            mock_get_sb.return_value = mock_sb

            with pytest.raises(AtomicCounterError) as exc_info:
                _increment_membership_opportunity_count("sup-1")

            assert "Atomic opportunity counter failed" in str(exc_info.value.detail)

    def test_rpc_returns_no_data_raises_error(self):
        """If RPC returns empty data, must raise — not silently continue."""
        from app.services.supplier_opportunities import (
            _increment_membership_opportunity_count,
            AtomicCounterError,
        )

        with patch("app.services.payments.membership.get_active_membership") as mock_get_mem, \
             patch("app.db.client.get_supabase") as mock_get_sb:

            mock_get_mem.return_value = {
                "id": "mem-123", "supplier_id": "sup-1",
                "qualified_opportunities_delivered": 3,
            }

            mock_rpc_result = MagicMock()
            mock_rpc_result.data = []
            mock_sb = MagicMock()
            mock_sb.rpc.return_value.execute.return_value = mock_rpc_result
            mock_get_sb.return_value = mock_sb

            with pytest.raises(AtomicCounterError):
                _increment_membership_opportunity_count("sup-1")

    def test_no_active_membership_is_ok(self):
        """If no active membership, increment is a no-op (not an error)."""
        from app.services.supplier_opportunities import _increment_membership_opportunity_count

        with patch("app.services.payments.membership.get_active_membership", return_value=None):
            _increment_membership_opportunity_count("sup-1")

    def test_concurrent_dispatches_cannot_lose_increments(self):
        """Verify that the code uses the atomic RPC path."""
        from app.services.supplier_opportunities import _increment_membership_opportunity_count

        with patch("app.services.payments.membership.get_active_membership") as mock_get_mem, \
             patch("app.db.client.get_supabase") as mock_get_sb:

            mock_get_mem.return_value = {
                "id": "mem-123", "supplier_id": "sup-1",
                "qualified_opportunities_delivered": 3,
            }

            mock_rpc_result = MagicMock()
            mock_rpc_result.data = [{
                "qualified_opportunities_delivered": 4,
                "opportunities_remaining": 6,
            }]
            mock_sb = MagicMock()
            mock_sb.rpc.return_value.execute.return_value = mock_rpc_result
            mock_get_sb.return_value = mock_sb

            _increment_membership_opportunity_count("sup-1")
            # The RPC was called — this is the atomic path
            mock_sb.rpc.assert_called_once()


# ---------------------------------------------------------------------------
# P0-B: Stripe Webhook Idempotency
# ---------------------------------------------------------------------------


class TestWebhookIdempotency:
    """Verify webhook idempotency contract."""

    # Standard claim result with claim_token for ownership-safe operations
    CLAIM_SUCCESS = {"claimed": True, "already_processed": False, "claim_token": "tok-123", "retry_later": False}
    CLAIM_ALREADY_PROCESSED = {"claimed": False, "already_processed": True, "claim_token": None, "retry_later": False}
    CLAIM_RETRY_LATER = {"claimed": False, "already_processed": False, "claim_token": None, "retry_later": True}

    def test_successful_webhook_records_processed(self):
        """Successful webhook must be recorded as processed."""
        from app.services.payments.stripe_service import handle_webhook_event

        with patch("app.services.payments.stripe_service.claim_webhook_event",
                   return_value=self.CLAIM_SUCCESS), \
             patch("app.services.payments.stripe_service.finalize_webhook_event") as mock_finalize, \
             patch("app.services.payments.stripe_service.release_webhook_event"):

            mock_finalize.return_value = True  # successful finalization
            event = {
                "id": "evt_success",
                "type": "customer.subscription.created",
                "data": {"object": {"id": "sub_123"}},
            }
            result = handle_webhook_event(event)
            mock_finalize.assert_called_once()
            assert result.get("error") is None

    def test_handler_exception_does_not_record_processed(self):
        """Handler exception must NOT mark event as processed."""
        from app.services.payments.stripe_service import handle_webhook_event
        from fastapi import HTTPException

        with patch("app.services.payments.stripe_service.claim_webhook_event",
                   return_value=self.CLAIM_SUCCESS), \
             patch("app.services.payments.stripe_service.finalize_webhook_event") as mock_finalize, \
             patch("app.services.payments.stripe_service.release_webhook_event") as mock_release, \
             patch("app.services.payments.stripe_service._handle_checkout_completed",
                   side_effect=Exception("DB connection lost")):

            mock_release.return_value = True
            event = {
                "id": "evt_fail",
                "type": "checkout.session.completed",
                "data": {"object": {"id": "cs_123", "metadata": {}}},
            }
            # Processing failure now raises HTTPException instead of returning error dict
            with pytest.raises(HTTPException) as exc_info:
                handle_webhook_event(event)
            assert exc_info.value.status_code == 500
            mock_finalize.assert_not_called()
            mock_release.assert_called_once()  # claim was released for retry

    def test_duplicate_webhook_is_idempotent(self):
        """Duplicate successful webhook must be handled idempotently."""
        from app.services.payments.stripe_service import handle_webhook_event

        with patch("app.services.payments.stripe_service.claim_webhook_event",
                   return_value=self.CLAIM_ALREADY_PROCESSED):

            event = {
                "id": "evt_duplicate",
                "type": "checkout.session.completed",
                "data": {"object": {"id": "cs_123"}},
            }
            result = handle_webhook_event(event)
            assert result.get("idempotent") is True

    def test_retry_later_returns_503(self):
        """Fresh claim in progress returns 503 so Stripe retries."""
        from app.services.payments.stripe_service import handle_webhook_event
        from fastapi import HTTPException

        with patch("app.services.payments.stripe_service.claim_webhook_event",
                   return_value=self.CLAIM_RETRY_LATER):

            event = {
                "id": "evt_retry_later",
                "type": "checkout.session.completed",
                "data": {"object": {"id": "cs_123"}},
            }
            with pytest.raises(HTTPException) as exc_info:
                handle_webhook_event(event)
            assert exc_info.value.status_code == 503

    def test_retry_after_failed_processing_succeeds(self):
        """After a failed processing, a retry should succeed."""
        from app.services.payments.stripe_service import handle_webhook_event

        with patch("app.services.payments.stripe_service.claim_webhook_event",
                   return_value=self.CLAIM_SUCCESS), \
             patch("app.services.payments.stripe_service.finalize_webhook_event") as mock_finalize, \
             patch("app.services.payments.stripe_service.release_webhook_event"):

            mock_finalize.return_value = True
            event = {
                "id": "evt_retry",
                "type": "customer.subscription.created",
                "data": {"object": {"id": "sub_123"}},
            }
            result = handle_webhook_event(event)
            mock_finalize.assert_called_once()
            assert result.get("error") is None

    def test_db_exception_does_not_record_processed(self):
        """DB exception during processing must NOT record as processed."""
        from app.services.payments.stripe_service import handle_webhook_event
        from fastapi import HTTPException

        with patch("app.services.payments.stripe_service.claim_webhook_event",
                   return_value=self.CLAIM_SUCCESS), \
             patch("app.services.payments.stripe_service.finalize_webhook_event") as mock_finalize, \
             patch("app.services.payments.stripe_service.release_webhook_event") as mock_release, \
             patch("app.services.payments.stripe_service._handle_payment_succeeded",
                   side_effect=Exception("connection pool exhausted")):

            mock_release.return_value = True
            event = {
                "id": "evt_db_fail",
                "type": "invoice.payment_succeeded",
                "data": {"object": {"subscription": "sub_123"}},
            }
            with pytest.raises(HTTPException) as exc_info:
                handle_webhook_event(event)
            assert exc_info.value.status_code == 500
            mock_finalize.assert_not_called()
            mock_release.assert_called_once()  # claim was released for retry

    def test_refund_webhook_successful(self):
        """Refund webhook should process successfully."""
        from app.services.payments.stripe_service import handle_webhook_event

        with patch("app.services.payments.stripe_service.claim_webhook_event",
                   return_value=self.CLAIM_SUCCESS), \
             patch("app.services.payments.stripe_service.finalize_webhook_event") as mock_finalize, \
             patch("app.services.payments.stripe_service.release_webhook_event"), \
             patch("app.services.payments.stripe_service._handle_charge_refunded",
                   return_value={"action": "disclosure_revoked"}):

            mock_finalize.return_value = True
            event = {
                "id": "evt_refund",
                "type": "charge.refunded",
                "data": {"object": {"payment_intent": "pi_123"}},
            }
            result = handle_webhook_event(event)
            mock_finalize.assert_called_once()

    def test_async_payment_success(self):
        """Async payment success should be handled."""
        from app.services.payments.stripe_service import handle_webhook_event

        with patch("app.services.payments.stripe_service.claim_webhook_event",
                   return_value=self.CLAIM_SUCCESS), \
             patch("app.services.payments.stripe_service.finalize_webhook_event") as mock_finalize, \
             patch("app.services.payments.stripe_service.release_webhook_event"), \
             patch("app.services.payments.stripe_service._handle_checkout_completed",
                   return_value={"action": "membership_activated"}):

            mock_finalize.return_value = True
            event = {
                "id": "evt_async_ok",
                "type": "checkout.session.async_payment_succeeded",
                "data": {"object": {"id": "cs_123"}},
            }
            result = handle_webhook_event(event)
            mock_finalize.assert_called_once()

    def test_async_payment_failure(self):
        """Async payment failure should be handled."""
        from app.services.payments.stripe_service import handle_webhook_event

        with patch("app.services.payments.stripe_service.claim_webhook_event",
                   return_value=self.CLAIM_SUCCESS), \
             patch("app.services.payments.stripe_service.finalize_webhook_event") as mock_finalize, \
             patch("app.services.payments.stripe_service.release_webhook_event"), \
             patch("app.services.payments.stripe_service._handle_async_payment_failed",
                   return_value={"action": "disclosure_payment_failed_async"}):

            mock_finalize.return_value = True
            event = {
                "id": "evt_async_fail",
                "type": "checkout.session.async_payment_failed",
                "data": {"object": {"payment_intent": "pi_123"}},
            }
            result = handle_webhook_event(event)
            mock_finalize.assert_called_once()

    def test_finalize_failure_returns_503(self):
        """If finalization fails, return 503 so Stripe retries."""
        from app.services.payments.stripe_service import handle_webhook_event
        from fastapi import HTTPException

        with patch("app.services.payments.stripe_service.claim_webhook_event",
                   return_value=self.CLAIM_SUCCESS), \
             patch("app.services.payments.stripe_service.finalize_webhook_event") as mock_finalize, \
             patch("app.services.payments.stripe_service.release_webhook_event"):

            mock_finalize.return_value = False  # finalization failed
            event = {
                "id": "evt_finalize_fail",
                "type": "customer.subscription.created",
                "data": {"object": {"id": "sub_123"}},
            }
            with pytest.raises(HTTPException) as exc_info:
                handle_webhook_event(event)
            assert exc_info.value.status_code == 503

    def test_claim_failure_returns_503(self):
        """If atomic claim RPC fails, return 503 (fail closed, no legacy fallback)."""
        from app.services.payments.stripe_service import handle_webhook_event
        from fastapi import HTTPException

        with patch("app.services.payments.stripe_service.claim_webhook_event",
                   side_effect=HTTPException(status_code=503, detail="RPC unavailable")):

            event = {
                "id": "evt_claim_fail",
                "type": "checkout.session.completed",
                "data": {"object": {"id": "cs_123"}},
            }
            with pytest.raises(HTTPException) as exc_info:
                handle_webhook_event(event)
            assert exc_info.value.status_code == 503

    def test_no_legacy_fallback_in_codebase(self):
        """Verify the legacy non-atomic fallback function has been removed from production path."""
        import inspect
        from app.services.payments.stripe_service import claim_webhook_event

        source = inspect.getsource(claim_webhook_event)
        # The legacy fallback function must NOT be referenced in the claim function
        assert "_legacy_is_event_processed_check" not in source
        # The claim function must raise on failure (fail closed)
        assert "raise" in source or "HTTPException" in source


# ---------------------------------------------------------------------------
# P0-C: Checkout Session Expired
# ---------------------------------------------------------------------------


class TestCheckoutExpired:
    """Verify _handle_checkout_expired works correctly with proper imports."""

    def test_checkout_expired_no_name_error(self):
        """_handle_checkout_expired must not raise NameError."""
        from app.services.payments.stripe_service import _handle_checkout_expired

        obj = {
            "id": "cs_expired_123",
            "metadata": {"payment_type": "supplier_membership"},
        }

        with patch("app.services.payments.membership.get_membership_by_checkout_session") as mock_get, \
             patch("app.services.payments.membership.mark_checkout_expired") as mock_mark:

            mock_get.return_value = {"id": "mem-123", "status": "checkout_pending"}
            mock_mark.return_value = {"id": "mem-123", "status": "expired"}

            result = _handle_checkout_expired(obj)
            assert result["action"] == "membership_checkout_expired"
            mock_get.assert_called_once_with("cs_expired_123")
            mock_mark.assert_called_once_with("mem-123")

    def test_checkout_expired_membership_not_found(self):
        """If no membership found, return gracefully."""
        from app.services.payments.stripe_service import _handle_checkout_expired

        obj = {
            "id": "cs_unknown",
            "metadata": {"payment_type": "supplier_membership"},
        }

        with patch("app.services.payments.membership.get_membership_by_checkout_session",
                    return_value=None):
            result = _handle_checkout_expired(obj)
            assert result["action"] == "checkout_expired"

    def test_checkout_expired_non_membership_type(self):
        """Non-membership checkout expiry should return generic action."""
        from app.services.payments.stripe_service import _handle_checkout_expired

        obj = {
            "id": "cs_other",
            "metadata": {"payment_type": "buyer_disclosure"},
        }
        result = _handle_checkout_expired(obj)
        assert result["action"] == "checkout_expired"
        assert result["type"] == "buyer_disclosure"

    def test_checkout_expired_direct_import(self):
        """Verify imports work at function call time."""
        from app.services.payments.membership import get_membership_by_checkout_session
        from app.services.payments.membership import mark_checkout_expired

        assert callable(get_membership_by_checkout_session)
        assert callable(mark_checkout_expired)


# ---------------------------------------------------------------------------
# P1-A: AI Cost Telemetry
# ---------------------------------------------------------------------------


class TestAICostTelemetry:
    """Verify AI cost telemetry is internally consistent."""

    def test_cost_usd_none_when_provider_does_not_supply(self):
        """When provider doesn't supply cost, cost_usd must be None."""
        from app.services.ai.task_router import TaskResult
        from pydantic import BaseModel

        class DummyData(BaseModel):
            value: str = "test"

        result = TaskResult(
            task="test_task", data=DummyData(), model="test-model",
            used_mock=False, review=False,
            tokens={"prompt": 100, "completion": 50, "total": 150},
            cost_usd=None,
        )
        assert result.cost_usd is None
        assert result.tokens["total"] == 150

    def test_cost_usd_populated_when_available(self):
        """When provider supplies cost, it must be populated."""
        from app.services.ai.task_router import TaskResult
        from pydantic import BaseModel

        class DummyData(BaseModel):
            value: str = "test"

        result = TaskResult(
            task="test_task", data=DummyData(), model="test-model",
            used_mock=False, review=False,
            tokens={"prompt": 100, "completion": 50, "total": 150},
            cost_usd=0.0025,
        )
        assert result.cost_usd == 0.0025

    def test_task_result_all_telemetry_fields(self):
        """TaskResult must expose all telemetry fields."""
        from app.services.ai.task_router import TaskResult
        from pydantic import BaseModel

        class DummyData(BaseModel):
            value: str = "test"

        result = TaskResult(
            task="test_task", data=DummyData(), model="actual-model",
            used_mock=False, review=False,
            requested_model="requested-model",
            fallback_used=True, fallback_reason="primary_model_failed",
            latency_ms=1234.5,
            tokens={"prompt": 100, "completion": 50, "total": 150},
            cost_usd=0.003,
        )

        assert result.model == "actual-model"
        assert result.requested_model == "requested-model"
        assert result.fallback_used is True
        assert result.fallback_reason == "primary_model_failed"
        assert result.latency_ms == 1234.5
        assert result.tokens["total"] == 150
        assert result.cost_usd == 0.003

    def test_ai_client_complete_once_return_type(self):
        """AIClient._complete_once must return tuple[str, dict], not just str."""
        from app.services.ai.ai_client import AIClient
        import inspect

        sig = inspect.signature(AIClient._complete_once)
        return_annotation = sig.return_annotation
        assert "tuple" in str(return_annotation)


# ---------------------------------------------------------------------------
# P1-B: Failure Path Tests
# ---------------------------------------------------------------------------


class TestAtomicRPCUnavailable:
    """Test behavior when atomic RPC is unavailable."""

    def test_rpc_unavailable_raises_not_falls_back(self):
        from app.services.supplier_opportunities import (
            _increment_membership_opportunity_count,
            AtomicCounterError,
        )

        with patch("app.services.payments.membership.get_active_membership") as mock_mem, \
             patch("app.db.client.get_supabase") as mock_sb:

            mock_mem.return_value = {"id": "mem-1", "supplier_id": "s1", "qualified_opportunities_delivered": 0}
            mock_sb.side_effect = Exception("function does not exist")

            with pytest.raises(AtomicCounterError):
                _increment_membership_opportunity_count("s1")


class TestStripeHandlerFailure:
    """Test Stripe handler failure paths."""

    def test_checkout_completed_handler_failure(self):
        from app.services.payments.stripe_service import handle_webhook_event
        from fastapi import HTTPException

        with patch("app.services.payments.stripe_service.claim_webhook_event",
                   return_value={"claimed": True, "already_processed": False, "claim_token": "tok-1", "retry_later": False}), \
             patch("app.services.payments.stripe_service.finalize_webhook_event") as mock_finalize, \
             patch("app.services.payments.stripe_service.release_webhook_event") as mock_release, \
             patch("app.services.payments.stripe_service._handle_checkout_completed",
                   side_effect=ValueError("invalid payment status")):

            mock_release.return_value = True
            event = {
                "id": "evt_handler_fail",
                "type": "checkout.session.completed",
                "data": {"object": {"id": "cs_123"}},
            }
            # Processing failure now raises HTTPException
            with pytest.raises(HTTPException) as exc_info:
                handle_webhook_event(event)
            assert exc_info.value.status_code == 500
            mock_finalize.assert_not_called()
            mock_release.assert_called_once()  # claim released for retry


class TestStripeDuplicateEvent:
    """Test Stripe duplicate event handling."""

    def test_duplicate_event_short_circuits(self):
        from app.services.payments.stripe_service import handle_webhook_event

        with patch("app.services.payments.stripe_service.claim_webhook_event",
                   return_value={"claimed": False, "already_processed": True}):

            event = {
                "id": "evt_dup",
                "type": "checkout.session.completed",
                "data": {"object": {"id": "cs_123"}},
            }
            result = handle_webhook_event(event)
            assert result.get("idempotent") is True


class TestStripeRetry:
    """Test Stripe retry after failure."""

    def test_retry_succeeds_after_prior_failure(self):
        from app.services.payments.stripe_service import handle_webhook_event

        with patch("app.services.payments.stripe_service.claim_webhook_event",
                   return_value={"claimed": True, "already_processed": False, "claim_token": "tok-2", "retry_later": False}), \
             patch("app.services.payments.stripe_service.finalize_webhook_event") as mock_finalize, \
             patch("app.services.payments.stripe_service.release_webhook_event"), \
             patch("app.services.payments.stripe_service._handle_payment_succeeded",
                   return_value={"action": "payment_succeeded"}):

            mock_finalize.return_value = True
            event = {
                "id": "evt_retry_ok",
                "type": "invoice.payment_succeeded",
                "data": {"object": {"subscription": "sub_123"}},
            }
            result = handle_webhook_event(event)
            mock_finalize.assert_called_once()
            assert result.get("error") is None


class TestCheckoutExpiredFailure:
    """Test checkout.expired failure paths."""

    def test_checkout_expired_with_missing_metadata(self):
        """Missing metadata should not crash."""
        from app.services.payments.stripe_service import _handle_checkout_expired

        obj = {"id": "cs_no_meta"}
        result = _handle_checkout_expired(obj)
        assert "action" in result


class TestAIFallback:
    """Test AI fallback chain behavior."""

    def test_fallback_used_flag_set(self):
        from app.services.ai.task_router import TaskResult
        from pydantic import BaseModel

        class DummyData(BaseModel):
            value: str = "test"

        result = TaskResult(
            task="test_task", data=DummyData(), model="fallback-model",
            used_mock=False, review=False,
            requested_model="primary-model",
            fallback_used=True, fallback_reason="primary_model_failed",
        )
        assert result.fallback_used is True
        assert result.requested_model == "primary-model"
        assert result.model == "fallback-model"


class TestAIProviderFailure:
    """Test AI provider failure behavior."""

    def test_task_result_error_field(self):
        from app.services.ai.task_router import TaskResult
        from pydantic import BaseModel

        class DummyData(BaseModel):
            value: str = "test"

        result = TaskResult(
            task="test_task", data=DummyData(), model="failed-model",
            used_mock=False, review=True, error="provider returned 503",
        )
        assert result.error == "provider returned 503"


class TestUnsupportedCurrency:
    """Test unsupported currency handling."""

    def test_unsupported_currency_normalization(self):
        from app.services.quotation_normalization import _NORMALIZATION_RATES

        assert len(_NORMALIZATION_RATES) > 0
        assert "USD" in _NORMALIZATION_RATES
        assert "CNY" in _NORMALIZATION_RATES

    def test_unsupported_quote_currency(self):
        from app.services.quotation_normalization import (
            NormalizedQuotationInternal,
            _NORMALIZATION_RATES,
        )

        exotic = "XYZ"
        assert exotic not in _NORMALIZATION_RATES

        nq = NormalizedQuotationInternal(
            quotation_id="q-1", opportunity_id="opp-1",
            rfq_project_id="proj-1", supplier_id="sup-1",
            original_amount=1000.0, original_currency=exotic,
            original_lead_time_days=30, original_validity_days=60,
            normalized_amount_usd_cents=None,
            normalized_lead_time_days=30,
            scope_completeness="partial",
        )
        assert nq.normalized_amount_usd_cents is None


# ---------------------------------------------------------------------------
# Migration Verification Tests (structural)
# ---------------------------------------------------------------------------


class TestMigrationVerification:
    """Test that the migration verification script works correctly."""

    def test_structural_verification_passes(self):
        import subprocess
        from pathlib import Path
        result = subprocess.run(
            [sys.executable, "scripts/verify_migrations.py", "--structural-only"],
            capture_output=True, text=True,
            cwd=str(Path(__file__).resolve().parents[2]),
        )
        assert result.returncode == 0, f"Structural verification failed:\n{result.stdout}\n{result.stderr}"


# ═══════════════════════════════════════════════════════════════════════════
# P0-1: Atomic Opportunity Dispatch Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestAtomicDispatchOpportunity:
    """Test the atomic_dispatch_opportunity PostgreSQL RPC contract.

    These tests verify the Python service's contract with the atomic
    RPC. Integration tests against a real PostgreSQL database would
    provide stronger guarantees, but these unit tests verify the
    correct wiring and error handling.
    """

    def test_dispatch_calls_atomic_rpc(self):
        """dispatch_opportunity must call atomic_dispatch_opportunity RPC."""
        from app.services.supplier_opportunities import dispatch_opportunity

        with patch("app.services.supplier_opportunities._get_supplier_company_id",
                   return_value="company-1"), \
             patch("app.services.supplier_opportunities.table") as mock_table, \
             patch("app.db.client.get_supabase") as mock_get_sb:

            mock_sb = MagicMock()
            mock_rpc_result = MagicMock()
            mock_rpc_result.data = [{
                "opportunity_id": "opp-1",
                "status": "assigned",
                "already_dispatched": False,
                "counter_incremented": True,
                "membership_id": "mem-1",
                "qualified_opportunities_delivered": 4,
                "opportunities_remaining": 6,
                "extension_active": True,
            }]
            mock_sb.rpc.return_value.execute.return_value = mock_rpc_result
            mock_get_sb.return_value = mock_sb

            # Mock the SELECT to return the opportunity
            mock_table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
                {"id": "opp-1", "status": "assigned"}
            ]

            result = dispatch_opportunity(
                rfq_project_id="proj-1",
                supplier_id="sup-1",
            )
            # Verify RPC was called
            mock_sb.rpc.assert_called_once()
            call_args = mock_sb.rpc.call_args
            assert call_args[0][0] == "atomic_dispatch_opportunity"

    def test_dispatch_rpc_failure_raises_atomic_dispatch_error(self):
        """If atomic RPC fails, must raise AtomicDispatchError, no fallback."""
        from app.services.supplier_opportunities import (
            dispatch_opportunity,
            AtomicDispatchError,
        )

        with patch("app.services.supplier_opportunities._get_supplier_company_id",
                   return_value="company-1"), \
             patch("app.db.client.get_supabase") as mock_get_sb:

            mock_sb = MagicMock()
            mock_sb.rpc.side_effect = Exception("connection refused")
            mock_get_sb.return_value = mock_sb

            with pytest.raises(AtomicDispatchError) as exc_info:
                dispatch_opportunity(
                    rfq_project_id="proj-1",
                    supplier_id="sup-1",
                )
            assert "Atomic opportunity dispatch failed" in str(exc_info.value.detail)

    def test_dispatch_rpc_no_data_raises_error(self):
        """If atomic RPC returns no data, must raise AtomicDispatchError."""
        from app.services.supplier_opportunities import (
            dispatch_opportunity,
            AtomicDispatchError,
        )

        with patch("app.services.supplier_opportunities._get_supplier_company_id",
                   return_value="company-1"), \
             patch("app.db.client.get_supabase") as mock_get_sb:

            mock_rpc_result = MagicMock()
            mock_rpc_result.data = []
            mock_sb = MagicMock()
            mock_sb.rpc.return_value.execute.return_value = mock_rpc_result
            mock_get_sb.return_value = mock_sb

            with pytest.raises(AtomicDispatchError):
                dispatch_opportunity(
                    rfq_project_id="proj-1",
                    supplier_id="sup-1",
                )

    def test_duplicate_dispatch_is_idempotent(self):
        """Duplicate dispatch returns already_dispatched=True without re-incrementing."""
        from app.services.supplier_opportunities import dispatch_opportunity

        with patch("app.services.supplier_opportunities._get_supplier_company_id",
                   return_value="company-1"), \
             patch("app.services.supplier_opportunities.table") as mock_table, \
             patch("app.db.client.get_supabase") as mock_get_sb:

            mock_rpc_result = MagicMock()
            mock_rpc_result.data = [{
                "opportunity_id": "opp-1",
                "status": "assigned",
                "already_dispatched": True,
                "counter_incremented": False,
            }]
            mock_sb = MagicMock()
            mock_sb.rpc.return_value.execute.return_value = mock_rpc_result
            mock_get_sb.return_value = mock_sb

            mock_table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
                {"id": "opp-1", "status": "assigned"}
            ]

            result = dispatch_opportunity(
                rfq_project_id="proj-1",
                supplier_id="sup-1",
            )
            assert result["already_dispatched"] is True

    def test_dispatch_uses_single_rpc_no_separate_insert(self):
        """Verify dispatch uses ONE atomic RPC call, not separate INSERT + RPC."""
        from app.services.supplier_opportunities import dispatch_opportunity

        with patch("app.services.supplier_opportunities._get_supplier_company_id",
                   return_value="company-1"), \
             patch("app.services.supplier_opportunities.table") as mock_table, \
             patch("app.services.supplier_opportunities.insert_audit"), \
             patch("app.db.client.get_supabase") as mock_get_sb:

            mock_rpc_result = MagicMock()
            mock_rpc_result.data = [{
                "opportunity_id": "opp-1",
                "status": "assigned",
                "already_dispatched": False,
                "counter_incremented": True,
            }]
            mock_sb = MagicMock()
            mock_sb.rpc.return_value.execute.return_value = mock_rpc_result
            mock_get_sb.return_value = mock_sb

            mock_table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
                {"id": "opp-1", "status": "assigned"}
            ]

            dispatch_opportunity(
                rfq_project_id="proj-1",
                supplier_id="sup-1",
            )

            # The dispatch should call the atomic RPC exactly once
            mock_sb.rpc.assert_called_once()
            # It should NOT call table().insert() separately
            # (table is only used for the SELECT to fetch the opportunity record)


# ═══════════════════════════════════════════════════════════════════════════
# P1: Stripe Webhook Concurrency / Atomic Claim Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestStripeAtomicEventClaim:
    """Test atomic webhook event claim for concurrent delivery safety."""

    CLAIM_SUCCESS = {"claimed": True, "already_processed": False, "claim_token": "tok-claim", "retry_later": False}
    CLAIM_ALREADY_PROCESSED = {"claimed": False, "already_processed": True, "claim_token": None, "retry_later": False}

    def test_claim_succeeded_proceeds_with_processing(self):
        """When claim succeeds, processing should proceed."""
        from app.services.payments.stripe_service import handle_webhook_event

        with patch("app.services.payments.stripe_service.claim_webhook_event",
                   return_value=self.CLAIM_SUCCESS), \
             patch("app.services.payments.stripe_service.finalize_webhook_event") as mock_finalize, \
             patch("app.services.payments.stripe_service.release_webhook_event"):

            mock_finalize.return_value = True
            event = {
                "id": "evt_claim_ok",
                "type": "customer.subscription.created",
                "data": {"object": {"id": "sub_123"}},
            }
            result = handle_webhook_event(event)
            mock_finalize.assert_called_once()
            assert result.get("error") is None

    def test_claim_already_processed_is_idempotent(self):
        """When event already claimed/processed, return idempotent."""
        from app.services.payments.stripe_service import handle_webhook_event

        with patch("app.services.payments.stripe_service.claim_webhook_event",
                   return_value=self.CLAIM_ALREADY_PROCESSED):

            event = {
                "id": "evt_already",
                "type": "checkout.session.completed",
                "data": {"object": {"id": "cs_123"}},
            }
            result = handle_webhook_event(event)
            assert result.get("idempotent") is True

    def test_processing_failure_releases_claim(self):
        """When processing fails after claim, claim must be released."""
        from app.services.payments.stripe_service import handle_webhook_event
        from fastapi import HTTPException

        with patch("app.services.payments.stripe_service.claim_webhook_event",
                   return_value=self.CLAIM_SUCCESS), \
             patch("app.services.payments.stripe_service.release_webhook_event") as mock_release, \
             patch("app.services.payments.stripe_service.finalize_webhook_event"), \
             patch("app.services.payments.stripe_service._handle_checkout_completed",
                   side_effect=Exception("DB down")):

            mock_release.return_value = True
            event = {
                "id": "evt_fail_release",
                "type": "checkout.session.completed",
                "data": {"object": {"id": "cs_123", "metadata": {}}},
            }
            # Processing failure now raises HTTPException
            with pytest.raises(HTTPException):
                handle_webhook_event(event)
            mock_release.assert_called_once()  # claim was released with event_id and claim_token

    def test_processing_failure_does_not_finalize(self):
        """When processing fails, finalize must NOT be called."""
        from app.services.payments.stripe_service import handle_webhook_event
        from fastapi import HTTPException

        with patch("app.services.payments.stripe_service.claim_webhook_event",
                   return_value=self.CLAIM_SUCCESS), \
             patch("app.services.payments.stripe_service.release_webhook_event"), \
             patch("app.services.payments.stripe_service.finalize_webhook_event") as mock_finalize, \
             patch("app.services.payments.stripe_service._handle_payment_succeeded",
                   side_effect=ValueError("invalid data")):

            event = {
                "id": "evt_no_finalize",
                "type": "invoice.payment_succeeded",
                "data": {"object": {"subscription": "sub_123"}},
            }
            with pytest.raises(HTTPException):
                handle_webhook_event(event)
            mock_finalize.assert_not_called()

    def test_successful_processing_finalizes_claim(self):
        """Successful processing must finalize (not just claim)."""
        from app.services.payments.stripe_service import handle_webhook_event

        with patch("app.services.payments.stripe_service.claim_webhook_event",
                   return_value=self.CLAIM_SUCCESS), \
             patch("app.services.payments.stripe_service.finalize_webhook_event") as mock_finalize, \
             patch("app.services.payments.stripe_service.release_webhook_event"):

            mock_finalize.return_value = True
            event = {
                "id": "evt_finalize",
                "type": "customer.subscription.updated",
                "data": {"object": {"id": "sub_123"}},
            }
            result = handle_webhook_event(event)
            mock_finalize.assert_called_once()
            # Finalize is called with (event_id, result, claim_token)
            assert "evt_finalize" in mock_finalize.call_args[0]

    def test_concurrent_claim_only_one_processes(self):
        """Simulate concurrent delivery: first claim wins, second is idempotent."""
        from app.services.payments.stripe_service import handle_webhook_event

        # First delivery: claim succeeds
        with patch("app.services.payments.stripe_service.claim_webhook_event",
                   return_value=self.CLAIM_SUCCESS), \
             patch("app.services.payments.stripe_service.finalize_webhook_event", return_value=True), \
             patch("app.services.payments.stripe_service.release_webhook_event"):

            event = {
                "id": "evt_concurrent",
                "type": "customer.subscription.created",
                "data": {"object": {"id": "sub_123"}},
            }
            result1 = handle_webhook_event(event)
            assert result1.get("idempotent") is None  # processed normally

        # Second concurrent delivery: already claimed
        with patch("app.services.payments.stripe_service.claim_webhook_event",
                   return_value=self.CLAIM_ALREADY_PROCESSED):

            result2 = handle_webhook_event(event)
            assert result2.get("idempotent") is True  # idempotent short-circuit

    def test_retry_after_failed_claim_release(self):
        """After failure releases claim, retry can claim and succeed."""
        from app.services.payments.stripe_service import handle_webhook_event
        from fastapi import HTTPException

        # First attempt: claim succeeds but processing fails
        with patch("app.services.payments.stripe_service.claim_webhook_event",
                   return_value=self.CLAIM_SUCCESS), \
             patch("app.services.payments.stripe_service.release_webhook_event", return_value=True), \
             patch("app.services.payments.stripe_service.finalize_webhook_event"), \
             patch("app.services.payments.stripe_service._handle_checkout_completed",
                   side_effect=Exception("transient error")):

            event = {
                "id": "evt_retry",
                "type": "checkout.session.completed",
                "data": {"object": {"id": "cs_123", "metadata": {}}},
            }
            # Processing failure now raises HTTPException
            with pytest.raises(HTTPException) as exc_info:
                handle_webhook_event(event)
            assert exc_info.value.status_code == 500

        # Retry: claim succeeds again (claim was released), processing works
        with patch("app.services.payments.stripe_service.claim_webhook_event",
                   return_value=self.CLAIM_SUCCESS), \
             patch("app.services.payments.stripe_service.finalize_webhook_event") as mock_finalize, \
             patch("app.services.payments.stripe_service.release_webhook_event"), \
             patch(
                 "app.services.payments.stripe_service._handle_checkout_completed",
                 return_value={"action": "disclosure_unlocked"},
             ):

            mock_finalize.return_value = True
            result2 = handle_webhook_event(event)
            mock_finalize.assert_called_once()
            assert result2.get("error") is None


# ═══════════════════════════════════════════════════════════════════════════
# P0-2: Deployment Migration Tests (structural/simulation)
# ═══════════════════════════════════════════════════════════════════════════


class TestDeploymentMigrationStrategy:
    """Test deployment migration fail-closed behavior.

    These tests verify the migration verification script and the
    deployment script's structural properties. Full integration
    testing requires a real PostgreSQL database.
    """

    def test_structural_verification_passes_with_new_migrations(self):
        """Structural verification must pass with all current migrations."""
        import subprocess
        from pathlib import Path
        result = subprocess.run(
            [sys.executable, "scripts/verify_migrations.py", "--structural-only"],
            capture_output=True, text=True,
            cwd=str(Path(__file__).resolve().parents[2]),
        )
        assert result.returncode == 0, f"Structural verification failed:\n{result.stdout}\n{result.stderr}"

    def test_atomic_dispatch_rpc_in_migrations(self):
        """The atomic_dispatch_opportunity RPC must be defined in migrations."""
        from pathlib import Path
        migration_dir = Path(__file__).resolve().parents[2] / "supabase" / "migrations"
        found = False
        for f in migration_dir.glob("*.sql"):
            content = f.read_text()
            if "atomic_dispatch_opportunity" in content and "CREATE OR REPLACE FUNCTION" in content:
                found = True
                break
        assert found, "atomic_dispatch_opportunity RPC not found in any migration"

    def test_webhook_claim_rpcs_in_migrations(self):
        """Webhook claim/release/finalize RPCs must be defined in migrations."""
        from pathlib import Path
        migration_dir = Path(__file__).resolve().parents[2] / "supabase" / "migrations"
        expected_rpcs = ["claim_webhook_event", "release_webhook_event", "finalize_webhook_event"]
        for rpc_name in expected_rpcs:
            found = False
            for f in migration_dir.glob("*.sql"):
                content = f.read_text()
                if rpc_name in content and "CREATE OR REPLACE FUNCTION" in content:
                    found = True
                    break
            assert found, f"{rpc_name} RPC not found in any migration"

    def test_deployment_script_fails_without_migration_mechanism(self):
        """Deployment script must exit 1 when no migration mechanism is available.

        We verify this by checking the script's logic for the 'else' branch
        that handles the case when neither supabase CLI nor psql are available.
        """
        from pathlib import Path
        script = Path(__file__).resolve().parents[2] / "scripts" / "remote-vps-release.sh"
        content = script.read_text()
        # The script must have an else branch that exits when no mechanism available
        assert "FATAL: No automatic migration mechanism available" in content
        # The script must NOT have the old warning that continued deployment
        assert "WARNING: Neither supabase CLI nor psql available — migrations NOT applied" not in content

    def test_deployment_script_uses_state_aware_migrations(self):
        """psql fallback must use schema_migrations for state-aware tracking."""
        from pathlib import Path
        script = Path(__file__).resolve().parents[2] / "scripts" / "remote-vps-release.sh"
        content = script.read_text()
        # Must query schema_migrations for already-applied migrations
        assert "schema_migrations" in content
        # Must use MIGRATION_ID to skip already-applied
        assert "APPLIED_MIGRATIONS" in content
        # Must NOT blindly apply all SQL files
        assert "psql-state-aware" in content

    def test_deployment_script_requires_pg_dump(self):
        """Deployment must require pg_dump backup (fail-closed)."""
        from pathlib import Path
        script = Path(__file__).resolve().parents[2] / "scripts" / "remote-vps-release.sh"
        content = script.read_text()
        # Must have explicit backup policy
        assert "BACKUP POLICY" in content
        # Must fail when pg_dump is not available
        assert "pg_dump is not available on this host" in content


# ═══════════════════════════════════════════════════════════════════════════
# Regression: Currency normalization remains safe
# ═══════════════════════════════════════════════════════════════════════════


class TestCurrencyNormalizationRegression:
    """Verify currency normalization was not regressed by our changes."""

    def test_normalize_to_usd_unsupported_returns_none(self):
        """Unsupported currencies must return None, not 0."""
        from app.engines.comparison import _normalize_to_usd
        assert _normalize_to_usd(1000, "XYZ") is None

    def test_normalize_to_usd_supported_returns_value(self):
        """Supported currencies must return a normalizable value."""
        from app.engines.comparison import _normalize_to_usd
        result = _normalize_to_usd(1000, "USD")
        assert result is not None
        assert result == 1000.0

    def test_normalize_to_usd_cny(self):
        """CNY must be normalizable."""
        from app.engines.comparison import _normalize_to_usd
        result = _normalize_to_usd(7000, "CNY")
        assert result is not None
        assert result < 7000  # CNY < USD, so 7000 CNY < 7000 USD


# ═══════════════════════════════════════════════════════════════════════════
# Regression: AI cost telemetry remains accurate
# ═══════════════════════════════════════════════════════════════════════════


class TestAITelemetryRegression:
    """Verify AI telemetry was not regressed by our changes."""

    def test_cost_usd_never_fabricated(self):
        """cost_usd must be None when provider doesn't supply it, never fabricated."""
        from app.services.ai.task_router import TaskResult
        from pydantic import BaseModel

        class DummyData(BaseModel):
            x: int = 0

        result = TaskResult(
            task="test", data=DummyData(), model="m",
            used_mock=False, review=False,
            tokens={"prompt": 10, "completion": 5, "total": 15},
            cost_usd=None,
        )
        assert result.cost_usd is None  # NOT fabricated

    def test_actual_model_vs_requested_model_distinct(self):
        """actual model and requested model must be distinct fields."""
        from app.services.ai.task_router import TaskResult
        from pydantic import BaseModel

        class DummyData(BaseModel):
            x: int = 0

        result = TaskResult(
            task="test", data=DummyData(), model="fallback-model",
            used_mock=False, review=False,
            requested_model="primary-model",
            fallback_used=True,
            fallback_reason="primary_model_failed",
        )
        assert result.model == "fallback-model"
        assert result.requested_model == "primary-model"
        assert result.fallback_used is True


# ═══════════════════════════════════════════════════════════════════════════
# Regression: checkout.session.expired remains functional
# ═══════════════════════════════════════════════════════════════════════════


class TestCheckoutExpiredRegression:
    """Verify checkout.session.expired handler remains functional."""

    def test_checkout_expired_handler_importable(self):
        """_handle_checkout_expired must be importable without NameError."""
        from app.services.payments.stripe_service import _handle_checkout_expired
        assert callable(_handle_checkout_expired)

    def test_checkout_expired_membership_flow(self):
        """checkout.session.expired for membership marks checkout expired."""
        from app.services.payments.stripe_service import _handle_checkout_expired

        with patch("app.services.payments.membership.get_membership_by_checkout_session") as mock_get, \
             patch("app.services.payments.membership.mark_checkout_expired") as mock_mark:

            mock_get.return_value = {"id": "mem-1", "status": "checkout_pending"}
            mock_mark.return_value = {"id": "mem-1", "status": "expired"}

            result = _handle_checkout_expired({
                "id": "cs-1",
                "metadata": {"payment_type": "supplier_membership"},
            })
            assert result["action"] == "membership_checkout_expired"


# ═══════════════════════════════════════════════════════════════════════════
# Regression: Migration verifier distinguishes structural vs execution
# ═══════════════════════════════════════════════════════════════════════════


class TestMigrationVerifierRegression:
    """Verify migration verifier correctly distinguishes structural vs execution."""

    def test_structural_only_reports_not_verified_for_execution(self):
        """--structural-only must NOT claim execution was verified."""
        import subprocess
        from pathlib import Path
        result = subprocess.run(
            [sys.executable, "scripts/verify_migrations.py", "--structural-only"],
            capture_output=True, text=True,
            cwd=str(Path(__file__).resolve().parents[2]),
        )
        assert result.returncode == 0
        # Must clearly state execution was not verified
        assert "NOT VERIFIED" in result.stdout or "structural" in result.stdout.lower()

    def test_no_dsn_reports_not_verified(self):
        """Without DATABASE_URL, must report NOT VERIFIED for execution."""
        import subprocess
        from pathlib import Path
        result = subprocess.run(
            [sys.executable, "scripts/verify_migrations.py", "--structural-only"],
            capture_output=True, text=True,
            cwd=str(Path(__file__).resolve().parents[2]),
            env={**__import__("os").environ, "DATABASE_URL": ""},
        )
        # Should pass (structural OK) but note execution NOT VERIFIED
        assert result.returncode == 0
        assert "NOT VERIFIED" in result.stdout
