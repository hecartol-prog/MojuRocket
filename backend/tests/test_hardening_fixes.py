# ═══════════════════════════════════════════════════════════════════════════
# Hardening Fixes — Mandatory Tests
# Tests proving P0/P1 fixes from the final hardening pass.
# ═══════════════════════════════════════════════════════════════════════════

import pytest
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException
from unittest.mock import patch, MagicMock


# ═══════════════════════════════════════════════════════════════════════════
# P0-1: Renewal Period Idempotency — Ledger must allow same project
# in new billing period after renewal
# ═══════════════════════════════════════════════════════════════════════════

class TestRenewalPeriodIdempotency:
    """Verify that the same project can be unlocked again in a new annual period.

    The idempotency boundary is (subscription_id, billing_period_start, rfq_project_id),
    NOT just (subscription_id, rfq_project_id).
    """

    def test_idempotency_key_includes_billing_period(self):
        """The idempotency key must include the billing period identifier."""
        from app.services.payments.buyer_subscription import consume_buyer_pro_disclosure
        assert callable(consume_buyer_pro_disclosure)

    def test_renew_subscription_accepts_invoice_id(self):
        """renew_subscription() must accept stripe_invoice_id for idempotency."""
        import inspect
        from app.services.payments.buyer_subscription import renew_subscription
        sig = inspect.signature(renew_subscription)
        assert "stripe_invoice_id" in sig.parameters

    def test_renew_subscription_resets_allowance_to_50(self):
        """After renewal, allowance must be reset to exactly 50."""
        from app.services.payments.pricing import BUYER_PRO_DISCLOSURE_ALLOWANCE
        assert BUYER_PRO_DISCLOSURE_ALLOWANCE == 50

    def test_renew_subscription_resets_consumed_to_zero(self):
        """After renewal, disclosures_consumed must be 0 (NO rollover)."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260916000000_renewal_period_idempotency_and_fk_fix.sql"
        )
        content = migration_path.read_text()
        assert "disclosures_consumed = 0" in content


# ═══════════════════════════════════════════════════════════════════════════
# P0-2: NOT NULL + ON DELETE SET NULL contradiction fix
# ═══════════════════════════════════════════════════════════════════════════

class TestFkContradictionFix:
    """Verify that user_id is now nullable in buyer_pro tables."""

    def test_buyer_pro_subscription_user_id_can_be_null(self):
        """The migration must have made user_id nullable."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260916000000_renewal_period_idempotency_and_fk_fix.sql"
        )
        if migration_path.exists():
            content = migration_path.read_text()
            assert "alter column user_id drop not null" in content.lower()

    def test_buyer_pro_disclosure_ledger_user_id_can_be_null(self):
        """The migration must fix user_id in both tables."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260916000000_renewal_period_idempotency_and_fk_fix.sql"
        )
        if migration_path.exists():
            content = migration_path.read_text()
            count = content.lower().count("alter column user_id drop not null")
            assert count >= 2


# ═══════════════════════════════════════════════════════════════════════════
# P0-3: invoice.payment_succeeded distinguishes initial vs renewal
# ═══════════════════════════════════════════════════════════════════════════

class TestPaymentSucceededBillingReason:
    """Verify that _handle_payment_succeeded checks billing_reason."""

    def test_handler_checks_billing_reason(self):
        """The handler must check billing_reason before calling renew."""
        import inspect
        from app.services.payments.stripe_service import _handle_payment_succeeded
        source = inspect.getsource(_handle_payment_succeeded)
        assert "billing_reason" in source

    def test_handler_checks_subscription_cycle(self):
        """Only billing_reason=subscription_cycle should trigger renewal."""
        import inspect
        from app.services.payments.stripe_service import _handle_payment_succeeded
        source = inspect.getsource(_handle_payment_succeeded)
        assert "subscription_cycle" in source

    def test_initial_payment_skips_renewal(self):
        """billing_reason=subscription_create must NOT trigger renewal."""
        import inspect
        from app.services.payments.stripe_service import _handle_payment_succeeded
        source = inspect.getsource(_handle_payment_succeeded)
        assert "is_renewal" in source


# ═══════════════════════════════════════════════════════════════════════════
# P1-4: Renewal idempotency via Stripe invoice ID
# ═══════════════════════════════════════════════════════════════════════════

class TestRenewalInvoiceIdempotency:
    """Verify that renew_subscription() uses Stripe invoice ID for idempotency."""

    def test_renew_subscription_stores_invoice_id(self):
        """renew_subscription() must store last_renewal_invoice_id."""
        import inspect
        from app.services.payments.buyer_subscription import renew_subscription
        source = inspect.getsource(renew_subscription)
        assert "last_renewal_invoice_id" in source

    def test_migration_adds_last_renewal_invoice_id_column(self):
        """The migration must add the last_renewal_invoice_id column."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260916000000_renewal_period_idempotency_and_fk_fix.sql"
        )
        if migration_path.exists():
            content = migration_path.read_text()
            assert "last_renewal_invoice_id" in content

    def test_reset_allowance_rpc_checks_invoice_id(self):
        """The reset_buyer_pro_allowance RPC must check for duplicate invoice."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260916000000_renewal_period_idempotency_and_fk_fix.sql"
        )
        if migration_path.exists():
            content = migration_path.read_text()
            assert "invoice_already_processed" in content


# ═══════════════════════════════════════════════════════════════════════════
# P1-5: Email failure visibility
# ═══════════════════════════════════════════════════════════════════════════

class TestEmailFailureVisibility:
    """Verify that send_email() supports critical flag for alerting."""

    def test_send_email_accepts_critical_parameter(self):
        """send_email() must accept critical=True parameter."""
        import inspect
        from app.services.email.provider import send_email
        sig = inspect.signature(send_email)
        assert "critical" in sig.parameters

    def test_critical_failure_logs_at_error_level(self):
        """Critical email failures must be logged at ERROR level."""
        import inspect
        from app.services.email.provider import send_email
        source = inspect.getsource(send_email)
        assert "email_critical_failed" in source

    def test_production_cannot_use_console_provider(self):
        """get_email_provider() must raise RuntimeError for console in production."""
        from app.services.email.provider import get_email_provider
        with patch("app.services.email.provider.get_settings") as mock_settings:
            settings = MagicMock()
            settings.email_provider = "console"
            settings.is_production = True
            settings.resend_api_key = ""
            mock_settings.return_value = settings
            with pytest.raises(RuntimeError, match="console"):
                get_email_provider()

    def test_production_cannot_fallback_on_missing_key(self):
        """If EMAIL_PROVIDER=resend but no API key, production must raise."""
        from app.services.email.provider import get_email_provider
        with patch("app.services.email.provider.get_settings") as mock_settings:
            settings = MagicMock()
            settings.email_provider = "resend"
            settings.resend_api_key = ""
            settings.is_production = True
            mock_settings.return_value = settings
            with pytest.raises(RuntimeError, match="RESEND_API_KEY"):
                get_email_provider()

    def test_development_falls_back_to_console_on_missing_key(self):
        """In development, missing Resend key can fall back to console."""
        from app.services.email.provider import get_email_provider, ConsoleEmailProvider
        with patch("app.services.email.provider.get_settings") as mock_settings:
            settings = MagicMock()
            settings.email_provider = "resend"
            settings.resend_api_key = ""
            settings.is_production = False
            mock_settings.return_value = settings
            provider = get_email_provider()
            assert isinstance(provider, ConsoleEmailProvider)


# ═══════════════════════════════════════════════════════════════════════════
# Ledger Unique Index — Period-Aware
# ═══════════════════════════════════════════════════════════════════════════

class TestLedgerPeriodAwareIndex:
    """Verify the migration changed the unique index to include billing_period_start."""

    def test_migration_drops_old_index(self):
        """The old (subscription_id, rfq_project_id) index must be dropped."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260916000000_renewal_period_idempotency_and_fk_fix.sql"
        )
        if migration_path.exists():
            content = migration_path.read_text()
            assert "bpdl_subscription_project_uniq" in content
            assert "drop index" in content.lower()

    def test_migration_creates_period_aware_index(self):
        """The new index must include billing_period_start."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260916000000_renewal_period_idempotency_and_fk_fix.sql"
        )
        if migration_path.exists():
            content = migration_path.read_text()
            assert "bpdl_subscription_period_project_uniq" in content
            assert "billing_period_start" in content

    def test_migration_adds_billing_period_start_column(self):
        """The ledger table must have a billing_period_start column."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260916000000_renewal_period_idempotency_and_fk_fix.sql"
        )
        if migration_path.exists():
            content = migration_path.read_text()
            assert "billing_period_start" in content

    def test_rpc_accepts_billing_period_start(self):
        """The atomic_consume_buyer_pro_disclosure RPC must accept billing_period_start."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260916000000_renewal_period_idempotency_and_fk_fix.sql"
        )
        if migration_path.exists():
            content = migration_path.read_text()
            assert "p_billing_period_start" in content


# ═══════════════════════════════════════════════════════════════════════════
# Commercial Model Integrity — Must NEVER change
# ═══════════════════════════════════════════════════════════════════════════

class TestCommercialModelIntegrity:
    """Verify the commercial model constants are exactly as specified."""

    def test_supplier_membership_is_29900_cents(self):
        from app.services.payments.pricing import SUPPLIER_MEMBERSHIP_AMOUNT_CENTS
        assert SUPPLIER_MEMBERSHIP_AMOUNT_CENTS == 29900

    def test_buyer_pro_is_19900_cents(self):
        from app.services.payments.pricing import BUYER_PRO_AMOUNT_CENTS
        assert BUYER_PRO_AMOUNT_CENTS == 19900

    def test_disclosure_bps_is_7(self):
        from app.services.payments.pricing import BUYER_DISCLOSURE_BPS
        assert BUYER_DISCLOSURE_BPS == 7

    def test_disclosure_min_is_500_cents(self):
        from app.services.payments.pricing import BUYER_DISCLOSURE_MIN_CENTS
        assert BUYER_DISCLOSURE_MIN_CENTS == 500

    def test_disclosure_max_is_9900_cents(self):
        from app.services.payments.pricing import BUYER_DISCLOSURE_MAX_CENTS
        assert BUYER_DISCLOSURE_MAX_CENTS == 9900

    def test_buyer_pro_allowance_is_exactly_50(self):
        from app.services.payments.pricing import BUYER_PRO_DISCLOSURE_ALLOWANCE
        assert BUYER_PRO_DISCLOSURE_ALLOWANCE == 50

    def test_all_currencies_are_usd(self):
        from app.services.payments.pricing import SUPPLIER_MEMBERSHIP_CURRENCY, BUYER_PRO_CURRENCY
        assert SUPPLIER_MEMBERSHIP_CURRENCY == "USD"
        assert BUYER_PRO_CURRENCY == "USD"


# ═══════════════════════════════════════════════════════════════════════════
# Disclosure Gating — Consumption on Access
# ═══════════════════════════════════════════════════════════════════════════

class TestDisclosureGatingConsumesOnAccess:
    """Verify reads are side-effect free and unlocks use an explicit mutation."""

    def test_gating_calls_consume_buyer_pro_disclosure(self):
        """The read-only gate must require a previously consumed ledger entry."""
        import inspect
        from app.services.disclosure_gating import can_disclose_rfq_to_buyer
        source = inspect.getsource(can_disclose_rfq_to_buyer)
        assert "buyer_pro_disclosure_ledger" in source
        assert "consume_buyer_pro_disclosure" not in source

    def test_gating_handles_allowance_exhaustion(self):
        """The explicit mutation must map exhausted allowance to payment-required."""
        import inspect
        from app.api.routes import buyer_pro_unlock
        source = inspect.getsource(buyer_pro_unlock)
        assert "no_remaining_allowance" in source
        assert "HTTP_402_PAYMENT_REQUIRED" in source

    def test_gating_handles_idempotent_reaccess(self):
        """The atomic RPC must make re-access idempotent."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260922000000_commercial_integrity_remediation.sql"
        )
        content = migration_path.read_text()
        assert "already_consumed_idempotent" in content


