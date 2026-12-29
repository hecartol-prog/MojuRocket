# ═══════════════════════════════════════════════════════════════════════════
# Supplier Opportunity Service — Part 8
# Opportunity state machine, dispatch, accept/decline, quotation submission
# ═══════════════════════════════════════════════════════════════════════════
#
# STATE MACHINE:
#   assigned → viewed → accepted → quotation_submitted
#   assigned → viewed → declined
#   assigned → declined (direct)
#   assigned → expired (timeout)
#   declined → assigned (operator reopen only)
#   quotation_submitted → quotation_revised (new version)
#
# Only MUJU operators can dispatch and reopen.
# Suppliers can only view, accept, decline, and submit quotations.
# ═══════════════════════════════════════════════════════════════════════════

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException, status

from app.core.logging import logger
from app.db.client import insert_audit, table
from app.services.payments.pricing import GUARANTEE_OPPORTUNITY_TARGET


# ---------------------------------------------------------------------------
# Opportunity State Machine
# ---------------------------------------------------------------------------

# Valid transitions: current_state → set of allowed next states
OPPORTUNITY_TRANSITIONS: dict[str, set[str]] = {
    "assigned": {"viewed", "declined", "expired"},
    "viewed": {"accepted", "declined"},
    "accepted": {"quotation_submitted", "declined", "expired"},
    "quotation_submitted": {"quotation_revised"},
    "quotation_revised": {"quotation_revised"},  # can keep revising
    "declined": {"assigned"},  # only operator can reopen
    "expired": set(),  # terminal (unless operator reassigns)
}


def validate_opportunity_transition(current: str, target: str, *, is_operator: bool = False) -> None:
    """Validate a state transition. Raises ValueError if invalid.

    Some transitions are operator-only (e.g., reopening a declined opportunity).
    """
    # Operator-only transitions
    if current == "declined" and target == "assigned":
        if not is_operator:
            raise ValueError(f"Only MUJU operators can reopen a declined opportunity (cannot go {current} → {target})")
        return  # allowed for operators

    if current == "expired" and target == "assigned":
        if not is_operator:
            raise ValueError(f"Only MUJU operators can reassign an expired opportunity")
        return

    allowed = OPPORTUNITY_TRANSITIONS.get(current, set())
    if target not in allowed:
        raise ValueError(f"Invalid opportunity transition: {current} → {target}")


# ---------------------------------------------------------------------------
# Dispatch (operator-controlled)
# ---------------------------------------------------------------------------


class AtomicDispatchError(HTTPException):
    """Raised when the atomic dispatch RPC fails.

    This is a controlled server error — the dispatch must NOT succeed
    partially. If the atomic RPC fails, no opportunity or counter
    change may persist.
    """

    def __init__(self, supplier_id: str, detail: str) -> None:
        super().__init__(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"Atomic opportunity dispatch failed for supplier {supplier_id}: {detail}",
        )


