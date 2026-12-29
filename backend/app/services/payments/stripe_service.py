# ═══════════════════════════════════════════════════════════════════════════
# Stripe Service — Enhanced for Phase 2
# Supports: buyer disclosure checkout, supplier membership checkout,
# Buyer Pro subscription checkout, comprehensive webhook handling, idempotency
# ═══════════════════════════════════════════════════════════════════════════

from __future__ import annotations

import uuid
from typing import Any

from fastapi import HTTPException, status

from app.core.config import get_settings
from app.core.logging import logger


def create_checkout_session(
    *,
    plan: dict[str, Any],
    success_url: str,
    cancel_url: str,
    metadata: dict[str, str],
    idempotency_key: str | None = None,
) -> dict[str, str]:
    """Create a Stripe Checkout Session for a one-time payment.

    P1-A FIX: Accepts optional idempotency_key and passes it to the
    Stripe SDK. The idempotency_key MUST be derived from a durable
    checkout_operation_id (e.g., f"muju_checkout:{checkout_operation_id}").
    Without it, retries could create duplicate Checkout Sessions.
    """
    settings = get_settings()
    amount = plan.get("amount_cents") or 0
    stripe_key = (settings.stripe_secret_key or "").strip()

    if not stripe_key:
        if settings.allow_simulated_payments:
            logger.info("stripe_dev_checkout plan=%s idem_key=%s", plan.get("code"), idempotency_key)
            return {"id": f"dev_{plan.get('code')}", "url": success_url, "mode": "dev"}
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Payment is not configured.",
        )

    if not amount:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Pricing plan has no payable amount.")

    import stripe

    client = stripe.StripeClient(stripe_key)

    # P1-A FIX: Pass idempotency_key to Stripe SDK for request-level idempotency.
    create_kwargs: dict[str, Any] = {}
    if idempotency_key:
        create_kwargs["idempotency_key"] = idempotency_key

    session = client.checkout.sessions.create(
        {
            "mode": "payment",
            "success_url": success_url,
            "cancel_url": cancel_url,
            "metadata": metadata,
            "line_items": [
                {
                    "quantity": 1,
                    "price_data": {
                        "currency": (plan.get("currency") or "usd").lower(),
                        "unit_amount": amount,
                        "product_data": {"name": plan["name"]},
                    },
                }
            ],
        },
        **create_kwargs,
    )
    return {"id": session.id, "url": session.url or success_url, "mode": "stripe"}


def create_subscription_checkout_session(
    *,
    price_id: str,
    success_url: str,
    cancel_url: str,
    metadata: dict[str, str],
    idempotency_key: str | None = None,
) -> dict[str, str]:
    """Create a Stripe Checkout Session for a recurring subscription.

    Uses mode='subscription' with a pre-created Stripe Price ID.
    This is used for Buyer Pro ($199/year) checkout.
    The server controls the price via the Stripe Price ID —
    the browser cannot override it.

    P1-A FIX: Accepts optional idempotency_key and passes it to the
    Stripe SDK for request-level idempotency.
    """
    settings = get_settings()
    stripe_key = (settings.stripe_secret_key or "").strip()

    if not stripe_key:
        if settings.allow_simulated_payments:
            logger.info("stripe_dev_subscription_checkout price_id=%s idem_key=%s", price_id, idempotency_key)
            return {"id": f"dev_sub_{price_id}", "url": success_url, "mode": "dev"}
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Payment is not configured.",
        )

    if not price_id:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Subscription Price ID is not configured.",
        )

    import stripe

    client = stripe.StripeClient(stripe_key)

    # P1-A FIX: Pass idempotency_key to Stripe SDK for request-level idempotency.
    create_kwargs: dict[str, Any] = {}
    if idempotency_key:
        create_kwargs["idempotency_key"] = idempotency_key

    session = client.checkout.sessions.create(
        {
            "mode": "subscription",
            "success_url": success_url,
            "cancel_url": cancel_url,
            "metadata": metadata,
            "line_items": [
                {
                    "quantity": 1,
                    "price": price_id,
                }
            ],
            "billing_address_collection": "auto",
            "payment_method_collection": "always",
        },
        **create_kwargs,
    )
    return {"id": session.id, "url": session.url or success_url, "mode": "stripe"}


def verify_webhook(payload: bytes, signature: str | None) -> dict[str, Any] | None:
    settings = get_settings()
    webhook_secret = (settings.stripe_webhook_secret or "").strip()
    if not webhook_secret:
        if settings.allow_simulated_payments:
            return None
        logger.error("stripe_webhook_unconfigured")
        return None
    import stripe

    return stripe.Webhook.construct_event(payload, signature, webhook_secret)


# ---------------------------------------------------------------------------
# Phase 2: Enhanced Webhook Event Handling
# ---------------------------------------------------------------------------

# Stale claim timeout in seconds (5 minutes)
# Stripe webhooks typically process in <1 second.
# Stripe retries after ~1 minute initially, then exponential backoff.
# A 5-minute stale timeout is conservative: it means a crashed worker's
# claim can be reclaimed on the next Stripe retry cycle.
WEBHOOK_STALE_TIMEOUT_SECONDS = 300


