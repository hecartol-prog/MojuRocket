# ═══════════════════════════════════════════════════════════════════════════
# Supplier Opportunity Routes — Part 8
# Supplier-facing opportunity workflow: view, accept, decline, submit quotation
# ═══════════════════════════════════════════════════════════════════════════

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from typing import Optional

from app.core.auth import CurrentUser, require_supplier
from app.core.rate_limit import check_quotation_submit_limit
from app.db.client import table, insert_audit
from app.services.supplier_opportunities import (
    list_opportunities_for_supplier,
    get_opportunity_detail,
    view_opportunity,
    accept_opportunity,
    decline_opportunity,
    submit_quotation,
    get_opportunity_count,
)

router = APIRouter(prefix="/supplier/opportunities")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _get_supplier_id(user: CurrentUser) -> str:
    """Derive supplier_id from the authenticated user's company.

    NEVER accepts supplier_id from the client.
    """
    if not user.company_id:
        raise HTTPException(403, detail="No company association")
    resp = (
        table("suppliers")
        .select("id, company_id")
        .eq("company_id", user.company_id)
        .limit(1)
        .execute()
    )
    if not resp.data:
        raise HTTPException(404, detail="No supplier profile found for your company")
    return resp.data[0]["id"]


# ---------------------------------------------------------------------------
# Pydantic Models
# ---------------------------------------------------------------------------

class QuotationSubmissionIn(BaseModel):
    """Supplier quotation submission — all fields server-validated."""
    amount: float = Field(gt=0, description="Quotation amount in the given currency")
    currency: str = Field(default="USD", max_length=3, description="ISO 4217 currency code")
    lead_time_days: Optional[int] = Field(default=None, ge=1, le=365, description="Lead time in days")
    validity_days: Optional[int] = Field(default=None, ge=1, le=365, description="Quotation validity in days")
    notes: Optional[str] = Field(default=None, max_length=2000, description="Supplier notes")
    commercial_terms: Optional[dict] = Field(default=None, description="Additional commercial terms")
    quotation_date: Optional[str] = Field(default=None, description="Quotation date YYYY-MM-DD")


class DeclineIn(BaseModel):
    reason: Optional[str] = Field(default=None, max_length=1000, description="Decline reason")


# ---------------------------------------------------------------------------
# 1. List Opportunities
# ---------------------------------------------------------------------------

@router.get("")
async def list_opportunities(
    status: Optional[str] = Query(None, description="Filter by status"),
    user: CurrentUser = Depends(require_supplier),
):
    """List all RFQ opportunities for the authenticated supplier."""
    supplier_id = await _get_supplier_id(user)

    # Check membership
    from app.services.payments.membership import is_membership_active
    has_membership = is_membership_active(supplier_id)
    if not has_membership and not user.is_staff:
        raise HTTPException(403, detail="Active membership required to view opportunities")

    opportunities = list_opportunities_for_supplier(supplier_id, status_filter=status)
    opp_count = get_opportunity_count(supplier_id)

    return {
        "data": opportunities,
        "total_opportunities": opp_count,
        "has_membership": has_membership,
    }


# ---------------------------------------------------------------------------
# 2. Opportunity Count (for membership display)
#    MUST be declared before /{opportunity_id} to avoid route collision.
#    Without this, GET /count matches /{opportunity_id} with id="count".
# ---------------------------------------------------------------------------

@router.get("/count")
async def opportunity_count(user: CurrentUser = Depends(require_supplier)):
    """Get the count of qualified opportunities for membership display."""
    supplier_id = await _get_supplier_id(user)
    count = get_opportunity_count(supplier_id)

    from app.services.payments.pricing import GUARANTEE_OPPORTUNITY_TARGET
    return {
        "count": count,
        "guarantee_target": GUARANTEE_OPPORTUNITY_TARGET,
        "remaining": max(0, GUARANTEE_OPPORTUNITY_TARGET - count),
    }


# ---------------------------------------------------------------------------
# 3. Opportunity Detail
# ---------------------------------------------------------------------------

@router.get("/{opportunity_id}")
async def get_opportunity(
    opportunity_id: str,
    user: CurrentUser = Depends(require_supplier),
):
    """Get detailed opportunity info including RFQ summary."""
    supplier_id = await _get_supplier_id(user)
    detail = get_opportunity_detail(opportunity_id, supplier_id)

    # Auto-mark as viewed
    if detail["status"] == "assigned":
        view_opportunity(opportunity_id=opportunity_id, supplier_id=supplier_id)
        detail["status"] = "viewed"

    return {"data": detail}


# ---------------------------------------------------------------------------
# 4. Accept Opportunity
# ---------------------------------------------------------------------------

@router.post("/{opportunity_id}/accept")
async def accept_op(
    opportunity_id: str,
    user: CurrentUser = Depends(require_supplier),
):
    """Accept an RFQ opportunity."""
    supplier_id = await _get_supplier_id(user)
    result = accept_opportunity(opportunity_id=opportunity_id, supplier_id=supplier_id)
    return {"data": result}


# ---------------------------------------------------------------------------
# 5. Decline Opportunity
# ---------------------------------------------------------------------------

@router.post("/{opportunity_id}/decline")
async def decline_op(
    opportunity_id: str,
    body: DeclineIn = DeclineIn(),
    user: CurrentUser = Depends(require_supplier),
):
    """Decline an RFQ opportunity."""
    supplier_id = await _get_supplier_id(user)
    result = decline_opportunity(
        opportunity_id=opportunity_id,
        supplier_id=supplier_id,
        reason=body.reason,
    )
    return {"data": result}


# ---------------------------------------------------------------------------
# 6. Submit Quotation
# ---------------------------------------------------------------------------

@router.post("/{opportunity_id}/quotation")
async def submit_quote(
    opportunity_id: str,
    body: QuotationSubmissionIn,
    user: CurrentUser = Depends(require_supplier),
):
    """Submit a quotation against an accepted opportunity.

    The supplier_id is ALWAYS derived from the authenticated session.
    Never trusts client-supplied supplier_id.
    """
    check_quotation_submit_limit(user.id)
    supplier_id = await _get_supplier_id(user)

    # Get the opportunity to find the RFQ project ID
    opp = (
        table("rfq_opportunities")
        .select("id, rfq_project_id, status, supplier_id")
        .eq("id", opportunity_id)
        .limit(1)
        .execute()
    )
    if not opp.data:
        raise HTTPException(404, detail="Opportunity not found")

    # Tenant isolation
    if opp.data[0]["supplier_id"] != supplier_id:
        raise HTTPException(403, detail="Access denied")

    rfq_project_id = opp.data[0]["rfq_project_id"]

    quotation = submit_quotation(
        opportunity_id=opportunity_id,
        supplier_id=supplier_id,
        rfq_project_id=rfq_project_id,
        amount=body.amount,
        currency=body.currency,
        lead_time_days=body.lead_time_days,
        validity_days=body.validity_days,
        notes=body.notes,
        commercial_terms=body.commercial_terms,
        quotation_date=body.quotation_date,
        submitted_by=user.id,
        company_id=user.company_id,
    )

    return {"data": quotation}



