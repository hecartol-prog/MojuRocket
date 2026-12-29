# ═══════════════════════════════════════════════════════════════════════════
# Supplier Membership Service — Phase 2.5
# $299/year membership with 10-opportunity guarantee
#
# BLOCKER A FIX: All state transitions use atomic conditional UPDATEs.
# - activate_membership: uses atomic_activate_membership RPC
# - cancel_membership: uses atomic_cancel_membership RPC
# - mark_payment_failed: atomic UPDATE WHERE status IN allowed states
# - mark_checkout_expired: atomic UPDATE WHERE status IN allowed states
# - renew_membership: atomic UPDATE WHERE status = 'active'
#
# This prevents duplicate business effects when stale webhook claims
# are reclaimed and the same event is processed again.
# ═══════════════════════════════════════════════════════════════════════════

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import HTTPException, status

from app.core.logging import logger
from app.db.client import insert_audit, table
from app.services.payments.pricing import (
    GUARANTEE_OPPORTUNITY_TARGET,
    SUPPLIER_MEMBERSHIP_AMOUNT_CENTS,
    SUPPLIER_MEMBERSHIP_CURRENCY,
    SUPPLIER_MEMBERSHIP_DURATION_DAYS,
)


# ---------------------------------------------------------------------------
# Membership State Machine
# ---------------------------------------------------------------------------
# inactive → checkout_pending (Stripe checkout initiated)
# checkout_pending → active (webhook confirms payment)
# checkout_pending → payment_failed (webhook reports failure)
# checkout_pending → expired (checkout.session.expired)
# active → expired (expires_at reached, < guarantee opportunities)
# active → cancelled (supplier cancels)
# payment_failed → checkout_pending (retry checkout)

VALID_TRANSITIONS: dict[str, set[str]] = {
    "inactive": {"checkout_pending"},
    "checkout_pending": {"active", "payment_failed", "expired"},
    "active": {"expired", "cancelled", "payment_failed"},
    "cancelled": set(),  # terminal
    "payment_failed": {"checkout_pending", "active"},
    "expired": {"checkout_pending"},  # can re-subscribe
}


def _validate_transition(current: str, target: str) -> None:
    allowed = VALID_TRANSITIONS.get(current, set())
    if target not in allowed:
        raise ValueError(f"Invalid membership transition: {current} → {target}")


# ---------------------------------------------------------------------------
# Core Membership Operations
# ---------------------------------------------------------------------------


def get_active_membership(supplier_id: str) -> dict[str, Any] | None:
    """Get the active membership for a supplier (if any)."""
    resp = (
        table("supplier_memberships_v2")
        .select("*")
        .eq("supplier_id", supplier_id)
        .eq("status", "active")
        .limit(1)
        .execute()
    )
    return resp.data[0] if resp.data else None


def get_latest_membership(supplier_id: str) -> dict[str, Any] | None:
    """Get the most recent membership record for a supplier (any status)."""
    resp = (
        table("supplier_memberships_v2")
        .select("*")
        .eq("supplier_id", supplier_id)
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )
    return resp.data[0] if resp.data else None


def get_membership_by_checkout_session(session_id: str) -> dict[str, Any] | None:
    """Find membership by Stripe checkout session ID."""
    resp = (
        table("supplier_memberships_v2")
        .select("*")
        .eq("stripe_checkout_session_id", session_id)
        .limit(1)
        .execute()
    )
    return resp.data[0] if resp.data else None


def get_membership_by_checkout_operation(operation_id: str) -> dict[str, Any] | None:
    resp = (
        table("supplier_memberships_v2")
        .select("*")
        .eq("checkout_operation_id", operation_id)
        .limit(1)
        .execute()
    )
    return resp.data[0] if resp.data else None