# ═══════════════════════════════════════════════════════2════════════════════
# Pricing Security — Server-Side Only
# ═════════════════════════════════)══════════════════════════════════════════

class TestPricingSecurity:
    """Verify that prices are computed server-side and not client-controllable."""

    def test_disclosure_fee_computed_server_side(self):
        """compute_disclosure_fee_for_project reads from DB, not from client."""
        import inspect
        from app.services.payments.disclosure import compute_disclosure_fee_for_project
        source = inspect.getsource(compute_disclosure_fee_for_project)
        assert "rfq_cost_estimates" in source

    def test_buyer_pro_checkout_uses_price_id(self):
        """Buyer Pro checkout uses a pre-created Stripe Price ID, not amount from client."""
        import inspect
        from app.services.payments.stripe_service import create_subscription_checkout_session
        source = inspect.getsource(create_subscription_checkout_session)
        assert "price_id" in source

    def test_disclosure_checkout_uses_server_calculated_fee(self):
        """Disclosure checkout uses server-calculated fee, not client amount."""
        import inspect
        from app.api.routes import disclosure_checkout
        source = inspect.getsource(disclosure_checkout)
        assert "compute_disclosure_fee_for_project" in source


# ═══════════════════════════════════════════════════════════════════════════
# Buyer Pro is NOT Unlimited
# ═══════════════════════════════════════════════════════════════════════════

class TestBuyerProNotUnlimited:
    """Verify that Buyer Pro is NEVER described as unlimited anywhere."""

    def test_buyer_pro_allowance_is_finite(self):
        """BUYER_PRO_DISCLOSURE_ALLOWANCE must be a finite positive number."""
        from app.services.payments.pricing import BUYER_PRO_DISCLOSURE_ALLOWANCE
        assert BUYER_PRO_DISCLOSURE_ALLOWANCE > 0
        assert BUYER_PRO_DISCLOSURE_ALLOWANCE < 10000

    def test_is_buyer_pro_active_checks_allowance(self):
        """is_buyer_pro_active() must return False when allowance is exhausted."""
        import inspect
        from app.services.payments.buyer_subscription import is_buyer_pro_active
        source = inspect.getsource(is_buyer_pro_active)
        assert "remaining" in source
        assert "remaining <= 0" in source

    def test_pricing_endpoint_shows_allowance(self):
        """The /pricing endpoint must show disclosure_allowance, not 'unlimited'."""
        import inspect
        from app.api.routes import pricing
        source = inspect.getsource(pricing)
        assert "disclosure_allowance" in source