def dispatch_opportunity(
    *,
    rfq_project_id: str,
    supplier_id: str,
    match_score: float | None = None,
    match_reasons: list[str] | None = None,
    qualification_basis: str | None = None,
    operator_id: str | None = None,
) -> dict[str, Any]:
    """Dispatch a qualified RFQ opportunity to a supplier.

    ATOMIC CONTRACT (P0-1):
    Uses the atomic_dispatch_opportunity PostgreSQL RPC which performs
    ALL of the following in a single database transaction:

    A. Validates the supplier exists (company_id lookup)
    B. Checks whether the opportunity already exists for the RFQ/supplier
    C. If it already exists: returns it without incrementing the counter (idempotent)
    D. If not: INSERT rfq_opportunities + UPDATE membership counter atomically
    E. On ANY failure: neither the opportunity nor counter change persists

    The previous two-step (INSERT then RPC) was unsafe: if the counter
    RPC failed after the INSERT succeeded, a permanent counter discrepancy
    could result. This atomic RPC eliminates that class of bug.

    Only MUJU operators should call this.
    """
    from app.db.client import get_supabase
    from app.services.payments.pricing import GUARANTEE_OPPORTUNITY_TARGET

    now = datetime.now(timezone.utc)

    # Resolve company_id first (fails fast if supplier doesn't exist)
    company_id = _get_supplier_company_id(supplier_id)

    # Call the atomic PostgreSQL RPC — single transaction
    try:
        result = (
            get_supabase()
            .rpc("atomic_dispatch_opportunity", {
                "p_rfq_project_id": rfq_project_id,
                "p_supplier_id": supplier_id,
                "p_company_id": company_id,
                "p_match_score": match_score,
                "p_match_reasons": match_reasons or [],
                "p_qualification_basis": qualification_basis,
                "p_operator_id": operator_id,
                "p_guarantee_target": GUARANTEE_OPPORTUNITY_TARGET,
                "p_now": now.isoformat(),
            })
            .execute()
        )
    except Exception as exc:
        logger.error(
            "atomic_dispatch_failed supplier=%s rfq=%s error=%s — NO fallback",
            supplier_id, rfq_project_id, str(exc)[:200],
        )
        raise AtomicDispatchError(supplier_id, str(exc)[:200]) from exc

    if not result.data:
        raise AtomicDispatchError(
            supplier_id,
            "atomic_dispatch_opportunity RPC returned no data",
        )

    # Parse the JSONB result from the RPC
    rpc_result = result.data[0] if isinstance(result.data, list) else result.data

    # The RPC returns a dict-like with the JSONB fields
    # Supabase Python client may return the JSONB as a dict directly
    if isinstance(rpc_result, dict):
        dispatch_data = rpc_result
    else:
        # If returned as a JSON string, parse it
        import json
        dispatch_data = json.loads(rpc_result) if isinstance(rpc_result, str) else rpc_result

    already_dispatched = dispatch_data.get("already_dispatched", False)
    counter_incremented = dispatch_data.get("counter_incremented", False)
    opportunity_id = dispatch_data.get("opportunity_id")

    # Fetch the actual opportunity record for the return value
    opp_resp = (
        table("rfq_opportunities")
        .select("*")
        .eq("id", opportunity_id)
        .limit(1)
        .execute()
    )
    opportunity = opp_resp.data[0] if opp_resp.data else {"id": opportunity_id}

    if already_dispatched:
        logger.info(
            "dispatch_idempotent opportunity=%s supplier=%s project=%s",
            opportunity_id, supplier_id, rfq_project_id,
        )
    else:
        logger.info(
            "opportunity_dispatched id=%s supplier=%s project=%s counter_incremented=%s",
            opportunity_id, supplier_id, rfq_project_id, counter_incremented,
        )
        insert_audit(
            actor_id=operator_id,
            company_id=company_id,
            action="opportunity_dispatched",
            entity_type="rfq_opportunity",
            entity_id=opportunity_id,
            metadata={"rfq_project_id": rfq_project_id, "supplier_id": supplier_id, "match_score": match_score},
        )

    return {"opportunity": opportunity, "already_dispatched": already_dispatched}


def _get_supplier_company_id(supplier_id: str) -> str:
    """Get company_id for a supplier."""
    resp = table("suppliers").select("company_id").eq("id", supplier_id).execute()
    if not resp.data:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Supplier not found.")
    return resp.data[0]["company_id"]


class AtomicCounterError(HTTPException):
    """Raised when the atomic opportunity counter RPC fails.

    This is a controlled server error — the dispatch must NOT succeed
    if the counter cannot be atomically incremented, as that would
    reintroduce the race condition.
    """

    def __init__(self, supplier_id: str, detail: str) -> None:
        super().__init__(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"Atomic opportunity counter failed for supplier {supplier_id}: {detail}",
        )


def _increment_membership_opportunity_count(supplier_id: str) -> None:
    """Increment the qualified_opportunities_delivered on active membership.

    Uses the atomic_increment_opportunity_count Postgres RPC for race-free
    counter increment. If the RPC fails, raises AtomicCounterError — the
    caller must NOT create a successful opportunity dispatch.

    There is NO fallback to read-then-write. The read-then-write pattern
    reintroduces the original race condition where concurrent dispatches
    can lose increments.
    """
    from app.services.payments.membership import get_active_membership
    from app.db.client import get_supabase

    membership = get_active_membership(supplier_id)
    if not membership:
        logger.info("dispatch_no_active_membership supplier=%s", supplier_id)
        return

    membership_id = membership["id"]

    # ONLY path: atomic Postgres RPC — single UPDATE SET count = count + 1
    # No fallback. If this fails, the dispatch fails.
    try:
        result = (
            get_supabase()
            .rpc("atomic_increment_opportunity_count", {
                "p_membership_id": membership_id,
                "p_guarantee_target": GUARANTEE_OPPORTUNITY_TARGET,
            })
            .execute()
        )
        if result.data:
            row = result.data[0] if isinstance(result.data, list) else result.data
            new_count = row.get("qualified_opportunities_delivered", 0)
            remaining = row.get("opportunities_remaining", 0)
            logger.info(
                "membership_opportunity_count_incremented_atomic supplier=%s count=%d remaining=%d",
                supplier_id, new_count, remaining,
            )
            return
        # RPC returned no data — treat as failure
        raise AtomicCounterError(
            supplier_id,
            "atomic_increment_opportunity_count RPC returned no data",
        )
    except AtomicCounterError:
        raise  # re-raise our controlled error
    except Exception as exc:
        logger.error(
            "atomic_rpc_failed supplier=%s error=%s — dispatch aborted, no fallback",
            supplier_id, str(exc)[:200],
        )
        raise AtomicCounterError(supplier_id, str(exc)[:200]) from exc


