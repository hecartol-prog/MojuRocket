# ═══════════════════════════════════════════════════════════════════════════
# Commercial Pricing — Single Source of Truth
# ═══════════════════════════════════════════════════════════════════════════
# This module is the ONLY place where commercial prices are defined.
# No other file should hard-code $299, 0.07%, or any other commercial value.
# ═══════════════════════════════════════════════════════════════════════════

from __future__ import annotations

from dataclasses import dataclass


# ---------------------------------------------------------------------------
# Supplier Membership
# ---------------------------------------------------------------------------

SUPPLIER_MEMBERSHIP_AMOUNT_CENTS: int = 29900  # $299.00 in cents
SUPPLIER_MEMBERSHIP_CURRENCY: str = "USD"
SUPPLIER_MEMBERSHIP_PLAN_CODE: str = "supplier_membership"
SUPPLIER_MEMBERSHIP_NAME: str = "Supplier Membership"
SUPPLIER_MEMBERSHIP_DURATION_DAYS: int = 365

# 10-opportunity guarantee: membership extends until this many
# qualified opportunities have been delivered
GUARANTEE_OPPORTUNITY_TARGET: int = 10


# ---------------------------------------------------------------------------
# Buyer Disclosure Fee
# ---------------------------------------------------------------------------

# 0.07% = 7 basis points = 7 / 10_000
BUYER_DISCLOSURE_BPS: int = 7
BUYER_DISCLOSURE_BPS_DIVISOR: int = 10_000
BUYER_DISCLOSURE_PLAN_CODE: str = "buyer_disclosure"

# Configurable guardrails (NOT final commercial policy)
# These prevent unreasonably small or large charges
BUYER_DISCLOSURE_MIN_CENTS: int = 500    # $5.00 minimum
BUYER_DISCLOSURE_MAX_CENTS: int = 9900   # $99.00 maximum


# ---------------------------------------------------------------------------
# Buyer Pro Annual Subscription
# ---------------------------------------------------------------------------

BUYER_PRO_AMOUNT_CENTS: int = 19900  # $199.00 in cents
BUYER_PRO_CURRENCY: str = "USD"
BUYER_PRO_PLAN_CODE: str = "buyer_pro"
BUYER_PRO_NAME: str = "Buyer Pro"
BUYER_PRO_DURATION_DAYS: int = 365
BUYER_PRO_DISCLOSURE_ALLOWANCE: int = 50  # 50 Supplier & Quote Access unlocks per year


# ---------------------------------------------------------------------------
# Free Reference Cost
# ---------------------------------------------------------------------------

COST_INTELLIGENCE_FREE_PLAN_CODE: str = "cost_intelligence_free"


# ---------------------------------------------------------------------------
# Legacy Plan Codes (retired, must NOT execute)
# ---------------------------------------------------------------------------

RETIRED_PLAN_CODES: frozenset[str] = frozenset({
    "supplier_discovery",
    "competitive_rfq",
    "managed_procurement",
})


# ---------------------------------------------------------------------------
# Pricing helpers
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DisclosureFeeResult:
    """Result of disclosure fee calculation."""
    reference_cost_cents: int
    raw_fee_cents: int        # exact 0.07% before guardrails
    fee_cents: int            # after guardrails
    currency: str
    min_applied: bool         # True if minimum was applied
    max_applied: bool         # True if maximum was applied


def calculate_disclosure_fee(
    reference_cost_cents: int,
    currency: str = "USD",
) -> DisclosureFeeResult:
    """Calculate buyer disclosure fee: 0.07% of reference cost.

    Uses integer arithmetic to avoid floating-point monetary errors.
    Applies configurable min/max guardrails.

    Args:
        reference_cost_cents: Reference cost in cents (must be >= 0).
        currency: ISO 4217 currency code.

    Returns:
        DisclosureFeeResult with the calculated fee.
    """
    if reference_cost_cents < 0:
        raise ValueError("reference_cost_cents must be non-negative")

    # P0 fix: zero reference cost must not bypass payment — enforce minimum
    # A project with no cost estimate should not allow free disclosure.
    if reference_cost_cents == 0:
        # Apply the minimum fee regardless — no zero-cost disclosure allowed
        return DisclosureFeeResult(
            reference_cost_cents=0,
            raw_fee_cents=0,
            fee_cents=BUYER_DISCLOSURE_MIN_CENTS,
            currency=currency,
            min_applied=True,
            max_applied=False,
        )

    # Integer arithmetic: (reference_cents * bps) / divisor
    # This avoids floating-point entirely
    raw_fee_cents = (reference_cost_cents * BUYER_DISCLOSURE_BPS) // BUYER_DISCLOSURE_BPS_DIVISOR

    min_applied = False
    max_applied = False
    fee_cents = raw_fee_cents

    # Apply guardrails (zero-cost case handled above)
    if fee_cents < BUYER_DISCLOSURE_MIN_CENTS:
        fee_cents = BUYER_DISCLOSURE_MIN_CENTS
        min_applied = True

    if fee_cents > BUYER_DISCLOSURE_MAX_CENTS:
        fee_cents = BUYER_DISCLOSURE_MAX_CENTS
        max_applied = True

    return DisclosureFeeResult(
        reference_cost_cents=reference_cost_cents,
        raw_fee_cents=raw_fee_cents,
        fee_cents=fee_cents,
        currency=currency,
        min_applied=min_applied,
        max_applied=max_applied,
    )


def format_cents_as_dollars(cents: int) -> str:
    """Format cents as a dollar string like '$7.00'."""
    dollars = cents // 100
    remainder = cents % 100
    return f"${dollars}.{remainder:02d}"
