from __future__ import annotations

from typing import Any

# P0-3 fix: Import normalization rates for currency-aware comparison.
# Quotes in unsupported currencies are marked incomparable and excluded
# from financial ranking to prevent raw-amount cross-currency comparison.
from app.services.quotation_normalization import _NORMALIZATION_RATES


def _normalize_to_usd(amount: float | None, currency: str | None) -> float | None:
    """Convert amount to USD using normalization rates.

    Returns None ONLY for unsupported currencies or None inputs.
    Returns 0.0 for amount=0 with a supported currency (0 USD is valid).
    """
    if amount is None or currency is None:
        return None
    rate = _NORMALIZATION_RATES.get(currency.upper())
    if rate is None:
        return None  # Unsupported currency — incomparable
    return amount * rate


def compare_quotes_to_reference(
    quotes: list[dict[str, Any]],
    reference: dict[str, Any] | None,
    suppliers_by_id: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compare factory quotations against the MUJU Rocket reference range. Never pick cheapest as best."""
    suppliers_by_id = suppliers_by_id or {}
    disclaimer = (
        "This is a MUJU Rocket reference estimate based on the available RFQ information. "
        "It is not a supplier quotation. Actual factories determine actual market prices."
    )
    if not reference:
        return {"disclaimer": disclaimer, "reference": None, "rows": [], "guidance": "No reference cost is available yet."}

    ref_currency = (reference.get("currency") or "USD").upper()
    low = float(reference.get("low_amount") or 0)
    high = float(reference.get("high_amount") or 0)
    target = float(reference.get("target_amount") or 0)

    # Normalize reference to USD for comparison.
    # CRITICAL: If the reference currency is unsupported, we CANNOT fall back
    # to raw amounts — that would compare 100 CNY as 100 USD. Fail closed.
    ref_low_usd = _normalize_to_usd(low, ref_currency)
    ref_high_usd = _normalize_to_usd(high, ref_currency)
    ref_currency_incomparable = ref_low_usd is None  # reference currency not normalizable

    if ref_currency_incomparable:
        # Mark ALL quotes as incomparable since the reference itself cannot be normalized.
        # Do NOT perform financial ranking against a non-normalizable reference.
        rows: list[dict[str, Any]] = []
        for quote in quotes:
            price = quote.get("mold_price")
            quote_currency = (quote.get("currency") or "USD").upper()
            name = (
                quote.get("supplier_name")
                or suppliers_by_id.get(quote.get("supplier_id"), {}).get("company_name")
                or "Factory"
            )
            anomalies = list(quote.get("anomalies") or []) + [
                {"code": "reference_currency_incomparable", "severity": "high"},
            ]
            rows.append({
                "supplier_id": quote.get("supplier_id"),
                "name": name,
                "mold_price": price,
                "currency": quote_currency,
                "original_currency": quote.get("original_currency") or quote.get("currency") or "USD",
                "price_usd": None,
                "currency_incomparable": True,
                "lead_time_days": quote.get("lead_time_days"),
                "position": "reference_incomparable",
                "note_code": "reference_incomparable",
                "note_pct": None,
                "note": (
                    f"Reference cost is in {ref_currency} which cannot be normalized. "
                    "No financial comparison is possible. "
                    "Do not rank by raw amount."
                ),
                "exclusions": quote.get("excluded_operations") or [],
                "anomalies": anomalies,
                "hot_runner": quote.get("hot_runner"),
                "incomplete": any(
                    (a.get("code") if isinstance(a, dict) else "") in {"incomplete_quote", "missing_mold_price"}
                    for a in anomalies
                ),
            })
        return {
            "disclaimer": disclaimer,
            "estimate_type": "REFERENCE_SHOULD_COST",
            "reference": {"low": low, "target": target, "high": high, "currency": ref_currency},
            "reference_incomparable": True,
            "rows": rows,
            "guidance": f"Reference currency {ref_currency} is not normalizable. No financial ranking is shown.",
            "groups": None,
        }

    rows: list[dict[str, Any]] = []
    for quote in quotes:
        price = quote.get("mold_price")
        quote_currency = (quote.get("currency") or "USD").upper()
        name = (
            quote.get("supplier_name")
            or suppliers_by_id.get(quote.get("supplier_id"), {}).get("company_name")
            or "Factory"
        )
        anomalies = quote.get("anomalies") or []
        exclusions = quote.get("excluded_operations") or []
        pct = None
        currency_incomparable = False

        # P0-3 fix: Normalize price to USD for comparison
        price_usd = _normalize_to_usd(float(price) if price is not None else None, quote_currency)

        if price is None:
            position = "unknown"
            note = "Quoted mold price is unknown. Do not treat this as a complete quotation."
        elif price_usd is None:
            # Unsupported quote currency — cannot compare against reference
            position = "currency_incomparable"
            currency_incomparable = True
            note = (
                f"Quoted in {quote_currency} which cannot be normalized to {ref_currency}. "
                "This quotation is excluded from financial ranking. "
                "Do not treat this as cheaper or more expensive based on raw amount."
            )
            anomalies = list(anomalies) + [{"code": "currency_incomparable", "severity": "high"}]
        elif ref_low_usd and price_usd < ref_low_usd:
            pct = round((ref_low_usd - price_usd) / ref_low_usd * 100)
            position = "below_range"
            note = (
                f"{pct}% below the MUJU Rocket reference range. Review exclusions and assumptions before selection. "
                "Do not conclude this factory is best because it is cheapest."
            )
        elif ref_high_usd and price_usd > ref_high_usd:
            pct = round((price_usd - ref_high_usd) / ref_high_usd * 100)
            position = "above_range"
            note = f"{pct}% above the MUJU Rocket reference range. Investigate premium assumptions."
        else:
            position = "within_range"
            note = "Within the MUJU Rocket reference range."
        if exclusions and position == "below_range":
            note += " Exclusions: " + ", ".join(str(x) for x in exclusions)
        rows.append(
            {
                "supplier_id": quote.get("supplier_id"),
                "name": name,
                "mold_price": price,
                "currency": quote_currency,
                "original_currency": quote.get("original_currency") or quote.get("currency") or "USD",
                "price_usd": price_usd,
                "currency_incomparable": currency_incomparable,
                "lead_time_days": quote.get("lead_time_days"),
                "position": position,
                "note_code": position,
                "note_pct": pct,
                "note": note,
                "exclusions": exclusions,
                "anomalies": anomalies,
                "hot_runner": quote.get("hot_runner"),
                "incomplete": any(
                    (a.get("code") if isinstance(a, dict) else "") in {"incomplete_quote", "missing_mold_price"}
                    for a in anomalies
                ),
            }
        )
    return {
        "disclaimer": disclaimer,
        "estimate_type": "REFERENCE_SHOULD_COST",
        "reference": {"low": low, "target": target, "high": high, "currency": ref_currency},
        "rows": rows,
        "guidance": "MUJU Rocket does not automatically recommend the lowest price.",
        "groups": None,
    }


def _not_quoted_row(supplier_id: str, name: str, currency: str) -> dict[str, Any]:
    return {
        "supplier_id": supplier_id,
        "name": name,
        "mold_price": None,
        "currency": currency,
        "original_currency": currency,
        "lead_time_days": None,
        "position": "not_quoted",
        "note_code": "not_quoted",
        "note_pct": None,
        "note": "Not quoted. Absence is not a zero price.",
        "exclusions": [],
        "anomalies": [],
        "hot_runner": None,
        "incomplete": True,
        "not_quoted": True,
    }


def compare_quotes_by_scenario(
    quotes: list[dict[str, Any]],
    references_by_scenario: dict[str, dict[str, Any]],
    scenarios: list[dict[str, Any]],
    suppliers_by_id: dict[str, dict[str, Any]] | None = None,
    supplier_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Compare factory quotations within each scenario. Never mix configurations."""
    suppliers_by_id = suppliers_by_id or {}
    disclaimer = (
        "This is a MUJU Rocket reference estimate based on the available RFQ information. "
        "It is not a supplier quotation. Actual factories determine actual market prices."
    )
    if not scenarios:
        latest_ref = next(iter(references_by_scenario.values()), None) if references_by_scenario else None
        legacy = compare_quotes_to_reference(quotes, latest_ref, suppliers_by_id)
        return legacy

    discovered: list[str] = []
    for quote in quotes:
        sid = quote.get("supplier_id")
        if sid and sid not in discovered:
            discovered.append(sid)
    ordered_suppliers = supplier_ids or discovered

    groups: list[dict[str, Any]] = []
    for scenario in scenarios:
        scenario_id = scenario.get("id")
        reference = references_by_scenario.get(scenario_id) or {}
        grouped_quotes = [q for q in quotes if q.get("quotation_scenario_id") == scenario_id and q.get("mold_price") is not None]
        priced = compare_quotes_to_reference(grouped_quotes, reference or None, suppliers_by_id)
        rows_by_supplier = {row.get("supplier_id"): row for row in priced.get("rows") or []}
        currency = (reference.get("currency") if reference else None) or "USD"
        rows: list[dict[str, Any]] = []
        for sid in ordered_suppliers:
            name = suppliers_by_id.get(sid, {}).get("company_name") or sid or "Factory"
            existing = rows_by_supplier.get(sid)
            if existing:
                existing = dict(existing)
                existing["quotation_scenario_id"] = scenario_id
                existing["not_quoted"] = False
                rows.append(existing)
            else:
                row = _not_quoted_row(sid, name, currency)
                row["quotation_scenario_id"] = scenario_id
                rows.append(row)
        groups.append(
            {
                "quotation_scenario_id": scenario_id,
                "scenario_code": scenario.get("scenario_code"),
                "scenario_name": scenario.get("name"),
                "reference": priced.get("reference"),
                "rows": rows,
            }
        )
    return {
        "disclaimer": disclaimer,
        "estimate_type": "REFERENCE_SHOULD_COST",
        "reference": None,
        "rows": [row for group in groups for row in group["rows"]],
        "groups": groups,
        "guidance": "MUJU Rocket does not automatically recommend the lowest price. Compare quotations only within the same configuration.",
    }
