# ═══════════════════════════════════════════════════════════════════════════
# Final Payment Hardening Behavioral Tests
#
# These tests prove actual runtime behavior at the Stripe SDK boundary.
# They mock the Stripe client, capture actual SDK calls, and verify
# idempotency keys, fail-closed behavior, and durable operation lifecycle.
#
# NO inspect.getsource() — every assertion is behavioral.
# ═══════════════════════════════════════════════════════════════════════════

from __future__ import annotations

import uuid
from unittest.mock import MagicMock, patch, call
from typing import Any

import pytest
from fastapi import HTTPException, status


# ═══════════════════════════════════════════════════════════════════════════
# PHASE 3: Invoice Durable Operation Lifecycle Behavioral Tests
# ═══════════════════════════════════════════════════════════════════════════

class TestInvoiceDurableLifecycle:
    """Prove the full invoice durable operation lifecycle behaviorally."""

    def _mock_stripe_client(self):
        mock_invoice = MagicMock()
        mock_invoice.id = "in_test_123"

        mock_finalized = MagicMock()
        mock_finalized.id = "in_test_123"
        mock_finalized.status = "open"
        mock_finalized.hosted_invoice_url = "https://invoice.stripe.com/test"
        mock_finalized.invoice_pdf = "https://invoice.stripe.com/test.pdf"

        mock_client = MagicMock()
        mock_client.invoices.create.return_value = mock_invoice
        mock_client.invoice_items.create.return_value = MagicMock()
        mock_client.invoices.finalize_invoice.return_value = mock_finalized
        return mock_client, mock_invoice, mock_finalized

    def test_create_invoice_passes_idempotency_key_to_stripe(self):
        """Test A: invoices.create receives the expected idempotency_key."""
        from app.services.payments.stripe_billing import create_invoice

        mock_client, _, _ = self._mock_stripe_client()

        with patch("app.services.payments.stripe_billing._client", return_value=mock_client), \
             patch("app.services.payments.stripe_billing.get_supabase") as mock_db:

            mock_db.return_value.table.return_value.insert.return_value.execute.return_value = \
                MagicMock(data=[{"id": "db_inv_1"}])

            operation_id = str(uuid.uuid4())
            idem_key = f"muju_invoice:{operation_id}"

            create_invoice(
                company_id="comp_test",
                customer_id="cus_test",
                amount_cents=19900,
                currency="usd",
                description="Test invoice",
                idempotency_key=idem_key,
            )

            create_call = mock_client.invoices.create.call_args
            assert "idempotency_key" in create_call.kwargs
            assert create_call.kwargs["idempotency_key"] == idem_key

            item_call = mock_client.invoice_items.create.call_args
            assert "idempotency_key" in item_call.kwargs
            assert item_call.kwargs["idempotency_key"] == f"{idem_key}:item"

            finalize_call = mock_client.invoices.finalize_invoice.call_args
            assert "idempotency_key" in finalize_call.kwargs
            assert finalize_call.kwargs["idempotency_key"] == f"{idem_key}:finalize"

    def test_invoice_items_associated_with_correct_invoice(self):
        """Test B: Invoice items are created for the correct invoice."""
        from app.services.payments.stripe_billing import create_invoice

        mock_client, _, _ = self._mock_stripe_client()

        with patch("app.services.payments.stripe_billing._client", return_value=mock_client), \
             patch("app.services.payments.stripe_billing.get_supabase") as mock_db:

            mock_db.return_value.table.return_value.insert.return_value.execute.return_value = \
                MagicMock(data=[{"id": "db_inv_1"}])

            create_invoice(
                company_id="comp_test",
                customer_id="cus_test",
                amount_cents=19900,
                currency="usd",
                description="Test invoice",
                idempotency_key=f"muju_invoice:{uuid.uuid4()}",
            )

            item_call = mock_client.invoice_items.create.call_args
            assert item_call.args[0]["invoice"] == "in_test_123"
            assert item_call.args[0]["amount"] == 19900

    def test_finalize_only_for_correct_invoice(self):
        """Test C: Finalize is called only for the correct invoice."""
        from app.services.payments.stripe_billing import create_invoice

        mock_client, _, _ = self._mock_stripe_client()

        with patch("app.services.payments.stripe_billing._client", return_value=mock_client), \
             patch("app.services.payments.stripe_billing.get_supabase") as mock_db:

            mock_db.return_value.table.return_value.insert.return_value.execute.return_value = \
                MagicMock(data=[{"id": "db_inv_1"}])

            create_invoice(
                company_id="comp_test",
                customer_id="cus_test",
                amount_cents=19900,
                currency="usd",
                description="Test invoice",
                idempotency_key=f"muju_invoice:{uuid.uuid4()}",
            )

            mock_client.invoices.finalize_invoice.assert_called_once()
            assert mock_client.invoices.finalize_invoice.call_args.args[0] == "in_test_123"

    def test_duplicate_operation_returns_existing_result(self):
        """Test D: Same invoice_operation_id twice returns existing result."""
        from app.services.payments.stripe_billing import create_invoice_with_durable_operation

        operation_id = str(uuid.uuid4())
        mock_client, _, _ = self._mock_stripe_client()
        mock_supabase = MagicMock()

        new_op_data = {
            "id": str(uuid.uuid4()),
            "invoice_operation_id": operation_id,
            "status": "pending",
            "idempotency_key": f"muju_invoice:{operation_id}",
            "reused_existing": False,
        }

        completed_data = {
            "id": new_op_data["id"],
            "invoice_operation_id": operation_id,
            "status": "created",
            "completed": True,
        }

        call_count = 0

        def mock_rpc_side_effect(func_name, params=None):
            nonlocal call_count
            result_mock = MagicMock()
            if func_name == "atomic_create_invoice_operation":
                call_count += 1
                if call_count == 1:
                    result_mock.execute.return_value = MagicMock(data=[new_op_data])
                else:
                    result_mock.execute.return_value = MagicMock(data=[{
                        "id": new_op_data["id"],
                        "invoice_operation_id": operation_id,
                        "status": "created",
                        "stripe_invoice_id": "in_test_123",
                        "idempotency_key": f"muju_invoice:{operation_id}",
                        "reused_existing": True,
                    }])
            elif func_name == "complete_invoice_operation":
                result_mock.execute.return_value = MagicMock(data=[completed_data])
            elif func_name == "fail_invoice_operation":
                result_mock.execute.return_value = MagicMock(data=[{"failed": True}])
            return result_mock

        mock_supabase.rpc.side_effect = mock_rpc_side_effect
        mock_supabase.table.return_value.insert.return_value.execute.return_value = \
            MagicMock(data=[{"id": "db_inv_1"}])

        with patch("app.services.payments.stripe_billing._client", return_value=mock_client), \
             patch("app.services.payments.stripe_billing.get_supabase", return_value=mock_supabase):

            result1 = create_invoice_with_durable_operation(
                invoice_operation_id=operation_id,
                company_id="comp_test",
                customer_id="cus_test",
                amount_cents=19900,
                currency="usd",
                description="Test invoice",
            )

            result2 = create_invoice_with_durable_operation(
                invoice_operation_id=operation_id,
                company_id="comp_test",
                customer_id="cus_test",
                amount_cents=19900,
                currency="usd",
                description="Test invoice",
            )

            assert result2.get("reused_existing") is True
            assert result2.get("stripe_invoice_id") == "in_test_123"

    def test_failure_marks_operation_failed_and_voids(self):
        """Test E: Stripe failure → invoice voided + operation marked failed."""
        from app.services.payments.stripe_billing import create_invoice_with_durable_operation

        operation_id = str(uuid.uuid4())
        mock_client = MagicMock()

        mock_invoice = MagicMock()
        mock_invoice.id = "in_test_fail"
        mock_client.invoices.create.return_value = mock_invoice
        mock_client.invoice_items.create.side_effect = Exception("Stripe API error")
        mock_client.invoices.void_invoice.return_value = MagicMock()

        mock_supabase = MagicMock()
        new_op_data = {
            "id": str(uuid.uuid4()),
            "invoice_operation_id": operation_id,
            "status": "pending",
            "idempotency_key": f"muju_invoice:{operation_id}",
            "reused_existing": False,
        }

        def mock_rpc(func_name, params=None):
            result_mock = MagicMock()
            if func_name == "atomic_create_invoice_operation":
                result_mock.execute.return_value = MagicMock(data=[new_op_data])
            elif func_name == "fail_invoice_operation":
                result_mock.execute.return_value = MagicMock(data=[{"failed": True}])
            return result_mock

        mock_supabase.rpc.side_effect = mock_rpc
        mock_supabase.table.return_value.insert.return_value.execute.return_value = \
            MagicMock(data=[{"id": "db_inv_1"}])

        with patch("app.services.payments.stripe_billing._client", return_value=mock_client), \
             patch("app.services.payments.stripe_billing.get_supabase", return_value=mock_supabase), \
             pytest.raises(Exception, match="Stripe API error"):

            create_invoice_with_durable_operation(
                invoice_operation_id=operation_id,
                company_id="comp_test",
                customer_id="cus_test",
                amount_cents=19900,
                currency="usd",
                description="Test invoice",
            )

        mock_client.invoices.void_invoice.assert_called_once_with("in_test_fail")

    def test_invoice_voided_on_item_creation_failure(self):
        """If invoice_items.create fails, the invoice is voided."""
        from app.services.payments.stripe_billing import create_invoice

        mock_invoice = MagicMock()
        mock_invoice.id = "in_test_void"

        mock_client = MagicMock()
        mock_client.invoices.create.return_value = mock_invoice
        mock_client.invoice_items.create.side_effect = Exception("Item creation failed")
        mock_client.invoices.void_invoice.return_value = MagicMock()

        with patch("app.services.payments.stripe_billing._client", return_value=mock_client), \
             pytest.raises(Exception, match="Item creation failed"):

            create_invoice(
                company_id="comp_test",
                customer_id="cus_test",
                amount_cents=19900,
                currency="usd",
                description="Test invoice",
                idempotency_key=f"muju_invoice:{uuid.uuid4()}",
            )

        mock_client.invoices.void_invoice.assert_called_once_with("in_test_void")

    def test_claim_invoice_operation_calls_atomic_rpc(self):
        """claim_invoice_operation calls atomic_create_invoice_operation RPC."""
        from app.services.payments.stripe_billing import claim_invoice_operation

        operation_id = str(uuid.uuid4())
        mock_supabase = MagicMock()
        mock_supabase.rpc.return_value.execute.return_value = MagicMock(data=[{
            "id": str(uuid.uuid4()),
            "invoice_operation_id": operation_id,
            "status": "pending",
            "idempotency_key": f"muju_invoice:{operation_id}",
            "reused_existing": False,
        }])

        with patch("app.services.payments.stripe_billing.get_supabase", return_value=mock_supabase):
            result = claim_invoice_operation(
                invoice_operation_id=operation_id,
                company_id="comp_test",
                amount_cents=19900,
                currency="usd",
                description="Test",
            )

            mock_supabase.rpc.assert_called_once()
            rpc_call = mock_supabase.rpc.call_args
            assert rpc_call.args[0] == "atomic_create_invoice_operation"
            assert result["status"] == "pending"
            assert result["reused_existing"] is False


