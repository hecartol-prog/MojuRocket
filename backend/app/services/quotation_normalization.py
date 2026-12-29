# ═══════════════════════════════════════════════════════════════════════════
# Quotation Normalization Service — Section 19
# Separates SUPPLIER_ORIGINAL from MUJU_INTERNAL representation.
# The original quotation is NEVER modified — normalization produces a separate
# internal representation used for comparison and intelligence.
# ═══════════════════════════════════════════════════════════════════════════

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.core.logging import logger
from app.db.client import table


# ---------------------------------------------------------------------------
# Currency normalization (all amounts converted to USD cents for comparison)
# ---------------------------------------------------------------------------

# Simple fixed rates for normalization; in production, use a forex API
_NORMALIZATION_RATES: dict[str, float] = {
    "USD": 1.0,
    "EUR": 1.08,
    "GBP": 1.27,
    "CNY": 0.14,
    "JPY": 0.0067,
    "CHF": 1.13,
    "CAD": 0.74,
    "AUD": 0.65,
    "KRW": 0.00075,
}


def normalize_amount_to_usd(amount: float | int | None, currency: str | None) -> float | None:
    """Return a comparable USD amount, or None when no trusted FX rate exists."""
    if amount is None:
        return None
    rate = _NORMALIZATION_RATES.get((currency or "").upper())
    if rate is None:
        return None
    return float(amount) * rate

# P0 fix: Currencies not in _NORMALIZATION_RATES are NOT COMPARABLE.
# They must NOT silently default to FX=1.0 (treated as USD-equivalent).
# Normalization returns None for unsupported currencies, and comparison
# logic must skip those quotations.


@dataclass(frozen=True)
class NormalizedQuotationInternal:
    """MUJU internal normalized representation of a supplier quotation.

    This is SEPARATE from the supplier's original quotation.
    Used for internal comparison, benchmarking, and intelligence.
    NEVER exposed to other suppliers.
    """
    quotation_id: str
    opportunity_id: str
    rfq_project_id: str
    supplier_id: str
    # Original values (preserved for reference)
    original_amount: float
    original_currency: str
    original_lead_time_days: int | None
    original_validity_days: int | None
    # Normalized values (USD cents, for comparison; None if currency not supported)
    normalized_amount_usd_cents: int | None
    normalized_lead_time_days: int | None
    # Scope normalization
    scope_completeness: str  # "full", "partial", "minimal"
    excluded_categories: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    # Anomaly flags
    anomalies: list[dict[str, Any]] = field(default_factory=list)
    # Metadata
    normalization_version: int = 1


def normalize_supplier_quotation(
    *,
    quotation_id: str,
    rfq_project_id: str | None = None,
) -> NormalizedQuotationInternal:
    """Normalize a supplier quotation into the MUJU internal representation.

    This function:
    1. Reads the ORIGINAL supplier_quotations record (never modifies it)
    2. Converts currency to USD cents using current rates
    3. Normalizes lead time
    4. Determines scope completeness
    5. Identifies anomalies
    6. Returns a NormalizedQuotationInternal (NOT stored — computed on demand)

    The separation between SUPPLIER_ORIGINAL and MUJU_INTERNAL is EXPLICIT:
    - supplier_quotations table = SUPPLIER_ORIGINAL (immutable per version)
    - This function output = MUJU_INTERNAL (computed, not stored in supplier tables)
    """
    # Fetch the original quotation
    resp = (
        table("supplier_quotations")
        .select("*")
        .eq("id", quotation_id)
        .limit(1)
        .execute()
        .data
    )
    if not resp:
        raise ValueError(f"Quotation {quotation_id} not found")
    q = resp[0]

    # Fetch opportunity for context
    opp_id = q.get("rfq_opportunity_id", "")
    opp_resp = (
        table("rfq_opportunities")
        .select("id, rfq_project_id, supplier_id")
        .eq("id", opp_id)
        .limit(1)
        .execute()
        .data
    ) if opp_id else []
    opp = opp_resp[0] if opp_resp else {}
    project_id = rfq_project_id or opp.get("rfq_project_id") or q.get("rfq_project_id")
    supplier_id = opp.get("supplier_id") or q.get("supplier_id")

    # Currency normalization
    original_amount = q.get("amount", 0)
    original_currency = (q.get("currency") or "USD").upper()
    rate = _NORMALIZATION_RATES.get(original_currency)

    # P0 fix: Unsupported currencies are NOT COMPARABLE
    # They must NOT be silently treated as USD (FX=1.0 was a critical bug)
    if rate is None:
        logger.warning(
            "quotation_unsupported_currency quotation=%s currency=%s amount=%s",
            quotation_id, original_currency, original_amount,
        )
        normalized_cents = None  # Not comparable — excluded from cross-supplier comparison
    else:
        normalized_usd = original_amount * rate
        normalized_cents = int(round(normalized_usd * 100))

    # Lead time normalization
    lead_time = q.get("lead_time_days")
    validity = q.get("validity_days")

    # Scope completeness determination
    commercial_terms = q.get("commercial_terms") or {}
    scope = _determine_scope_completeness(q, commercial_terms)

    # Anomaly detection
    anomalies = _detect_quotation_anomalies(q, project_id)

    return NormalizedQuotationInternal(
        quotation_id=quotation_id,
        opportunity_id=opp_id,
        rfq_project_id=project_id or "",
        supplier_id=supplier_id or "",
        original_amount=original_amount,
        original_currency=original_currency,
        original_lead_time_days=lead_time,
        original_validity_days=validity,
        normalized_amount_usd_cents=normalized_cents,
        normalized_lead_time_days=lead_time,
        scope_completeness=scope,
        excluded_categories=commercial_terms.get("exclusions", []),
        assumptions=commercial_terms.get("assumptions", []),
        anomalies=anomalies,
    )