def claim_webhook_event(stripe_event_id: str, event_type: str) -> dict[str, Any]:
    """Atomically claim a webhook event for processing.

    Uses the claim_webhook_event PostgreSQL RPC which performs atomic
    INSERT ... ON CONFLICT with processing/processed state distinction
    and stale claim reclamation.

    FAIL-CLOSED: If the atomic RPC is unavailable, throws an exception,
    is unavailable, or returns an invalid response, the webhook handler
    MUST NOT process the event. Instead, a 5xx is returned so Stripe retries.

    Returns:
        {"claimed": True, "claim_token": <uuid>, ...} — proceed with processing
        {"claimed": False, "already_processed": True, ...} — skip
        {"claimed": False, "retry_later": True, ...} — fresh claim in progress, wait
    """
    from app.db.client import get_supabase

    try:
        result = (
            get_supabase()
            .rpc("claim_webhook_event", {
                "p_stripe_event_id": stripe_event_id,
                "p_event_type": event_type,
                "p_stale_timeout_seconds": WEBHOOK_STALE_TIMEOUT_SECONDS,
            })
            .execute()
        )
        if result.data:
            row = result.data[0] if isinstance(result.data, list) else result.data
            if isinstance(row, dict):
                return row
            import json
            return json.loads(row) if isinstance(row, str) else {"claimed": False, "already_processed": True}
    except Exception as exc:
        # FAIL-CLOSED: No legacy fallback. If the atomic RPC cannot establish
        # a claim, we MUST NOT process the event. Returning a claim failure
        # causes the webhook handler to return a 5xx, allowing Stripe to retry.
        logger.error(
            "webhook_claim_rpc_failed event_id=%s error=%s — FAIL CLOSED, no fallback",
            stripe_event_id, str(exc)[:200],
        )
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"Cannot atomically claim webhook event {stripe_event_id}: {str(exc)[:100]}",
        ) from exc

    # No data returned — treat as claim failure (fail closed)
    logger.error(
        "webhook_claim_no_data event_id=%s — FAIL CLOSED",
        stripe_event_id,
    )
    raise HTTPException(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        f"Webhook event claim returned no data for {stripe_event_id}",
    )


def release_webhook_event(stripe_event_id: str, claim_token: str) -> bool:
    """Release a claimed webhook event so Stripe can retry.

    Called when processing fails AFTER the claim was made.
    Sets status='failed' and clears the claim_token so the event
    can be reclaimed on the next Stripe retry.

    Ownership-safe: Only releases if claim_token matches, preventing
    an old crashed worker from releasing a newer worker's claim.
    """
    from app.db.client import get_supabase
    try:
        result = (
            get_supabase()
            .rpc("release_webhook_event", {
                "p_stripe_event_id": stripe_event_id,
                "p_claim_token": claim_token,
            })
            .execute()
        )
        if result.data:
            row = result.data[0] if isinstance(result.data, list) else result.data
            released = bool(row)
            if released:
                logger.info("webhook_event_released event_id=%s", stripe_event_id)
            else:
                logger.warning(
                    "webhook_release_ownership_mismatch event_id=%s — claim token does not match or event not in processing state",
                    stripe_event_id,
                )
            return released
    except Exception as exc:
        logger.error("webhook_release_rpc_failed event_id=%s error=%s", stripe_event_id, str(exc)[:200])
    return False


def finalize_webhook_event(stripe_event_id: str, result: dict[str, Any], claim_token: str) -> bool:
    """Mark a claimed webhook event as successfully processed.

    Ownership-safe: Only finalizes if claim_token matches and status='processing'.
    Atomically transitions processing → processed.

    Returns True on success, False on failure (ownership mismatch or wrong state).
    The caller MUST check the return value and handle failure explicitly.
    """
    from app.db.client import get_supabase
    try:
        rpc_result = (
            get_supabase()
            .rpc("finalize_webhook_event", {
                "p_stripe_event_id": stripe_event_id,
                "p_result": result,
                "p_claim_token": claim_token,
            })
            .execute()
        )
        if rpc_result.data:
            row = rpc_result.data[0] if isinstance(rpc_result.data, list) else rpc_result.data
            finalized = bool(row)
            if finalized:
                logger.info("webhook_event_finalized event_id=%s", stripe_event_id)
            else:
                logger.error(
                    "webhook_finalize_ownership_mismatch event_id=%s claim_token=%s — event NOT finalized, possible stale claim or concurrent processing",
                    stripe_event_id, claim_token,
                )
            return finalized
    except Exception as exc:
        logger.error(
            "webhook_finalize_rpc_failed event_id=%s claim_token=%s error=%s",
            stripe_event_id, claim_token, str(exc)[:200],
        )
    return False


# ---------------------------------------------------------------------------
# Backward-compatible wrappers (NOT used in production webhook path)
# ---------------------------------------------------------------------------


def record_processed_event(
    stripe_event_id: str,
    event_type: str,
    result: dict[str, Any] | None = None,
) -> None:
    """Record that a Stripe event has been processed (backward-compatible wrapper).

    WARNING: This wrapper does NOT have a claim_token, so it cannot provide
    ownership-safe finalization. It should NOT be used from the production
    webhook processing path. Use claim_webhook_event/finalize_webhook_event
    with claim_token instead.
    """
    logger.warning(
        "record_processed_event_called_without_claim_token event_id=%s — using legacy path",
        stripe_event_id,
    )
    # Use a nil UUID as claim token — the RPC will fail ownership check
    # if the event was claimed by a real worker, which is the correct behavior
    finalize_webhook_event(stripe_event_id, result or {}, str(uuid.UUID(int=0)))


def is_event_processed(stripe_event_id: str) -> bool:
    """Check if a Stripe event has already been processed (backward-compatible).

    WARNING: This should NOT be used from the production webhook path.
    The production path must use claim_webhook_event() for atomic idempotency.
    """
    claim_result = claim_webhook_event(stripe_event_id, "")
    if claim_result.get("already_processed"):
        return True
    # We claimed it but we're just checking — release it immediately
    claim_token = claim_result.get("claim_token")
    if claim_token:
        release_webhook_event(stripe_event_id, claim_token)
    return False