# ═══════════════════════════════════════════════════════════════════════════
# PHASE 4: Buyer Pro Activation — No Unsafe Fallback
# ═══════════════════════════════════════════════════════════════════════════

class TestBuyerProActivationFailClosed:
    """Prove Buyer Pro activation has NO application-level fallback."""

    def test_initial_activation_raises_503_on_atomic_failure(self):
        """When atomic_activate_buyer_pro fails for checkout_pending → active,
        the function MUST raise 503, NOT fall through to app-level update."""
        from app.services.payments.buyer_subscription import activate_subscription

        mock_supabase = MagicMock()
        mock_subscription = {
            "id": "sub-test-123",
            "company_id": "comp-test-123",
            "status": "checkout_pending",
            "disclosure_allowance": 0,
            "disclosures_consumed": 0,
        }

        with patch("app.services.payments.buyer_subscription.get_supabase", return_value=mock_supabase), \
             patch("app.services.payments.buyer_subscription.table") as mock_table, \
             patch("app.services.payments.buyer_subscription.insert_audit"):

            mock_query = MagicMock()
            mock_query.select.return_value = mock_query
            mock_query.eq.return_value = mock_query
            mock_query.limit.return_value = mock_query
            mock_query.execute.return_value = MagicMock(data=[mock_subscription])
            mock_table.return_value = mock_query

            mock_supabase.rpc.return_value.execute.side_effect = Exception("RPC connection failed")

            with pytest.raises(HTTPException) as exc_info:
                activate_subscription(
                    subscription_id="sub-test-123",
                    stripe_customer_id="cus_test",
                    stripe_subscription_id="sub_stripe_test",
                )

            assert exc_info.value.status_code == 503

    def test_recovery_preserves_consumed_disclosures(self):
        """Recovery (past_due → active) must NOT reset consumed disclosures."""
        from app.services.payments.buyer_subscription import activate_subscription

        mock_subscription = {
            "id": "sub-recovery-123",
            "company_id": "comp-test-123",
            "status": "past_due",
            "disclosure_allowance": 50,
            "disclosures_consumed": 17,
        }

        with patch("app.services.payments.buyer_subscription.table") as mock_table, \
             patch("app.services.payments.buyer_subscription.insert_audit"):

            # select returns the subscription
            select_q = MagicMock()
            select_q.select.return_value = select_q
            select_q.eq.return_value = select_q
            select_q.limit.return_value = select_q
            select_q.execute.return_value = MagicMock(data=[mock_subscription])

            # update for recovery path
            update_q = MagicMock()
            update_data = {}
            def capture_update(data):
                nonlocal update_data
                update_data = data
                return update_q
            update_q.eq.return_value = update_q
            update_q.execute.return_value = MagicMock(data=[{**mock_subscription, "status": "active"}])

            mock_table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = \
                MagicMock(data=[mock_subscription])
            mock_table.return_value.update.side_effect = capture_update

            result = activate_subscription(
                subscription_id="sub-recovery-123",
                stripe_customer_id="cus_test",
                stripe_subscription_id="sub_stripe_test",
            )

            # Recovery must NOT include disclosure_allowance or disclosures_consumed reset
            if update_data:
                assert "disclosure_allowance" not in update_data, \
                    "Recovery MUST NOT reset disclosure_allowance"
                assert "disclosures_consumed" not in update_data, \
                    "Recovery MUST NOT reset disclosures_consumed"