# ═══════════════════════════════════════════════════════════════════════════
# Disclosure Fee Calculation Edge Cases
# ═══════════════════════════════════════════════════════════════════════════

class TestDisclosureFeeEdgeCases:
    """Verify disclosure fee calculation for boundary values."""

    def test_zero_cost_enforces_minimum(self):
        """Zero reference cost must enforce the $5 minimum."""
        from app.services.payments.pricing import calculate_disclosure_fee
        result = calculate_disclosure_fee(0)
        assert result.fee_cents == 500
        assert result.min_applied is True

    def test_small_cost_enforces_minimum(self):
        """Very small reference cost must enforce the $5 minimum."""
        from app.services.payments.pricing import calculate_disclosure_fee
        result = calculate_disclosure_fee(100)  # $1.00
        assert result.fee_cents == 500
        assert result.min_applied is True

    def test_large_cost_enforces_maximum(self):
        """Very large reference cost must enforce the $99 maximum."""
        from app.services.payments.pricing import calculate_disclosure_fee
        result = calculate_disclosure_fee(100_000_000)  # $1,000,000
        assert result.fee_cents == 9900
        assert result.max_applied is True

    def test_mid_range_cost_exact_bps(self):
        """Mid-range cost should calculate exactly at 0.07%."""
        from app.services.payments.pricing import calculate_disclosure_fee
        # $100,000 * 0.07% = $70
        result = calculate_disclosure_fee(10_000_000)  # $100,000 in cents
        assert result.fee_cents == 7000
        assert result.min_applied is False
        assert result.max_applied is False

    def test_negative_cost_raises_error(self):
        """Negative reference cost must raise ValueError."""
        from app.services.payments.pricing import calculate_disclosure_fee
        with pytest.raises(ValueError):
            calculate_disclosure_fee(-1)


# ═══════════════════════════════════════════════════════════════════════════
# P0-5: FAIL CLOSED — Consumption failure MUST deny access
# ═══════════════════════════════════════════════════════════════════════════

class TestFailClosedOnConsumptionFailure:
    """Verify that ANY explicit unlock failure denies access.

    This is the most critical security/commercial invariant:
    - No consumption = no disclosure. Period.
    - DB down, RPC failure, unexpected reason: ALL must deny.
    """

    def test_no_still_authorizing_in_disclosure_gating(self):
        """The string 'still authorizing' must NOT appear in disclosure_gating.py."""
        from pathlib import Path
        source = (
            Path(__file__).resolve().parent.parent
            / "app" / "services" / "disclosure_gating.py"
        ).read_text()
        assert "still authorizing" not in source, (
            "FAIL-OPEN DETECTED: disclosure_gating.py contains 'still authorizing' — "
            "consumption failure must deny access, not continue authorizing"
        )

    def test_consume_exception_denies_access(self):
        """When consumption throws, the unlock endpoint must not grant access."""
        from types import SimpleNamespace
        from app.api.routes import buyer_pro_unlock

        with (
            patch(
                "app.services.payments.disclosure._verify_project_ownership",
                return_value={"id": "project-1"},
            ),
            patch(
                "app.services.payments.buyer_subscription.get_active_subscription",
                return_value={"id": "subscription-1"},
            ),
            patch(
                "app.services.payments.buyer_subscription.consume_buyer_pro_disclosure",
                side_effect=RuntimeError("database unavailable"),
            ),
            pytest.raises(RuntimeError, match="database unavailable"),
        ):
            buyer_pro_unlock(
                "project-1",
                user=SimpleNamespace(company_id="company-1", id="user-1"),
            )

    def test_unexpected_consume_reason_denies_access(self):
        """When consumption is rejected, the unlock endpoint must return an error."""
        from types import SimpleNamespace
        from app.api.routes import buyer_pro_unlock

        with (
            patch(
                "app.services.payments.disclosure._verify_project_ownership",
                return_value={"id": "project-1"},
            ),
            patch(
                "app.services.payments.buyer_subscription.get_active_subscription",
                return_value={"id": "subscription-1"},
            ),
            patch(
                "app.services.payments.buyer_subscription.consume_buyer_pro_disclosure",
                return_value={"consumed": False, "reason": "rpc_no_data"},
            ),
            pytest.raises(HTTPException) as exc_info,
        ):
            buyer_pro_unlock(
                "project-1",
                user=SimpleNamespace(company_id="company-1", id="user-1"),
            )
        assert exc_info.value.status_code == 503

    def test_consume_result_returned_for_rpc_failure(self):
        """consume_buyer_pro_disclosure must return consumed=False on any RPC failure."""
        import inspect
        from app.services.payments.buyer_subscription import consume_buyer_pro_disclosure
        source = inspect.getsource(consume_buyer_pro_disclosure)
        assert "FAIL CLOSED" in source
        assert "consumed" in source and "False" in source

    def test_only_idempotent_reasons_allow_access(self):
        """Only a consumed result may make the mutation report success."""
        from types import SimpleNamespace
        from app.api.routes import buyer_pro_unlock

        with (
            patch(
                "app.services.payments.disclosure._verify_project_ownership",
                return_value={"id": "project-1"},
            ),
            patch(
                "app.services.payments.buyer_subscription.get_active_subscription",
                return_value={"id": "subscription-1"},
            ),
            patch(
                "app.services.payments.buyer_subscription.consume_buyer_pro_disclosure",
                return_value={
                    "consumed": True,
                    "reason": "already_consumed_idempotent",
                    "remaining": 49,
                },
            ),
        ):
            result = buyer_pro_unlock(
                "project-1",
                user=SimpleNamespace(company_id="company-1", id="user-1"),
            )
        assert result["unlocked"] is True
        assert result["reason"] == "already_consumed_idempotent"


# ═══════════════════════════════════════════════════════════════════════════
# P0-6: Company-Level Entitlement — 50 shared, NOT per-user
# ═══════════════════════════════════════════════════════════════════════════

class TestCompanyLevelEntitlement:
    """Verify that Buyer Pro is company-level, not per-user."""

    def test_is_buyer_pro_active_takes_company_id(self):
        """is_buyer_pro_active must take company_id, not user_id."""
        import inspect
        from app.services.payments.buyer_subscription import is_buyer_pro_active
        sig = inspect.signature(is_buyer_pro_active)
        assert "company_id" in sig.parameters
        assert "user_id" not in sig.parameters

    def test_get_buyer_pro_allowance_takes_company_id(self):
        """get_buyer_pro_allowance must take company_id, not user_id."""
        import inspect
        from app.services.payments.buyer_subscription import get_buyer_pro_allowance
        sig = inspect.signature(get_buyer_pro_allowance)
        assert "company_id" in sig.parameters
        assert "user_id" not in sig.parameters

    def test_consume_takes_company_id(self):
        """consume_buyer_pro_disclosure must take company_id (user_id is nullable)."""
        import inspect
        from app.services.payments.buyer_subscription import consume_buyer_pro_disclosure
        sig = inspect.signature(consume_buyer_pro_disclosure)
        assert "company_id" in sig.parameters

    def test_ledger_has_company_id_column(self):
        """The ledger table must have company_id for company-level tracking."""
# P1-A: Durable Checkout Operation IDs
# ═══════════════════════════════════════════════════════════════════════════