def handle_webhook_event(event: dict[str, Any]) -> dict[str, Any]:
    """Handle a verified Stripe webhook event.

    ATOMIC IDEMPOTENCY CONTRACT (P1 Enhanced):
      1. Verify webhook signature (caller responsibility).
      2. ATOMICALLY claim the event via claim_webhook_event RPC.
         - If already processed: return idempotent immediately.
         - If claimed successfully: proceed to step 3 with claim_token.
         - If retry_later (fresh claim in progress): return 503 so Stripe retries.
         - If RPC fails: return 503 (fail closed, no legacy fallback).
      3. Process business operation.
      4. ONLY after successful processing, finalize the event claim
         with the claim_token for ownership safety.
      5. If finalization fails: log error, return 503 (event stays in
         'processing' state — stale claim reclamation will allow retry).
      6. If processing fails:
         - release the claim with claim_token (sets status='failed')
         - return failure so Stripe retries
         - preserve enough logging for diagnosis

    The atomic claim (INSERT ... ON CONFLICT) guarantees that
    even under concurrent duplicate delivery, exactly ONE worker will
    process the event's business logic.
    """
    event_type = event.get("type", "")
    event_id = event.get("id", "")

    # Step 2: Atomic idempotency claim (fail-closed, no legacy fallback)
    claim_token: str | None = None
    if event_id:
        claim_result = claim_webhook_event(event_id, event_type)

        if claim_result.get("already_processed"):
            logger.info("webhook_event_already_processed event_id=%s type=%s", event_id, event_type)
            return {"received": True, "type": event_type, "idempotent": True}

        if claim_result.get("retry_later"):
            # Fresh claim in progress — another worker is processing
            logger.info("webhook_event_retry_later event_id=%s type=%s — claim in progress", event_id, event_type)
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "Webhook event is currently being processed by another worker. Stripe should retry.",
            )

        if not claim_result.get("claimed"):
            # Should not happen with current RPC, but be safe — fail closed
            logger.warning("webhook_event_not_claimed event_id=%s type=%s", event_id, event_type)
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "Cannot claim webhook event. Stripe should retry.",
            )

        claim_token = claim_result.get("claim_token")

    data = event.get("data", {})
    obj = data.get("object") if isinstance(data, dict) else None

    # Step 3: Process business operation
    # Pass stripe_event_id to all handlers for atomic idempotency tracking
    try:
        if event_type == "checkout.session.completed" and obj:
            result = _handle_checkout_completed(obj, stripe_event_id=event_id)
        elif event_type == "checkout.session.expired" and obj:
            result = _handle_checkout_expired(obj, stripe_event_id=event_id)
        # Handle async payment methods (SEPA, bank debit)
        elif event_type == "checkout.session.async_payment_succeeded" and obj:
            result = _handle_checkout_completed(obj, stripe_event_id=event_id)  # same handler — payment now confirmed
        elif event_type == "checkout.session.async_payment_failed" and obj:
            result = _handle_async_payment_failed(obj, stripe_event_id=event_id)
        elif event_type == "customer.subscription.created" and obj:
            result = _handle_subscription_created(obj)
        elif event_type == "customer.subscription.updated" and obj:
            result = _handle_subscription_updated(obj)
        elif event_type == "invoice.payment_succeeded" and obj:
            result = _handle_payment_succeeded(obj)
        elif event_type == "invoice.payment_failed" and obj:
            result = _handle_payment_failed(obj)
        elif event_type == "customer.subscription.deleted" and obj:
            result = _handle_subscription_deleted(obj)
        elif event_type == "charge.refunded" and obj:
            result = _handle_charge_refunded(obj, stripe_event_id=event_id)
        else:
            logger.info("webhook_event_unhandled type=%s", event_type)
            result = {"received": True, "type": event_type}
    except Exception as e:
        # Step 6: Processing failed — release the claim so Stripe can retry
        if event_id and claim_token:
            released = release_webhook_event(event_id, claim_token)
            if not released:
                logger.error(
                    "webhook_release_failed_after_processing_error event_id=%s — claim may be stale",
                    event_id,
                )
        logger.exception(
            "webhook_event_processing_failed type=%s event_id=%s — claim released, Stripe will retry",
            event_type, event_id,
        )
        # Return error so the webhook endpoint returns non-200 to Stripe
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            f"Webhook processing failed: {str(e)[:200]}",
        ) from e

    # Step 4: ONLY after successful processing, finalize the event claim
    if event_id and claim_token:
        finalized = finalize_webhook_event(event_id, result, claim_token)
        if not finalized:
            # Step 5: Finalization failed — event remains in 'processing' state.
            # This is a serious condition: business logic succeeded but we cannot
            # confirm that in the database. The event will be reclaimed after
            # the stale timeout (5 minutes), and the idempotent business logic
            # will prevent duplicate side effects.
            logger.error(
                "webhook_finalize_failed event_id=%s claim_token=%s — business logic succeeded but finalization failed. "
                "Event remains in 'processing' state. Stale claim reclamation will allow retry. "
                "Business idempotency protects against duplicate side effects.",
                event_id, claim_token,
            )
            # Return 503 so Stripe retries — the stale claim will be reclaimed
            # and the idempotent business logic will prevent duplicate effects
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "Webhook event finalization failed. Stripe should retry.",
            )

    return result


# ---------------------------------------------------------------------------
# Webhook Handlers
# ---------------------------------------------------------------------------


def _get_metadata(obj: dict[str, Any]) -> dict[str, str]:
    metadata = obj.get("metadata") or {}
    if not isinstance(metadata, dict):
        return dict(metadata) if metadata else {}
    return metadata


