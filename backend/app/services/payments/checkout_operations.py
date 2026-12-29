# ═══════════════════════════════════════════════════════════════════════════
# Checkout Operations Service — Durable Operation Identity + Lifecycle
#
# Manages the lifecycle of checkout operation records that are persisted
# BEFORE the external Stripe side effect. This ensures that:
#   1. Same logical checkout retry reuses the same operation ID
#   2. New checkout attempt gets a new operation ID
#   3. Stripe idempotency keys derive from durable operation IDs
#   4. Webhook correlation uses operation IDs
#   5. Checkout lifecycle: pending → completed | expired | failed
# ═══════════════════════════════════════════════════════════════════════════

from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import HTTPException, status

from app.core.logging import logger
from app.db.client import get_supabase, table


# Product type constants (must match migration CHECK constraint)
PRODUCT_DISCLOSURE = "buyer_disclosure"
PRODUCT_BUYER_PRO = "buyer_pro"
PRODUCT_MEMBERSHIP = "supplier_membership"


def _parse_jsonb_result(data: Any) -> dict[str, Any] | None:
    """Parse a JSONB result from an RPC call.

    Supabase may return JSONB as a string or as a dict depending on
    the client version and PostgREST configuration.
    """
    if data is None:
        return None
    if isinstance(data, str):
        try:
            return json.loads(data)
        except (json.JSONDecodeError, TypeError):
            return None
    if isinstance(data, dict):
        return data
    return None


def get_or_create_checkout_operation(
    *,
    checkout_operation_id: str,
    product_type: str,
    company_id: str,
    user_id: str | None = None,
    rfq_project_id: str | None = None,
    supplier_id: str | None = None,
) -> dict[str, Any]:
    """Persist or retrieve a checkout operation record.

    P1-A CORE: This is called BEFORE the Stripe side effect.
    If a pending operation already exists for the same entity, return it
    (retry case). Otherwise create a new operation record.

    Concurrency-safe: if two requests create the same business-key
    operation simultaneously, the DB partial unique index catches the
    duplicate and returns the existing operation.

    Returns the checkout_operations row dict.
    """
    try:
        rpc_params: dict[str, Any] = {
            "p_checkout_operation_id": checkout_operation_id,
            "p_product_type": product_type,
            "p_company_id": company_id,
            "p_user_id": user_id,
        }
        if rfq_project_id:
            rpc_params["p_rfq_project_id"] = rfq_project_id
        if supplier_id:
            rpc_params["p_supplier_id"] = supplier_id

        result = (
            get_supabase()
            .rpc("get_or_create_checkout_operation", rpc_params)
            .execute()
        )
        if result.data:
            row = result.data[0] if isinstance(result.data, list) else result.data
            parsed = _parse_jsonb_result(row)
            if parsed:
                return parsed
    except Exception as exc:
        logger.error(
            "checkout_op_create_failed operation_id=%s error=%s",
            checkout_operation_id, str(exc)[:200],
        )
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"Cannot create checkout operation: {str(exc)[:100]}",
        ) from exc

    raise HTTPException(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "Checkout operation creation returned no data.",
    )


def update_checkout_operation_stripe_session(
    *,
    checkout_operation_id: str,
    stripe_checkout_session_id: str,
    stripe_customer_id: str | None = None,
) -> bool:
    """Update a checkout operation with the Stripe session ID after creation.

    Called AFTER Stripe Checkout Session is successfully created.
    """
    try:
        result = (
            get_supabase()
            .rpc("update_checkout_operation_stripe_session", {
                "p_checkout_operation_id": checkout_operation_id,
                "p_stripe_checkout_session_id": stripe_checkout_session_id,
                "p_stripe_customer_id": stripe_customer_id,
            })
            .execute()
        )
        if result.data:
            row = result.data[0] if isinstance(result.data, list) else result.data
            parsed = _parse_jsonb_result(row)
            if parsed:
                return parsed.get("updated", False)
    except Exception as exc:
        logger.error(
            "checkout_op_update_session_failed operation_id=%s error=%s",
            checkout_operation_id, str(exc)[:200],
        )
    return False


def complete_checkout_operation(
    *,
    checkout_operation_id: str,
) -> bool:
    """Mark a checkout operation as completed.

    Called AFTER the business effect (membership activation, disclosure
    unlock, Buyer Pro activation) succeeds.

    Idempotent: if already completed, returns True.
    """
    try:
        result = (
            get_supabase()
            .rpc("complete_checkout_operation", {
                "p_checkout_operation_id": checkout_operation_id,
            })
            .execute()
        )
        if result.data:
            row = result.data[0] if isinstance(result.data, list) else result.data
            parsed = _parse_jsonb_result(row)
            if parsed:
                # Idempotent: already_completed is also a success
                return parsed.get("completed", False) or parsed.get("reason") == "already_completed"
    except Exception as exc:
        logger.error(
            "checkout_op_complete_failed operation_id=%s error=%s",
            checkout_operation_id, str(exc)[:200],
        )
    return False


def fail_checkout_operation(
    *,
    checkout_operation_id: str,
) -> bool:
    """Mark a checkout operation as failed.

    Called when checkout.session.async_payment_failed or Stripe
    session creation fails.
    """
    try:
        result = (
            get_supabase()
            .rpc("fail_checkout_operation", {
                "p_checkout_operation_id": checkout_operation_id,
            })
            .execute()
        )
        if result.data:
            row = result.data[0] if isinstance(result.data, list) else result.data
            parsed = _parse_jsonb_result(row)
            if parsed:
                return parsed.get("failed", False)
    except Exception as exc:
        logger.error(
            "checkout_op_fail_failed operation_id=%s error=%s",
            checkout_operation_id, str(exc)[:200],
        )
    return False


def expire_checkout_operation(
    *,
    checkout_operation_id: str,
) -> bool:
    """Mark a checkout operation as expired.

    Called when checkout.session.expired is received.
    """
    try:
        result = (
            get_supabase()
            .rpc("expire_checkout_operation", {
                "p_checkout_operation_id": checkout_operation_id,
            })
            .execute()
        )
        if result.data:
            row = result.data[0] if isinstance(result.data, list) else result.data
            parsed = _parse_jsonb_result(row)
            if parsed:
                return parsed.get("expired", False)
    except Exception as exc:
        logger.error(
            "checkout_op_expire_failed operation_id=%s error=%s",
            checkout_operation_id, str(exc)[:200],
        )
    return False


def get_checkout_operation_by_stripe_session(
    stripe_checkout_session_id: str,
) -> dict[str, Any] | None:
    """Find a checkout operation by its Stripe checkout session ID.

    Uses the get_checkout_operation_by_stripe_session RPC (SECURITY DEFINER,
    service_role only) for proper authorization.
    """
    try:
        result = (
            get_supabase()
            .rpc("get_checkout_operation_by_stripe_session", {
                "p_stripe_checkout_session_id": stripe_checkout_session_id,
            })
            .execute()
        )
        if result.data:
            row = result.data[0] if isinstance(result.data, list) else result.data
            parsed = _parse_jsonb_result(row)
            if parsed and parsed.get("found") is not False:
                return parsed
    except Exception as exc:
        logger.error(
            "checkout_op_lookup_failed session_id=%s error=%s",
            stripe_checkout_session_id, str(exc)[:200],
        )
    return None