# ---------------------------------------------------------------------------
# Supplier Actions (view, accept, decline)
# ---------------------------------------------------------------------------


def view_opportunity(
    *,
    opportunity_id: str,
    supplier_id: str,
) -> dict[str, Any]:
    """Mark an opportunity as viewed by the supplier.

    Validates tenant: the supplier must own the opportunity.
    """
    opp = _get_opportunity_for_supplier(opportunity_id, supplier_id)

    if opp["status"] == "assigned":
        now = datetime.now(timezone.utc)
        updated = (
            table("rfq_opportunities")
            .update({"status": "viewed", "viewed_at": now.isoformat(), "updated_at": now.isoformat()})
            .eq("id", opportunity_id)
            .execute()
            .data[0]
        )
        return updated

    # Already viewed or further along — idempotent
    return opp


def accept_opportunity(
    *,
    opportunity_id: str,
    supplier_id: str,
) -> dict[str, Any]:
    """Supplier accepts an opportunity.

    Valid from: assigned, viewed
    """
    opp = _get_opportunity_for_supplier(opportunity_id, supplier_id)

    if opp["status"] == "assigned":
        # Allow direct accept from assigned (auto-view)
        now = datetime.now(timezone.utc)
        table("rfq_opportunities").update({
            "status": "viewed", "viewed_at": now.isoformat(), "updated_at": now.isoformat()
        }).eq("id", opportunity_id).execute()
        opp["status"] = "viewed"

    validate_opportunity_transition(opp["status"], "accepted")

    now = datetime.now(timezone.utc)
    updated = (
        table("rfq_opportunities")
        .update({"status": "accepted", "accepted_at": now.isoformat(), "updated_at": now.isoformat()})
        .eq("id", opportunity_id)
        .execute()
        .data[0]
    )

    insert_audit(
        actor_id=None,  # supplier user — we don't have their user_id here
        company_id=opp.get("company_id"),
        action="opportunity_accepted",
        entity_type="rfq_opportunity",
        entity_id=opportunity_id,
    )

    return updated


def decline_opportunity(
    *,
    opportunity_id: str,
    supplier_id: str,
    reason: str | None = None,
) -> dict[str, Any]:
    """Supplier declines an opportunity.

    Valid from: assigned, viewed, accepted
    """
    opp = _get_opportunity_for_supplier(opportunity_id, supplier_id)
    validate_opportunity_transition(opp["status"], "declined")

    now = datetime.now(timezone.utc)
    updated = (
        table("rfq_opportunities")
        .update({
            "status": "declined",
            "declined_at": now.isoformat(),
            "decline_reason": reason,
            "updated_at": now.isoformat(),
        })
        .eq("id", opportunity_id)
        .execute()
        .data[0]
    )

    insert_audit(
        actor_id=None,
        company_id=opp.get("company_id"),
        action="opportunity_declined",
        entity_type="rfq_opportunity",
        entity_id=opportunity_id,
        metadata={"reason": reason},
    )

    return updated


# ---------------------------------------------------------------------------
# Quotation Submission
# ---------------------------------------------------------------------------


