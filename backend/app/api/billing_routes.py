from __future__ import annotations

import uuid as _uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.core.auth import CurrentUser, get_current_user, require_staff
from app.db.client import get_supabase
from app.services.payments.stripe_billing import (
    create_invoice_with_durable_operation,
    ensure_customer,
    list_company_invoices,
)

router = APIRouter()


class BillingAddress(BaseModel):
    line1: str | None = None
    line2: str | None = None
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None
    country: str | None = Field(default=None, min_length=2, max_length=2)


class BillingProfileIn(BaseModel):
    email: str | None = None
    name: str | None = None
    address: BillingAddress | None = None


class InvoiceCreateIn(BaseModel):
    company_id: str
    amount_cents: int = Field(gt=0)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    description: str = Field(min_length=1, max_length=500)
    due_days: int = Field(default=30, ge=1, le=90)
    collection_method: str = "send_invoice"
    metadata: dict[str, str] = Field(default_factory=dict)
    # P1-B FIX: Durable invoice operation ID for idempotent retries.
    # REQUIRED: The caller MUST provide a durable invoice_operation_id.
    # A retry after a lost response MUST reuse the same operation ID
    # to produce the same Stripe idempotency key and avoid duplicate invoices.
    invoice_operation_id: str


def _company_id(user: CurrentUser) -> str:
    if not user.company_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "No company association")
    return user.company_id


@router.get("/billing/customer")
def get_billing_customer(user: CurrentUser = Depends(get_current_user)) -> dict[str, Any]:
    company_id = _company_id(user)
    response = get_supabase().table("stripe_billing_customers").select("*").eq("company_id", company_id).limit(1).execute()
    return {"customer": response.data[0] if response.data else None}


@router.put("/billing/customer")
def update_billing_customer(body: BillingProfileIn, user: CurrentUser = Depends(get_current_user)) -> dict[str, Any]:
    company_id = _company_id(user)
    email = (body.email or user.email).strip()
    if not email:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Billing email is required.")
    result = ensure_customer(
        company_id=company_id,
        email=email,
        name=body.name or user.company_name,
        address=body.address.model_dump(exclude_none=True) if body.address else None,
    )
    customer = result["customer"]
    return {
        "customer": {
            "id": customer.id,
            "email": customer.email,
            "name": customer.name,
            "address": customer.address,
        },
        "record": result["record"],
    }


@router.get("/billing/invoices")
def get_billing_invoices(user: CurrentUser = Depends(get_current_user)) -> dict[str, Any]:
    return {"invoices": list_company_invoices(_company_id(user))}


@router.post("/billing/invoices")
def create_billing_invoice(body: InvoiceCreateIn, _staff: CurrentUser = Depends(require_staff)) -> dict[str, Any]:
    """Create an invoice using the FULL durable operation lifecycle.

    P2 FIX: The invoice operation is atomically claimed BEFORE Stripe
    side effects. If already completed, the existing result is returned
    without creating another Stripe invoice. If pending/failed, safe
    retry behavior is applied.
    """
    customer_row = (
        get_supabase()
        .table("stripe_billing_customers")
        .select("stripe_customer_id")
        .eq("company_id", body.company_id)
        .limit(1)
        .execute()
    )
    if not customer_row.data:
        raise HTTPException(status.HTTP_409_CONFLICT, "Billing customer is not configured for this company.")

    # P1-B FIX: invoice_operation_id is REQUIRED for durable idempotency.
    # Validate it's a proper UUID format.
    try:
        _uuid.UUID(body.invoice_operation_id, version=4)
    except ValueError:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "invoice_operation_id must be a valid UUID v4.",
        )
    invoice_operation_id = body.invoice_operation_id

    # P2 FIX: Use the full durable lifecycle instead of bare create_invoice.
    # This ensures:
    #   1. Operation is atomically claimed BEFORE Stripe
    #   2. Already-completed operations return existing result
    #   3. Failed operations can be safely retried
    #   4. After Stripe success, operation is marked completed
    return create_invoice_with_durable_operation(
        invoice_operation_id=invoice_operation_id,
        company_id=body.company_id,
        customer_id=customer_row.data[0]["stripe_customer_id"],
        amount_cents=body.amount_cents,
        currency=body.currency,
        description=body.description,
        due_days=body.due_days,
        collection_method=body.collection_method,
        metadata=body.metadata,
    )