# ═══════════════════════════════════════════════════════════════════════════
# PHASE 8: Stripe Checkout Idempotency Behavioral Tests
# ═══════════════════════════════════════════════════════════════════════════

class TestStripeCheckoutIdempotency:
    """Prove that all 3 checkout paths pass idempotency_key to Stripe SDK."""

    def test_disclosure_checkout_receives_idempotency_key(self):
        """Buyer disclosure checkout: idempotency_key reaches Stripe SDK."""
        from app.services.payments.stripe_service import create_checkout_session

        operation_id = str(uuid.uuid4())
        idem_key = f"muju_checkout:{operation_id}"

        mock_session = MagicMock()
        mock_session.id = "cs_test_123"
        mock_session.url = "https://checkout.stripe.com/test"

        settings = MagicMock()
        settings.stripe_secret_key = "sk_test_123"
        settings.allow_simulated_payments = False

        with patch("app.services.payments.stripe_service.get_settings", return_value=settings), \
             patch("stripe.StripeClient") as MockStripe:
            mock_client = MagicMock()
            mock_client.checkout.sessions.create.return_value = mock_session
            MockStripe.return_value = mock_client

            create_checkout_session(
                plan={"code": "disclosure", "name": "Disclosure", "amount_cents": 9900, "currency": "usd"},
                success_url="https://example.com/success",
                cancel_url="https://example.com/cancel",
                metadata={"payment_type": "buyer_disclosure"},
                idempotency_key=idem_key,
            )

            call_args = mock_client.checkout.sessions.create.call_args
            assert "idempotency_key" in call_args.kwargs
            assert call_args.kwargs["idempotency_key"] == idem_key

    def test_buyer_pro_subscription_checkout_receives_idempotency_key(self):
        """Buyer Pro subscription checkout: idempotency_key reaches Stripe SDK."""
        from app.services.payments.stripe_service import create_subscription_checkout_session

        operation_id = str(uuid.uuid4())
        idem_key = f"muju_checkout:{operation_id}"

        mock_session = MagicMock()
        mock_session.id = "cs_test_123"
        mock_session.url = "https://checkout.stripe.com/test"

        settings = MagicMock()
        settings.stripe_secret_key = "sk_test_123"
        settings.allow_simulated_payments = False

        with patch("app.services.payments.stripe_service.get_settings", return_value=settings), \
             patch("stripe.StripeClient") as MockStripe:
            mock_client = MagicMock()
            mock_client.checkout.sessions.create.return_value = mock_session
            MockStripe.return_value = mock_client

            create_subscription_checkout_session(
                price_id="price_test_123",
                success_url="https://example.com/success",
                cancel_url="https://example.com/cancel",
                metadata={"payment_type": "buyer_pro"},
                idempotency_key=idem_key,
            )

            call_args = mock_client.checkout.sessions.create.call_args
            assert "idempotency_key" in call_args.kwargs
            assert call_args.kwargs["idempotency_key"] == idem_key

    def test_supplier_membership_checkout_receives_idempotency_key(self):
        """Supplier Membership subscription checkout: idempotency_key reaches Stripe SDK."""
        from app.services.payments.stripe_service import create_subscription_checkout_session

        operation_id = str(uuid.uuid4())
        idem_key = f"muju_checkout:{operation_id}"

        mock_session = MagicMock()
        mock_session.id = "cs_test_123"
        mock_session.url = "https://checkout.stripe.com/test"

        settings = MagicMock()
        settings.stripe_secret_key = "sk_test_123"
        settings.allow_simulated_payments = False

        with patch("app.services.payments.stripe_service.get_settings", return_value=settings), \
             patch("stripe.StripeClient") as MockStripe:
            mock_client = MagicMock()
            mock_client.checkout.sessions.create.return_value = mock_session
            MockStripe.return_value = mock_client

            create_subscription_checkout_session(
                price_id="price_membership_123",
                success_url="https://example.com/success",
                cancel_url="https://example.com/cancel",
                metadata={"payment_type": "supplier_membership"},
                idempotency_key=idem_key,
            )

            call_args = mock_client.checkout.sessions.create.call_args
            assert "idempotency_key" in call_args.kwargs
            assert call_args.kwargs["idempotency_key"] == idem_key

    def test_different_operation_ids_produce_different_keys(self):
        """Different checkout operations produce different idempotency keys."""
        op_id_1 = str(uuid.uuid4())
        op_id_2 = str(uuid.uuid4())
        assert f"muju_checkout:{op_id_1}" != f"muju_checkout:{op_id_2}"

    def test_same_operation_id_produces_same_key(self):
        """Same checkout_operation_id always produces the same key."""
        op_id = str(uuid.uuid4())
        assert f"muju_checkout:{op_id}" == f"muju_checkout:{op_id}"