def create_checkout_pending_membership(
    *,
    supplier_id: str,
    company_id: str,
    stripe_customer_id: str | None = None,
    stripe_checkout_session_id: str | None = None,
    idempotency_key: str,
    checkout_operation_id: str | None = None,
) -> dict[str, Any]:
    """Create a membership record in checkout_pending state.

    Called when a supplier initiates a Stripe checkout session.
    Idempotent: if a record already exists for this checkout session, returns it.
    """
    # Check for existing active membership
    existing = get_active_membership(supplier_id)
    if existing:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Supplier already has an active membership.",
        )

    if checkout_operation_id:
        existing_operation = get_membership_by_checkout_operation(checkout_operation_id)
        if existing_operation:
            return existing_operation
    if stripe_checkout_session_id:
        existing_checkout = get_membership_by_checkout_session(stripe_checkout_session_id)
        if existing_checkout:
            return existing_checkout

    now = datetime.now(timezone.utc)
    insert_data: dict[str, Any] = {
        "supplier_id": supplier_id,
        "company_id": company_id,
        "status": "checkout_pending",
        "stripe_customer_id": stripe_customer_id,
        "stripe_checkout_session_id": stripe_checkout_session_id,
        "idempotency_key": idempotency_key,
        "amount_cents": SUPPLIER_MEMBERSHIP_AMOUNT_CENTS,
        "currency": SUPPLIER_MEMBERSHIP_CURRENCY,
        "metadata": {"created_via": "stripe_checkout"},
    }
    # P1-A FIX: Store checkout_operation_id on the membership record
    if checkout_operation_id:
        insert_data["checkout_operation_id"] = checkout_operation_id

    membership = (
        table("supplier_memberships_v2")
        .insert(insert_data)
        .execute()
        .data[0]
    )

    logger.info(
        "membership_checkout_pending supplier=%s checkout=%s",
        supplier_id, stripe_checkout_session_id,
    )
    return membership


def attach_checkout_session(membership_id: str, session_id: str) -> dict[str, Any]:
    result = (
        table("supplier_memberships_v2")
        .update({
            "stripe_checkout_session_id": session_id,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
        .eq("id", membership_id)
        .eq("status", "checkout_pending")
        .execute()
    )
    if not result.data:
        raise HTTPException(status.HTTP_409_CONFLICT, "Membership entitlement is not pending.")
    return result.data[0]


def activate_membership(
    *,
    membership_id: str,
    stripe_payment_intent_id: str | None = None,
    stripe_customer_id: str | None = None,
    stripe_subscription_id: str | None = None,
    stripe_event_id: str | None = None,
) -> dict[str, Any]:
    """Activate a membership after confirmed payment.

    BLOCKER A FIX: Uses atomic_activate_membership RPC which performs
    a conditional UPDATE (checkout_pending → active). If the membership
    is already active or in another state, returns the current state
    idempotently. This prevents duplicate activation when a stale
    webhook claim is reclaimed.
    """
    from app.db.client import get_supabase

    now = datetime.now(timezone.utc)

    try:
        rpc_result = (
            get_supabase()
            .rpc("atomic_activate_membership", {
                "p_membership_id": membership_id,
                "p_stripe_payment_intent_id": stripe_payment_intent_id,
                "p_stripe_customer_id": stripe_customer_id,
                "p_stripe_subscription_id": stripe_subscription_id,
                "p_stripe_event_id": stripe_event_id,
                "p_guarantee_target": GUARANTEE_OPPORTUNITY_TARGET,
                "p_now": now.isoformat(),
            })
            .execute()
        )
        if not rpc_result.data:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Membership not found.")

        row = rpc_result.data[0] if isinstance(rpc_result.data, list) else rpc_result.data
        if isinstance(row, str):
            import json
            row = json.loads(row)

        activated = row.get("activated", False)

        if activated:
            logger.info(
                "membership_activated id=%s supplier=%s",
                membership_id, row.get("supplier_id"),
            )
            # Fetch full record for audit + return
            full = (
                table("supplier_memberships_v2")
                .select("*")
                .eq("id", membership_id)
                .limit(1)
                .execute()
            )
            if full.data:
                membership = full.data[0]
                insert_audit(
                    actor_id=None,
                    company_id=membership.get("company_id"),
                    action="membership_activated",
                    entity_type="supplier_memberships_v2",
                    entity_id=membership_id,
                    metadata={
                        "stripe_payment_intent_id": stripe_payment_intent_id,
                        "stripe_event_id": stripe_event_id,
                    },
                )
                return membership
            return row
        else:
            # Already active or in another state — idempotent return
            reason = row.get("reason", "unknown")
            logger.info(
                "membership_activate_idempotent id=%s reason=%s",
                membership_id, reason,
            )
            # Fetch current state for return
            full = (
                table("supplier_memberships_v2")
                .select("*")
                .eq("id", membership_id)
                .limit(1)
                .execute()
            )
            return full.data[0] if full.data else row

    except HTTPException:
        raise
    except Exception as exc:
        logger.error(
            "atomic_activate_failed id=%s error=%s — FAIL CLOSED",
            membership_id, str(exc)[:200],
        )
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"Atomic membership activation failed: {str(exc)[:200]}",
        ) from exc


def mark_payment_failed(membership_id: str) -> dict[str, Any] | None:
    """Atomically fail initial or recurring membership payment."""
    from app.db.client import get_supabase
    try:
        result = get_supabase().rpc(
            "atomic_mark_membership_payment_failed",
            {"p_membership_id": membership_id},
        ).execute()
        if not result.data:
            return None
        row = result.data[0] if isinstance(result.data, list) else result.data
        if isinstance(row, str):
            import json
            row = json.loads(row)
        return row
    except Exception as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"Atomic membership payment failure update failed: {str(exc)[:100]}",
        ) from exc