def _handle_checkout_completed(obj: dict[str, Any], *, stripe_event_id: str = "") -> dict[str, Any]:
    """Handle checkout.session.completed — activates membership, disclosure, or Buyer Pro.

    BLOCKER A FIX: Uses atomic RPCs for state transitions:
    - activate_membership: atomic_activate_membership (checkout_pending → active)
    - complete_disclosure_payment: atomic_complete_disclosure (pending → paid)
    Both are database-enforced idempotent — safe even with stale claim recovery.

    CHECKOUT LIFECYCLE: After the business effect succeeds, the checkout
    operation is marked as completed. This is idempotent.
    """
    from app.services.payments.membership import (
        activate_membership,
        get_membership_by_checkout_session,
    )
    from app.services.payments.disclosure import complete_disclosure_payment
    from app.services.payments.checkout_operations import (
        complete_checkout_operation,
        get_checkout_operation_by_stripe_session,
    )

    metadata = _get_metadata(obj)
    session_id = obj.get("id", "")
    payment_intent = obj.get("payment_intent")
    payment_type = metadata.get("payment_type", "")
    stripe_customer = obj.get("customer")
    stripe_subscription = obj.get("subscription")

    # P0 fix: For async payment methods (SEPA, bank debit), the checkout
    # completes with payment_status="unpaid". We must NOT unlock disclosure
    # until the money actually arrives via checkout.session.async_payment_succeeded.
    payment_status = obj.get("payment_status", "paid")
    if payment_status != "paid":
        logger.warning(
            "checkout_completed_payment_not_paid session=%s payment_status=%s type=%s",
            session_id, payment_status, payment_type,
        )
        return {"action": "checkout_completed_pending_payment", "payment_status": payment_status}

    result_action = None

    if payment_type == "supplier_membership":
        # Find the membership by checkout session
        membership = get_membership_by_checkout_session(session_id)
        if not membership and metadata.get("muju_checkout_operation_id"):
            from app.services.payments.membership import get_membership_by_checkout_operation
            membership = get_membership_by_checkout_operation(metadata["muju_checkout_operation_id"])
        if not membership:
            raise RuntimeError("Expected pending supplier membership was not found.")
        activated = activate_membership(
            membership_id=membership["id"],
            stripe_payment_intent_id=payment_intent,
            stripe_customer_id=stripe_customer,
            stripe_event_id=stripe_event_id,
            stripe_subscription_id=stripe_subscription,
        )
        if activated.get("status") != "active":
            raise RuntimeError(f"Membership activation effect was not completed: {activated.get('status')}")
        result_action = {"action": "membership_activated", "membership_id": membership["id"]}

    elif payment_type == "buyer_disclosure":
        project_id = metadata.get("project_id")
        company_id = metadata.get("company_id")
        if not project_id or not company_id:
            raise RuntimeError("Disclosure checkout metadata is incomplete.")
        completed = complete_disclosure_payment(
            rfq_project_id=project_id,
            company_id=company_id,
            stripe_payment_intent_id=payment_intent,
            stripe_event_id=stripe_event_id or obj.get("id"),
        )
        if isinstance(completed, dict) and completed.get("status") != "paid":
            raise RuntimeError(f"Disclosure payment effect was not completed: {completed.get('status')}")
        result_action = {"action": "disclosure_unlocked", "project_id": project_id}

    elif payment_type == "buyer_pro":
        # Buyer Pro subscription checkout completed
        from app.services.payments.buyer_subscription import (
            get_subscription_by_checkout_session,
            activate_subscription,
        )
        subscription = get_subscription_by_checkout_session(session_id)
        if not subscription and metadata.get("muju_checkout_operation_id"):
            from app.services.payments.buyer_subscription import get_subscription_by_checkout_operation
            subscription = get_subscription_by_checkout_operation(metadata["muju_checkout_operation_id"])
        if not subscription:
            raise RuntimeError("Expected pending Buyer Pro subscription was not found.")
        activated = activate_subscription(
            subscription_id=subscription["id"],
            stripe_customer_id=stripe_customer,
            stripe_subscription_id=stripe_subscription,
        )
        if activated.get("status") != "active":
            raise RuntimeError(f"Buyer Pro activation effect was not completed: {activated.get('status')}")
        result_action = {"action": "buyer_pro_activated", "subscription_id": subscription["id"]}

    # CHECKOUT LIFECYCLE: Mark the checkout operation as completed
    # This is done AFTER the business effect succeeds and is idempotent.
    if result_action:
        operation_id = metadata.get("muju_checkout_operation_id")
        if not operation_id and session_id:
            op = get_checkout_operation_by_stripe_session(session_id)
            operation_id = (op or {}).get("checkout_operation_id")
        if metadata.get("muju_checkout_operation_id") and not operation_id:
            raise RuntimeError("Expected checkout operation was not found.")
        if operation_id and not complete_checkout_operation(checkout_operation_id=operation_id):
            raise RuntimeError("Checkout operation could not be completed after its business effect.")

    if result_action:
        return result_action

    logger.error("checkout_completed_unmanaged_payment_type type=%s session=%s", payment_type, session_id)
    raise RuntimeError(f"Checkout payment type is not managed: {payment_type or 'missing'}")