def compare_normalized_quotations(
    quotations: list[NormalizedQuotationInternal],
) -> dict[str, Any]:
    """Compare multiple normalized quotations for the same RFQ.

    Returns a comparison summary. NEVER exposes supplier identity.
    P0 fix: Quotations with unsupported currencies (normalized_amount_usd_cents=None)
    are excluded from amount comparison.
    """
    if not quotations:
        return {"count": 0, "comparison": "no_data"}

    # P0 fix: Filter out quotations with unsupported currencies from amount comparison
    comparable = [q for q in quotations if q.normalized_amount_usd_cents is not None]
    incomparable = [q for q in quotations if q.normalized_amount_usd_cents is None]

    if incomparable:
        logger.warning(
            "quotation_comparison_skipping_incomparable count=%d currencies=%s",
            len(incomparable),
            [q.original_currency for q in incomparable],
        )

    amounts = [q.normalized_amount_usd_cents for q in comparable]
    lead_times = [q.normalized_lead_time_days for q in comparable if q.normalized_lead_time_days]

    result: dict[str, Any] = {
        "count": len(quotations),
        "comparable_count": len(comparable),
        "incomparable_count": len(incomparable),
    }

    if amounts:
        result["amount"] = {
            "min_cents": min(amounts),
            "max_cents": max(amounts),
            "avg_cents": sum(amounts) // len(amounts),
            "spread_cents": max(amounts) - min(amounts),
        }
    else:
        result["amount"] = None  # No comparable quotations

    if lead_times:
        result["lead_time"] = {
            "min_days": min(lead_times),
            "max_days": max(lead_times),
            "avg_days": sum(lead_times) // len(lead_times),
        }
    else:
        result["lead_time"] = None

    result["scope_completeness"] = [q.scope_completeness for q in quotations]
    return result


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _determine_scope_completeness(
    quotation: dict[str, Any],
    commercial_terms: dict[str, Any],
) -> str:
    """Determine how complete the quotation scope is."""
    has_amount = quotation.get("amount") is not None and quotation["amount"] > 0
    has_lead_time = quotation.get("lead_time_days") is not None
    has_validity = quotation.get("validity_days") is not None
    has_notes = bool(quotation.get("notes"))
    has_terms = bool(commercial_terms)

    score = sum([has_amount, has_lead_time, has_validity, has_notes, has_terms])
    if score >= 4:
        return "full"
    if score >= 2:
        return "partial"
    return "minimal"


def _detect_quotation_anomalies(
    quotation: dict[str, Any],
    rfq_project_id: str | None,
) -> list[dict[str, Any]]:
    """Detect anomalies in a quotation."""
    anomalies: list[dict[str, Any]] = []

    amount = quotation.get("amount", 0)
    if amount <= 0:
        anomalies.append({"code": "invalid_amount", "severity": "critical"})

    currency = (quotation.get("currency") or "USD").upper()
    if currency not in _NORMALIZATION_RATES:
        anomalies.append({"code": "unsupported_currency", "severity": "medium", "currency": currency})

    lead_time = quotation.get("lead_time_days")
    if lead_time is not None and lead_time < 14:
        anomalies.append({"code": "very_short_lead_time", "severity": "low", "days": lead_time})
    if lead_time is not None and lead_time > 180:
        anomalies.append({"code": "very_long_lead_time", "severity": "medium", "days": lead_time})

    validity = quotation.get("validity_days")
    if validity is not None and validity < 7:
        anomalies.append({"code": "short_validity", "severity": "medium", "days": validity})

    return anomalies