def mark_checkout_expired(membership_id: str) -> dict[str, Any] | None:
    """Mark membership as expired when checkout session expires. Atomic."""
    now = datetime.now(timezone.utc)
    # Atomic UPDATE: only from checkout_pending → expired
    result = (
        table("supplier_memberships_v2")
        .update({"status": "expired", "updated_at": now.isoformat()})
        .eq("id", membership_id)
        .eq("status", "checkout_pending")
        .execute()
    )
    if result.data:
        logger.info("membership_checkout_expired id=%s", membership_id)
        return result.data[0]

    # Idempotent: check current state
    resp = (
        table("supplier_memberships_v2")
        .select("*")
        .eq("id", membership_id)
        .limit(1)
        .execute()
    )
    if not resp.data:
        return None
    membership = resp.data[0]
    if membership["status"] in ("active", "expired", "payment_failed"):
        return membership  # already resolved
    return membership


def cancel_membership(
    membership_id: str,
    reason: str = "user_cancelled",
) -> dict[str, Any] | None:
    """Cancel an active membership.

    BLOCKER A FIX: Uses atomic_cancel_membership RPC which performs
    a conditional UPDATE (active → cancelled). If already cancelled
    or not active, returns current state idempotently.
    """
    from app.db.client import get_supabase

    now = datetime.now(timezone.utc)

    try:
        rpc_result = (
            get_supabase()
            .rpc("atomic_cancel_membership", {
                "p_membership_id": membership_id,
                "p_reason": reason,
                "p_now": now.isoformat(),
            })
            .execute()
        )
        if not rpc_result.data:
            return None

        row = rpc_result.data[0] if isinstance(rpc_result.data, list) else rpc_result.data
        if isinstance(row, str):
            import json
            row = json.loads(row)

        cancelled = row.get("cancelled", False)

        if cancelled:
            logger.info("membership_cancelled id=%s reason=%s", membership_id, reason)
            # Fetch full record for audit + return
            full = (
                table("supplier_memberships_v2")
                .select("*")
                .eq("id", membership_id)
                .limit(1)
                .execute()
            )
            if full.data:
                membership = full.data[0]
                insert_audit(
                    actor_id=None,
                    company_id=membership.get("company_id"),
                    action="membership_cancelled",
                    entity_type="supplier_memberships_v2",
                    entity_id=membership_id,
                    metadata={"reason": reason},
                )
                return membership
            return row
        else:
            # Already cancelled or not active — idempotent return
            logger.info(
                "membership_cancel_idempotent id=%s reason=%s",
                membership_id, row.get("reason"),
            )
            full = (
                table("supplier_memberships_v2")
                .select("*")
                .eq("id", membership_id)
                .limit(1)
                .execute()
            )
            return full.data[0] if full.data else row

    except Exception as exc:
        logger.error(
            "atomic_cancel_failed id=%s error=%s — FAIL CLOSED",
            membership_id, str(exc)[:200],
        )
        # P0-2 FIX: FAIL CLOSED. If the atomic RPC fails, we MUST NOT
        # fall back to reading the current state and returning success.
        # The webhook MUST NOT be finalized. Stripe can retry.
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"Atomic membership cancellation failed: {str(exc)[:200]}",
        ) from exc