def _handle_checkout_expired(obj: dict[str, Any], *, stripe_event_id: str = "") -> dict[str, Any]:
    """Handle checkout.session.expired.

    Idempotency: mark_checkout_expired uses atomic conditional UPDATE
    (checkout_pending → expired). Safe even with stale claim recovery.

    CHECKOUT LIFECYCLE: Also marks the checkout operation as expired.
    """
    from app.services.payments.membership import (
        get_membership_by_checkout_session,
        mark_checkout_expired,
    )
    from app.services.payments.checkout_operations import (
        expire_checkout_operation,
        get_checkout_operation_by_stripe_session,
    )

    metadata = _get_metadata(obj)
    session_id = obj.get("id", "")
    payment_type = metadata.get("payment_type", "")
    result_action = {"action": "checkout_expired", "type": payment_type}

    if payment_type == "supplier_membership":
        membership = get_membership_by_checkout_session(session_id)
        if membership:
            mark_checkout_expired(membership["id"])
            result_action = {"action": "membership_checkout_expired"}

    elif payment_type == "buyer_pro":
        from app.services.payments.buyer_subscription import (
            get_subscription_by_checkout_session,
            mark_checkout_expired as mark_buyer_pro_expired,
        )
        subscription = get_subscription_by_checkout_session(session_id)
        if subscription:
            mark_buyer_pro_expired(subscription["id"])
            result_action = {"action": "buyer_pro_checkout_expired"}

    # CHECKOUT LIFECYCLE: Mark the checkout operation as expired
    if session_id:
        try:
            op = get_checkout_operation_by_stripe_session(session_id)
            if op and op.get("checkout_operation_id"):
                expire_checkout_operation(
                    checkout_operation_id=op["checkout_operation_id"],
                )
        except Exception as exc:
            logger.warning(
                "checkout_op_expire_lifecycle_failed session=%s error=%s",
                session_id, str(exc)[:200],
            )

    return result_action


def _handle_subscription_created(obj: dict[str, Any]) -> dict[str, Any]:
    """Handle customer.subscription.created — Buyer Pro subscription creation.

    If the subscription was created from a checkout session, the checkout.session.completed
    handler already activated it. This handler catches subscriptions created outside
    of checkout (e.g., via Stripe API, Stripe Customer Portal, or migration).
    """
    subscription_id = obj.get("id")
    stripe_customer = obj.get("customer")
    metadata = _get_metadata(obj)
    payment_type = metadata.get("payment_type", "")

    # Only handle Buyer Pro subscriptions
    if payment_type == "buyer_pro" or _is_buyer_pro_subscription(obj):
        from app.services.payments.buyer_subscription import (
            get_subscription_by_stripe_subscription_id,
            activate_subscription,
        )
        sub = get_subscription_by_stripe_subscription_id(subscription_id)
        if not sub:
            raise RuntimeError("Expected Buyer Pro subscription state was not found.")
        if sub and sub["status"] != "active":
            # Extract period dates from Stripe
            current_period_start = None
            current_period_end = None
            period_start = obj.get("current_period_start")
            period_end = obj.get("current_period_end")
            if period_start:
                from datetime import datetime, timezone
                current_period_start = datetime.fromtimestamp(period_start, tz=timezone.utc).isoformat()
            if period_end:
                from datetime import datetime, timezone
                current_period_end = datetime.fromtimestamp(period_end, tz=timezone.utc).isoformat()

            activate_subscription(
                subscription_id=sub["id"],
                stripe_customer_id=stripe_customer,
                stripe_subscription_id=subscription_id,
                current_period_start=current_period_start,
                current_period_end=current_period_end,
            )
            return {"action": "buyer_pro_activated", "subscription_id": sub["id"]}

    # Also check supplier membership when this event explicitly belongs to it.
    if payment_type != "supplier_membership":
        return {"action": "subscription_created", "subscription_id": subscription_id}
    from app.db.client import table
    resp = (
        table("supplier_memberships_v2")
        .select("id")
        .eq("stripe_subscription_id", subscription_id)
        .limit(1)
        .execute()
    )
    if resp.data:
        return {"action": "supplier_membership_subscription_created", "membership_id": resp.data[0]["id"]}

    raise RuntimeError("Expected supplier membership state was not found.")


def _is_buyer_pro_subscription(obj: dict[str, Any]) -> bool:
    """Check if a Stripe subscription object belongs to Buyer Pro.

    Inspects the subscription's price metadata or plan metadata.
    """
    # Check metadata first
    metadata = _get_metadata(obj)
    if metadata.get("payment_type") == "buyer_pro" or metadata.get("plan_code") == "buyer_pro":
        return True

    # Check items for our Buyer Pro price ID
    from app.core.config import get_settings
    settings = get_settings()
    buyer_pro_price_id = (settings.stripe_buyer_pro_price_id or "").strip()
    if buyer_pro_price_id:
        items = obj.get("items", {}).get("data", [])
        for item in items:
            price = item.get("price", {})
            if price.get("id") == buyer_pro_price_id:
                return True

    return False


