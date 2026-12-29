# ═══════════════════════════════════════════════════════════════════════════
# Buyer Disclosure Service — Phase 2.5
# 0.07% disclosure fee, payment gating, access control
#
# BLOCKER A FIX: All state transitions use atomic conditional UPDATEs.
# - complete_disclosure_payment: uses atomic_complete_disclosure RPC
# - refund_disclosure: uses atomic_refund_disclosure RPC
# - mark_disclosure_failed: atomic UPDATE WHERE status = 'pending'
#
# This prevents duplicate business effects when stale webhook claims
# are reclaimed and the same event is processed again.
# ═══════════════════════════════════════════════════════════════════════════

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException, status

from app.core.auth import CurrentUser
from app.core.logging import logger
from app.db.client import insert_audit, table
from app.services.payments.pricing import (
    BUYER_DISCLOSURE_PLAN_CODE,
    BUYER_DISCLOSURE_MIN_CENTS,
    BUYER_DISCLOSURE_MAX_CENTS,
    calculate_disclosure_fee,
    DisclosureFeeResult,
)


# ---------------------------------------------------------------------------
# Disclosure Fee Calculation (server-side only)
# ---------------------------------------------------------------------------


def compute_disclosure_fee_for_project(
    *,
    rfq_project_id: str,
    company_id: str,
) -> DisclosureFeeResult:
    """Compute the disclosure fee for a project's reference cost.

    The reference cost is FREE. The disclosure fee is 0.07% of it.
    This MUST happen server-side — never trust client-supplied fees.
    """
    project = (
        table("rfq_projects")
        .select("id, company_id")
        .eq("id", rfq_project_id)
        .eq("company_id", company_id)
        .limit(1)
        .execute()
        .data
    )
    if not project:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found.")

    # Get the project's reference cost
    cost_rows = (
        table("rfq_cost_estimates")
        .select("target_amount")
        .eq("rfq_project_id", rfq_project_id)
        .limit(1)
        .execute()
        .data
    )

    if not cost_rows:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Reference cost not available. Run cost analysis first.",
        )

    # target_amount is in dollars (float), convert to cents
    target_amount_dollars = cost_rows[0].get("target_amount")
    if target_amount_dollars is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Reference cost is incomplete.")
    reference_cost_cents = int(round(target_amount_dollars * 100))

    return calculate_disclosure_fee(reference_cost_cents)


def get_reference_cost_cents(rfq_project_id: str) -> int | None:
    """Get the reference cost in cents for a project (for free display)."""
    cost_rows = (
        table("rfq_cost_estimates")
        .select("target_amount")
        .eq("rfq_project_id", rfq_project_id)
        .limit(1)
        .execute()
        .data
    )
    if not cost_rows:
        return None
    target = cost_rows[0].get("target_amount")
    if target is None:
        return None
    return int(round(target * 100))


# ---------------------------------------------------------------------------
# Disclosure Payment Operations
# ---------------------------------------------------------------------------