def renew_membership(
    membership_id: str,
    *,
    stripe_invoice_id: str | None = None,
    stripe_event_id: str | None = None,
    stripe_subscription_id: str | None = None,
) -> dict[str, Any] | None:
    """Renew an active membership (extend expires_at by 1 year).

    P0-1 FIX: Uses atomic_renew_membership RPC which:
    1. Checks membership_renewal_effects for this stripe_invoice_id (idempotency)
    2. Records the renewal effect (UNIQUE constraint on stripe_invoice_id)
    3. Extends expires_at
    All in one PostgreSQL transaction.

    If stripe_invoice_id is not provided, falls back to a direct conditional
    UPDATE (for non-Stripe renewal paths, e.g., admin override).
    This fallback is NOT protected against duplicate renewal — callers
    that go through Stripe webhook MUST provide stripe_invoice_id.
    """
    from app.db.client import get_supabase

    now = datetime.now(timezone.utc)

    # If we have a Stripe invoice ID, use the atomic RPC for guaranteed
    # business-effect idempotency
    if stripe_invoice_id:
        try:
            rpc_result = (
                get_supabase()
                .rpc("atomic_renew_membership", {
                    "p_membership_id": membership_id,
                    "p_stripe_invoice_id": stripe_invoice_id,
                    "p_stripe_event_id": stripe_event_id,
                    "p_stripe_subscription_id": stripe_subscription_id,
                    "p_duration_days": SUPPLIER_MEMBERSHIP_DURATION_DAYS,
                    "p_now": now.isoformat(),
                })
                .execute()
            )
            if not rpc_result.data:
                raise HTTPException(
                    status.HTTP_503_SERVICE_UNAVAILABLE,
                    "Atomic renewal RPC returned no data.",
                )

            row = rpc_result.data[0] if isinstance(rpc_result.data, list) else rpc_result.data
            if isinstance(row, str):
                import json
                row = json.loads(row)

            renewed = row.get("renewed", False)

            if renewed:
                logger.info(
                    "membership_renewed id=%s invoice=%s expires_at=%s",
                    membership_id, stripe_invoice_id, row.get("new_expires_at"),
                )
                insert_audit(
                    actor_id=None,
                    company_id=None,
                    action="membership_renewed",
                    entity_type="supplier_memberships_v2",
                    entity_id=membership_id,
                    metadata={
                        "stripe_invoice_id": stripe_invoice_id,
                        "stripe_event_id": stripe_event_id,
                        "previous_expires_at": row.get("previous_expires_at"),
                        "new_expires_at": row.get("new_expires_at"),
                    },
                )
                # Fetch full record for return
                full = (
                    table("supplier_memberships_v2")
                    .select("*")
                    .eq("id", membership_id)
                    .limit(1)
                    .execute()
                )
                return full.data[0] if full.data else row
            else:
                reason = row.get("reason", "unknown")
                logger.info(
                    "membership_renew_idempotent id=%s invoice=%s reason=%s",
                    membership_id, stripe_invoice_id, reason,
                )
                # Fetch current state for return
                full = (
                    table("supplier_memberships_v2")
                    .select("*")
                    .eq("id", membership_id)
                    .limit(1)
                    .execute()
                )
                return full.data[0] if full.data else row

        except HTTPException:
            raise
        except Exception as exc:
            logger.error(
                "atomic_renew_failed id=%s invoice=%s error=%s — FAIL CLOSED",
                membership_id, stripe_invoice_id, str(exc)[:200],
            )
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                f"Atomic membership renewal failed: {str(exc)[:200]}",
            ) from exc

    # Fallback path: no stripe_invoice_id (admin override, non-Stripe paths)
    # This is NOT protected against duplicate renewal. Callers through
    # Stripe webhook MUST provide stripe_invoice_id.
    new_expires = now + timedelta(days=SUPPLIER_MEMBERSHIP_DURATION_DAYS)

    result = (
        table("supplier_memberships_v2")
        .update({
            "expires_at": new_expires.isoformat(),
            "updated_at": now.isoformat(),
        })
        .eq("id", membership_id)
        .eq("status", "active")
        .execute()
    )
    if result.data:
        logger.info("membership_renewed_no_stripe_key id=%s", membership_id)
        return result.data[0]

    # Not active — idempotent no-op
    resp = (
        table("supplier_memberships_v2")
        .select("*")
        .eq("id", membership_id)
        .limit(1)
        .execute()
    )
    return resp.data[0] if resp.data else None