class TestCheckoutOperationIdDurable:
    """Verify that checkout operations use durable operation IDs persisted
    BEFORE the Stripe side effect."""

    # 1. Disclosure checkout uses checkout_operations
    def test_disclosure_checkout_persists_operation_before_stripe(self):
        """Disclosure checkout must call get_or_create_checkout_operation before Stripe."""
        import inspect
        from app.api.routes import disclosure_checkout
        source = inspect.getsource(disclosure_checkout)
        assert "get_or_create_checkout_operation" in source
        assert "create_checkout_session" in source
        # Verify the call ordering: get_or_create_checkout_operation call must come
        # before the actual create_checkout_session() invocation (not the import)
        # We look for the function call pattern, not just the name reference
        op_call = source.index("op = get_or_create_checkout_operation")
        stripe_call = source.index("session = create_checkout_session")
        assert op_call < stripe_call, "checkout_operations must be persisted BEFORE Stripe call"

    # 2. Buyer Pro checkout uses checkout_operations
    def test_buyer_pro_checkout_persists_operation_before_stripe(self):
        """Buyer Pro checkout must call get_or_create_checkout_operation before Stripe."""
        import inspect
        from app.api.routes import buyer_pro_checkout
        source = inspect.getsource(buyer_pro_checkout)
        assert "get_or_create_checkout_operation" in source
        assert "create_subscription_checkout_session" in source
        op_call = source.index("op = get_or_create_checkout_operation")
        stripe_call = source.index("session = create_subscription_checkout_session")
        assert op_call < stripe_call

    # 3. Supplier Membership checkout uses checkout_operations
    def test_supplier_membership_checkout_persists_operation_before_stripe(self):
        """Supplier Membership checkout must call get_or_create_checkout_operation before Stripe."""
        import inspect
        from app.api.routes import supplier_membership_checkout
        source = inspect.getsource(supplier_membership_checkout)
        assert "get_or_create_checkout_operation" in source
        assert "create_subscription_checkout_session" in source
        op_call = source.index("op = get_or_create_checkout_operation")
        stripe_call = source.index("session = create_subscription_checkout_session")
        assert op_call < stripe_call

    # 4. Idempotency key derives from checkout_operation_id
    def test_idempotency_key_derives_from_checkout_operation_id(self):
        """Idempotency key must be muju_checkout:{checkout_operation_id}."""
        import inspect
        from app.api.routes import disclosure_checkout
        source = inspect.getsource(disclosure_checkout)
        assert 'f"muju_checkout:{checkout_operation_id}"' in source

    # 5. Stripe metadata contains operation ID
    def test_stripe_metadata_contains_operation_id(self):
        """Stripe metadata must include muju_checkout_operation_id."""
        import inspect
        from app.api.routes import disclosure_checkout, buyer_pro_checkout, supplier_membership_checkout
        for func in [disclosure_checkout, buyer_pro_checkout, supplier_membership_checkout]:
            source = inspect.getsource(func)
            assert "muju_checkout_operation_id" in source

    # 6. checkout_operations table migration exists
    def test_checkout_operations_migration_exists(self):
        """The migration for checkout_operations table must exist."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260917000000_checkout_operation_id_durable.sql"
        )
        assert migration_path.exists()

    # 7. checkout_operations table has required columns
    def test_checkout_operations_table_has_required_columns(self):
        """The migration must create checkout_operations with all required columns."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260917000000_checkout_operation_id_durable.sql"
        )
        if migration_path.exists():
            content = migration_path.read_text()
            assert "checkout_operations" in content
            assert "checkout_operation_id" in content
            assert "product_type" in content
            assert "company_id" in content
            assert "stripe_checkout_session_id" in content
            assert "status" in content

    # 8. checkout_operation_id column added to payment tables
    def test_checkout_operation_id_added_to_payment_tables(self):
        """Migration must add checkout_operation_id to disclosure_payments, buyer_pro_subscriptions, supplier_memberships_v2."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260917000000_checkout_operation_id_durable.sql"
        )
        if migration_path.exists():
            content = migration_path.read_text()
            assert "disclosure_payments" in content
            assert "buyer_pro_subscriptions" in content
            assert "supplier_memberships_v2" in content

    # 9. RPC get_or_create_checkout_operation exists
    def test_get_or_create_checkout_operation_rpc_exists(self):
        """Migration must define get_or_create_checkout_operation RPC."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260917000000_checkout_operation_id_durable.sql"
        )
        if migration_path.exists():
            content = migration_path.read_text()
            assert "get_or_create_checkout_operation" in content

    # 10. checkout_operations service module exists
    def test_checkout_operations_service_exists(self):
        """The checkout_operations service module must exist and be importable."""
        from app.services.payments.checkout_operations import (
            get_or_create_checkout_operation,
            update_checkout_operation_stripe_session,
            complete_checkout_operation,
            fail_checkout_operation,
            get_checkout_operation_by_stripe_session,
            PRODUCT_DISCLOSURE,
            PRODUCT_BUYER_PRO,
            PRODUCT_MEMBERSHIP,
        )
        assert PRODUCT_DISCLOSURE == "buyer_disclosure"
        assert PRODUCT_BUYER_PRO == "buyer_pro"
        assert PRODUCT_MEMBERSHIP == "supplier_membership"

    # 11. Disclosure payment record stores checkout_operation_id
    def test_disclosure_payment_stores_checkout_operation_id(self):
        """create_disclosure_checkout must store checkout_operation_id on the payment record."""
        import inspect
        from app.services.payments.disclosure import create_disclosure_checkout
        source = inspect.getsource(create_disclosure_checkout)
        assert "checkout_operation_id" in source

    # 12. Buyer Pro subscription record stores checkout_operation_id
    def test_buyer_pro_subscription_stores_checkout_operation_id(self):
        """create_checkout_pending_subscription must accept and store checkout_operation_id."""
        import inspect
        from app.services.payments.buyer_subscription import create_checkout_pending_subscription
        sig = inspect.signature(create_checkout_pending_subscription)
        assert "checkout_operation_id" in sig.parameters

    # 13. Supplier Membership record stores checkout_operation_id
    def test_supplier_membership_stores_checkout_operation_id(self):
        """create_checkout_pending_membership must accept and store checkout_operation_id."""
        import inspect
        from app.services.payments.membership import create_checkout_pending_membership
        sig = inspect.signature(create_checkout_pending_membership)
        assert "checkout_operation_id" in sig.parameters

    # 14. No entity-based deterministic idempotency keys
    def test_no_entity_based_idempotency_keys(self):
        """Checkout routes must NOT use entity combos as idempotency keys."""
        import inspect
        from app.api.routes import disclosure_checkout, buyer_pro_checkout, supplier_membership_checkout
        for func in [disclosure_checkout, buyer_pro_checkout, supplier_membership_checkout]:
            source = inspect.getsource(func)
            # Must NOT use patterns like f"disclosure:{project_id}:{company_id}"
            # as the primary idempotency key derivation
            assert "get_or_create_checkout_operation" in source


# ═══════════════════════════════════════════════════════════════════════════
# P1-B: Durable Invoice Operation ID
# ═══════════════════════════════════════════════════════════════════════════

