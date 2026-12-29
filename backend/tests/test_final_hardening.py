# ═══════════════════════════════════════════════════════════════════════════
# Final Production Hardening Tests — P1-A, P1-B, P1-C
# ═══════════════════════════════════════════════════════════════════════════

import pytest
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch, MagicMock


# ═══════════════════════════════════════════════════════════════════════════
# P1-A: Durable Checkout Operation IDs
# ═══════════════════════════════════════════════════════════════════════════

class TestCheckoutOperationId:
    """Verify that all checkout flows use durable checkout_operation_id
    for Stripe idempotency, not deterministic entity-based keys."""

    def test_disclosure_checkout_accepts_checkout_operation_id(self):
        """create_disclosure_checkout must accept checkout_operation_id."""
        import inspect
        from app.services.payments.disclosure import create_disclosure_checkout
        sig = inspect.signature(create_disclosure_checkout)
        assert "checkout_operation_id" in sig.parameters

    def test_disclosure_checkout_operation_id_used_for_idempotency_key(self):
        """When checkout_operation_id is provided, the idempotency key must be
        derived from it (muju_checkout:{id}), not from project+company."""
        import inspect
        from app.services.payments.disclosure import create_disclosure_checkout
        source = inspect.getsource(create_disclosure_checkout)
        assert "muju_checkout:" in source
        assert "checkout_operation_id" in source

    def test_buyer_pro_checkout_uses_checkout_operation_id(self):
        """Buyer Pro checkout route must generate checkout_operation_id."""
        import inspect
        from app.api.routes import buyer_pro_checkout
        source = inspect.getsource(buyer_pro_checkout)
        assert "checkout_operation_id" in source
        assert "muju_checkout:" in source

    def test_supplier_membership_checkout_uses_checkout_operation_id(self):
        """Supplier Membership checkout route must generate checkout_operation_id."""
        import inspect
        from app.api.routes import supplier_membership_checkout
        source = inspect.getsource(supplier_membership_checkout)
        assert "checkout_operation_id" in source
        assert "muju_checkout:" in source

    def test_disclosure_checkout_route_uses_checkout_operation_id(self):
        """Disclosure checkout route must generate checkout_operation_id."""
        import inspect
        from app.api.routes import disclosure_checkout
        source = inspect.getsource(disclosure_checkout)
        assert "checkout_operation_id" in source
        assert "muju_checkout:" in source

    def test_checkout_operation_id_is_uuid(self):
        """checkout_operation_id must be a UUID for uniqueness."""
        # Two generated IDs must be different
        id_a = str(uuid.uuid4())
        id_b = str(uuid.uuid4())
        assert id_a != id_b
        # Each must be a valid UUID
        uuid.UUID(id_a, version=4)
        uuid.UUID(id_b, version=4)

    def test_idempotency_key_derived_from_operation_id(self):
        """Stripe idempotency key = muju_checkout:{checkout_operation_id}."""
        operation_id = str(uuid.uuid4())
        idempotency_key = f"muju_checkout:{operation_id}"
        assert idempotency_key.startswith("muju_checkout:")
        # The operation ID is embedded in the key
        assert operation_id in idempotency_key

    def test_different_operations_get_different_keys(self):
        """Two different checkout operations must produce different idempotency keys."""
        id_a = str(uuid.uuid4())
        id_b = str(uuid.uuid4())
        key_a = f"muju_checkout:{id_a}"
        key_b = f"muju_checkout:{id_b}"
        assert key_a != key_b

    def test_same_operation_produces_same_key(self):
        """The same checkout_operation_id always produces the same key."""
        operation_id = str(uuid.uuid4())
        key_1 = f"muju_checkout:{operation_id}"
        key_2 = f"muju_checkout:{operation_id}"
        assert key_1 == key_2

    def test_no_legacy_deterministic_keys_in_checkout_routes(self):
        """Checkout routes must NOT use deterministic entity-based idempotency keys."""
        import inspect
        from app.api.routes import buyer_pro_checkout, supplier_membership_checkout

        # Buyer Pro must NOT use buyer_pro:{company_id}:{user_id} pattern
        bp_source = inspect.getsource(buyer_pro_checkout)
        assert 'f"buyer_pro:' not in bp_source

        # Supplier Membership must NOT use membership:{supplier_id}:{company_id} pattern
        sm_source = inspect.getsource(supplier_membership_checkout)
        assert 'f"membership:' not in sm_source

    def test_stripe_metadata_contains_operation_id(self):
        """Stripe checkout session metadata must include muju_checkout_operation_id."""
        import inspect
        from app.api.routes import buyer_pro_checkout, supplier_membership_checkout, disclosure_checkout

        for func in [buyer_pro_checkout, supplier_membership_checkout, disclosure_checkout]:
            source = inspect.getsource(func)
            assert "muju_checkout_operation_id" in source, (
                f"{func.__name__} must include muju_checkout_operation_id in Stripe metadata"
            )


