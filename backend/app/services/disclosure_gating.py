# ═══════════════════════════════════════════════════════════════════════════
# Authoritative Disclosure Gating — Part 8
# ONE function: can_disclose_rfq_to_buyer()
# This is the ONLY place that decides whether a buyer can see supplier details.
# ═══════════════════════════════════════════════════════════════════════════
#
# Verifies (two paths):
#
# PATH A — Per-Project Quote Access (0.07% fee):
#   1. Buyer owns the RFQ
#   2. Payment exists
#   3. Payment is confirmed (status = 'paid')
#   4. Payment amount matches the server-calculated disclosure fee
#   5. Payment is for the correct RFQ
#   6. Payment has not been refunded/reversed (status != 'refunded')
#   7. Disclosure has not been revoked (revoked_at IS NULL)
#
# PATH B — Buyer Pro Subscription ($199/year, 50 unlocks/year):
#   1. Buyer owns the RFQ
#   2. Company has an active Buyer Pro subscription
#   3. Subscription current_period_end has not passed
#   4. Company has remaining disclosure allowance (> 0)
#   5. Disclosure has not been revoked
#
# Buyer Pro provides 50 annual company-level Supplier & Quote Access unlocks.
# When allowance is exhausted, the buyer falls through to individual Quote Access.
#
# Frontend components must NOT implement their own disclosure logic.
# ═══════════════════════════════════════════════════════════════════════════

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.core.logging import logger
from app.db.client import table
from app.services.payments.pricing import calculate_disclosure_fee
from app.services.payments.buyer_subscription import (
    is_buyer_pro_active,
    get_buyer_pro_allowance,
)


@dataclass(frozen=True)
class DisclosureGateResult:
    """Result of the authoritative disclosure gate check."""
    can_disclose: bool
    reason: str
    # Which path granted access
    via_buyer_pro: bool = False
    via_quote_access: bool = False
    # Diagnostic details (never exposed to buyer, for internal use only)
    ownership_ok: bool = False
    payment_exists: bool = False
    payment_confirmed: bool = False
    amount_matches: bool = False
    rfq_matches: bool = False
    not_refunded: bool = False
    not_revoked: bool = False
    buyer_pro_active: bool = False
    # Buyer Pro allowance details
    buyer_pro_allowance: int = 0
    buyer_pro_consumed: int = 0
    buyer_pro_remaining: int = 0