def create_disclosure_checkout(
    *,
    user: CurrentUser,
    rfq_project_id: str,
    fee_result: DisclosureFeeResult,
    stripe_checkout_session_id: str | None = None,
    checkout_operation_id: str | None = None,
) -> dict[str, Any]:
    """Create a disclosure payment record in pending state.

    P1-A FIX: Accepts checkout_operation_id for durable idempotency.
    The checkout_operation_id is the canonical business-operation identity
    used for both the Stripe idempotency key and the DB record.
    """
    # Verify project ownership
    project = _verify_project_ownership(user, rfq_project_id)

    # Check for existing paid disclosure (idempotent)
    existing = _get_paid_disclosure(rfq_project_id, user.company_id or "")
    if existing:
        return existing

    # Check durable identity before Stripe creates a session.
    if checkout_operation_id:
        operation_rows = (
            table("disclosure_payments")
            .select("*")
            .eq("checkout_operation_id", checkout_operation_id)
            .limit(1)
            .execute()
            .data
        )
        if operation_rows:
            return operation_rows[0]

    # Check for existing pending disclosure
    pending = _get_pending_disclosure(rfq_project_id, user.company_id or "")
    if pending:
        # Update with new checkout session if different
        now = datetime.now(timezone.utc)
        update_data: dict[str, Any] = {
            "stripe_checkout_session_id": stripe_checkout_session_id,
            "updated_at": now.isoformat(),
        }
        if checkout_operation_id:
            update_data["idempotency_key"] = f"muju_checkout:{checkout_operation_id}"
            update_data["checkout_operation_id"] = checkout_operation_id
        return (
            table("disclosure_payments")
            .update(update_data)
            .eq("id", pending["id"])
            .execute()
            .data[0]
        )

    # P1-A FIX: Use durable checkout_operation_id for idempotency key.
    # If no checkout_operation_id provided, fall back to deterministic key
    # (backward-compatible for tests/direct calls).
    if checkout_operation_id:
        idempotency_key = f"muju_checkout:{checkout_operation_id}"
    else:
        idempotency_key = f"disclosure:{rfq_project_id}:{user.company_id}"
    now = datetime.now(timezone.utc)

    insert_data: dict[str, Any] = {
        "rfq_project_id": rfq_project_id,
        "company_id": user.company_id,
        "user_id": user.id,
        "reference_cost_cents": fee_result.reference_cost_cents,
        "disclosure_fee_cents": fee_result.fee_cents,
        "currency": fee_result.currency,
        "stripe_checkout_session_id": stripe_checkout_session_id,
        "status": "pending",
        "idempotency_key": idempotency_key,
    }
    # P1-A FIX: Store checkout_operation_id on the payment record for correlation
    if checkout_operation_id:
        insert_data["checkout_operation_id"] = checkout_operation_id

    payment = (
        table("disclosure_payments")
        .insert(insert_data)
        .execute()
        .data[0]
    )

    # Also create a commercial_transaction record
    table("commercial_transactions").insert({
        "tx_type": "buyer_disclosure",
        "company_id": user.company_id,
        "user_id": user.id,
        "rfq_project_id": rfq_project_id,
        "amount_cents": fee_result.fee_cents,
        "currency": fee_result.currency,
        "reference_amount_cents": fee_result.reference_cost_cents,
        "stripe_checkout_session_id": stripe_checkout_session_id,
        "status": "pending",
        "metadata": {
            "raw_fee_cents": fee_result.raw_fee_cents,
            "min_applied": fee_result.min_applied,
            "max_applied": fee_result.max_applied,
        },
    }).execute()

    return payment