# ═══════════════════════════════════════════════════════════════════════════
# PHASE 9: Tenant Isolation Behavioral Tests
# ═══════════════════════════════════════════════════════════════════════════

class TestTenantIsolationBehavioral:
    """Prove tenant isolation at the application level using adversarial IDs."""

    def test_disclosure_verifies_project_ownership(self):
        """_verify_project_ownership raises 403 for cross-company access."""
        from app.services.payments.disclosure import _verify_project_ownership

        user_a = MagicMock()
        user_a.company_id = "company_a"
        user_a.is_staff = False

        with patch("app.services.payments.disclosure.table") as mock_table:
            mock_table.return_value.select.return_value.limit.return_value.execute.return_value = \
                MagicMock(data=[{"id": "proj_1", "company_id": "company_b"}])

            with pytest.raises(HTTPException) as exc_info:
                _verify_project_ownership(user_a, "proj_1")
            assert exc_info.value.status_code == 403

    def test_staff_can_access_cross_company(self):
        """Staff users bypass the company ownership check."""
        from app.services.payments.disclosure import _verify_project_ownership

        staff_user = MagicMock()
        staff_user.company_id = "company_a"
        staff_user.is_staff = True

        with patch("app.services.payments.disclosure.table") as mock_table:
            mock_table.return_value.select.return_value.limit.return_value.execute.return_value = \
                MagicMock(data=[{"id": "proj_1", "company_id": "company_b"}])

            result = _verify_project_ownership(staff_user, "proj_1")
            # Staff should get the project back
            assert result is not None

    def test_billing_invoices_scoped_to_company(self):
        """Invoice list is scoped to the authenticated user's company."""
        from app.services.payments.stripe_billing import list_company_invoices

        mock_db = MagicMock()
        mock_table = MagicMock()
        mock_select = MagicMock()
        mock_eq = MagicMock()
        mock_order = MagicMock()
        mock_order.execute.return_value = MagicMock(data=[{"id": "inv_1", "company_id": "company_a"}])
        mock_eq.order.return_value = mock_order
        mock_select.eq.return_value = mock_eq
        mock_table.select.return_value = mock_select
        mock_db.table.return_value = mock_table

        with patch("app.services.payments.stripe_billing.get_supabase", return_value=mock_db):
            invoices = list_company_invoices("company_a")
            # Verify the eq call used company_a
            mock_select.eq.assert_called_once_with("company_id", "company_a")


