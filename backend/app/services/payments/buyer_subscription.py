# ═══════════════════════════════════════════════════════════════════════════
# Buyer Pro Subscription Service
# $199/year recurring subscription for professional / repeat buyers
# 50 annual company-level Supplier & Quote Access unlocks
# ═══════════════════════════════════════════════════════════════════════════

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException, status

from app.core.logging import logger
from app.db.client import get_supabase, insert_audit, table
from app.services.payments.pricing import (
    BUYER_PRO_AMOUNT_CENTS,
    BUYER_PRO_CURRENCY,
    BUYER_PRO_DURATION_DAYS,
    BUYER_PRO_DISCLOSURE_ALLOWANCE,
)


# ---------------------------------------------------------------------------
# Buyer Pro Subscription State Machine
# ---------------------------------------------------------------------------
# inactive → checkout_pending (Stripe Checkout initiated)
# checkout_pending → active (webhook confirms subscription)
# checkout_pending → payment_failed (webhook reports failure)
# checkout_pending → expired (checkout.session.expired)
# active → past_due (renewal payment failed)
# active → cancelled (buyer cancels or Stripe subscription deleted)
# active → expired (current_period_end reached without renewal)
# past_due → active (payment recovery)
# past_due → cancelled (buyer or Stripe cancels)
# cancelled → (terminal — access retained through current_period_end)
# expired → checkout_pending (can re-subscribe)

BUYER_PRO_VALID_TRANSITIONS: dict[str, set[str]] = {
    "inactive": {"checkout_pending"},
    "checkout_pending": {"active", "payment_failed", "expired"},
    "active": {"past_due", "cancelled", "expired", "refunded"},
    "past_due": {"active", "cancelled", "expired", "refunded"},
    "cancelled": set(),  # terminal
    "expired": {"checkout_pending"},  # can re-subscribe
    "payment_failed": {"checkout_pending", "active", "refunded"},  # retry or direct recovery
    "refunded": set(),
}


def _validate_transition(current: str, target: str) -> None:
    allowed = BUYER_PRO_VALID_TRANSITIONS.get(current, set())
    if target not in allowed:
        raise ValueError(f"Invalid buyer_pro transition: {current} → {target}")


# ---------------------------------------------------------------------------
# Core Subscription Operations
# ---------------------------------------------------------------------------


def get_active_subscription(company_id: str) -> dict[str, Any] | None:
    """Get the active Buyer Pro subscription for a company (if any)."""
    resp = (
        table("buyer_pro_subscriptions")
        .select("*")
        .eq("company_id", company_id)
        .eq("status", "active")
        .limit(1)
        .execute()
    )
    return resp.data[0] if resp.data else None


def get_latest_subscription(company_id: str) -> dict[str, Any] | None:
    """Get the most recent subscription record for a company (any status)."""
    resp = (
        table("buyer_pro_subscriptions")
        .select("*")
        .eq("company_id", company_id)
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )
    return resp.data[0] if resp.data else None


def get_subscription_by_checkout_session(session_id: str) -> dict[str, Any] | None:
    """Find subscription by Stripe checkout session ID."""
    resp = (
        table("buyer_pro_subscriptions")
        .select("*")
        .eq("stripe_checkout_session_id", session_id)
        .limit(1)
        .execute()
    )
    return resp.data[0] if resp.data else None


def get_subscription_by_checkout_operation(operation_id: str) -> dict[str, Any] | None:
    """Find the entitlement persisted before the Stripe side effect."""
    resp = (
        table("buyer_pro_subscriptions")
        .select("*")
        .eq("checkout_operation_id", operation_id)
        .limit(1)
        .execute()
    )
    return resp.data[0] if resp.data else None


def get_subscription_by_stripe_subscription_id(subscription_id: str) -> dict[str, Any] | None:
    """Find subscription by Stripe subscription ID."""
    resp = (
        table("buyer_pro_subscriptions")
        .select("*")
        .eq("stripe_subscription_id", subscription_id)
        .limit(1)
        .execute()
    )
    return resp.data[0] if resp.data else None