def submit_quotation(
    *,
    opportunity_id: str,
    supplier_id: str,
    rfq_project_id: str,
    amount: float,
    currency: str = "USD",
    lead_time_days: int | None = None,
    validity_days: int | None = None,
    notes: str | None = None,
    commercial_terms: dict[str, Any] | None = None,
    quotation_date: str | None = None,
    submitted_by: str | None = None,
    company_id: str | None = None,
) -> dict[str, Any]:
    """Submit a quotation against an accepted opportunity.

    The opportunity must be in 'accepted' or 'quotation_submitted' or
    'quotation_revised' state. If resubmitting, creates a new version.

    Never accepts supplier_id from the client — derived from auth.
    """
    opp = _get_opportunity_for_supplier(opportunity_id, supplier_id)

    # Validate opportunity state
    if opp["status"] not in ("accepted", "quotation_submitted", "quotation_revised"):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Cannot submit quotation for opportunity in '{opp['status']}' state. "
            f"Accept the opportunity first.",
        )

    now = datetime.now(timezone.utc)
    q_date = quotation_date or now.strftime("%Y-%m-%d")

    # Get current version count
    existing_quotes = (
        table("supplier_quotations")
        .select("id, version")
        .eq("rfq_opportunity_id", opportunity_id)
        .order("version", desc=True)
        .limit(1)
        .execute()
        .data
    )
    next_version = (existing_quotes[0]["version"] + 1) if existing_quotes else 1

    # Determine the new opportunity status
    new_opp_status = "quotation_submitted" if next_version == 1 else "quotation_revised"

    # Create the quotation record
    quotation = (
        table("supplier_quotations")
        .insert({
            "rfq_opportunity_id": opportunity_id,
            "rfq_project_id": rfq_project_id,
            "supplier_id": supplier_id,
            "company_id": company_id,
            "version": next_version,
            "amount": amount,
            "currency": currency,
            "lead_time_days": lead_time_days,
            "validity_days": validity_days,
            "notes": notes,
            "commercial_terms": commercial_terms or {},
            "quotation_date": q_date,
            "submitted_by": submitted_by,
            "status": "submitted",
            "submitted_at": now.isoformat(),
        })
        .execute()
        .data[0]
    )

    # Update opportunity status
    table("rfq_opportunities").update({
        "status": new_opp_status,
        "quotation_id": quotation["id"],
        "responded_at": now.isoformat(),
        "updated_at": now.isoformat(),
    }).eq("id", opportunity_id).execute()

    action = "quotation_submitted" if next_version == 1 else "quotation_revised"
    insert_audit(
        actor_id=submitted_by,
        company_id=company_id,
        action=action,
        entity_type="supplier_quotation",
        entity_id=quotation["id"],
        metadata={"opportunity_id": opportunity_id, "version": next_version, "rfq_project_id": rfq_project_id},
    )

    logger.info(
        "quotation_submitted id=%s version=%d opportunity=%s supplier=%s",
        quotation["id"], next_version, opportunity_id, supplier_id,
    )

    return quotation


# ---------------------------------------------------------------------------
# Query Helpers
# ---------------------------------------------------------------------------


def list_opportunities_for_supplier(
    supplier_id: str,
    status_filter: str | None = None,
) -> list[dict[str, Any]]:
    """List all opportunities for a supplier.

    Only returns opportunities belonging to this supplier (tenant isolation).
    """
    query = (
        table("rfq_opportunities")
        .select("*, rfq_projects(id, title, status, application_category_id, product_family_id)")
        .eq("supplier_id", supplier_id)
        .order("dispatched_at", desc=True)
    )
    if status_filter:
        query = query.eq("status", status_filter)
    return query.execute().data


def get_opportunity_detail(
    opportunity_id: str,
    supplier_id: str,
) -> dict[str, Any]:
    """Get detailed opportunity info for a supplier (with RFQ summary).

    Tenant-isolated: only the owning supplier can see this.
    """
    opp = _get_opportunity_for_supplier(opportunity_id, supplier_id)

    # Enrich with RFQ info
    rfq = (
        table("rfq_projects")
        .select("id, title, status, specifications, application_category_id, product_family_id, created_at")
        .eq("id", opp["rfq_project_id"])
        .single()
        .execute()
        .data
    )

    # Get any submitted quotations
    quotations = (
        table("supplier_quotations")
        .select("id, version, amount, currency, lead_time_days, validity_days, notes, quotation_date, status, submitted_at")
        .eq("rfq_opportunity_id", opportunity_id)
        .order("version", desc=True)
        .execute()
        .data
    )

    return {
        **opp,
        "rfq": rfq,
        "quotations": quotations,
    }


def get_opportunity_count(supplier_id: str) -> int:
    """Count of qualified, non-invalidated opportunities."""
    resp = (
        table("rfq_opportunities")
        .select("id", count="exact")
        .eq("supplier_id", supplier_id)
        .in_("status", ["assigned", "viewed", "accepted", "quotation_submitted", "quotation_revised", "qualified", "dispatched"])
        .execute()
    )
    return resp.count if resp.count is not None else len(resp.data)


# ---------------------------------------------------------------------------
# Qualified Opportunity Determination (Section 10)
# ---------------------------------------------------------------------------