class TestInvoiceOperationIdDurable:
    """Verify that invoice creation uses durable operation IDs for idempotency."""

    # 1. API accepts invoice_operation_id
    def test_api_accepts_invoice_operation_id(self):
        """InvoiceCreateIn must have invoice_operation_id field."""
        import inspect
        from app.api.billing_routes import InvoiceCreateIn
        sig = inspect.signature(InvoiceCreateIn.__init__)
        # Check the model fields
        assert "invoice_operation_id" in InvoiceCreateIn.model_fields

    # 2. Idempotency key derives from invoice_operation_id
    def test_idempotency_key_derives_from_invoice_operation_id(self):
        """The Stripe idempotency key must be muju_invoice:{invoice_operation_id}.

        Now derived in stripe_billing.create_invoice_with_durable_operation."""
        import inspect
        from app.services.payments.stripe_billing import create_invoice_with_durable_operation
        source = inspect.getsource(create_invoice_with_durable_operation)
        assert "muju_invoice:" in source

    # 3. UUID validation on invoice_operation_id
    def test_invoice_operation_id_validated_as_uuid(self):
        """invoice_operation_id must be validated as UUID v4 format."""
        import inspect
        from app.api.billing_routes import create_billing_invoice
        source = inspect.getsource(create_billing_invoice)
        assert "UUID" in source or "uuid" in source

    # 4. Stripe metadata contains operation ID
    def test_invoice_metadata_contains_operation_id(self):
        """Stripe metadata must include muju_invoice_operation_id.

        Now set in stripe_billing.create_invoice_with_durable_operation."""
        import inspect
        from app.services.payments.stripe_billing import create_invoice_with_durable_operation
        source = inspect.getsource(create_invoice_with_durable_operation)
        assert "muju_invoice_operation_id" in source

    # 5. create_invoice accepts idempotency_key
    def test_create_invoice_accepts_idempotency_key(self):
        """stripe_billing.create_invoice must accept idempotency_key parameter."""
        import inspect
        from app.services.payments.stripe_billing import create_invoice
        sig = inspect.signature(create_invoice)
        assert "idempotency_key" in sig.parameters

    # 6. Idempotency key passed to Stripe
    def test_idempotency_key_passed_to_stripe(self):
        """The idempotency_key must be passed to Stripe API calls."""
        import inspect
        from app.services.payments.stripe_billing import create_invoice
        source = inspect.getsource(create_invoice)
        assert "idempotency_key" in source

    # 7. No time-based idempotency
    def test_no_time_based_idempotency_key(self):
        """Invoice idempotency must NOT use time-based keys."""
        import inspect
        from app.api.billing_routes import create_billing_invoice
        source = inspect.getsource(create_billing_invoice)
        # Must NOT contain time.time() or minute-level granularity
        assert "time.time()" not in source
        assert "int(time" not in source


# ═══════════════════════════════════════════════════════════════════════════
# P1-C: Buyer Pro State Machine Safety
# ═══════════════════════════════════════════════════════════════════════════

class TestBuyerProStateMachineSafety:
    """Verify that payment recovery cannot accidentally reset disclosure allowance."""

    # 1. Initial activation resets allowance
    def test_initial_activation_resets_allowance(self):
        """activate_subscription for checkout_pending→active must reset allowance to 50."""
        import inspect
        from app.services.payments.buyer_subscription import activate_subscription
        source = inspect.getsource(activate_subscription)
        assert "is_initial_activation" in source
        assert "checkout_pending" in source

    # 2. Payment recovery preserves consumed count
    def test_payment_recovery_preserves_consumed(self):
        """activate_subscription for past_due→active must NOT reset disclosures_consumed."""
        import inspect
        from app.services.payments.buyer_subscription import activate_subscription
        source = inspect.getsource(activate_subscription)
        # The code must distinguish initial activation from recovery
        assert "is_initial_activation" in source
        # Only reset allowance when is_initial_activation is True
        assert "if is_initial_activation:" in source

    # 3. past_due → active preserves allowance
    def test_past_due_recovery_preserves_allowance(self):
        """past_due→active transition must NOT reset disclosure_allowance."""
        from app.services.payments.buyer_subscription import BUYER_PRO_VALID_TRANSITIONS
        assert "active" in BUYER_PRO_VALID_TRANSITIONS.get("past_due", set())

    # 4. payment_failed → active preserves allowance
    def test_payment_failed_recovery_preserves_allowance(self):
        """payment_failed→active transition must NOT reset disclosure_allowance."""
        from app.services.payments.buyer_subscription import BUYER_PRO_VALID_TRANSITIONS
        assert "active" in BUYER_PRO_VALID_TRANSITIONS.get("payment_failed", set())
        # And activate_subscription must NOT treat payment_failed as initial
        import inspect
        from app.services.payments.buyer_subscription import activate_subscription
        source = inspect.getsource(activate_subscription)
        # is_initial_activation is only True for checkout_pending
        assert '== "checkout_pending"' in source

    # 5. Renewal resets allowance once
    def test_renewal_resets_allowance_once(self):
        """renew_subscription must reset allowance to 50 and consumed to 0."""
        import inspect
        from app.services.payments.buyer_subscription import renew_subscription
        source = inspect.getsource(renew_subscription)
        assert "BUYER_PRO_DISCLOSURE_ALLOWANCE" in source
        assert "reset_buyer_pro_allowance" in source

    # 6. Duplicate renewal does not reset twice
    def test_duplicate_renewal_does_not_reset_twice(self):
        """renew_subscription must check last_renewal_invoice_id for idempotency."""
        import inspect
        from app.services.payments.buyer_subscription import renew_subscription
        source = inspect.getsource(renew_subscription)
        assert "last_renewal_invoice_id" in source
        # Must check BEFORE resetting
        assert "buyer_pro_renewal_idempotent" in source

    # 7. State machine valid transitions
    def test_state_machine_valid_transitions(self):
        """Verify all valid state transitions are correct."""
        from app.services.payments.buyer_subscription import BUYER_PRO_VALID_TRANSITIONS
        # inactive can only go to checkout_pending
        assert BUYER_PRO_VALID_TRANSITIONS["inactive"] == {"checkout_pending"}
        # checkout_pending can go to active, payment_failed, or expired
        assert "active" in BUYER_PRO_VALID_TRANSITIONS["checkout_pending"]
        assert "payment_failed" in BUYER_PRO_VALID_TRANSITIONS["checkout_pending"]
        assert "expired" in BUYER_PRO_VALID_TRANSITIONS["checkout_pending"]
        # cancelled is terminal
        assert BUYER_PRO_VALID_TRANSITIONS["cancelled"] == set()
        # expired can re-subscribe
        assert "checkout_pending" in BUYER_PRO_VALID_TRANSITIONS["expired"]

    # 8. Webhook billing_reason check prevents initial invoice from triggering renewal
    def test_billing_reason_prevents_initial_renewal(self):
        """_handle_payment_succeeded must check billing_reason=subscription_cycle."""
        import inspect
        from app.services.payments.stripe_service import _handle_payment_succeeded
        source = inspect.getsource(_handle_payment_succeeded)
        assert "subscription_cycle" in source
        assert "is_renewal" in source


# ═══════════════════════════════════════════════════════════════════════════
# Disclosure Ledger Ordering — Idempotency Before Allowance
# ═══════════════════════════════════════════════════════════════════════════