def create_checkout_pending_subscription(
    *,
    company_id: str,
    user_id: str,
    stripe_customer_id: str | None = None,
    stripe_checkout_session_id: str | None = None,
    idempotency_key: str,
    checkout_operation_id: str | None = None,
) -> dict[str, Any]:
    """Create a subscription record in checkout_pending state.

    Called when a buyer initiates a Buyer Pro Stripe checkout session.
    """
    # Check for existing active subscription
    existing = get_active_subscription(company_id)
    if existing:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Company already has an active Buyer Pro subscription.",
        )

    # Check durable identity first because the Stripe session does not exist yet.
    if checkout_operation_id:
        existing_operation = get_subscription_by_checkout_operation(checkout_operation_id)
        if existing_operation:
            return existing_operation
    if stripe_checkout_session_id:
        existing_checkout = get_subscription_by_checkout_session(stripe_checkout_session_id)
        if existing_checkout:
            return existing_checkout

    now = datetime.now(timezone.utc)
    insert_data: dict[str, Any] = {
        "company_id": company_id,
        "user_id": user_id,
        "status": "checkout_pending",
        "stripe_customer_id": stripe_customer_id,
        "stripe_checkout_session_id": stripe_checkout_session_id,
        "idempotency_key": idempotency_key,
        "amount_cents": BUYER_PRO_AMOUNT_CENTS,
        "currency": BUYER_PRO_CURRENCY,
        "plan_code": "buyer_pro",
        "disclosure_allowance": BUYER_PRO_DISCLOSURE_ALLOWANCE,
        "disclosures_consumed": 0,
        "metadata": {"created_via": "stripe_checkout"},
    }
    # P1-A FIX: Store checkout_operation_id on the subscription record
    if checkout_operation_id:
        insert_data["checkout_operation_id"] = checkout_operation_id

    subscription = (
        table("buyer_pro_subscriptions")
        .insert(insert_data)
        .execute()
        .data[0]
    )

    logger.info(
        "buyer_pro_checkout_pending company=%s checkout=%s",
        company_id, stripe_checkout_session_id,
    )
    return subscription


