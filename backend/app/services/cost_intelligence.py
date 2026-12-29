# ═══════════════════════════════════════════════════════════════
# Cost Intelligence — Phase 1 (connected to production workflow)
# Integrates historical quotation data with the parametric cost model
# Provides benchmark pricing and cost range analysis
# ═══════════════════════════════════════════════════════════════

from __future__ import annotations

from typing import Any, Optional

from app.core.logging import logger
from app.db.client import table

# Version identifier for intelligence versioning
COST_INTELLIGENCE_VERSION = "benchmark_v1"

# Confidence levels based on sample size
CONFIDENCE_INSUFFICIENT = "insufficient"   # < 3 observations
CONFIDENCE_INDICATIVE = "indicative"       # 3-5 observations
CONFIDENCE_MODERATE = "moderate"           # 6-10 observations
CONFIDENCE_STRONG = "strong"               # 11+ observations

MIN_OBSERVATIONS = 3


def get_benchmark_price(
    application_category_id: Optional[str] = None,
    product_family_id: Optional[str] = None,
    cavities: Optional[int] = None,
    mold_steel: Optional[str] = None,
    hot_runner: Optional[bool] = None,
    currency: str = "USD",
) -> dict[str, Any]:
    """Get benchmark pricing from historical quotation bank.

    Returns price distribution (p25, p50, p75, min, max, count) for matching quotations.
    Only uses quotations where included_in_benchmark = true.
    """
    query = table("historical_quotations").select(
        "quoted_price, currency, cavities, mold_steel, hot_runner, quotation_date"
    ).eq("included_in_benchmark", True).eq("outcome", "awarded")

    if application_category_id:
        query = query.eq("application_category_id", application_category_id)
    if product_family_id:
        query = query.eq("product_family_id", product_family_id)
    if cavities:
        query = query.eq("cavities", cavities)
    if mold_steel:
        query = query.eq("mold_steel", mold_steel)
    if hot_runner is not None:
        query = query.eq("hot_runner", hot_runner)

    resp = query.execute()
    prices = [r["quoted_price"] for r in resp.data if r.get("quoted_price")]

    if not prices:
        return {
            "count": 0,
            "benchmark_available": False,
            "message": "No benchmark data available for these parameters",
            "confidence_level": CONFIDENCE_INSUFFICIENT,
            "cost_intelligence_version": COST_INTELLIGENCE_VERSION,
        }

    prices.sort()
    n = len(prices)
    p25 = prices[max(0, n // 4 - 1)]
    p50 = prices[n // 2]
    p75 = prices[min(n - 1, 3 * n // 4)]

    # Sample-size confidence
    if n < MIN_OBSERVATIONS:
        confidence_level = CONFIDENCE_INSUFFICIENT
    elif n <= 5:
        confidence_level = CONFIDENCE_INDICATIVE
    elif n <= 10:
        confidence_level = CONFIDENCE_MODERATE
    else:
        confidence_level = CONFIDENCE_STRONG

    return {
        "count": n,
        "benchmark_available": True,
        "currency": currency,
        "min": round(prices[0], 2),
        "p25": round(p25, 2),
        "p50": round(p50, 2),
        "p75": round(p75, 2),
        "max": round(prices[-1], 2),
        "avg": round(sum(prices) / n, 2),
        "range_ratio": round(prices[-1] / max(prices[0], 1), 2),
        "confidence_level": confidence_level,
        "cost_intelligence_version": COST_INTELLIGENCE_VERSION,
    }


def compare_to_benchmark(quoted_price: float, benchmark: dict[str, Any]) -> dict[str, Any]:
    """Compare a quoted price against benchmark data.

    Returns position (percentile) and assessment.
    """
    if not benchmark.get("benchmark_available"):
        return {"assessed": False, "message": "No benchmark available"}

    prices = sorted([benchmark["min"], benchmark["p25"], benchmark["p50"], benchmark["p75"], benchmark["max"]])
    n = benchmark["count"]

    # Calculate percentile
    below = sum(1 for p in prices if p < quoted_price)
    percentile = round(below / len(prices) * 100, 1) if prices else 50

    if percentile <= 25:
        assessment = "competitive"
        color = "green"
    elif percentile <= 50:
        assessment = "below_median"
        color = "blue"
    elif percentile <= 75:
        assessment = "above_median"
        color = "orange"
    else:
        assessment = "premium"
        color = "red"

    return {
        "assessed": True,
        "quoted_price": quoted_price,
        "benchmark_p50": benchmark["p50"],
        "percentile": percentile,
        "assessment": assessment,
        "color": color,
        "message": f"Price is at {percentile}th percentile ({assessment})",
    }


def get_category_price_ranges() -> list[dict[str, Any]]:
    """Get price ranges by application category for admin dashboard.
    """
    # Get categories with quotations
    resp = (
        table("historical_quotations")
        .select("application_category_id, quoted_price, cavities, quotation_date")
        .eq("included_in_benchmark", True)
        .not_("application_category_id", "is", "null")
        .execute()
    )

    cat_prices: dict[str, list[float]] = {}
    for r in resp.data:
        cat_id = r.get("application_category_id")
        price = r.get("quoted_price")
        if cat_id and price:
            cat_prices.setdefault(cat_id, []).append(price)

    # Get category names
    if not cat_prices:
        return []

    cat_ids = list(cat_prices.keys())
    cat_resp = table("application_categories").select("id, name, slug").in_("id", cat_ids).execute()
    cat_names = {c["id"]: c["name"] for c in cat_resp.data}

    results = []
    for cat_id, prices in cat_prices.items():
        prices.sort()
        n = len(prices)
        results.append({
            "category_id": cat_id,
            "category_name": cat_names.get(cat_id, "Unknown"),
            "count": n,
            "min": round(prices[0], 2),
            "p50": round(prices[n // 2], 2),
            "max": round(prices[-1], 2),
            "avg": round(sum(prices) / n, 2),
        })

    results.sort(key=lambda x: x["count"], reverse=True)
    return results