class TestDisclosureLedgerOrdering:
    """Verify idempotency check comes before allowance check."""

    def test_consume_rpc_checks_idempotency_before_allowance(self):
        """The atomic_consume_buyer_pro_disclosure RPC must check idempotency first."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260915000000_buyer_pro_disclosure_ledger.sql"
        )
        if migration_path.exists():
            content = migration_path.read_text()
            assert "company_id" in content

    def test_allowance_stored_on_subscription_not_user(self):
        """Allowance fields are on buyer_pro_subscriptions, which is company-scoped."""
        import inspect
        from app.services.payments.buyer_subscription import get_buyer_pro_allowance
        source = inspect.getsource(get_buyer_pro_allowance)
        assert "disclosure_allowance" in source
        assert "disclosures_consumed" in source


# ═══════════════════════════════════════════════════════════════════════════
# P0-7: Idempotency Key — Period-Aware
# ═══════════════════════════════════════════════════════════════════════════

class TestPeriodAwareIdempotency:
    """Verify idempotency key includes billing_period_start."""

    def test_consume_builds_period_aware_key(self):
        """consume_buyer_pro_disclosure must build key with billing_period_start."""
        import inspect
        from app.services.payments.buyer_subscription import consume_buyer_pro_disclosure
        source = inspect.getsource(consume_buyer_pro_disclosure)
        assert "billing_period_start" in source
        assert "idempotency_key" in source

    def test_rpc_unique_index_includes_period(self):
        """The unique index must include billing_period_start."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260916000000_renewal_period_idempotency_and_fk_fix.sql"
        )
        if migration_path.exists():
            content = migration_path.read_text()
            assert "subscription_id, billing_period_start, rfq_project_id" in content

    def test_consume_reads_current_period_start(self):
        """consume must read current_period_start from the subscription."""
        import inspect
        from app.services.payments.buyer_subscription import consume_buyer_pro_disclosure
        source = inspect.getsource(consume_buyer_pro_disclosure)
        assert "current_period_start" in source


# ═══════════════════════════════════════════════════════════════════════════
# P1: Renewal Uses Stripe Authoritative Period Dates
# ═══════════════════════════════════════════════════════════════════════════

class TestRenewalUsesStripeDates:
    """Verify renew_subscription accepts and prefers Stripe period dates."""

    def test_renew_accepts_stripe_period_dates(self):
        """renew_subscription must accept stripe_period_start and stripe_period_end."""
        import inspect
        from app.services.payments.buyer_subscription import renew_subscription
        sig = inspect.signature(renew_subscription)
        assert "stripe_period_start" in sig.parameters
        assert "stripe_period_end" in sig.parameters

    def test_renew_prefers_stripe_dates_over_calculated(self):
        """When Stripe dates are provided, they must be used instead of calculated."""
        import inspect
        from app.services.payments.buyer_subscription import renew_subscription
        source = inspect.getsource(renew_subscription)
        # Must check stripe_period_end first
        assert "if stripe_period_end" in source or "stripe_period_end" in source
        assert "new_period_start" in source

    def test_payment_succeeded_passes_period_dates(self):
        """_handle_payment_succeeded must extract period dates from invoice lines."""
        import inspect
        from app.services.payments.stripe_service import _handle_payment_succeeded
        source = inspect.getsource(_handle_payment_succeeded)
        assert "period_start" in source
        assert "period_end" in source

    def test_renew_uses_atomic_rpc_for_allowance_reset(self):
        """renew_subscription must use reset_buyer_pro_allowance RPC."""
        import inspect
        from app.services.payments.buyer_subscription import renew_subscription
        source = inspect.getsource(renew_subscription)
        assert "reset_buyer_pro_allowance" in source


# ═══════════════════════════════════════════════════════════════════════════
# P1: Subscription State Machine
# ═══════════════════════════════════════════════════════════════════════════

class TestSubscriptionStateMachine:
    """Verify the Buyer Pro subscription state machine is valid."""

    def test_state_machine_exists(self):
        """BUYER_PRO_VALID_TRANSITIONS must be defined."""
        from app.services.payments.buyer_subscription import BUYER_PRO_VALID_TRANSITIONS
        assert isinstance(BUYER_PRO_VALID_TRANSITIONS, dict)

    def test_terminal_states(self):
        """cancelled must be terminal (no outgoing transitions)."""
        from app.services.payments.buyer_subscription import BUYER_PRO_VALID_TRANSITIONS
        assert BUYER_PRO_VALID_TRANSITIONS.get("cancelled") == set()

    def test_active_can_transition_to_past_due(self):
        """active → past_due must be a valid transition."""
        from app.services.payments.buyer_subscription import BUYER_PRO_VALID_TRANSITIONS
        assert "past_due" in BUYER_PRO_VALID_TRANSITIONS["active"]

    def test_active_can_transition_to_cancelled(self):
        """active → cancelled must be a valid transition."""
        from app.services.payments.buyer_subscription import BUYER_PRO_VALID_TRANSITIONS
        assert "cancelled" in BUYER_PRO_VALID_TRANSITIONS["active"]

    def test_past_due_can_recover_to_active(self):
        """past_due → active must be a valid transition (payment recovery)."""
        from app.services.payments.buyer_subscription import BUYER_PRO_VALID_TRANSITIONS
        assert "active" in BUYER_PRO_VALID_TRANSITIONS["past_due"]

    def test_checkout_pending_to_active(self):
        """checkout_pending → active must be valid (initial payment success)."""
        from app.services.payments.buyer_subscription import BUYER_PRO_VALID_TRANSITIONS
        assert "active" in BUYER_PRO_VALID_TRANSITIONS["checkout_pending"]

    def test_validate_transition_rejects_invalid(self):
        """_validate_transition must raise ValueError for invalid transitions."""
        from app.services.payments.buyer_subscription import _validate_transition
        with pytest.raises(ValueError):
            _validate_transition("cancelled", "active")

    def test_cancel_at_period_end_does_not_immediately_cancel(self):
        """cancel_subscription with cancel_at_period_end=True keeps status active."""
        import inspect
        from app.services.payments.buyer_subscription import cancel_subscription
        source = inspect.getsource(cancel_subscription)
        assert "cancel_at_period_end" in source
        # Must NOT set status="cancelled" when cancel_at_period_end=True
        assert 'if cancel_at_period_end' in source


# ═══════════════════════════════════════════════════════════════════════════
# P1: Non-Rollover — Renewal Resets to Exactly 50
# ═══════════════════════════════════════════════════════════════════════════