def _handle_subscription_updated(obj: dict[str, Any]) -> dict[str, Any]:
    """Handle customer.subscription.updated — status/period changes."""
    subscription_id = obj.get("id")
    stripe_status = obj.get("status", "")

    # Check Buyer Pro subscription
    if _is_buyer_pro_subscription(obj):
        from app.services.payments.buyer_subscription import (
            get_subscription_by_stripe_subscription_id,
            update_subscription_from_stripe,
        )
        sub = get_subscription_by_stripe_subscription_id(subscription_id)
        if not sub:
            raise RuntimeError("Expected Buyer Pro subscription state was not found.")
        if sub:
            # Extract period dates
            current_period_start = None
            current_period_end = None
            period_start = obj.get("current_period_start")
            period_end = obj.get("current_period_end")
            if period_start:
                from datetime import datetime, timezone
                current_period_start = datetime.fromtimestamp(period_start, tz=timezone.utc).isoformat()
            if period_end:
                from datetime import datetime, timezone
                current_period_end = datetime.fromtimestamp(period_end, tz=timezone.utc).isoformat()

            cancel_at_period_end = obj.get("cancel_at_period_end", False)
            cancellation_reason = None
            if obj.get("cancellation_details"):
                cancellation_reason = obj["cancellation_details"].get("reason")

            update_subscription_from_stripe(
                subscription_id=sub["id"],
                stripe_status=stripe_status,
                current_period_start=current_period_start,
                current_period_end=current_period_end,
                cancel_at_period_end=cancel_at_period_end,
                cancellation_reason=cancellation_reason,
            )
            return {"action": "buyer_pro_updated", "subscription_id": sub["id"]}

    # Check supplier membership only for an explicitly managed event.
    if _get_metadata(obj).get("payment_type") != "supplier_membership":
        return {"action": "subscription_updated", "subscription_id": subscription_id}
    from app.db.client import table
    resp = (
        table("supplier_memberships_v2")
        .select("id")
        .eq("stripe_subscription_id", subscription_id)
        .limit(1)
        .execute()
    )
    if resp.data:
        return {"action": "supplier_membership_subscription_updated", "membership_id": resp.data[0]["id"]}

    raise RuntimeError("Expected supplier membership state was not found.")


def _handle_payment_succeeded(obj: dict[str, Any]) -> dict[str, Any]:
    """Handle invoice.payment_succeeded — renewal payment.

    P0-3 FIX: Distinguishes initial payment from renewal using
    Stripe's billing_reason field:
    - "subscription_create" = first invoice for new subscription → SKIP renewal
    - "subscription_cycle" = automatic renewal → process renewal
    - "subscription_update" = proration from update → SKIP (no period extension)

    Without this check, the first invoice.payment_succeeded would call
    renew_subscription() which would incorrectly extend the period by an
    extra year and reset the allowance on a freshly-activated subscription.

    P0-1 FIX: Passes stripe_invoice_id to renew_membership for
    database-enforced business-effect idempotency.
    The atomic_renew_membership RPC guarantees that the same
    stripe_invoice_id can only extend membership ONCE, even under:
    - duplicate webhook delivery
    - concurrent duplicate delivery
    - stale claim recovery
    - worker/process crash after mutation
    """
    from app.services.payments.membership import renew_membership

    metadata = _get_metadata(obj)
    subscription_id = obj.get("subscription")
    invoice_id = obj.get("id")  # Stripe Invoice ID — the idempotency key
    billing_reason = obj.get("billing_reason", "")

    if subscription_id:
        # P0-3 FIX: Only process renewal for subscription_cycle invoices.
        # subscription_create = initial payment (already handled by checkout.session.completed)
        # subscription_update = proration (no period extension needed)
        # P0-3 FIX: Only subscription_cycle is renewal. All other billing_reason
        # values are treated as NOT renewal (fail closed for unknown values).
        # Known non-renewal reasons: subscription_create, subscription_update,
        # subscription_threshold, manual, upcoming, subscription_automatic_tax
        is_renewal = billing_reason == "subscription_cycle"

        # Check Buyer Pro subscription first
        from app.services.payments.buyer_subscription import (
            get_subscription_by_stripe_subscription_id,
            renew_subscription,
        )
        buyer_sub = get_subscription_by_stripe_subscription_id(subscription_id)
        if buyer_sub:
            if not is_renewal:
                logger.info(
                    "buyer_pro_invoice_not_renewal subscription=%s billing_reason=%s — skipping renewal",
                    subscription_id, billing_reason,
                )
                return {"action": "buyer_pro_invoice_not_renewal", "billing_reason": billing_reason}
            # P1 FIX: Extract Stripe's authoritative period dates from
            # the invoice's subscription_details lines. These are the
            # source of truth — we must NOT calculate our own dates.
            period_start = None
            period_end = None
            # Stripe invoice lines contain period info
            lines = obj.get("lines", {}).get("data", [])
            if lines:
                period = lines[0].get("period", {})
                ps = period.get("start")
                pe = period.get("end")
                if ps:
                    from datetime import datetime as _dt, timezone as _tz
                    period_start = _dt.fromtimestamp(ps, tz=_tz.utc).isoformat()
                if pe:
                    from datetime import datetime as _dt, timezone as _tz
                    period_end = _dt.fromtimestamp(pe, tz=_tz.utc).isoformat()
            renew_subscription(
                buyer_sub["id"],
                stripe_invoice_id=invoice_id or "",
                stripe_period_start=period_start,
                stripe_period_end=period_end,
            )
            return {"action": "buyer_pro_renewed", "invoice_id": invoice_id}

        # Then check supplier membership
        from app.db.client import table
        resp = (
            table("supplier_memberships_v2")
            .select("id")
            .eq("stripe_subscription_id", subscription_id)
            .limit(1)
            .execute()
        )
        if resp.data:
            renew_membership(
                resp.data[0]["id"],
                stripe_invoice_id=invoice_id or "",
                stripe_subscription_id=subscription_id,
            )
            return {"action": "membership_renewed", "invoice_id": invoice_id}

    return {"action": "payment_succeeded"}