# ---------------------------------------------------------------------------
# Qualified Opportunity Tracking (10-opportunity guarantee)
# ---------------------------------------------------------------------------


def increment_qualified_opportunities(
    *,
    supplier_id: str,
    rfq_project_id: str,
    capability_match_score: float | None = None,
    qualification_threshold: float = 0.5,
) -> dict[str, Any]:
    """Record a qualified opportunity for a supplier and update membership.

    This is the core of the 10-opportunity guarantee logic.
    Only QUALIFIED opportunities count (not mere matches).

    Thread safety: Uses atomic_dispatch_opportunity RPC which handles
    both the opportunity creation and counter increment in a single
    PostgreSQL transaction.
    """
    from app.db.client import get_supabase

    company_id = _get_supplier_company_id(supplier_id)
    now = datetime.now(timezone.utc)

    try:
        rpc_result = (
            get_supabase()
            .rpc("atomic_dispatch_opportunity", {
                "p_rfq_project_id": rfq_project_id,
                "p_supplier_id": supplier_id,
                "p_company_id": company_id,
                "p_match_score": capability_match_score,
                "p_match_reasons": [],
                "p_qualification_basis": "increment_qualified_opportunities",
                "p_guarantee_target": GUARANTEE_OPPORTUNITY_TARGET,
                "p_now": now.isoformat(),
            })
            .execute()
        )
        if not rpc_result.data:
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                f"Atomic dispatch RPC returned no data for supplier {supplier_id}",
            )
        row = rpc_result.data[0] if isinstance(rpc_result.data, list) else rpc_result.data
        if isinstance(row, str):
            import json
            row = json.loads(row)
    except HTTPException:
        raise
    except Exception as exc:
        logger.error(
            "atomic_dispatch_failed supplier=%s error=%s — NO fallback",
            supplier_id, str(exc)[:200],
        )
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"Atomic opportunity dispatch failed for supplier {supplier_id}: {str(exc)[:200]}",
        ) from exc

    return {
        "opportunity_id": row.get("opportunity_id"),
        "already_dispatched": row.get("already_dispatched", False),
        "counter_incremented": row.get("counter_incremented", False),
        "new_count": row.get("qualified_opportunities_delivered"),
    }


def decrement_opportunity(
    *,
    opportunity_id: str,
    reason: str = "invalidated",
) -> dict[str, Any] | None:
    """Invalidate and decrement in one PostgreSQL transaction."""
    from app.db.client import get_supabase
    try:
        result = get_supabase().rpc(
            "atomic_decrement_opportunity_count",
            {"p_opportunity_id": opportunity_id, "p_reason": reason},
        ).execute()
        if not result.data:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Atomic decrement returned no data.")
        row = result.data[0] if isinstance(result.data, list) else result.data
        if isinstance(row, str):
            import json
            row = json.loads(row)
        return row
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"Atomic opportunity decrement failed: {str(exc)[:100]}",
        ) from exc


def get_opportunity_count(supplier_id: str) -> int:
    """Get the count of qualified, non-invalidated opportunities."""
    resp = (
        table("rfq_opportunities")
        .select("id", count="exact")
        .eq("supplier_id", supplier_id)
        .eq("status", "qualified")
        .execute()
    )
    return resp.count if resp.count is not None else len(resp.data)


def _get_supplier_company_id(supplier_id: str) -> str:
    """Get company_id for a supplier."""
    resp = table("suppliers").select("company_id").eq("id", supplier_id).execute()
    if not resp.data:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Supplier not found.")
    return resp.data[0]["company_id"]


# ---------------------------------------------------------------------------
# Membership Status Check (for authorization)
# ---------------------------------------------------------------------------


def is_membership_active(supplier_id: str) -> bool:
    """Check if supplier has an active membership."""
    membership = get_active_membership(supplier_id)
    if not membership:
        return False
    # Check expiration
    expires_at = membership.get("expires_at")
    if expires_at:
        exp = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
        now = datetime.now(timezone.utc)
        if now > exp:
            # Extension is active if guarantee not met
            if membership.get("extension_active"):
                return True
            # Expired — mark it atomically
            table("supplier_memberships_v2").update({
                "status": "expired",
                "updated_at": now.isoformat(),
            }).eq("id", membership["id"]).eq("status", "active").execute()
            return False
    return True