def is_qualified_supplier_opportunity(
    *,
    opportunity_id: str,
    supplier_id: str,
) -> tuple[bool, str]:
    """Determine whether an opportunity is a genuinely qualified supplier opportunity.

    This is the ONE authoritative function for the 10-opportunity guarantee rule.
    An opportunity counts as qualified only if ALL of the following hold:

    1. Valid RFQ project exists and is in a valid state
    2. Sufficient technical specification (classification completed)
    3. Valid classification (application_category_id is set)
    4. Valid Reference Cost or cost-estimation result exists
    5. Supplier capability match was performed (match_score exists)
    6. Supplier has eligible/active membership (or staff override)
    7. No disqualifying supplier status (not invalidated, duplicate, or rejected)
    8. Dispatch was actually made to this supplier (dispatched_at is set)

    Returns:
        (is_qualified, reason) — a tuple of bool and explanation string.
    """
    # 1. Fetch the opportunity
    opp_resp = (
        table("rfq_opportunities")
        .select("*")
        .eq("id", opportunity_id)
        .eq("supplier_id", supplier_id)
        .limit(1)
        .execute()
        .data
    )
    if not opp_resp:
        return False, "Opportunity not found or does not belong to this supplier"
    opp = opp_resp[0]

    # 7. Check disqualifying status
    if opp["status"] in ("invalidated", "duplicate", "expired", "declined"):
        return False, f"Opportunity status is '{opp['status']}' which is disqualifying"

    if not opp.get("counts_toward_guarantee", True):
        return False, "Opportunity is marked as not counting toward guarantee"

    # 8. Dispatch was actually made
    if not opp.get("dispatched_at"):
        return False, "Opportunity has not been dispatched to this supplier"

    # Now check the RFQ project conditions
    rfq_project_id = opp.get("rfq_project_id")
    if not rfq_project_id:
        return False, "Opportunity has no associated RFQ project"

    project_resp = (
        table("rfq_projects")
        .select("id, status, application_category_id, product_family_id")
        .eq("id", rfq_project_id)
        .limit(1)
        .execute()
        .data
    )
    if not project_resp:
        return False, "Associated RFQ project does not exist"
    project = project_resp[0]

    # 1. Valid RFQ state
    if project["status"] in ("draft", "deleted", "archived"):
        return False, f"RFQ project status '{project['status']}' is not valid for qualification"

    # 3. Valid classification
    if not project.get("application_category_id"):
        return False, "RFQ has not been classified (no application_category_id)"

    # 4. Reference Cost exists
    cost_resp = (
        table("rfq_cost_estimates")
        .select("id")
        .eq("rfq_project_id", rfq_project_id)
        .limit(1)
        .execute()
        .data
    )
    if not cost_resp:
        return False, "No Reference Cost / cost estimate exists for this RFQ"

    # 5. Supplier capability match was performed
    if opp.get("capability_match_score") is None and not opp.get("match_reasons"):
        return False, "No capability match score or reasons recorded"

    # 6. Supplier membership is active
    from app.services.payments.membership import is_membership_active
    if not is_membership_active(supplier_id):
        return False, "Supplier does not have an active membership"

    return True, "All qualification criteria met"


# ---------------------------------------------------------------------------
# Internal Helpers
# ---------------------------------------------------------------------------


def _get_opportunity_for_supplier(opportunity_id: str, supplier_id: str) -> dict[str, Any]:
    """Get an opportunity, enforcing tenant isolation.

    The supplier_id MUST be derived from the authenticated user's identity,
    never from the client request.
    """
    resp = (
        table("rfq_opportunities")
        .select("*")
        .eq("id", opportunity_id)
        .limit(1)
        .execute()
    )
    if not resp.data:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Opportunity not found.")

    opp = resp.data[0]

    # Tenant isolation: supplier must own this opportunity
    if opp["supplier_id"] != supplier_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Access denied.")

    return opp


def reopen_opportunity(
    *,
    opportunity_id: str,
    operator_id: str | None = None,
) -> dict[str, Any]:
    """Operator reopens a declined/expired opportunity.

    Only MUJU operators can do this.
    """
    resp = (
        table("rfq_opportunities")
        .select("id, status, supplier_id, company_id")
        .eq("id", opportunity_id)
        .limit(1)
        .execute()
    )
    if not resp.data:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Opportunity not found.")

    opp = resp.data[0]
    validate_opportunity_transition(opp["status"], "assigned", is_operator=True)

    now = datetime.now(timezone.utc)
    updated = (
        table("rfq_opportunities")
        .update({
            "status": "assigned",
            "dispatched_at": now.isoformat(),
            "declined_at": None,
            "decline_reason": None,
            "updated_at": now.isoformat(),
        })
        .eq("id", opportunity_id)
        .execute()
        .data[0]
    )

    insert_audit(
        actor_id=operator_id,
        company_id=opp.get("company_id"),
        action="opportunity_reopened",
        entity_type="rfq_opportunity",
        entity_id=opportunity_id,
    )

    return updated