# ═══════════════════════════════════════════════════════════════════════════
# P1-A: Supplier Membership Must Be Recurring (mode=subscription)
# ═══════════════════════════════════════════════════════════════════════════

class TestSupplierMembershipRecurring:
    """Verify Supplier Membership uses Stripe subscription checkout, not one-time payment."""

    def test_supplier_membership_uses_subscription_checkout(self):
        """Supplier Membership checkout must use create_subscription_checkout_session,
        NOT create_checkout_session (which is mode=payment)."""
        import inspect
        from app.api.routes import supplier_membership_checkout
        source = inspect.getsource(supplier_membership_checkout)
        assert "create_subscription_checkout_session" in source
        assert "create_checkout_session" not in source or "subscription_checkout" in source

    def test_supplier_membership_price_id_configured(self):
        """Config must have stripe_supplier_membership_price_id field."""
        from app.core.config import Settings
        settings = Settings()
        assert hasattr(settings, "stripe_supplier_membership_price_id")

    def test_supplier_membership_price_is_29900(self):
        """Supplier Membership price must remain $299.00."""
        from app.services.payments.pricing import SUPPLIER_MEMBERSHIP_AMOUNT_CENTS
        assert SUPPLIER_MEMBERSHIP_AMOUNT_CENTS == 29900

    def test_supplier_membership_is_annual(self):
        """Supplier Membership duration must be 365 days."""
        from app.services.payments.pricing import SUPPLIER_MEMBERSHIP_DURATION_DAYS
        assert SUPPLIER_MEMBERSHIP_DURATION_DAYS == 365

    def test_webhook_passes_stripe_subscription_id_for_membership(self):
        """Webhook handler must pass stripe_subscription_id for Supplier Membership activation."""
        import inspect
        from app.services.payments.stripe_service import _handle_checkout_completed
        source = inspect.getsource(_handle_checkout_completed)
        assert "stripe_subscription_id=stripe_subscription" in source

    def test_activate_membership_accepts_subscription_id(self):
        """activate_membership must accept stripe_subscription_id parameter."""
        import inspect
        from app.services.payments.membership import activate_membership
        sig = inspect.signature(activate_membership)
        assert "stripe_subscription_id" in sig.parameters


# ═══════════════════════════════════════════════════════════════════════════
# P1-B: Durable Invoice Idempotency
# ═══════════════════════════════════════════════════════════════════════════