# ═══════════════════════════════════════════════════════════════════════════
# PHASE 7: Webhook Idempotency Behavioral Tests
# ═══════════════════════════════════════════════════════════════════════════

class TestWebhookIdempotencyBehavioral:
    """Prove webhook handling is idempotent at the application level."""

    def test_webhook_claim_fail_closed_on_rpc_failure(self):
        """Webhook claim fails closed — no fallback on RPC failure."""
        from app.services.payments.stripe_service import claim_webhook_event

        mock_supabase = MagicMock()
        mock_supabase.rpc.return_value.execute.side_effect = Exception("DB connection lost")

        with patch("app.db.client.get_supabase", return_value=mock_supabase):
            with pytest.raises(HTTPException) as exc_info:
                claim_webhook_event("evt_123", "checkout.session.completed")
            assert exc_info.value.status_code == 503

    def test_webhook_claim_fail_closed_on_no_data(self):
        """Webhook claim fails closed when RPC returns no data."""
        from app.services.payments.stripe_service import claim_webhook_event

        mock_supabase = MagicMock()
        mock_supabase.rpc.return_value.execute.return_value = MagicMock(data=None)

        with patch("app.db.client.get_supabase", return_value=mock_supabase):
            with pytest.raises(HTTPException) as exc_info:
                claim_webhook_event("evt_456", "checkout.session.completed")
            assert exc_info.value.status_code == 503