def _handle_payment_failed(obj: dict[str, Any]) -> dict[str, Any]:
    """Handle invoice.payment_failed.

    Idempotency: mark_payment_failed checks status and is a no-op
    if already payment_failed.
    """
    from app.services.payments.membership import mark_payment_failed

    subscription_id = obj.get("subscription")
    if subscription_id:
        # Check Buyer Pro subscription first
        from app.services.payments.buyer_subscription import (
            get_subscription_by_stripe_subscription_id,
            mark_subscription_past_due,
        )
        buyer_sub = get_subscription_by_stripe_subscription_id(subscription_id)
        if buyer_sub:
            mark_subscription_past_due(buyer_sub["id"])
            return {"action": "buyer_pro_payment_failed"}

        # Then check supplier membership
        from app.db.client import table
        resp = (
            table("supplier_memberships_v2")
            .select("id")
            .eq("stripe_subscription_id", subscription_id)
            .limit(1)
            .execute()
        )
        if resp.data:
            mark_payment_failed(resp.data[0]["id"])
            return {"action": "membership_payment_failed"}

    return {"action": "payment_failed"}


def _handle_charge_refunded(obj: dict[str, Any], *, stripe_event_id: str = "") -> dict[str, Any]:
    """Handle charge.refunded — P0 fix: revoke disclosure when Stripe refund occurs.

    P1-3 fix: Also cancel membership if the refund was for a membership payment.

    BLOCKER A FIX: Uses atomic RPCs for state transitions:
    - refund_disclosure: atomic_refund_disclosure (paid → refunded)
    - cancel_membership: atomic_cancel_membership (active → cancelled)
    Both are database-enforced idempotent — safe even with stale claim recovery.

    If a refund is issued via the Stripe Dashboard (not through refund_disclosure()),
    Stripe sends a charge.refunded event. Without this handler, the DB would remain
    status='paid' with identity_revealed=True even though the buyer's money was returned.
    """
    from app.services.payments.disclosure import refund_disclosure
    from app.services.payments.membership import cancel_membership
    from app.db.client import table as db_table

    payment_intent_id = obj.get("payment_intent")
    if not payment_intent_id:
        logger.info("charge_refunded_no_payment_intent id=%s", obj.get("id"))
        return {"action": "charge_refunded_no_intent"}

    # 1. Check disclosure_payments — use atomic refund_disclosure
    resp = (
        db_table("disclosure_payments")
        .select("id, status")
        .eq("stripe_payment_intent_id", payment_intent_id)
        .limit(1)
        .execute()
    )
    if resp.data:
        disclosure = resp.data[0]
        if disclosure["status"] != "paid":
            return {"action": "charge_refunded_already_revoked", "status": disclosure["status"]}
        refund_disclosure(disclosure["id"])
        logger.info(
            "charge_refunded_disclosure_revoked disclosure_id=%s intent=%s",
            disclosure["id"], payment_intent_id,
        )
        return {"action": "disclosure_revoked_via_stripe_refund", "disclosure_id": disclosure["id"]}

    # 2. Buyer Pro refunds revoke the subscription entitlement atomically.
    resp = (
        db_table("buyer_pro_subscriptions")
        .select("id, status")
        .eq("stripe_payment_intent_id", payment_intent_id)
        .limit(1)
        .execute()
    )
    if resp.data:
        from app.services.payments.buyer_subscription import refund_subscription
        subscription = resp.data[0]
        if subscription["status"] == "refunded":
            return {"action": "buyer_pro_already_refunded", "subscription_id": subscription["id"]}
        refund_subscription(subscription["id"])
        return {"action": "buyer_pro_refunded", "subscription_id": subscription["id"]}

    # 3. Check supplier_memberships_v2 — use atomic cancel_membership
    resp = (
        db_table("supplier_memberships_v2")
        .select("id, status")
        .eq("stripe_payment_intent_id", payment_intent_id)
        .limit(1)
        .execute()
    )
    if resp.data:
        membership = resp.data[0]
        if membership["status"] == "active":
            cancel_membership(membership["id"], reason="stripe_charge_refunded")
            logger.info(
                "charge_refunded_membership_cancelled membership_id=%s intent=%s",
                membership["id"], payment_intent_id,
            )
            return {"action": "membership_cancelled_via_stripe_refund", "membership_id": membership["id"]}
        return {"action": "charge_refunded_membership_not_active", "status": membership["status"]}

    logger.info("charge_refunded_no_matching_record intent=%s", payment_intent_id)
    return {"action": "charge_refunded_no_matching_record"}


def _fail_checkout_op_for_session(obj: dict[str, Any]) -> None:
    """Helper: mark the checkout operation as failed for a Stripe session.

    Used by _handle_async_payment_failed to transition the checkout
    operation lifecycle. Best-effort — errors are logged, not raised.
    """
    from app.services.payments.checkout_operations import (
        fail_checkout_operation,
        get_checkout_operation_by_stripe_session,
    )
    session_id = obj.get("id", "")
    metadata = _get_metadata(obj)
    operation_id = metadata.get("muju_checkout_operation_id")
    try:
        if not operation_id and session_id:
            op = get_checkout_operation_by_stripe_session(session_id)
            operation_id = (op or {}).get("checkout_operation_id")
        if operation_id:
            fail_checkout_operation(
                checkout_operation_id=operation_id,
            )
    except Exception as exc:
        logger.warning(
            "checkout_op_fail_lifecycle_failed session=%s error=%s",
            session_id, str(exc)[:200],
        )