def attach_checkout_session(subscription_id: str, session_id: str) -> dict[str, Any]:
    """Attach Stripe correlation after session creation without granting access."""
    result = (
        table("buyer_pro_subscriptions")
        .update({
            "stripe_checkout_session_id": session_id,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
        .eq("id", subscription_id)
        .eq("status", "checkout_pending")
        .execute()
    )
    if not result.data:
        raise HTTPException(status.HTTP_409_CONFLICT, "Buyer Pro entitlement is not pending.")
    return result.data[0]


def _finalize_activation(
    result: dict[str, Any],
    subscription: dict[str, Any],
    subscription_id: str,
    stripe_customer_id: str | None,
    stripe_subscription_id: str | None,
) -> dict[str, Any]:
    """Record activation audit; the atomic RPC owns the commercial transaction."""
    insert_audit(
        actor_id=None,
        company_id=subscription["company_id"],
        action="buyer_pro_activated",
        entity_type="buyer_pro_subscriptions",
        entity_id=subscription_id,
        metadata={"stripe_subscription_id": stripe_subscription_id, "allowance": BUYER_PRO_DISCLOSURE_ALLOWANCE},
    )

    return result


def refund_subscription(subscription_id: str, reason: str = "stripe_charge_refunded") -> dict[str, Any]:
    """Atomically revoke a Buyer Pro entitlement after a confirmed refund."""
    try:
        rpc_result = (
            get_supabase()
            .rpc("atomic_refund_buyer_pro", {
                "p_subscription_id": subscription_id,
                "p_reason": reason,
            })
            .execute()
        )
        if not rpc_result.data:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Buyer Pro subscription not found.")
        row = rpc_result.data[0] if isinstance(rpc_result.data, list) else rpc_result.data
        if isinstance(row, str):
            import json
            row = json.loads(row)
        if not row.get("refunded"):
            raise HTTPException(status.HTTP_409_CONFLICT, f"Buyer Pro refund rejected: {row.get('reason')}")
        return row
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"Atomic Buyer Pro refund failed: {str(exc)[:100]}",
        ) from exc


def activate_subscription(
    *,
    subscription_id: str,
    stripe_customer_id: str | None = None,
    stripe_subscription_id: str | None = None,
    current_period_start: str | None = None,
    current_period_end: str | None = None,
) -> dict[str, Any]:
    """Activate a subscription after confirmed Stripe webhook.

    Called from checkout.session.completed or customer.subscription.created.
    Idempotent: if already active, returns existing record.

    P1-C FIX: Only resets disclosure allowance/consumed for INITIAL activation
    (checkout_pending → active). For payment recovery transitions (e.g.
    past_due → active), preserves the existing allowance/consumed counts.
    This prevents a payment recovery from incorrectly granting another
    50 disclosures.
    """
    resp = (
        table("buyer_pro_subscriptions")
        .select("*")
        .eq("id", subscription_id)
        .limit(1)
        .execute()
    )
    if not resp.data:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Subscription not found.")

    subscription = resp.data[0]

    # Idempotent: already active
    if subscription["status"] == "active":
        logger.info("buyer_pro_already_active id=%s", subscription_id)
        return subscription

    current_status = subscription["status"]
    _validate_transition(current_status, "active")

    # P1-C FIX: Determine if this is initial activation or payment recovery.
    # INITIAL ACTIVATION: checkout_pending → active
    #   → Reset allowance to 50, consumed to 0 (new annual entitlement)
    #   → Use atomic_activate_buyer_pro RPC for DB-level atomicity
    # PAYMENT RECOVERY: past_due → active, payment_failed → active
    #   → Preserve existing allowance/consumed (no free extra disclosures)
    #   → Use application-level update (preserves allowance)
    is_initial_activation = current_status == "checkout_pending"

    now = datetime.now(timezone.utc)
    # Use Stripe period dates if provided, otherwise calculate from now
    if current_period_end:
        expires_at = current_period_end
    else:
        expires_at = (now + timedelta(days=BUYER_PRO_DURATION_DAYS)).isoformat()

    if not current_period_start:
        current_period_start = now.isoformat()

    # ATOMIC ACTIVATION: Use DB-level RPC for checkout_pending → active
    # This is concurrency-safe: two simultaneous webhooks cannot both
    # transition the subscription from checkout_pending to active.
    if is_initial_activation:
        try:
            rpc_result = (
                get_supabase()
                .rpc("atomic_activate_buyer_pro", {
                    "p_subscription_id": subscription_id,
                    "p_stripe_customer_id": stripe_customer_id,
                    "p_stripe_subscription_id": stripe_subscription_id,
                    "p_current_period_start": current_period_start,
                    "p_current_period_end": expires_at if isinstance(expires_at, str) else expires_at,
                    "p_disclosure_allowance": BUYER_PRO_DISCLOSURE_ALLOWANCE,
                })
                .execute()
            )
            if rpc_result.data:
                import json as _json
                data = rpc_result.data
                if isinstance(data, list) and data:
                    data = data[0]
                if isinstance(data, str):
                    data = _json.loads(data)
                if isinstance(data, dict) and data.get("activated"):
                    logger.info(
                        "buyer_pro_activated_atomic id=%s company=%s allowance=%d",
                        subscription_id, subscription["company_id"], BUYER_PRO_DISCLOSURE_ALLOWANCE,
                    )
                    # Refresh the subscription from DB after atomic RPC
                    refreshed = (
                        table("buyer_pro_subscriptions")
                        .select("*")
                        .eq("id", subscription_id)
                        .limit(1)
                        .execute()
                    )
                    if refreshed.data:
                        result = refreshed.data[0]
                    else:
                        result = subscription
                    # Skip the application-level update below
                    # Continue to commercial_transaction + audit
                    return _finalize_activation(
                        result, subscription, subscription_id,
                        stripe_customer_id, stripe_subscription_id,
                    )
                # RPC returned but not activated (e.g., already active from concurrent webhook)
                if isinstance(data, dict) and data.get("reason") == "already_active":
                    logger.info("buyer_pro_already_active_atomic id=%s", subscription_id)
                    return subscription
        except Exception as exc:
            # FAIL-CLOSED: If the atomic RPC fails for initial activation,
            # we MUST NOT fall through to an application-level update.
            # The atomic RPC is the sole authority for concurrency-safe
            # checkout_pending → active transition with allowance grant.
            # Falling back would allow race conditions and duplicate credits.
            logger.error(
                "atomic_activate_buyer_pro_failed FAIL CLOSED id=%s error=%s — "
                "no app-level fallback for initial activation",
                subscription_id, str(exc)[:200],
            )
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                f"Atomic Buyer Pro activation failed (retryable): {str(exc)[:100]}",
            ) from exc

    # Payment recovery path (past_due → active, payment_failed → active)
    # For recovery, we use application-level update that PRESERVES
    # existing allowance/consumed values — no free extra disclosures.
    if not is_initial_activation:
        update_data: dict[str, Any] = {
            "status": "active",
            "started_at": current_period_start,
            "current_period_start": current_period_start,
            "current_period_end": expires_at if isinstance(expires_at, str) else expires_at,
            "expires_at": expires_at if isinstance(expires_at, str) else expires_at,
            "updated_at": now.isoformat(),
        }

        if stripe_customer_id:
            update_data["stripe_customer_id"] = stripe_customer_id
        if stripe_subscription_id:
            update_data["stripe_subscription_id"] = stripe_subscription_id

        result = (
            table("buyer_pro_subscriptions")
            .update(update_data)
            .eq("id", subscription_id)
            .execute()
            .data[0]
        )

        logger.info(
            "buyer_pro_recovery_activated id=%s company=%s allowance=%d consumed=%d",
            subscription_id, subscription["company_id"],
            subscription.get("disclosure_allowance"), subscription.get("disclosures_consumed"),
        )

        return _finalize_activation(
            result, subscription, subscription_id,
        stripe_customer_id, stripe_subscription_id,
    )