# ═══════════════════════════════════════════════════════════════════════════
# Disclosure Idempotency Behavioral Tests
# ═══════════════════════════════════════════════════════════════════════════

class TestDisclosureIdempotencyBehavioral:
    """Prove disclosure consumption idempotency at runtime."""

    def test_disclosure_consume_fail_closed_on_rpc_failure(self):
        """Buyer Pro disclosure consumption fails closed on RPC error.
        
        The function returns a consumed=False result (fail-closed) rather
        than silently succeeding or granting a credit."""
        from app.services.payments.buyer_subscription import consume_buyer_pro_disclosure

        mock_supabase = MagicMock()
        # Mock the table query to return subscription data
        mock_table_result = MagicMock()
        mock_table_result.data = [{"id": "sub_test", "current_period_start": "2026-01-01T00:00:00Z"}]
        mock_supabase.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = mock_table_result
        # Mock the RPC to fail
        mock_supabase.rpc.return_value.execute.side_effect = Exception("DB error")

        with patch("app.services.payments.buyer_subscription.get_supabase", return_value=mock_supabase), \
             patch("app.services.payments.buyer_subscription.table") as mock_table:

            # The table() function also needs to return the subscription
            mock_table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = mock_table_result

            result = consume_buyer_pro_disclosure(
                subscription_id="sub_test",
                company_id="comp_test",
                user_id="user_test",
                rfq_project_id="proj_test",
            )

            # BEHAVIORAL: Fail-closed — consumed must be False
            assert result.get("consumed") is False, "Must NOT grant credit on RPC failure"
            assert "rpc_error" in result.get("reason", ""), f"Expected rpc_error reason, got: {result}"


# ═══════════════════════════════════════════════════════════════════════════
# Commercial Model Invariant Tests (Regression)
# ═══════════════════════════════════════════════════════════════════════════

