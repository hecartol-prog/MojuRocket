from __future__ import annotations

import json
import os
from typing import Any

from fastapi import HTTPException, status

from app.core.logging import logger
from app.db.client import get_supabase


def _client():
    import stripe
    from app.core.config import get_settings

    key = (get_settings().stripe_secret_key or "").strip()
    if not key:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Stripe is not configured.")
    return stripe.StripeClient(key)


def tax_enabled() -> bool:
    return os.getenv("STRIPE_TAX_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}


def _address_payload(address: dict[str, Any] | None) -> dict[str, str] | None:
    if not address:
        return None
    allowed = {"line1", "line2", "city", "state", "postal_code", "country"}
    value = {k: str(v).strip() for k, v in address.items() if k in allowed and v is not None and str(v).strip()}
    return value or None


def _parse_jsonb(data: Any) -> dict[str, Any] | None:
    """Parse a JSONB result from an RPC call."""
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


def ensure_customer(*, company_id: str, email: str, name: str | None, address: dict[str, Any] | None) -> dict[str, Any]:
    """Create or update the Stripe Customer mapped one-to-one to a MUJU company."""
    db = get_supabase()
    existing = db.table("stripe_billing_customers").select("*").eq("company_id", company_id).limit(1).execute()
    client = _client()
    payload: dict[str, Any] = {"email": email, "metadata": {"muju_company_id": company_id}}
    if name:
        payload["name"] = name
    normalized_address = _address_payload(address)
    if normalized_address:
        payload["address"] = normalized_address

    if existing.data:
        customer_id = existing.data[0]["stripe_customer_id"]
        customer = client.customers.update(customer_id, payload)
        row = existing.data[0]
    else:
        customer = client.customers.create(payload)
        inserted = db.table("stripe_billing_customers").insert({
            "company_id": company_id,
            "stripe_customer_id": customer.id,
            "email": email,
            "name": name,
        }).execute()
        row = inserted.data[0] if inserted.data else {}
    return {"customer": customer, "record": row}


# ---------------------------------------------------------------------------
# Durable Invoice Operation Lifecycle
# ---------------------------------------------------------------------------
# The authoritative lifecycle is:
#   1. atomic_create_invoice_operation → claim the operation (idempotent)
#   2. If already completed → return existing result
#   3. If new → perform Stripe side effects with idempotency key
#   4. On success → complete_invoice_operation → mark completed
#   5. On failure → fail_invoice_operation → mark failed (allows retry)
#
# This protects against:
#   - HTTP/browser/frontend duplicate submission
#   - Backend/worker retry
#   - Process crash after Stripe succeeds but before MUJU marks completed
#   - Timeout scenarios
# ---------------------------------------------------------------------------


def claim_invoice_operation(
    *,
    invoice_operation_id: str,
    company_id: str,
    user_id: str | None = None,
    amount_cents: int,
    currency: str = "USD",
    description: str = "",
    metadata: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Atomically claim/create an invoice operation BEFORE Stripe side effects.

    This is the FIRST step in the durable invoice lifecycle.
    - If the operation is new: creates it with status='pending'
    - If it already exists and is 'created': returns it with reused_existing=True
    - If it already exists and is 'pending': returns it (safe retry)
    - If it already exists and is 'failed': returns it (allows retry decision)

    Returns the operation dict with keys:
      id, invoice_operation_id, status, stripe_invoice_id,
      idempotency_key, reused_existing
    """
    db = get_supabase()
    try:
        rpc_params: dict[str, Any] = {
            "p_invoice_operation_id": invoice_operation_id,
            "p_company_id": company_id,
            "p_amount_cents": amount_cents,
            "p_user_id": user_id,
            "p_currency": currency,
            "p_description": description,
            "p_metadata": metadata or {},
        }
        result = db.rpc("atomic_create_invoice_operation", rpc_params).execute()
        if result.data:
            row = result.data[0] if isinstance(result.data, list) else result.data
            parsed = _parse_jsonb(row)
            if parsed:
                return parsed
    except Exception as exc:
        logger.error(
            "atomic_create_invoice_operation_failed op_id=%s error=%s",
            invoice_operation_id, str(exc)[:200],
        )
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"Cannot claim invoice operation: {str(exc)[:100]}",
        ) from exc

    raise HTTPException(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "Invoice operation claim returned no data.",
    )


def complete_invoice_operation(
    *,
    invoice_operation_id: str,
    stripe_invoice_id: str,
    stripe_customer_id: str | None = None,
) -> dict[str, Any]:
    """Mark an invoice operation as completed AFTER Stripe side effects succeed.

    This is the FINAL step in the durable invoice lifecycle.
    Transitions: pending → created
    If already completed: returns idempotently with completed=false, reason=already_created.
    """
    db = get_supabase()
    try:
        result = db.rpc("complete_invoice_operation", {
            "p_invoice_operation_id": invoice_operation_id,
            "p_stripe_invoice_id": stripe_invoice_id,
            "p_stripe_customer_id": stripe_customer_id,
        }).execute()
        if result.data:
            row = result.data[0] if isinstance(result.data, list) else result.data
            parsed = _parse_jsonb(row)
            if parsed:
                return parsed
    except Exception as exc:
        logger.error(
            "complete_invoice_operation_failed op_id=%s stripe_inv=%s error=%s",
            invoice_operation_id, stripe_invoice_id, str(exc)[:200],
        )
        # DO NOT raise — the Stripe invoice was created successfully.
        # This is a reconciliation gap, not a commercial error.
        # The operation will be recovered on next retry or via reconciliation.
        logger.warning(
            "INVOICE_OPERATION_COMPLETION_GAP op_id=%s stripe_inv=%s — "
            "requires manual reconciliation or retry",
            invoice_operation_id, stripe_invoice_id,
        )
        return {"completed": False, "reason": "completion_rpc_failed", "stripe_invoice_id": stripe_invoice_id}

    return {"completed": False, "reason": "no_data"}


def fail_invoice_operation(
    *,
    invoice_operation_id: str,
    reason: str | None = None,
) -> dict[str, Any]:
    """Mark an invoice operation as failed when Stripe processing fails.

    Transitions: pending → failed
    This allows the same operation to be retried by the caller with a new
    attempt after fixing the root cause.
    """
    db = get_supabase()
    try:
        result = db.rpc("fail_invoice_operation", {
            "p_invoice_operation_id": invoice_operation_id,
            "p_reason": reason or "stripe_processing_failed",
        }).execute()
        if result.data:
            row = result.data[0] if isinstance(result.data, list) else result.data
            parsed = _parse_jsonb(row)
            if parsed:
                return parsed
    except Exception as exc:
        logger.error(
            "fail_invoice_operation_failed op_id=%s error=%s",
            invoice_operation_id, str(exc)[:200],
        )
    return {"failed": False, "reason": "rpc_error"}


def get_invoice_operation_status(
    invoice_operation_id: str,
) -> dict[str, Any] | None:
    """Get the current status of an invoice operation for recovery/reconciliation."""
    db = get_supabase()
    try:
        result = db.rpc("get_invoice_operation_by_id", {
            "p_invoice_operation_id": invoice_operation_id,
        }).execute()
        if result.data:
            row = result.data[0] if isinstance(result.data, list) else result.data
            parsed = _parse_jsonb(row)
            if parsed and parsed.get("found") is not False:
                return parsed
    except Exception as exc:
        logger.error(
            "get_invoice_operation_status_failed op_id=%s error=%s",
            invoice_operation_id, str(exc)[:200],
        )
    return None


def create_invoice(*, company_id: str, customer_id: str, amount_cents: int, currency: str,
                   description: str, due_days: int = 30, collection_method: str = "send_invoice",
                   metadata: dict[str, str] | None = None,
                   idempotency_key: str | None = None) -> dict[str, Any]:
    """Create and finalize a one-off Stripe invoice with optional automatic tax.

    P1-B FIX: Accepts optional idempotency_key for durable idempotency.
    If provided, the same key is sent to Stripe for idempotent request handling.
    """
    if amount_cents <= 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invoice amount must be greater than zero.")
    if collection_method not in {"send_invoice", "charge_automatically"}:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid collection method.")
    if collection_method == "send_invoice" and not 1 <= due_days <= 90:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "due_days must be between 1 and 90.")

    client = _client()
    invoice_metadata = {"muju_company_id": company_id, **(metadata or {})}
    create_payload: dict[str, Any] = {
        "customer": customer_id,
        "currency": currency.lower(),
        "collection_method": collection_method,
        "automatic_tax": {"enabled": tax_enabled()},
        "metadata": invoice_metadata,
        "description": description,
        "auto_advance": False,
    }
    if collection_method == "send_invoice":
        create_payload["days_until_due"] = due_days

    # P1-B FIX: Pass idempotency_key to Stripe if provided
    # Derive related idempotency keys for sub-operations to prevent
    # duplicate items/finalization on retry while maintaining idempotency.
    create_kwargs = {}
    item_kwargs = {}
    finalize_kwargs = {}
    if idempotency_key:
        create_kwargs["idempotency_key"] = idempotency_key
        # Sub-operations use derived keys to prevent cross-contamination
        # while remaining deterministic for the same operation.
        item_kwargs["idempotency_key"] = f"{idempotency_key}:item"
        finalize_kwargs["idempotency_key"] = f"{idempotency_key}:finalize"

    invoice = client.invoices.create(create_payload, **create_kwargs)
    try:
        client.invoice_items.create(
            {
                "customer": customer_id,
                "invoice": invoice.id,
                "amount": amount_cents,
                "currency": currency.lower(),
                "description": description,
                "metadata": invoice_metadata,
            },
            **item_kwargs,
        )
        finalized = client.invoices.finalize_invoice(invoice.id, **finalize_kwargs)
        row = get_supabase().table("stripe_billing_invoices").insert({
            "company_id": company_id,
            "stripe_invoice_id": invoice.id,
            "stripe_customer_id": customer_id,
            "status": finalized.status or "open",
            "amount_cents": amount_cents,
            "currency": currency.lower(),
            "description": description,
            "hosted_invoice_url": finalized.hosted_invoice_url,
            "invoice_pdf": finalized.invoice_pdf,
        }).execute()
        return {"invoice": finalized, "record": row.data[0] if row.data else {}}
    except Exception:
        try:
            client.invoices.void_invoice(invoice.id)
        except Exception as void_error:
            logger.error("stripe_invoice_void_failed invoice_id=%s error=%s", invoice.id, str(void_error)[:200])
        raise


def create_invoice_with_durable_operation(
    *,
    invoice_operation_id: str,
    company_id: str,
    customer_id: str,
    user_id: str | None = None,
    amount_cents: int,
    currency: str = "USD",
    description: str,
    due_days: int = 30,
    collection_method: str = "send_invoice",
    metadata: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Create an invoice with the FULL durable operation lifecycle.

    This is the authoritative entry point that combines:
      1. atomic_create_invoice_operation (claim before Stripe)
      2. create_invoice (Stripe side effects)
      3. complete_invoice_operation (mark completed after Stripe)

    Protection against:
      - HTTP/browser/frontend duplicate submission
      - Backend/worker retry
      - Process crash after Stripe succeeds
      - Timeout scenarios
      - Duplicate invoice-item creation
      - Duplicate finalize attempts
    """
    # STEP 1: Atomically claim the invoice operation
    operation = claim_invoice_operation(
        invoice_operation_id=invoice_operation_id,
        company_id=company_id,
        user_id=user_id,
        amount_cents=amount_cents,
        currency=currency,
        description=description,
        metadata=metadata,
    )

    operation_status = operation.get("status")
    reused_existing = operation.get("reused_existing", False)

    # STEP 2: If already completed, return existing result
    if operation_status == "created":
        stripe_invoice_id = operation.get("stripe_invoice_id")
        logger.info(
            "invoice_operation_already_completed op_id=%s stripe_inv=%s",
            invoice_operation_id, stripe_invoice_id,
        )
        # Return the existing completed operation's data
        # The caller should use the stripe_invoice_id to fetch the invoice
        return {
            "operation": operation,
            "invoice": None,  # Caller should fetch by stripe_invoice_id
            "record": None,
            "reused_existing": True,
            "stripe_invoice_id": stripe_invoice_id,
        }

    # STEP 3: If operation is 'failed', allow retry by re-claiming
    # (The operation stays 'failed' until the caller retries, at which point
    #  we need to reset it to 'pending' for a new attempt.)
    # Since atomic_create_invoice_operation returns the existing operation,
    # we check the status and handle accordingly.
    if operation_status == "failed":
        # Failed operations can be retried. We update the status back to pending.
        db = get_supabase()
        try:
            db.table("invoice_operations").update({
                "status": "pending",
            }).eq("invoice_operation_id", invoice_operation_id).eq("status", "failed").execute()
            logger.info(
                "invoice_operation_retry_after_failure op_id=%s",
                invoice_operation_id,
            )
        except Exception as exc:
            logger.error(
                "invoice_operation_retry_reset_failed op_id=%s error=%s",
                invoice_operation_id, str(exc)[:200],
            )
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                f"Cannot retry failed invoice operation: {str(exc)[:100]}",
            ) from exc

    # STEP 4: Perform Stripe side effects
    idempotency_key = f"muju_invoice:{invoice_operation_id}"

    try:
        invoice_result = create_invoice(
            company_id=company_id,
            customer_id=customer_id,
            amount_cents=amount_cents,
            currency=currency,
            description=description,
            due_days=due_days,
            collection_method=collection_method,
            metadata={
                **(metadata or {}),
                "muju_invoice_operation_id": invoice_operation_id,
            },
            idempotency_key=idempotency_key,
        )
    except Exception as exc:
        # STEP 5a: Mark operation as failed
        fail_invoice_operation(
            invoice_operation_id=invoice_operation_id,
            reason=f"stripe_error: {str(exc)[:200]}",
        )
        raise

    # STEP 5b: Mark operation as completed
    stripe_invoice_id = invoice_result.get("invoice", {}).id if invoice_result.get("invoice") else None
    if stripe_invoice_id:
        completion = complete_invoice_operation(
            invoice_operation_id=invoice_operation_id,
            stripe_invoice_id=stripe_invoice_id,
            stripe_customer_id=customer_id,
        )
        if not completion.get("completed"):
            logger.warning(
                "invoice_operation_completion_gap op_id=%s stripe_inv=%s completion=%s",
                invoice_operation_id, stripe_invoice_id, completion,
            )
    else:
        logger.warning(
            "invoice_operation_no_stripe_id op_id=%s — cannot mark completed",
            invoice_operation_id,
        )

    return {
        "operation": operation,
        "invoice": invoice_result.get("invoice"),
        "record": invoice_result.get("record"),
        "reused_existing": False,
        "stripe_invoice_id": stripe_invoice_id,
    }


def list_company_invoices(company_id: str) -> list[dict[str, Any]]:
    response = get_supabase().table("stripe_billing_invoices").select("*").eq("company_id", company_id).order("created_at", desc=True).execute()
    return response.data or []