def mark_subscription_past_due(subscription_id: str) -> dict[str, Any] | None:
    """Mark subscription as past_due (renewal payment failed)."""
    resp = (
        table("buyer_pro_subscriptions")
        .select("id, status, company_id")
        .eq("id", subscription_id)
        .limit(1)
        .execute()
    )
    if not resp.data:
        return None
    subscription = resp.data[0]
    if subscription["status"] == "past_due":
        return subscription  # idempotent
    _validate_transition(subscription["status"], "past_due")
    now = datetime.now(timezone.utc)
    return (
        table("buyer_pro_subscriptions")
        .update({"status": "past_due", "updated_at": now.isoformat()})
        .eq("id", subscription_id)
        .execute()
        .data[0]
    )


def mark_payment_failed(subscription_id: str) -> dict[str, Any] | None:
    """Mark subscription as payment_failed."""
    resp = (
        table("buyer_pro_subscriptions")
        .select("id, status, company_id")
        .eq("id", subscription_id)
        .limit(1)
        .execute()
    )
    if not resp.data:
        return None
    subscription = resp.data[0]
    if subscription["status"] == "payment_failed":
        return subscription  # idempotent
    _validate_transition(subscription["status"], "payment_failed")
    now = datetime.now(timezone.utc)
    return (
        table("buyer_pro_subscriptions")
        .update({"status": "payment_failed", "updated_at": now.isoformat()})
        .eq("id", subscription_id)
        .execute()
        .data[0]
    )


def mark_checkout_expired(subscription_id: str) -> dict[str, Any] | None:
    """Mark subscription as expired when checkout session expires."""
    resp = (
        table("buyer_pro_subscriptions")
        .select("id, status")
        .eq("id", subscription_id)
        .limit(1)
        .execute()
    )
    if not resp.data:
        return None
    subscription = resp.data[0]
    if subscription["status"] in ("active", "expired"):
        return subscription  # already resolved
    _validate_transition(subscription["status"], "expired")
    now = datetime.now(timezone.utc)
    return (
        table("buyer_pro_subscriptions")
        .update({"status": "expired", "updated_at": now.isoformat()})
        .eq("id", subscription_id)
        .execute()
        .data[0]
    )