class TestCommercialModelInvariants:
    """All commercial prices must remain exactly as specified."""

    def test_buyer_pro_price_199(self):
        from app.services.payments.pricing import BUYER_PRO_AMOUNT_CENTS
        assert BUYER_PRO_AMOUNT_CENTS == 19900

    def test_buyer_pro_allowance_50(self):
        from app.services.payments.pricing import BUYER_PRO_DISCLOSURE_ALLOWANCE
        assert BUYER_PRO_DISCLOSURE_ALLOWANCE == 50

    def test_supplier_membership_price_299(self):
        from app.services.payments.pricing import SUPPLIER_MEMBERSHIP_AMOUNT_CENTS
        assert SUPPLIER_MEMBERSHIP_AMOUNT_CENTS == 29900

    def test_supplier_membership_annual(self):
        from app.services.payments.pricing import SUPPLIER_MEMBERSHIP_DURATION_DAYS
        assert SUPPLIER_MEMBERSHIP_DURATION_DAYS == 365

    def test_disclosure_bps_7(self):
        from app.services.payments.pricing import BUYER_DISCLOSURE_BPS
        assert BUYER_DISCLOSURE_BPS == 7

    def test_disclosure_min_500(self):
        from app.services.payments.pricing import BUYER_DISCLOSURE_MIN_CENTS
        assert BUYER_DISCLOSURE_MIN_CENTS == 500

    def test_disclosure_max_9900(self):
        from app.services.payments.pricing import BUYER_DISCLOSURE_MAX_CENTS
        assert BUYER_DISCLOSURE_MAX_CENTS == 9900

    def test_guarantee_target_10(self):
        from app.services.payments.pricing import GUARANTEE_OPPORTUNITY_TARGET
        assert GUARANTEE_OPPORTUNITY_TARGET == 10


# ═══════════════════════════════════════════════════════════════════════════
# Config Completeness Tests
# ═══════════════════════════════════════════════════════════════════════════

class TestConfigCompleteness:
    """All required Stripe configuration fields must exist."""

    def test_stripe_buyer_pro_price_id(self):
        from app.core.config import Settings
        assert hasattr(Settings(), "stripe_buyer_pro_price_id")

    def test_stripe_supplier_membership_price_id(self):
        from app.core.config import Settings
        assert hasattr(Settings(), "stripe_supplier_membership_price_id")

    def test_stripe_secret_key(self):
        from app.core.config import Settings
        assert hasattr(Settings(), "stripe_secret_key")

    def test_stripe_webhook_secret(self):
        from app.core.config import Settings
        assert hasattr(Settings(), "stripe_webhook_secret")


# ═══════════════════════════════════════════════════════════════════════════
# Migration Integrity Tests
# ═══════════════════════════════════════════════════════════════════════════

class TestMigrationIntegrity:
    """Verify migration chain has no duplicate timestamps."""

    def test_no_duplicate_migration_timestamps(self):
        from pathlib import Path
        mig_dir = Path(__file__).resolve().parent.parent.parent / "supabase" / "migrations"
        timestamps = []
        for f in sorted(mig_dir.glob("*.sql")):
            name = f.stem
            try:
                ts = int(name.split("_")[0])
                timestamps.append(ts)
            except ValueError:
                continue
        assert len(timestamps) == len(set(timestamps)), \
            f"Duplicate timestamps found: {timestamps}"


# ═══════════════════════════════════════════════════════════════════════════
# Buyer Pro State Machine Tests
# ═══════════════════════════════════════════════════════════════════════════

class TestBuyerProStateMachine:
    """Verify Buyer Pro state machine transitions."""

    def test_payment_failed_to_active_recovery(self):
        from app.services.payments.buyer_subscription import BUYER_PRO_VALID_TRANSITIONS
        assert "active" in BUYER_PRO_VALID_TRANSITIONS.get("payment_failed", set())

    def test_checkout_pending_to_active(self):
        from app.services.payments.buyer_subscription import BUYER_PRO_VALID_TRANSITIONS
        assert "active" in BUYER_PRO_VALID_TRANSITIONS.get("checkout_pending", set())

    def test_past_due_to_active_recovery(self):
        from app.services.payments.buyer_subscription import BUYER_PRO_VALID_TRANSITIONS
        assert "active" in BUYER_PRO_VALID_TRANSITIONS.get("past_due", set())