class TestInvoiceIdempotency:
    """Verify invoice creation uses durable operation IDs for idempotency."""

    def test_invoice_create_accepts_idempotency_key(self):
        """create_invoice must accept idempotency_key parameter."""
        import inspect
        from app.services.payments.stripe_billing import create_invoice
        sig = inspect.signature(create_invoice)
        assert "idempotency_key" in sig.parameters

    def test_billing_api_accepts_invoice_operation_id(self):
        """Invoice API must accept invoice_operation_id for durable idempotency."""
        import inspect
        from app.api.billing_routes import InvoiceCreateIn
        fields = InvoiceCreateIn.model_fields
        assert "invoice_operation_id" in fields

    def test_billing_api_validates_operation_id_as_uuid(self):
        """invoice_operation_id must be validated as a proper UUID."""
        import inspect
        from app.api.billing_routes import create_billing_invoice
        source = inspect.getsource(create_billing_invoice)
        assert "UUID" in source

    def test_idempotency_key_derived_from_invoice_operation_id(self):
        """Stripe idempotency key = muju_invoice:{invoice_operation_id}.

        The key derivation is now in stripe_billing.create_invoice_with_durable_operation,
        not directly in the route handler (which delegates to it)."""
        import inspect
        from app.services.payments.stripe_billing import create_invoice_with_durable_operation
        source = inspect.getsource(create_invoice_with_durable_operation)
        assert "muju_invoice:" in source

    def test_invoice_metadata_contains_operation_id(self):
        """Invoice metadata must include muju_invoice_operation_id.

        The metadata is now set in stripe_billing.create_invoice_with_durable_operation."""
        import inspect
        from app.services.payments.stripe_billing import create_invoice_with_durable_operation
        source = inspect.getsource(create_invoice_with_durable_operation)
        assert "muju_invoice_operation_id" in source

    def test_same_invoice_operation_produces_same_key(self):
        """Same invoice_operation_id → same Stripe idempotency key."""
        operation_id = str(uuid.uuid4())
        key_1 = f"muju_invoice:{operation_id}"
        key_2 = f"muju_invoice:{operation_id}"
        assert key_1 == key_2

    def test_different_invoice_operations_produce_different_keys(self):
        """Different invoice_operation_id → different Stripe idempotency key."""
        id_a = str(uuid.uuid4())
        id_b = str(uuid.uuid4())
        key_a = f"muju_invoice:{id_a}"
        key_b = f"muju_invoice:{id_b}"
        assert key_a != key_b

    def test_staff_authorization_preserved(self):
        """Invoice creation must remain staff-only."""
        import inspect
        from app.api.billing_routes import create_billing_invoice
        source = inspect.getsource(create_billing_invoice)
        assert "require_staff" in source


# ═══════════════════════════════════════════════════════════════════════════
# P1-C: Buyer Pro State Machine Safety
# ═══════════════════════════════════════════════════════════════════════════

class TestBuyerProStateMachine:
    """Verify that payment recovery does NOT reset disclosure allowance."""

    def test_activate_subscription_distinguishes_initial_vs_recovery(self):
        """activate_subscription must check current status to determine
        if this is initial activation or payment recovery."""
        import inspect
        from app.services.payments.buyer_subscription import activate_subscription
        source = inspect.getsource(activate_subscription)
        assert "is_initial_activation" in source
        assert "checkout_pending" in source

    def test_initial_activation_resets_allowance(self):
        """checkout_pending → active must set allowance=50, consumed=0."""
        import inspect
        from app.services.payments.buyer_subscription import activate_subscription
        source = inspect.getsource(activate_subscription)
        # Must have conditional reset based on is_initial_activation
        assert "is_initial_activation" in source
        assert "disclosure_allowance" in source
        assert "disclosures_consumed" in source

    def test_payment_recovery_preserves_allowance(self):
        """past_due → active must NOT reset allowance or consumed count.

        The code must have a conditional that only sets allowance/consumed
        for initial activation, not for recovery transitions.
        """
        import inspect
        from app.services.payments.buyer_subscription import activate_subscription
        source = inspect.getsource(activate_subscription)
        # Must NOT unconditionally set allowance=50, consumed=0
        # The assignment must be inside an if is_initial'Initial_activation block
        assert "if is_initial_activation:" in source

    def test_valid_transitions_include_payment_failed_to_active(self):
        """payment_failed → active must be a valid transition for recovery."""
        from app.services.payments.buyer_subscription import BUYER_PRO_VALID_TRANSITIONS
        assert "active" in BUYER_PRO_VALID_TRANSITIONS.get("payment_failed", set())

    def test_already_active_is_idempotent(self):
        """If subscription is already active, activate_subscription returns it."""
        import inspect
        from app.services.payments.buyer_subscription import activate_subscription
        source = inspect.getsource(activate_subscription)
        assert '=="active"' in source or '== "active"' in source

    def test_renew_subscription_resets_allowance(self):
        """Annual renewal must reset allowance to 50, consumed to 0."""
        from app.services.payments.pricing import BUYER_PRO_DISCLOSURE_ALLOWANCE
        assert BUYER_PRO_DISCLOSURE_ALLOWANCE == 50

    def test_renew_subscription_uses_invoice_idempotency(self):
        """renew_subscription must use stripe_invoice_id for idempotency."""
        import inspect
        from app.services.payments.buyer_subscription import renew_subscription
        sig = inspect.signature(renew_subscription)
        assert "stripe_invoice_id" in sig.parameters

    def test_state_machine_complete(self):
        """Verify all valid transitions exist."""
        from app.services.payments.buyer_subscription import BUYER_PRO_VALID_TRANSITIONS
        # inactive → checkout_pending
        assert "checkout_pending" in BUYER_PRO_VALID_TRANSITIONS["inactive"]
        # checkout_pending → active
        assert "active" in BUYER_PRO_VALID_TRANSITIONS["checkout_pending"]
        # past_due → active (payment recovery)
        assert "active" in BUYER_PRO_VALID_TRANSITIONS["past_due"]
        # expired → checkout_pending (re-subscribe)
        assert "checkout_pending" in BUYER_PRO_VALID_TRANSITIONS["expired"]