def cancel_subscription(
    subscription_id: str,
    reason: str = "user_cancelled",
    cancel_at_period_end: bool = True,
) -> dict[str, Any] | None:
    """Cancel a subscription.

    If cancel_at_period_end=True (default), retain access through current_period_end.
    Only mark as cancelled immediately if access should be revoked now.
    """
    resp = (
        table("buyer_pro_subscriptions")
        .select("id, status, company_id, current_period_end")
        .eq("id", subscription_id)
        .limit(1)
        .execute()
    )
    if not resp.data:
        return None
    subscription = resp.data[0]

    if subscription["status"] == "cancelled":
        return subscription  # idempotent

    now = datetime.now(timezone.utc)

    if cancel_at_period_end and subscription["status"] == "active":
        # Mark cancellation pending but retain access through period end
        result = (
            table("buyer_pro_subscriptions")
            .update({
                "cancel_at_period_end": True,
                "cancellation_reason": reason,
                "updated_at": now.isoformat(),
            })
            .eq("id", subscription_id)
            .execute()
            .data[0]
        )
        logger.info(
            "buyer_pro_cancel_pending id=%s reason=%s period_end=%s",
            subscription_id, reason, subscription.get("current_period_end"),
        )
        return result

    # Immediate cancellation
    _validate_transition(subscription["status"], "cancelled")
    result = (
        table("buyer_pro_subscriptions")
        .update({
            "status": "cancelled",
            "cancelled_at": now.isoformat(),
            "cancellation_reason": reason,
            "updated_at": now.isoformat(),
        })
        .eq("id", subscription_id)
        .execute()
        .data[0]
    )
    logger.info("buyer_pro_cancelled id=%s reason=%s", subscription_id, reason)
    return result