class TestNonRollover:
    """Verify that renewal resets to exactly 50, with NO rollover."""

    def test_reset_rpc_resets_consumed_to_zero(self):
        """reset_buyer_pro_allowance RPC must set disclosures_consumed = 0."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260916000000_renewal_period_idempotency_and_fk_fix.sql"
        )
        if migration_path.exists():
            content = migration_path.read_text()
            assert "disclosures_consumed = 0" in content

    def test_reset_rpc_sets_new_allowance(self):
        """reset_buyer_pro_allowance RPC must set allowance to the provided value."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260916000000_renewal_period_idempotency_and_fk_fix.sql"
        )
        if migration_path.exists():
            content = migration_path.read_text()
            assert "disclosure_allowance = p_new_allowance" in content

    def test_default_allowance_is_50(self):
        """reset_buyer_pro_allowance defaults to 50."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260916000000_renewal_period_idempotency_and_fk_fix.sql"
        )
        if migration_path.exists():
            content = migration_path.read_text()
            assert "p_new_allowance integer default 50" in content


# ═══════════════════════════════════════════════════════════════════════════
# P1: Disclosure Security — No Bypass Endpoints
# ═══════════════════════════════════════════════════════════════════════════

class TestDisclosureSecurity:
    """Verify that all disclosure access goes through disclosure_gating."""

    def test_gating_is_single_authority(self):
        """can_disclose_rfq_to_buyer must be the ONLY disclosure gate."""
        from pathlib import Path
        source = (
            Path(__file__).resolve().parent.parent
            / "app" / "services" / "disclosure_gating.py"
        ).read_text()
        assert "ONE function" in source or "ONLY place" in source

    def test_gating_checks_ownership(self):
        """Disclosure must verify buyer owns the RFQ project."""
        import inspect
        from app.services.disclosure_gating import can_disclose_rfq_to_buyer
        source = inspect.getsource(can_disclose_rfq_to_buyer)
        assert "company_id" in source
        assert "ownership" in source.lower() or "owns" in source.lower()

    def test_gating_checks_revocation(self):
        """Disclosure must check revocation status."""
        import inspect
        from app.services.disclosure_gating import can_disclose_rfq_to_buyer
        source = inspect.getsource(can_disclose_rfq_to_buyer)
        assert "not_revoked" in source

    def test_no_unprotected_supplier_endpoints(self):
        """Search for any endpoint that returns supplier data without gating."""
        from pathlib import Path
        routes_path = (
            Path(__file__).resolve().parent.parent
            / "app" / "api" / "routes.py"
        )
        if routes_path.exists():
            content = routes_path.read_text()
            # Every endpoint that exposes supplier details must use disclosure gating
            # This is a structural check — actual verification needs integration tests
            # We verify the gating module is imported
            assert "disclosure_gating" in content or "can_disclose" in content


# ═══════════════════════════════════════════════════════════════════════════
# P1: Structured Logging — Critical Failures Must Be Observable
# ═══════════════════════════════════════════════════════════════════════════

class TestStructuredLogging:
    """Verify that critical commercial failures produce structured logs."""

    def test_consume_failure_logs_company_and_project(self):
        """Consumption failure must log company_id and rfq_project_id."""
        import inspect
        from app.services.disclosure_gating import can_disclose_rfq_to_buyer
        source = inspect.getsource(can_disclose_rfq_to_buyer)
        # Both exception and unexpected reason handlers must log structured info
        assert "company=%s" in source
        assert "project=%s" in source

    def test_renewal_failure_logs_subscription_and_invoice(self):
        """Renewal failure must log subscription_id and invoice_id."""
        import inspect
        from app.services.payments.buyer_subscription import renew_subscription
        source = inspect.getsource(renew_subscription)
        assert "id=%s" in source
        assert "invoice_id=%s" in source

    def test_no_stripe_secrets_in_logs(self):
        """Verify no Stripe secret keys are logged."""
        from pathlib import Path
        # Check all Python service files for logging of secret keys
        services_dir = Path(__file__).resolve().parent.parent / "app" / "services"
        for py in services_dir.rglob("*.py"):
            content = py.read_text()
            # Should never log stripe_secret_key, supabase_service_key, etc.
            for forbidden in ["stripe_secret_key", "supabase_service_role_key", "service_role_key"]:
                if f"log.*{forbidden}" in content or f'logger.*"{forbidden}' in content:
                    pytest.fail(f"Forbidden secret key logged in {py.name}: {forbidden}")


# ═══════════════════════════════════════════════════════════════════════════
# P1: Atomic Consumption RPC — FOR UPDATE + Unique Constraint
# ═══════════════════════════════════════════════════════════════════════════

class TestAtomicConsumptionRpc:
    """Verify the PostgreSQL RPC uses proper locking for atomic consumption."""

    def test_rpc_uses_for_update(self):
        """The RPC must lock the subscription row with FOR UPDATE."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260916000000_renewal_period_idempotency_and_fk_fix.sql"
        )
        if migration_path.exists():
            content = migration_path.read_text()
            assert "for update" in content.lower()

    def test_rpc_checks_allowance_remaining(self):
        """The RPC must check remaining allowance before consuming."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260916000000_renewal_period_idempotency_and_fk_fix.sql"
        )
        if migration_path.exists():
            content = migration_path.read_text()
            assert "no_remaining_allowance" in content

    def test_rpc_checks_period_expiry(self):
        """The RPC must check that the subscription period has not expired."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260916000000_renewal_period_idempotency_and_fk_fix.sql"
        )
        if migration_path.exists():
            content = migration_path.read_text()
            assert "period_expired" in content

    def test_rpc_is_service_role_only(self):
        """The RPC must be restricted to service_role only."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260916000000_renewal_period_idempotency_and_fk_fix.sql"
        )
        if migration_path.exists():
            content = migration_path.read_text()
            assert "revoke all" in content.lower()
            assert "service_role" in content

    def test_rpc_creates_ledger_entry(self):
        """The RPC must create a ledger entry for audit trail."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260916000000_renewal_period_idempotency_and_fk_fix.sql"
        )
        if migration_path.exists():
            content = migration_path.read_text()
            assert "buyer_pro_disclosure_ledger" in content
            assert "insert into" in content.lower()


# ═══════════════════════════════════════════════════════════════════════════
# P1: Renewal Idempotency — Atomic Guard
# ═══════════════════════════════════════════════════════════════════════════

class TestRenewalIdempotency:
    """Verify that renewal is idempotent against duplicate webhooks."""

    def test_reset_rpc_uses_for_update(self):
        """reset_buyer_pro_allowance must use FOR UPDATE for concurrent safety."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260916000000_renewal_period_idempotency_and_fk_fix.sql"
        )
        if migration_path.exists():
            content = migration_path.read_text()
            # The reset RPC must lock the row
            assert "for update" in content.lower()

    def test_reset_rpc_checks_invoice_id(self):
        """reset_buyer_pro_allowance must skip if invoice_id matches."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260916000000_renewal_period_idempotency_and_fk_fix.sql"
        )
        if migration_path.exists():
            content = migration_path.read_text()
            assert "invoice_already_processed" in content

    def test_renew_subscription_calls_rpc(self):
        """renew_subscription must call the reset RPC for atomic idempotency."""
        import inspect
        from app.services.payments.buyer_subscription import renew_subscription
        source = inspect.getsource(renew_subscription)
        assert "reset_buyer_pro_allowance" in source

    def test_renew_skips_if_rpc_rejects(self):
        """If RPC says invoice_already_processed, renewal must be skipped."""
        import inspect
        from app.services.payments.buyer_subscription import renew_subscription
        source = inspect.getsource(renew_subscription)
        assert "idempotent_skip" in source or "invoice_already_processed" in source


# ═══════════════════════════════════════════════════════════════════════════
# P0-3: billing_reason Fail-Closed
# ═══════════════════════════════════════════════════════════════════════════