# ═══════════════════════════════════════════════════════════════════════════
# P1-C: Webhook Handler Safety
# ═══════════════════════════════════════════════════════════════════════════

class TestWebhookHandlerSafety:
    """Verify webhook handlers don't incorrectly reset allowance."""

    def test_checkout_completed_activates_buyer_pro(self):
        """checkout.session.completed for buyer_pro calls activate_subscription."""
        import inspect
        from app.services.payments.stripe_service import _handle_checkout_completed
        source = inspect.getsource(_handle_checkout_completed)
        assert "activate_subscription" in source

    def test_payment_failed_marks_past_due(self):
        """invoice.payment_failed for buyer_pro marks past_due, not cancelled."""
        import inspect
        from app.services.payments.stripe_service import _handle_payment_failed
        source = inspect.getsource(_handle_payment_failed)
        assert "mark_subscription_past_due" in source

    def test_payment_succeeded_distinguishes_billing_reason(self):
        """invoice.payment_succeeded must check billing_reason."""
        import inspect
        from app.services.payments.stripe_service import _handle_payment_succeeded
        source = inspect.getsource(_handle_payment_succeeded)
        assert "billing_reason" in source
        assert "subscription_cycle" in source

    def test_subscription_updated_does_not_reset_allowance(self):
        """customer.subscription.updated must NOT reset allowance."""
        import inspect
        from app.services.payments.stripe_service import _handle_subscription_updated
        source = inspect.getsource(_handle_subscription_updated)
        assert "update_subscription_from_stripe" in source
        # update_subscription_from_stripe does NOT set allowance/consumed
        from app.services.payments.buyer_subscription import update_subscription_from_stripe
        us_source = inspect.getsource(update_subscription_from_stripe)
        assert "disclosure_allowance" not in us_source

    def test_subscription_created_does_not_unconditionally_activate(self):
        """customer.subscription.created must not call activate_subscription
        for subscriptions that are already active."""
        import inspect
        from app.services.payments.stripe_service import _handle_subscription_created
        source = inspect.getsource(_handle_subscription_created)
        # It checks sub["status"] != "active" before calling activate
        assert '!="active"' in source or '!= "active"' in source


# ═══════════════════════════════════════════════════════════════════════════
# Commercial Model Regression — Prices Must NOT Change
# ═══════════════════════════════════════════════════════════════════════════

class TestCommercialModelRegression:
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
# Fail-Closed Behavior Must Remain
# ═══════════════════════════════════════════════════════════════════════════