def renew_subscription(
    subscription_id: str,
    *,
    stripe_invoice_id: str | None = None,
    stripe_period_start: str | None = None,
    stripe_period_end: str | None = None,
) -> dict[str, Any] | None:
    """Renew a subscription (extend period, reset allowance).

    Called by invoice.payment_succeeded webhook on renewal
    (billing_reason=subscription_cycle only — P0-3 fix).

    Resets disclosure allowance to fresh 50 (NO rollover).

    P1-4 FIX: Uses Stripe invoice ID for idempotency. If the same
    invoice is processed twice (duplicate webhook), the renewal is
    skipped — the last_renewal_invoice_id is checked BEFORE resetting
    the allowance, preventing double-reset.

    Also uses Stripe's authoritative period dates when provided,
    NOT calculated dates. This avoids date drift.
    """
    from app.db.client import get_supabase

    resp = (
        table("buyer_pro_subscriptions")
        .select("id, status, company_id, current_period_end, disclosure_allowance, disclosures_consumed, current_period_start, last_renewal_invoice_id")
        .eq("id", subscription_id)
        .limit(1)
        .execute()
    )
    if not resp.data:
        return None
    subscription = resp.data[0]
    if subscription["status"] not in ("active", "past_due"):
        logger.warning(
            "buyer_pro_renew_invalid_status id=%s status=%s — cannot renew",
            subscription_id, subscription["status"],
        )
        return None

    # P1-4 FIX: Check for duplicate renewal invoice BEFORE resetting allowance.
    # If the same Stripe invoice was already processed for renewal, skip.
    # This prevents a duplicate webhook from resetting the allowance twice.
    if stripe_invoice_id and subscription.get("last_renewal_invoice_id") == stripe_invoice_id:
        logger.info(
            "buyer_pro_renewal_idempotent id=%s invoice=%s — already processed",
            subscription_id, stripe_invoice_id,
        )
        return subscription  # idempotent — no-op

    now = datetime.now(timezone.utc)

    # P1 FIX: Use Stripe's authoritative period dates when provided.
    # Do NOT calculate from previous_period_end + 365 days — that drifts.
    if stripe_period_end:
        new_period_end = stripe_period_end
        new_period_start = stripe_period_start or now.isoformat()
    else:
        # Fallback: calculate from current period end (less ideal but safe)
        current_period_end = subscription.get("current_period_end")
        if current_period_end:
            base = datetime.fromisoformat(current_period_end.replace("Z", "+00:00"))
            new_period_end_dt = base + timedelta(days=BUYER_PRO_DURATION_DAYS)
        else:
            new_period_end_dt = now + timedelta(days=BUYER_PRO_DURATION_DAYS)
        new_period_end = new_period_end_dt.isoformat()
        new_period_start = now.isoformat()

    # P1 FIX: Use atomic reset_buyer_pro_allowance RPC for idempotent reset.
    # The RPC uses FOR UPDATE + last_renewal_invoice_id check to prevent
    # duplicate allowance reset under concurrent webhook delivery.
    try:
        rpc_result = (
            get_supabase()
            .rpc("reset_buyer_pro_allowance", {
                "p_subscription_id": subscription_id,
                "p_new_allowance": BUYER_PRO_DISCLOSURE_ALLOWANCE,
                "p_stripe_invoice_id": stripe_invoice_id or "",
            })
            .execute()
        )
        if rpc_result.data:
            rpc_row = rpc_result.data[0] if isinstance(rpc_result.data, list) else rpc_result.data
            if isinstance(rpc_row, str):
                import json
                rpc_row = json.loads(rpc_row)
            if not rpc_row.get("reset"):
                # RPC rejected the reset — likely duplicate invoice
                reason = rpc_row.get("reason", "unknown")
                logger.info(
                    "buyer_pro_renew_idempotent_skip id=%s invoice_id=%s reason=%s",
                    subscription_id, stripe_invoice_id, reason,
                )
                # This is NOT an error — it's correct idempotent behavior.
                # The allowance was already reset by a previous invocation.
                return subscription  # Return current state, no mutation
    except Exception as exc:
        # FAIL-CLOSED: If the atomic renewal RPC fails, we MUST NOT fall back
        # to a direct update that could double-grant allowances on concurrent
        # webhooks. The atomic RPC is the sole authority for idempotent renewal.
        logger.error(
            "buyer_pro_renew_rpc_failed FAIL CLOSED id=%s invoice_id=%s error=%s — "
            "no app-level fallback for allowance reset",
            subscription_id, stripe_invoice_id, str(exc)[:200],
        )
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"Atomic Buyer Pro renewal failed (retryable): {str(exc)[:100]}",
        ) from exc

    # Update period dates and status
    update_data: dict[str, Any] = {
        "current_period_start": new_period_start,
        "current_period_end": new_period_end,
        "expires_at": new_period_end,
        "cancel_at_period_end": False,  # Renewal clears pending cancellation
        "updated_at": now.isoformat(),
    }

    # If was past_due, recover to active
    if subscription["status"] == "past_due":
        update_data["status"] = "active"

    result = (
        table("buyer_pro_subscriptions")
        .update(update_data)
        .eq("id", subscription_id)
        .execute()
        .data[0]
    )

    logger.info(
        "buyer_pro_renewed id=%s new_period_start=%s new_period_end=%s allowance_reset=%d invoice_id=%s",
        subscription_id, new_period_start, new_period_end, BUYER_PRO_DISCLOSURE_ALLOWANCE,
        stripe_invoice_id,
    )
    return result