def attach_checkout_session(disclosure_id: str, session_id: str) -> dict[str, Any]:
    """Attach Stripe correlation to an already-persisted pending payment."""
    result = (
        table("disclosure_payments")
        .update({
            "stripe_checkout_session_id": session_id,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
        .eq("id", disclosure_id)
        .eq("status", "pending")
        .execute()
    )
    if not result.data:
        raise HTTPException(status.HTTP_409_CONFLICT, "Disclosure entitlement is not pending.")
    return result.data[0]


def complete_disclosure_payment(
    *,
    rfq_project_id: str,
    company_id: str,
    stripe_payment_intent_id: str | None = None,
    stripe_event_id: str | None = None,
) -> dict[str, Any]:
    """Mark disclosure as paid after confirmed webhook.

    BLOCKER A FIX: Uses atomic_complete_disclosure RPC which performs
    a conditional UPDATE (pending → paid). If already paid, returns
    the existing record idempotently. This prevents duplicate completion
    when a stale webhook claim is reclaimed.
    """
    from app.db.client import get_supabase

    now = datetime.now(timezone.utc)

    try:
        rpc_result = (
            get_supabase()
            .rpc("atomic_complete_disclosure", {
                "p_rfq_project_id": rfq_project_id,
                "p_company_id": company_id,
                "p_stripe_payment_intent_id": stripe_payment_intent_id,
                "p_stripe_event_id": stripe_event_id,
                "p_now": now.isoformat(),
            })
            .execute()
        )
        if not rpc_result.data:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Disclosure payment not found.")

        row = rpc_result.data[0] if isinstance(rpc_result.data, list) else rpc_result.data
        if isinstance(row, str):
            import json
            row = json.loads(row)

        completed = row.get("completed", False)

        if completed:
            logger.info(
                "disclosure_unlocked project=%s company=%s",
                rfq_project_id, company_id,
            )
            insert_audit(
                actor_id=None,
                company_id=company_id,
                action="disclosure_unlocked",
                entity_type="rfq_project",
                entity_id=rfq_project_id,
                metadata={"stripe_event_id": stripe_event_id},
            )
            # Fetch full record for return
            full = (
                table("disclosure_payments")
                .select("*")
                .eq("rfq_project_id", rfq_project_id)
                .eq("company_id", company_id)
                .eq("status", "paid")
                .limit(1)
                .execute()
            )
            return full.data[0] if full.data else row
        else:
            # Already paid or in another state — idempotent return
            reason = row.get("reason", "unknown")
            logger.info(
                "disclosure_complete_idempotent project=%s company=%s reason=%s",
                rfq_project_id, company_id, reason,
            )
            full = (
                table("disclosure_payments")
                .select("*")
                .eq("rfq_project_id", rfq_project_id)
                .eq("company_id", company_id)
                .limit(1)
                .execute()
            )
            return full.data[0] if full.data else row

    except HTTPException:
        raise
    except Exception as exc:
        logger.error(
            "atomic_complete_disclosure_failed project=%s company=%s error=%s — FAIL CLOSED",
            rfq_project_id, company_id, str(exc)[:200],
        )
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"Atomic disclosure completion failed: {str(exc)[:200]}",
        ) from exc


def mark_disclosure_failed(
    rfq_project_id: str,
    company_id: str,
) -> dict[str, Any] | None:
    """Mark disclosure as failed. Atomic conditional UPDATE."""
    now = datetime.now(timezone.utc)
    # Atomic UPDATE: only transitions pending → failed
    result = (
        table("disclosure_payments")
        .update({"status": "failed", "updated_at": now.isoformat()})
        .eq("rfq_project_id", rfq_project_id)
        .eq("company_id", company_id)
        .eq("status", "pending")
        .execute()
    )
    if result.data:
        return result.data[0]

    # Idempotent: check current state
    resp = (
        table("disclosure_payments")
        .select("*")
        .eq("rfq_project_id", rfq_project_id)
        .eq("company_id", company_id)
        .limit(1)
        .execute()
    )
    if not resp.data:
        return None
    disclosure = resp.data[0]
    if disclosure["status"] in ("paid", "failed"):
        return disclosure  # idempotent
    return disclosure


def refund_disclosure(
    disclosure_id: str,
) -> dict[str, Any] | None:
    """Mark disclosure as refunded and revoke access.

    BLOCKER A FIX: Uses atomic_refund_disclosure RPC which performs
    a conditional UPDATE (paid → refunded). If already refunded or
    not paid, returns current state idempotently.
    """
    from app.db.client import get_supabase

    now = datetime.now(timezone.utc)

    try:
        rpc_result = (
            get_supabase()
            .rpc("atomic_refund_disclosure", {
                "p_disclosure_id": disclosure_id,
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

        refunded = row.get("refunded", False)

        if refunded:
            logger.info(
                "disclosure_revoked id=%s project=%s",
                disclosure_id, row.get("rfq_project_id"),
            )
            insert_audit(
                actor_id=None,
                company_id=None,  # will be filled from record
                action="disclosure_revoked",
                entity_type="disclosure_payment",
                entity_id=disclosure_id,
                metadata={"rfq_project_id": row.get("rfq_project_id")},
            )
            # Fetch full record for return
            full = (
                table("disclosure_payments")
                .select("*")
                .eq("id", disclosure_id)
                .limit(1)
                .execute()
            )
            return full.data[0] if full.data else row
        else:
            # Already refunded or not in paid state
            reason = row.get("reason", "unknown")
            logger.info(
                "disclosure_refund_idempotent id=%s reason=%s",
                disclosure_id, reason,
            )
            if reason == "not_paid_yet":
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST,
                    "Cannot refund disclosure that has not been paid.",
                )
            full = (
                table("disclosure_payments")
                .select("*")
                .eq("id", disclosure_id)
                .limit(1)
                .execute()
            )
            return full.data[0] if full.data else row

    except HTTPException:
        raise
    except Exception as exc:
        logger.error(
            "atomic_refund_disclosure_failed id=%s error=%s — FAIL CLOSED",
            disclosure_id, str(exc)[:200],
        )
        # P0-2 FIX: FAIL CLOSED. If the atomic RPC fails, we MUST NOT
        # fall back to reading the current state and returning success.
        # The webhook MUST NOT be finalized. Stripe can retry.
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"Atomic disclosure refund failed: {str(exc)[:200]}",
        ) from exc


# ---------------------------------------------------------------------------
# Access Control — Is Disclosure Unlocked?
# ---------------------------------------------------------------------------


def is_disclosure_paid(
    *,
    rfq_project_id: str,
    company_id: str,
) -> bool:
    """Check if a company has paid to unlock disclosure for a project.

    This is a QUICK CHECK for idempotency/checkout routing — NOT the
    authoritative access control check. For authorization, use
    can_disclose_rfq_to_buyer() from disclosure_gating.py.
    """
    resp = (
        table("disclosure_payments")
        .select("id, status")
        .eq("rfq_project_id", rfq_project_id)
        .eq("company_id", company_id)
        .eq("status", "paid")
        .limit(1)
        .execute()
    )
    return bool(resp.data)


def get_disclosure_status(
    *,
    rfq_project_id: str,
    company_id: str,
) -> dict[str, Any]:
    """Get full disclosure status for a buyer's project."""
    owned = (
        table("rfq_projects")
        .select("id")
        .eq("id", rfq_project_id)
        .eq("company_id", company_id)
        .limit(1)
        .execute()
        .data
    )
    if not owned:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found.")
    resp = (
        table("disclosure_payments")
        .select("*")
        .eq("rfq_project_id", rfq_project_id)
        .eq("company_id", company_id)
        .limit(1)
        .execute()
    )
    disclosure = resp.data[0] if resp.data else None

    fee_result = None
    try:
        fee_result = compute_disclosure_fee_for_project(
            rfq_project_id=rfq_project_id,
            company_id=company_id,
        )
    except HTTPException:
        pass

    from app.services.disclosure_gating import can_disclose_rfq_to_buyer

    gate = can_disclose_rfq_to_buyer(
        rfq_project_id=rfq_project_id,
        buyer_company_id=company_id,
    )

    return {
        "has_payment": disclosure is not None,
        "is_unlocked": gate.can_disclose,
        "unlock_source": (
            "buyer_pro"
            if gate.via_buyer_pro
            else "quote_access"
            if gate.via_quote_access
            else None
        ),
        "buyer_pro_eligible": gate.buyer_pro_active and not gate.via_buyer_pro,
        "buyer_pro_remaining": gate.buyer_pro_remaining,
        "payment_status": disclosure["status"] if disclosure else None,
        "disclosure_id": disclosure["id"] if disclosure else None,
        "fee_cents": fee_result.fee_cents if fee_result else None,
        "fee_currency": fee_result.currency if fee_result else None,
        "reference_cost_cents": fee_result.reference_cost_cents if fee_result else None,
        "raw_fee_cents": fee_result.raw_fee_cents if fee_result else None,
        "min_applied": fee_result.min_applied if fee_result else None,
        "max_applied": fee_result.max_applied if fee_result else None,
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _verify_project_ownership(user: CurrentUser, project_id: str) -> dict[str, Any]:
    """Verify the user owns the project."""
    resp = (
        table("rfq_projects")
        .select("id, company_id")
        .eq("id", project_id)
        .limit(1)
        .execute()
    )
    if not resp.data:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found.")
    project = resp.data[0]
    if not user.is_staff and project["company_id"] != user.company_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Access denied.")
    return project


def _get_paid_disclosure(rfq_project_id: str, company_id: str) -> dict[str, Any] | None:
    resp = (
        table("disclosure_payments")
        .select("*")
        .eq("rfq_project_id", rfq_project_id)
        .eq("company_id", company_id)
        .eq("status", "paid")
        .limit(1)
        .execute()
    )
    return resp.data[0] if resp.data else None


def _get_pending_disclosure(rfq_project_id: str, company_id: str) -> dict[str, Any] | None:
    resp = (
        table("disclosure_payments")
        .select("*")
        .eq("rfq_project_id", rfq_project_id)
        .eq("company_id", company_id)
        .eq("status", "pending")
        .limit(1)
        .execute()
    )
    return resp.data[0] if resp.data else None


# Backward-compatible alias
is_disclosure_unlocked = is_disclosure_paid