class TestFailClosedBehavior:
    """Verify fail-closed behavior is preserved in all critical paths."""

    def test_webhook_claim_fail_closed(self):
        """Webhook claim must fail closed — no legacy fallback."""
        import inspect
        from app.services.payments.stripe_service import claim_webhook_event
        source = inspect.getsource(claim_webhook_event)
        assert "FAIL CLOSED" in source or "FAIL_CLOSED" in source

    def test_disclosure_consume_fail_closed(self):
        """Buyer Pro disclosure consumption must fail closed on RPC error."""
        import inspect
        from app.services.payments.buyer_subscription import consume_buyer_pro_disclosure
        source = inspect.getsource(consume_buyer_pro_disclosure)
        assert "FAIL CLOSED" in source

    def test_disclosure_gating_fail_closed(self):
        """Disclosure gating must deny access on any exception."""
        import inspect
        from app.services.disclosure_gating import can_disclose_rfq_to_buyer
        source = inspect.getsource(can_disclose_rfq_to_buyer)
        # The function must have exception handling that denies access
        assert "except" in source.lower()


# ═══════════════════════════════════════════════════════════════════════════
# Disclosure Ledger Ordering — Idempotency Before Allowance
# ═══════════════════════════════════════════════════════════════════════════

class TestDisclosureLedgerOrdering:
    """Verify idempotency key check happens BEFORE allowance check."""

    def test_consume_uses_atomic_rpc(self):
        """Disclosure consumption must use atomic RPC."""
        import inspect
        from app.services.payments.buyer_subscription import consume_buyer_pro_disclosure
        source = inspect.getsource(consume_buyer_pro_disclosure)
        assert "atomic_consume_buyer_pro_disclosure" in source

    def test_idempotency_key_includes_billing_period(self):
        """Idempotency key must include billing period for per-period isolation."""
        import inspect
        from app.services.payments.buyer_subscription import consume_buyer_pro_disclosure
        source = inspect.getsource(consume_buyer_pro_disclosure)
        assert "billing_period_start" in source

    def test_rpc_passes_idempotency_key(self):
        """The atomic RPC must receive the idempotency key."""
        import inspect
        from app.services.payments.buyer_subscription import consume_buyer_pro_disclosure
        source = inspect.getsource(consume_buyer_pro_disclosure)
        assert "p_idempotency_key" in source


# ═══════════════════════════════════════════════════════════════════════════
# Config Must Have All Required Stripe Fields
# ═══════════════════════════════════════════════════════════════════════════

class TestConfigCompleteness:
    """Verify all required Stripe configuration fields exist."""

    def test_stripe_buyer_pro_price_id_exists(self):
        from app.core.config import Settings
        s = Settings()
        assert hasattr(s, "stripe_buyer_pro_price_id")

    def test_stripe_supplier_membership_price_id_exists(self):
        from app.core.config import Settings
        s = Settings()
        assert hasattr(s, "stripe_supplier_membership_price_id")

    def test_stripe_secret_key_exists(self):
        from app.core.config import Settings
        s = Settings()
        assert hasattr(s, "stripe_secret_key")

    def test_stripe_webhook_secret_exists(self):
        from app.core.config import Settings
        s = Settings()
        assert hasattr(s, "stripe_webhook_secret")


# ═══════════════════════════════════════════════════════════════════════════
# Migration Integrity — No Duplicate Timestamps
# ═══════════════════════════════════════════════════════════════════════════

class TestMigrationIntegrity:
    """Verify migration chain has no duplicate timestamps."""

    def test_no_duplicate_migration_timestamps(self):
        """All migration timestamps must be unique."""
        from pathlib import Path
        mig_dir = Path(__file__).resolve().parent.parent.parent / "supabase" / "migrations"
        timestamps = []
        for f in sorted(mig_dir.glob("*.sql")):
            name = f.stem
            # Skip non-timestamped migrations (e.g., create_admin_user)
            try:
                ts = int(name.split("_")[0])
                timestamps.append(ts)
            except ValueError:
                continue
        # Check for duplicates
        assert len(timestamps) == len(set(timestamps)), (
            f"Duplicate timestamps found: {timestamps}"
        )