def update_subscription_from_stripe(
    *,
    subscription_id: str,
    stripe_status: str,
    current_period_start: str | None = None,
    current_period_end: str | None = None,
    cancel_at_period_end: bool = False,
    cancellation_reason: str | None = None,
) -> dict[str, Any] | None:
    """Update subscription state from Stripe webhook data.

    Maps Stripe subscription status to internal status.
    """
    # Map Stripe status to internal status
    stripe_to_internal = {
        "active": "active",
        "trialing": "active",  # Treat trial as active
        "past_due": "past_due",
        "canceled": "cancelled",
        "unpaid": "expired",
        "incomplete": "payment_failed",
        "incomplete_expired": "expired",
        "paused": "past_due",
    }
    internal_status = stripe_to_internal.get(stripe_status, "expired")

    now = datetime.now(timezone.utc)
    update_data: dict[str, Any] = {
        "updated_at": now.isoformat(),
        "cancel_at_period_end": cancel_at_period_end,
    }

    if current_period_start:
        update_data["current_period_start"] = current_period_start
    if current_period_end:
        update_data["current_period_end"] = current_period_end
        update_data["expires_at"] = current_period_end
    if cancellation_reason:
        update_data["cancellation_reason"] = cancellation_reason

    # Only update status if it's a valid transition
    resp = (
        table("buyer_pro_subscriptions")
        .select("id, status")
        .eq("id", subscription_id)
        .limit(1)
        .execute()
    )
    if not resp.data:
        return None

    current_status = resp.data[0]["status"]
    if current_status != internal_status:
        try:
            _validate_transition(current_status, internal_status)
            update_data["status"] = internal_status
        except ValueError:
            # Invalid transition — keep current status, log warning
            logger.warning(
                "buyer_pro_invalid_transition id=%s current=%s target=%s",
                subscription_id, current_status, internal_status,
            )

    if internal_status == "cancelled" and "status" in update_data:
        update_data["cancelled_at"] = now.isoformat()

    return (
        table("buyer_pro_subscriptions")
        .update(update_data)
        .eq("id", subscription_id)
        .execute()
        .data[0]
    )


# ---------------------------------------------------------------------------
# Entitlement Check — Is Buyer Pro Active WITH Remaining Allowance?
# ---------------------------------------------------------------------------


def is_buyer_pro_active(company_id: str) -> bool:
    """Authoritative check: does this company have active Buyer Pro access
    WITH remaining disclosure allowance?

    Checks:
    1. An active subscription exists for the company
    2. current_period_end has not passed (or cancel_at_period_end with time remaining)
    3. The company has remaining disclosure allowance (consumed < allowance)

    This is the ONLY function that should be used to gate Buyer Pro features.
    """
    subscription = get_active_subscription(company_id)
    if not subscription:
        return False

    now = datetime.now(timezone.utc)

    # Check period end
    current_period_end = subscription.get("current_period_end")
    if current_period_end:
        end = datetime.fromisoformat(current_period_end.replace("Z", "+00:00"))
        if now > end:
            # Period has ended — mark expired
            try:
                _validate_transition("active", "expired")
                table("buyer_pro_subscriptions").update({
                    "status": "expired",
                    "updated_at": now.isoformat(),
                }).eq("id", subscription["id"]).execute()
            except ValueError:
                pass
            return False

    # CRITICAL: Check remaining allowance
    allowance = subscription.get("disclosure_allowance", BUYER_PRO_DISCLOSURE_ALLOWANCE)
    consumed = subscription.get("disclosures_consumed", 0)
    remaining = allowance - consumed

    if remaining <= 0:
        # Buyer Pro is active but allowance is exhausted
        # The buyer must use individual Quote Access for new disclosures
        return False

    return True


def get_buyer_pro_allowance(company_id: str) -> dict[str, Any]:
    """Get the current disclosure allowance status for a company.

    Returns detailed allowance information including remaining unlocks.
    """
    subscription = get_active_subscription(company_id)

    if not subscription:
        return {
            "is_active": False,
            "allowance": 0,
            "consumed": 0,
            "remaining": 0,
        }

    now = datetime.now(timezone.utc)

    # Check period end
    current_period_end = subscription.get("current_period_end")
    if current_period_end:
        end = datetime.fromisoformat(current_period_end.replace("Z", "+00:00"))
        if now > end:
            return {
                "is_active": False,
                "allowance": 0,
                "consumed": 0,
                "remaining": 0,
            }

    allowance = subscription.get("disclosure_allowance", BUYER_PRO_DISCLOSURE_ALLOWANCE)
    consumed = subscription.get("disclosures_consumed", 0)
    remaining = max(0, allowance - consumed)

    return {
        "is_active": True,
        "subscription_id": subscription["id"],
        "allowance": allowance,
        "consumed": consumed,
        "remaining": remaining,
        "current_period_start": subscription.get("current_period_start"),
        "current_period_end": subscription.get("current_period_end"),
        "cancel_at_period_end": subscription.get("cancel_at_period_end", False),
    }


