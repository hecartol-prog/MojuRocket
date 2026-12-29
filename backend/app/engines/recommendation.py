from __future__ import annotations

from typing import Any

from app.engines.comparison import compare_quotes_by_scenario, compare_quotes_to_reference
from app.models.quotation_scenarios import effective_specification, scenario_tradeoffs
from app.services.quotation_normalization import normalize_amount_to_usd


def _usd_price(row: dict[str, Any]) -> float | None:
    if row.get("normalized_amount_usd_cents") is not None:
        return float(row["normalized_amount_usd_cents"]) / 100
    return normalize_amount_to_usd(row.get("mold_price"), row.get("currency") or "USD")


def _in_range(quote: dict[str, Any], reference: dict[str, Any] | None) -> bool:
    price = _usd_price(quote)
    if not reference or price is None:
        return False
    reference_currency = reference.get("currency") or "USD"
    low = normalize_amount_to_usd(reference.get("low_amount"), reference_currency)
    high = normalize_amount_to_usd(reference.get("high_amount"), reference_currency)
    return low is not None and high is not None and low <= price <= high


def _high_anomalies(row: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for item in row.get("anomalies") or []:
        if isinstance(item, dict) and item.get("severity") == "high":
            out.append(item)
    return out


def _completeness_penalty(row: dict[str, Any]) -> float:
    anomalies = row.get("anomalies") or []
    codes = {a.get("code") for a in anomalies if isinstance(a, dict)}
    penalty = 0.0
    if "incomplete_quote" in codes or "missing_mold_price" in codes:
        penalty += 18
    if "hot_runner_excluded" in codes:
        penalty += 10
    if "cavity_mismatch" in codes:
        penalty += 12
    return penalty


def build_recommendation(
    *,
    matches: list[dict[str, Any]],
    quotes: list[dict[str, Any]],
    suppliers_by_id: dict[str, dict[str, Any]],
    reference: dict[str, Any] | None,
    spec: dict[str, Any],
    ai_draft: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not quotes:
        raise ValueError("Cannot recommend without factory quotations.")
    ai_draft = ai_draft or {}

    def mold_price(row: dict[str, Any]) -> float:
        value = _usd_price(row)
        return value if value is not None else float("inf")

    priced = [q for q in quotes if _usd_price(q) is not None]
    if not priced:
        raise ValueError("Cannot recommend without FX-comparable factory quotations.")
    lowest = min(priced, key=mold_price)
    low_id = lowest["supplier_id"]

    def score_for(supplier_id: str) -> float:
        match = next((m for m in matches if m["supplier_id"] == supplier_id), None)
        return float(match["total_score"]) if match else 0.0

    def risk_penalty(row: dict[str, Any]) -> float:
        return 8 * len(_high_anomalies(row)) + _completeness_penalty(row)

    ranked = sorted(
        priced or quotes,
        key=lambda q: (
            -score_for(q["supplier_id"]) + risk_penalty(q) + (0 if _in_range(q, reference) else 12),
            mold_price(q) or 9_999_999,
        ),
    )
    recommended = ranked[0]
    alternative = next((q for q in ranked if q["supplier_id"] != recommended["supplier_id"]), ranked[0])

    rec_id = recommended["supplier_id"]
    alt_id = alternative["supplier_id"]
    rec_name = suppliers_by_id.get(rec_id, {}).get("company_name", rec_id)
    alt_name = suppliers_by_id.get(alt_id, {}).get("company_name", alt_id)
    low_name = suppliers_by_id.get(low_id, {}).get("company_name", low_id)

    rec_in_range = _in_range(recommended, reference)
    lowest_risk = None
    if low_id != rec_id:
        lowest_risk = (
            f"{low_name} is the lowest price but is not the recommendation because of technical fit, "
            "quote completeness, exclusions, or distance from the MUJU Rocket reference should-cost range."
        )

    rec_reason_codes = ["technical_fit"]
    rec_reasons = [
        f"{rec_name} is recommended based on technical fit, quotation completeness, and risk — not lowest price alone."
    ]
    if rec_in_range:
        rec_reason_codes.append("inside_range")
        rec_reasons.append("The recommended mold price sits inside the MUJU Rocket reference should-cost range.")
    if not _high_anomalies(recommended):
        rec_reason_codes.append("no_high_anomalies")
        rec_reasons.append("No high-severity quotation anomalies.")
    else:
        rec_reason_codes.append("review_flags")
        rec_reasons.append("Review remaining quotation flags before awarding.")

    risk_flags: list[dict[str, Any]] = []
    for quote in ranked:
        name = suppliers_by_id.get(quote["supplier_id"], {}).get("company_name", quote["supplier_id"])
        if not _in_range(quote, reference) and quote.get("mold_price") is not None:
            risk_flags.append(
                {
                    "label": "RISK FLAG",
                    "supplier": name,
                    "reason": "Quote is outside the MUJU Rocket reference range.",
                    "reason_code": "risk_outside_range",
                }
            )
        if _completeness_penalty(quote) >= 18:
            risk_flags.append(
                {
                    "label": "RISK FLAG",
                    "supplier": name,
                    "reason": "Incomplete quotation.",
                    "reason_code": "risk_incomplete",
                }
            )
        for anomaly in _high_anomalies(quote):
            risk_flags.append({"label": "RISK FLAG", "supplier": name, "reason": anomaly.get("message")})

    comparison = compare_quotes_to_reference(ranked, reference, suppliers_by_id)
    scoring_factors = {
        "dimensions": [
            "price",
            "reference_cost_alignment",
            "technical_fit",
            "quote_completeness",
            "lead_time",
            "exclusions",
            "risk_indicators",
            "supplier_verification_level",
        ],
        "match_scores": {m["supplier_id"]: m.get("total_score") for m in matches},
        "not_lowest_price_rule": True,
        "comparison_currency": "USD",
        "fx_aware": True,
    }

    used_ai_questions = bool(ai_draft.get("questions_for_buyer"))
    used_ai_negotiation = bool(ai_draft.get("negotiation_opportunities"))
    used_ai_next = bool(ai_draft.get("next_action"))
    payload = {
        "decision": "RECOMMENDED",
        "recommended_name": rec_name,
        "alternative_name": alt_name,
        "lowest_price_name": low_name,
        "recommended_reason": ai_draft.get("recommended_reason") or " ".join(rec_reasons),
        "alternative_reason": ai_draft.get("alternative_reason")
        or f"{alt_name} is a viable ALTERNATIVE if the recommended factory is unavailable.",
        "why_recommended": rec_reasons,
        "price_comparison": comparison["rows"],
        "reference_cost_comparison": comparison["reference"],
        "comparison": comparison,
        "risks": ai_draft.get("risks") or ([lowest_risk] if lowest_risk else []),
        "risk_flags": risk_flags,
        "negotiation_opportunities": ai_draft.get("negotiation_opportunities")
        or ["Ask the lowest-price factory to include currently excluded operations before comparing apples-to-apples."],
        "questions_for_buyer": ai_draft.get("questions_for_buyer")
        or ["Which exclusions are acceptable?", "Is branded hot runner mandatory?"],
        "next_action": ai_draft.get("next_action")
        or "Proceed with the recommended factory or request MUJU Rocket managed procurement.",
        "lowest_price_risk": lowest_risk,
        "disclaimer": comparison["disclaimer"],
        "presentation": {
            "name_policy": "demo_or_real",
            "why_recommended_codes": rec_reason_codes,
            "alternative_reason_code": "alternative",
            "lowest_price_reason_code": "lowest_not_recommended" if lowest_risk else None,
            "next_action_code": None if used_ai_next else "next_action",
            "negotiation_codes": [] if used_ai_negotiation else ["include_exclusions"],
            "question_codes": [] if used_ai_questions else ["q_exclusions", "q_hot_runner"],
        },
    }
    return {
        "recommended_supplier_id": rec_id,
        "alternative_supplier_id": alt_id,
        "lowest_price_supplier_id": low_id,
        "payload": payload,
        "scoring_factors": scoring_factors,
        "comparison": comparison,
    }


def build_multi_scenario_recommendation(
    *,
    matches: list[dict[str, Any]],
    quotes: list[dict[str, Any]],
    suppliers_by_id: dict[str, dict[str, Any]],
    spec: dict[str, Any],
    scenarios: list[dict[str, Any]],
    costs: list[dict[str, Any]],
    ai_draft: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Recommend within each configuration, then explain trade-offs across alternatives."""
    if not scenarios:
        reference = next((row for row in costs if not row.get("quotation_scenario_id")), costs[0] if costs else None)
        return build_recommendation(
            matches=matches,
            quotes=quotes,
            suppliers_by_id=suppliers_by_id,
            reference=reference,
            spec=spec,
            ai_draft=ai_draft,
        )

    cost_by_id = {row.get("quotation_scenario_id"): row for row in costs if row.get("quotation_scenario_id")}
    groups: list[dict[str, Any]] = []
    for scenario in scenarios:
        scenario_id = scenario.get("id")
        scenario_quotes = [
            quote
            for quote in quotes
            if quote.get("quotation_scenario_id") == scenario_id and quote.get("mold_price") is not None
        ]
        effective = effective_specification(spec, scenario.get("overrides") or {}).model_dump()
        if not scenario_quotes:
            groups.append(
                {
                    "quotation_scenario_id": scenario_id,
                    "scenario_code": scenario.get("scenario_code"),
                    "scenario_name": scenario.get("name"),
                    "recommended_supplier_id": None,
                    "not_quoted": True,
                    "payload": {
                        "decision": "NOT_QUOTED",
                        "recommended_reason": "Not quoted. Absence is not a zero price.",
                    },
                }
            )
            continue
        built = build_recommendation(
            matches=matches,
            quotes=scenario_quotes,
            suppliers_by_id=suppliers_by_id,
            reference=cost_by_id.get(scenario_id),
            spec=effective,
            ai_draft=ai_draft if len(scenarios) == 1 else None,
        )
        groups.append(
            {
                "quotation_scenario_id": scenario_id,
                "scenario_code": scenario.get("scenario_code"),
                "scenario_name": scenario.get("name"),
                "not_quoted": False,
                **built,
            }
        )

    tradeoffs = scenario_tradeoffs(scenarios, costs, spec)
    comparison = compare_quotes_by_scenario(quotes, cost_by_id, scenarios, suppliers_by_id)
    primary = next(
        (group for group in groups if group.get("quotation_scenario_id") == tradeoffs.get("lowest_cost_scenario_id") and group.get("recommended_supplier_id")),
        None,
    )
    if primary is None:
        primary = next((group for group in groups if group.get("recommended_supplier_id")), None)
    if primary is None:
        raise ValueError("Cannot recommend without factory quotations.")

    payload = dict(primary.get("payload") or {})
    payload["scenario_groups"] = [
        {
            "quotation_scenario_id": group.get("quotation_scenario_id"),
            "scenario_code": group.get("scenario_code"),
            "scenario_name": group.get("scenario_name"),
            "not_quoted": group.get("not_quoted"),
            "recommended_supplier_id": group.get("recommended_supplier_id"),
            "alternative_supplier_id": group.get("alternative_supplier_id"),
            "lowest_price_supplier_id": group.get("lowest_price_supplier_id"),
            "recommended_name": (group.get("payload") or {}).get("recommended_name"),
            "recommended_reason": (group.get("payload") or {}).get("recommended_reason"),
        }
        for group in groups
    ]
    payload["tradeoffs"] = tradeoffs
    payload["comparison"] = comparison
    payload["why_recommended"] = list(payload.get("why_recommended") or []) + list(tradeoffs.get("notes") or [])
    return {
        "recommended_supplier_id": primary["recommended_supplier_id"],
        "alternative_supplier_id": primary.get("alternative_supplier_id"),
        "lowest_price_supplier_id": primary.get("lowest_price_supplier_id"),
        "payload": payload,
        "scoring_factors": primary.get("scoring_factors") or {},
        "comparison": comparison,
    }