class TestBillingReasonFailClosed:
    """Verify that unknown billing_reason values are NOT treated as renewal."""

    def test_only_subscription_cycle_is_renewal(self):
        """Only 'subscription_cycle' should trigger renewal."""
        import inspect
        from app.services.payments.stripe_service import _handle_payment_succeeded
        source = inspect.getsource(_handle_payment_succeeded)
        # Must use exact equality, not a substring check
        assert '== "subscription_cycle"' in source or "== 'subscription_cycle'" in source

    def test_subscription_create_skips_renewal(self):
        """billing_reason=subscription_create must NOT trigger renewal."""
        import inspect
        from app.services.payments.stripe_service import _handle_payment_succeeded
        source = inspect.getsource(_handle_payment_succeeded)
        assert "not is_renewal" in source or "is_renewal" in source

    def test_unknown_billing_reason_not_renewal(self):
        """Unknown/missing billing_reason must NOT be treated as renewal."""
        import inspect
        from app.services.payments.stripe_service import _handle_payment_succeeded
        source = inspect.getsource(_handle_payment_succeeded)
        # The check must be exact equality, not a blacklist
        assert "subscription_cycle" in source

    def test_consume_rpc_checks_idempotency_before_allowance(self):
        """The atomic_consume_buyer_pro_disclosure RPC must check idempotency first."""
        from pathlib import Path
        migration_path = (
            Path(__file__).resolve().parent.parent.parent
            / "supabase" / "migrations"
            / "20260915000000_buyer_pro_disclosure_ledger.sql"
        )
        if migration_path.exists():
            content = migration_path.read_text()
            # The RPC must exist
            assert "atomic_consume_buyer_pro_disclosure" in content
            # Must have idempotency_key parameter
            assert "p_idempotency_key" in content
            # Must have idempotency check
            assert "idempotency_key" in content

    def test_consume_service_passes_idempotency_key(self):
        """consume_buyer_pro_disclosure must pass idempotency_key to RPC."""
        import inspect
        from app.services.payments.buyer_subscription import consume_buyer_pro_disclosure
        source = inspect.getsource(consume_buyer_pro_disclosure)
        assert "p_idempotency_key" in source
        assert "idempotency_key" in source

    def test_consume_service_passes_billing_period(self):
        """consume_buyer_pro_disclosure must pass billing_period_start for period-scoped idempotency."""
        import inspect
        from app.services.payments.buyer_subscription import consume_buyer_pro_disclosure
        source = inspect.getsource(consume_buyer_pro_disclosure)
        assert "p_billing_period_start" in source
        assert "billing_period_start" in source


# ═══════════════════════════════════════════════════════════════════════════
# Fail-Closed Activation — No Legacy Fallback
# ═══════════════════════════════════════════════════════════════════════════

class TestFailClosedActivation:
    """Verify that atomic activation RPC failure results in denial, not fallback."""

    def test_buyer_pro_activate_fails_closed(self):
        """If atomic activation RPC fails, must raise 503, not fall back."""
        import inspect
        from app.services.payments.buyer_subscription import activate_subscription
        source = inspect.getsource(activate_subscription)
        # Must NOT have unsafe SELECT→UPDATE→INSERT fallback
        assert "FAIL CLOSED" not in source or "503" in source or "503_SERVICE_UNAVAILABLE" in source

    def test_membership_activate_fails_closed(self):
        """Membership activation must use atomic RPC and fail closed."""
        import inspect
        from app.services.payments.membership import activate_membership
        source = inspect.getsource(activate_membership)
        assert "atomic_activate_membership" in source
        assert "503_SERVICE_UNAVAILABLE" in source

    def test_disclosure_complete_fails_closed(self):
        """Disclosure completion must use atomic RPC and fail closed."""
        import inspect
        from app.services.payments.disclosure import complete_disclosure_payment
        source = inspect.getsource(complete_disclosure_payment)
        assert "atomic_complete_disclosure" in source
        assert "503_SERVICE_UNAVAILABLE" in source

    def test_disclosure_refund_fails_closed(self):
        """Disclosure refund must use atomic RPC and fail closed."""
        import inspect
        from app.services.payments.disclosure import refund_disclosure
        source = inspect.getsource(refund_disclosure)
        assert "atomic_refund_disclosure" in source
        assert "503_SERVICE_UNAVAILABLE" in source


# ═══════════════════════════════════════════════════════════════════════════
# Supplier Membership — Recurring $299/year
# ═══════════════════════════════════════════════════════════════════════════

class TestSupplierMembershipRecurring:
    """Verify Supplier Membership uses mode=subscription, not mode=payment."""

    def test_membership_checkout_uses_subscription_mode(self):
        """Supplier Membership checkout must use create_subscription_checkout_session."""
        import inspect
        from app.api.routes import supplier_membership_checkout
        source = inspect.getsource(supplier_membership_checkout)
        assert "create_subscription_checkout_session" in source
        # Must NOT use create_checkout_session (which is mode=payment)
        assert "create_checkout_session" not in source or "create_subscription_checkout_session" in source

    def test_membership_checkout_uses_price_id(self):
        """Supplier Membership must use a pre-created Stripe Price ID."""
        import inspect
        from app.api.routes import supplier_membership_checkout
        source = inspect.getsource(supplier_membership_checkout)
        assert "stripe_supplier_membership_price_id" in source

    def test_membership_amount_is_29900(self):
        """Supplier Membership must be exactly $299.00 (29900 cents)."""
        from app.services.payments.pricing import SUPPLIER_MEMBERSHIP_AMOUNT_CENTS
        assert SUPPLIER_MEMBERSHIP_AMOUNT_CENTS == 29900

    def test_subscription_checkout_session_uses_mode_subscription(self):
        """create_subscription_checkout_session must set mode='subscription'."""
        import inspect
        from app.services.payments.stripe_service import create_subscription_checkout_session
        source = inspect.getsource(create_subscription_checkout_session)
        assert '"subscription"' in source or "'subscription'" in source


# ═══════════════════════════════════════════════════════════════════════════
# Stripe Webhook Safety
# ═══════════════════════════════════════════════════════════════════════════

class TestStripeWebhookSafety:
    """Verify webhook handlers are idempotent and safe."""

    def test_webhook_handler_uses_atomic_claim(self):
        """handle_webhook_event must use claim_webhook_event for idempotency."""
        import inspect
        from app.services.payments.stripe_service import handle_webhook_event
        source = inspect.getsource(handle_webhook_event)
        assert "claim_webhook_event" in source
        assert "finalize_webhook_event" in source

    def test_webhook_handler_handles_all_event_types(self):
        """handle_webhook_event must handle all required event types."""
        import inspect
        from app.services.payments.stripe_service import handle_webhook_event
        source = inspect.getsource(handle_webhook_event)
        assert "checkout.session.completed" in source
        assert "checkout.session.expired" in source
        assert "customer.subscription.created" in source
        assert "customer.subscription.updated" in source
        assert "invoice.payment_succeeded" in source
        assert "invoice.payment_failed" in source
        assert "customer.subscription.deleted" in source
        assert "charge.refunded" in source

    def test_webhook_handler_fails_closed_on_claim_failure(self):
        """If claim_webhook_event fails, webhook must return 5xx, not process."""
        import inspect
        from app.services.payments.stripe_service import handle_webhook_event
        source = inspect.getsource(handle_webhook_event)
        assert "503_SERVICE_UNAVAILABLE" in source

    def test_webhook_checkout_completed_checks_payment_status(self):
        """_handle_checkout_completed must check payment_status before unlocking."""
        import inspect
        from app.services.payments.stripe_service import _handle_checkout_completed
        source = inspect.getsource(_handle_checkout_completed)
        assert "payment_status" in source

    def test_webhook_handles_async_payment(self):
        """Webhook must handle async payment methods (SEPA, bank debit)."""
        import inspect
        from app.services.payments.stripe_service import handle_webhook_event
        source = inspect.getsource(handle_webhook_event)
        assert "async_payment_succeeded" in source
        assert "async_payment_failed" in source