def get_buyer_pro_status(company_id: str) -> dict[str, Any]:
    """Get full Buyer Pro status for a company."""
    subscription = get_latest_subscription(company_id)
    active = is_buyer_pro_active(company_id)
    allowance_info = get_buyer_pro_allowance(company_id)

    return {
        "is_active": active,
        "subscription": subscription,
        "plan_code": "buyer_pro",
        "amount_cents": BUYER_PRO_AMOUNT_CENTS,
        "currency": BUYER_PRO_CURRENCY,
        "duration_days": BUYER_PRO_DURATION_DAYS,
        "disclosure_allowance": BUYER_PRO_DISCLOSURE_ALLOWANCE,
        "allowance": allowance_info,
    }


# ---------------------------------------------------------------------------
# Atomic Disclosure Consumption via RPC
# ---------------------------------------------------------------------------


def consume_buyer_pro_disclosure(
    *,
    subscription_id: str,
    company_id: str,
    user_id: str,
    rfq_project_id: str,
) -> dict[str, Any]:
    """Atomically consume one Buyer Pro disclosure entitlement.

    Uses the atomic_consume_buyer_pro_disclosure PostgreSQL RPC which:
    1. Locks the subscription row FOR UPDATE (prevents concurrent consumption)
    2. Checks allowance remaining
    3. Checks idempotency: (subscription_id, billing_period_start, rfq_project_id)
    4. Atomically increments disclosures_consumed
    5. Creates a ledger entry with billing_period_start

    Returns the RPC result dict with keys:
    - consumed: bool
    - reason: str
    - remaining: int (if consumed)
    - sequence_number: int (if consumed)
    - ledger_id: uuid (if consumed)
    """
    from app.db.client import get_supabase

    # Get the subscription to determine billing_period_start
    sub = (
        table("buyer_pro_subscriptions")
        .select("id, current_period_start")
        .eq("id", subscription_id)
        .limit(1)
        .execute()
    )
    if not sub.data:
        return {"consumed": False, "reason": "subscription_not_found"}

    billing_period_start = sub.data[0].get("current_period_start")
    if not billing_period_start:
        return {"consumed": False, "reason": "no_billing_period"}

    # Build idempotency key: subscription + period + project
    idempotency_key = f"bp_disclose:{subscription_id}:{billing_period_start}:{rfq_project_id}"

    try:
        rpc_result = (
            get_supabase()
            .rpc("atomic_consume_buyer_pro_disclosure", {
                "p_subscription_id": subscription_id,
                "p_company_id": company_id,
                "p_user_id": user_id,
                "p_rfq_project_id": rfq_project_id,
                "p_idempotency_key": idempotency_key,
                "p_billing_period_start": billing_period_start,
                "p_metadata": {"consumed_via": "disclosure_endpoint"},
            })
            .execute()
        )

        if not rpc_result.data:
            return {"consumed": False, "reason": "rpc_no_data"}

        row = rpc_result.data[0] if isinstance(rpc_result.data, list) else rpc_result.data
        if isinstance(row, str):
            import json
            row = json.loads(row)

        return row

    except Exception as exc:
        logger.error(
            "atomic_consume_buyer_pro_disclosure_failed subscription=%s project=%s error=%s — FAIL CLOSED",
            subscription_id, rfq_project_id, str(exc)[:200],
        )
        return {"consumed": False, "reason": f"rpc_error: {str(exc)[:100]}"}