def can_disclose_rfq_to_buyer(
    *,
    rfq_project_id: str,
    buyer_company_id: str,
    user_id: str | None = None,
) -> DisclosureGateResult:
    """Authoritative disclosure authorization check.

    This is the ONE function that decides whether a buyer can see
    protected supplier information for an RFQ.

    Two paths to access:
    - PATH B (Buyer Pro): Active subscription with remaining allowance.
    - PATH A (Quote Access): Per-project payment unlocks that specific project.

    Buyer Pro is checked first — if active with remaining allowance,
    the buyer does not need per-project Quote Access payments.

    When Buyer Pro allowance is exhausted, the buyer falls through to
    individual Quote Access (PATH A).
    """
    # 1. Buyer owns the RFQ
    project = (
        table("rfq_projects")
        .select("id, company_id")
        .eq("id", rfq_project_id)
        .limit(1)
        .execute()
        .data
    )
    if not project:
        return DisclosureGateResult(
            can_disclose=False,
            reason="Project not found",
            ownership_ok=False,
        )
    if project[0]["company_id"] != buyer_company_id:
        return DisclosureGateResult(
            can_disclose=False,
            reason="Buyer does not own this RFQ",
            ownership_ok=False,
        )
    ownership_ok = True

    # ── PATH B: Buyer Pro Subscription ──
    # Check if company has active Buyer Pro subscription WITH remaining allowance.
    # is_buyer_pro_active() now checks allowance > 0.
    buyer_pro_active = False
    buyer_pro_allowance = 0
    buyer_pro_consumed = 0
    buyer_pro_remaining = 0
    try:
        buyer_pro_active = is_buyer_pro_active(buyer_company_id)
        if buyer_pro_active:
            allowance_info = get_buyer_pro_allowance(buyer_company_id)
            buyer_pro_allowance = allowance_info.get("allowance", 0)
            buyer_pro_consumed = allowance_info.get("consumed", 0)
            buyer_pro_remaining = allowance_info.get("remaining", 0)
    except Exception:
        logger.warning("buyer_pro_check_failed company=%s", buyer_company_id, exc_info=True)

    # GET authorization is read-only. Buyer Pro access exists only after the
    # explicit unlock mutation has created a ledger row for this project.
    not_revoked = True
    if buyer_pro_active:
        try:
            from app.services.payments.buyer_subscription import get_active_subscription
            active_sub = get_active_subscription(buyer_company_id)
            ledger = []
            if active_sub:
                ledger = (
                    table("buyer_pro_disclosure_ledger")
                    .select("id")
                    .eq("subscription_id", active_sub["id"])
                    .eq("rfq_project_id", rfq_project_id)
                    .limit(1)
                    .execute()
                    .data
                )
            if ledger:
                return DisclosureGateResult(
                    can_disclose=True,
                    reason="Disclosure authorized via consumed Buyer Pro unlock",
                    via_buyer_pro=True,
                    ownership_ok=ownership_ok,
                    not_revoked=True,
                    buyer_pro_active=True,
                    buyer_pro_allowance=buyer_pro_allowance,
                    buyer_pro_consumed=buyer_pro_consumed,
                    buyer_pro_remaining=buyer_pro_remaining,
                )
        except Exception:
            logger.error(
                "buyer_pro_ledger_check_failed company=%s project=%s — FAIL CLOSED",
                buyer_company_id, rfq_project_id, exc_info=True,
            )

    # ── PATH A: Per-Project Quote Access ──
    # 2-6. Check payment record
    # P0 fix: select revoked_at column for proper condition 7
    disclosure = (
        table("disclosure_payments")
        .select("id, status, disclosure_fee_cents, reference_cost_cents, rfq_project_id, currency, revoked_at")
        .eq("rfq_project_id", rfq_project_id)
        .eq("company_id", buyer_company_id)
        .order("created_at", desc=True)
        .limit(1)
        .execute()
        .data
    )

    if not disclosure:
        return DisclosureGateResult(
            can_disclose=False,
            reason="No payment record found and no active Buyer Pro subscription with remaining allowance",
            ownership_ok=ownership_ok,
            payment_exists=False,
            buyer_pro_active=buyer_pro_active,
            buyer_pro_remaining=buyer_pro_remaining,
        )
    payment_exists = True

    d = disclosure[0]

    # Evaluate ALL conditions without early returns (P0 fix: condition 6 was dead code)
    # 3. Payment confirmed
    payment_confirmed = d["status"] == "paid"

    # 4. Amount matches server-calculated fee
    # Re-derive the expected fee from the reference cost snapshot
    reference_cost_cents = d.get("reference_cost_cents", 0)
    amount_matches = True  # default
    if payment_confirmed and reference_cost_cents > 0:
        expected_fee = calculate_disclosure_fee(reference_cost_cents)
        stored_fee = d.get("disclosure_fee_cents") or 0
        if stored_fee != expected_fee.fee_cents:
            logger.warning(
                "disclosure_amount_mismatch project=%s recorded=%d expected=%d",
                rfq_project_id, stored_fee, expected_fee.fee_cents,
            )
            # Block if they paid less than required
            if stored_fee < expected_fee.fee_cents:
                amount_matches = False
            # Paid more — still OK (e.g., fee changed after checkout created)
    elif payment_confirmed and reference_cost_cents == 0:
        # P0 fix: zero reference cost with a paid record — verify the fee matches minimum
        expected_fee = calculate_disclosure_fee(0)
        stored_fee = d.get("disclosure_fee_cents") or 0
        if stored_fee < expected_fee.fee_cents:
            amount_matches = False

    # 5. Payment is for correct RFQ (redundant but explicit)
    rfq_matches = d["rfq_project_id"] == rfq_project_id

    # 6. Not refunded — P0 fix: evaluate independently (was dead code due to early return)
    not_refunded = d["status"] != "refunded"

    # 7. Revocation is explicit. identity_revealed=False is the initial
    # undisclosed state, not a revocation signal.
    revoked_at = d.get("revoked_at")
    not_revoked = revoked_at is None

    # Short-circuit with specific reason for common failure cases
    if not payment_confirmed:
        return DisclosureGateResult(
            can_disclose=False,
            reason=f"Payment status is '{d['status']}', not 'paid'",
            ownership_ok=ownership_ok,
            payment_exists=payment_exists,
            payment_confirmed=False,
            amount_matches=amount_matches,
            rfq_matches=rfq_matches,
            not_refunded=not_refunded,
            not_revoked=not_revoked,
            buyer_pro_active=buyer_pro_active,
        )


    can_disclose = all([ownership_ok, payment_exists, payment_confirmed,
                        amount_matches, rfq_matches, not_refunded, not_revoked])

    reason = "Disclosure authorized via Quote Access" if can_disclose else "One or more conditions failed"

    return DisclosureGateResult(
        can_disclose=can_disclose,
        reason=reason,
        via_quote_access=can_disclose,
        ownership_ok=ownership_ok,
        payment_exists=payment_exists,
        payment_confirmed=payment_confirmed,
        amount_matches=amount_matches,
        rfq_matches=rfq_matches,
        not_refunded=not_refunded,
        not_revoked=not_revoked,
        buyer_pro_active=buyer_pro_active,
    )