def _handle_async_payment_failed(obj: dict[str, Any], *, stripe_event_id: str = "") -> dict[str, Any]:
    """P1-2 fix: Handle checkout.session.async_payment_failed.

    For SEPA/bank debit, the checkout completes but payment is pending.
    If the async payment later fails, this handler marks the payment as failed
    and does NOT unlock the entitlement.

    Idempotency: Atomic conditional UPDATEs prevent duplicate state transitions.
    """
    from app.db.client import table as db_table

    payment_intent_id = obj.get("payment_intent")
    if not payment_intent_id:
        return {"action": "async_payment_failed_no_intent"}
    metadata = _get_metadata(obj)
    payment_type = metadata.get("payment_type")
    session_id = obj.get("id", "")
    operation_id = metadata.get("muju_checkout_operation_id")

    if payment_type == "buyer_disclosure" and metadata.get("project_id") and metadata.get("company_id"):
        from app.services.payments.disclosure import mark_disclosure_failed
        failed = mark_disclosure_failed(metadata["project_id"], metadata["company_id"])
        if not failed:
            raise RuntimeError("Expected pending disclosure was not found for async failure.")
        _fail_checkout_op_for_session(obj)
        return {"action": "disclosure_payment_failed_async"}

    if payment_type == "supplier_membership":
        from app.services.payments.membership import (
            get_membership_by_checkout_operation,
            get_membership_by_checkout_session,
            mark_payment_failed,
        )
        membership = get_membership_by_checkout_session(session_id)
        if not membership and operation_id:
            membership = get_membership_by_checkout_operation(operation_id)
        if not membership:
            raise RuntimeError("Expected pending membership was not found for async failure.")
        mark_payment_failed(membership["id"])
        _fail_checkout_op_for_session(obj)
        return {"action": "membership_payment_failed_async"}

    if payment_type == "buyer_pro":
        from app.services.payments.buyer_subscription import (
            get_subscription_by_checkout_operation,
            get_subscription_by_checkout_session,
            mark_payment_failed as mark_buyer_pro_failed,
        )
        subscription = get_subscription_by_checkout_session(session_id)
        if not subscription and operation_id:
            subscription = get_subscription_by_checkout_operation(operation_id)
        if not subscription:
            raise RuntimeError("Expected pending Buyer Pro state was not found for async failure.")
        mark_buyer_pro_failed(subscription["id"])
        _fail_checkout_op_for_session(obj)
        return {"action": "buyer_pro_payment_failed_async"}

    # Check disclosure_payments — atomic conditional UPDATE
    result = (
        db_table("disclosure_payments")
        .update({"status": "failed"})
        .eq("stripe_payment_intent_id", payment_intent_id)
        .eq("status", "pending")
        .execute()
    )
    if result.data:
        logger.info("async_payment_failed_disclosure disclosure_id=%s", result.data[0]["id"])
        # CHECKOUT LIFECYCLE: Mark the checkout operation as failed
        _fail_checkout_op_for_session(obj)
        return {"action": "disclosure_payment_failed_async"}

    # Check memberships — atomic conditional UPDATE
    result = (
        db_table("supplier_memberships_v2")
        .update({"status": "payment_failed"})
        .eq("stripe_payment_intent_id", payment_intent_id)
        .eq("status", "checkout_pending")
        .execute()
    )
    if result.data:
        logger.info("async_payment_failed_membership membership_id=%s", result.data[0]["id"])
        # CHECKOUT LIFECYCLE: Mark the checkout operation as failed
        _fail_checkout_op_for_session(obj)
        return {"action": "membership_payment_failed_async"}

    # CHECKOUT LIFECYCLE: Also try to fail the checkout operation for unknown types
    _fail_checkout_op_for_session(obj)
    return {"action": "async_payment_failed"}


def _handle_subscription_deleted(obj: dict[str, Any]) -> dict[str, Any]:
    """Handle customer.subscription.deleted — cancellation.

    Idempotency: cancel_membership checks status and is a no-op if already cancelled.
    """
    from app.services.payments.membership import cancel_membership

    subscription_id = obj.get("id")
    if subscription_id:
        # Check Buyer Pro subscription first
        from app.services.payments.buyer_subscription import (
            get_subscription_by_stripe_subscription_id,
            cancel_subscription,
        )
        buyer_sub = get_subscription_by_stripe_subscription_id(subscription_id)
        if buyer_sub:
            # Check if cancel_at_period_end — if so, access retained until period end
            cancel_at_period_end = obj.get("cancel_at_period_end", False)
            cancel_subscription(
                buyer_sub["id"],
                reason="stripe_subscription_deleted",
                cancel_at_period_end=cancel_at_period_end,
            )
            return {"action": "buyer_pro_cancelled"}

        # Then check supplier membership
        from app.db.client import table
        resp = (
            table("supplier_memberships_v2")
            .select("id")
            .eq("stripe_subscription_id", subscription_id)
            .limit(1)
            .execute()
        )
        if resp.data:
            cancel_membership(resp.data[0]["id"], reason="stripe_subscription_deleted")
            return {"action": "membership_cancelled"}

    return {"action": "subscription_deleted"}


# ---------------------------------------------------------------------------
# Convenience imports for backward compatibility
# ---------------------------------------------------------------------------

# Import membership and disclosure services at module level for convenience
from app.services.payments.membership import (
    get_active_membership,
    get_latest_membership,
    is_membership_active,
    create_checkout_pending_membership,
    activate_membership,
    cancel_membership,
    renew_membership,
    increment_qualified_opportunities,
    decrement_opportunity,
    get_opportunity_count,
)
from app.services.payments.disclosure import (
    compute_disclosure_fee_for_project,
    get_reference_cost_cents,
    create_disclosure_checkout,
    complete_disclosure_payment,
    is_disclosure_unlocked,
    get_disclosure_status,
    refund_disclosure,
)
from app.services.payments.buyer_subscription import (
    is_buyer_pro_active,
    get_buyer_pro_status,
    get_active_subscription,
    get_latest_subscription,
    create_checkout_pending_subscription,
    activate_subscription as activate_buyer_pro_subscription,
    cancel_subscription as cancel_buyer_pro_subscription,
    renew_subscription as renew_buyer_pro_subscription,
    mark_subscription_past_due,
    update_subscription_from_stripe,
)
