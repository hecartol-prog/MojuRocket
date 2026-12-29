from __future__ import annotations

import re
from typing import Any

from app.models.specs import NormalizedQuote, QuoteLineItem


QUOTE_CATEGORIES = [
    "mold_tooling",
    "steel",
    "hot_runner",
    "cnc",
    "edm",
    "wire_edm",
    "polishing",
    "texture",
    "heat_treatment",
    "inserts",
    "mold_trials",
    "t1",
    "inspection",
    "packaging",
    "shipping",
    "other",
]

_CATEGORY_ALIASES = {
    "mold": "mold_tooling",
    "mould": "mold_tooling",
    "tooling": "mold_tooling",
    "tool": "mold_tooling",
    "hot runner": "hot_runner",
    "hot-runner": "hot_runner",
    "hotrunner": "hot_runner",
    "moldmaster": "hot_runner",
    "mold-masters": "hot_runner",
    "husky": "hot_runner",
    "yudo": "hot_runner",
    "electrode": "edm",
    "edm": "edm",
    "wire edm": "wire_edm",
    "wedm": "wire_edm",
    "cnc": "cnc",
    "polish": "polishing",
    "texture": "texture",
    "heat treat": "heat_treatment",
    "heat treatment": "heat_treatment",
    "insert": "inserts",
    "t1": "t1",
    "t-1": "t1",
    "trial": "mold_trials",
    "tryout": "mold_trials",
    "inspection": "inspection",
    "cmm": "inspection",
    "packaging": "packaging",
    "packing": "packaging",
    "shipping": "shipping",
    "freight": "shipping",
    "steel": "steel",
}


def detect_anomalies(
    quote: NormalizedQuote,
    spec: dict[str, Any],
    reference: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    anomalies: list[dict[str, Any]] = []
    if quote.mold_price is None:
        anomalies.append(
            {
                "code": "missing_mold_price",
                "severity": "high",
                "message": "Mold price is missing. Treat this quote as incomplete.",
            }
        )
    if spec.get("hot_runner") is True and (not quote.hot_runner or "exclud" in str(quote.hot_runner).lower()):
        anomalies.append(
            {
                "code": "hot_runner_excluded",
                "severity": "high",
                "message": "Hot runner appears excluded or unspecified.",
            }
        )
    if spec.get("texture") and (not quote.texture or "exclud" in str(quote.texture).lower()):
        anomalies.append({"code": "texture_excluded", "severity": "medium", "message": "Specified texture is excluded."})
    if spec.get("cavity_count") and quote.cavities and spec["cavity_count"] != quote.cavities:
        anomalies.append(
            {
                "code": "cavity_mismatch",
                "severity": "high",
                "message": f"Quote cavities {quote.cavities} differ from RFQ {spec['cavity_count']}.",
            }
        )
    if quote.original_currency and quote.currency and quote.original_currency.upper() != quote.currency.upper():
        anomalies.append(
            {
                "code": "currency_mismatch",
                "severity": "medium",
                "message": f"Quote currency {quote.original_currency} was not converted. Compare with care.",
            }
        )
    if reference and quote.mold_price is not None:
        low = float(reference.get("low_amount") or 0)
        high = float(reference.get("high_amount") or 0)
        target = float(reference.get("target_amount") or 0)
        if low and quote.mold_price < low * 0.86:
            pct = round((low - quote.mold_price) / low * 100)
            anomalies.append(
                {
                    "code": "suspiciously_low",
                    "severity": "high",
                    "message": f"Mold price is {pct}% below the MUJU Rocket reference range. Review exclusions before selection.",
                }
            )
        if high and quote.mold_price > high * 1.25:
            anomalies.append(
                {
                    "code": "suspiciously_high",
                    "severity": "medium",
                    "message": "Mold price is well above the reference range. Investigate premium assumptions.",
                }
            )
        if quote.lead_time_days and quote.lead_time_days < 21 and target and quote.mold_price < target:
            anomalies.append(
                {
                    "code": "unrealistic_lead_time",
                    "severity": "medium",
                    "message": "Lead time under 3 weeks is unusual for this tooling scope.",
                }
            )
    if quote.excluded_operations:
        anomalies.append(
            {
                "code": "excluded_costs",
                "severity": "medium",
                "message": "Quote excludes: " + ", ".join(quote.excluded_operations),
            }
        )
    completeness = quote_completeness(quote)
    if completeness["missing"]:
        anomalies.append(
            {
                "code": "incomplete_quote",
                "severity": "medium",
                "message": "Incomplete quotation: " + ", ".join(completeness["missing"]),
            }
        )
    return anomalies


def quote_completeness(quote: NormalizedQuote) -> dict[str, Any]:
    missing: list[str] = []
    if quote.mold_price is None:
        missing.append("mold_price")
    if quote.lead_time_days is None:
        missing.append("lead_time")
    if not quote.hot_runner:
        missing.append("hot_runner_inclusion")
    return {"complete": len(missing) == 0, "missing": missing}


def parse_quote_text(raw_text: str) -> dict[str, Any]:
    """Deterministic first-pass parse. Unknown stays unknown — never guessed."""
    text = raw_text or ""
    lower = text.lower()
    currency = "USD"
    original_currency = None
    if re.search(r"\b(rmb|cny|yuan|¥|￥)\b", lower):
        original_currency = "CNY"
        currency = "CNY"
    elif re.search(r"\b(eur|€)\b", lower):
        original_currency = "EUR"
        currency = "EUR"
    elif "$" in text or "usd" in lower:
        original_currency = "USD"
        currency = "USD"

    mold_price = _amount_near(lower, ["mold", "mould", "tooling", "tool"])
    part_price = _amount_near(lower, ["part price", "unit price", "piece price"])
    lead = _int_near(lower, [r"(\d+)\s*(?:working\s+)?days?", r"(\d+)\s*weeks?"], weeks=True)
    cavities = _int_near(lower, [r"(\d+)\s*[-\s]?cav"])

    hot_runner = None
    if re.search(r"hot[\s-]?runner|moldmaster|husky|yudo", lower):
        hot_runner = "excluded" if _excluded(lower, "hot") else "included"

    included: list[str] = []
    excluded: list[str] = []
    line_items: list[dict[str, Any]] = []
    for alias, category in _CATEGORY_ALIASES.items():
        if alias not in lower:
            continue
        inclusion = "unknown"
        if _excluded(lower, alias):
            inclusion = "excluded"
            if category.replace("_", " ") not in excluded and alias not in excluded:
                excluded.append(alias)
        elif re.search(rf"(includ|incl\.).{{0,40}}{re.escape(alias)}|{re.escape(alias)}.{{0,40}}(includ|incl\.)", lower):
            inclusion = "included"
            included.append(alias)
        amount = _amount_near(lower, [alias])
        line_items.append(
            {
                "category": category,
                "amount": amount if category != "mold_tooling" else (amount or mold_price),
                "inclusion": inclusion,
                "original_text": alias,
                "confidence": 0.7 if inclusion != "unknown" or amount is not None else 0.4,
            }
        )

    steel = None
    for grade in ("p20", "718h", "nak80", "s136", "h13"):
        if grade in lower.replace(" ", ""):
            steel = grade.upper() if grade != "718h" else "718H"
            break

    return {
        "currency": currency,
        "original_currency": original_currency or currency,
        "mold_price": mold_price,
        "part_price": part_price,
        "lead_time_days": lead,
        "cavities": cavities,
        "hot_runner": hot_runner,
        "steel": steel,
        "included_operations": included,
        "excluded_operations": excluded,
        "line_items": line_items,
        "original_text_excerpt": text[:1500],
    }


def merge_normalization(seed: dict[str, Any], ai_payload: dict[str, Any], raw_text: str) -> dict[str, Any]:
    """Prefer explicit source text. Reject AI prices that do not appear in the quote."""
    merged = {**seed}
    for key, value in ai_payload.items():
        if key in {"anomalies"}:
            continue
        if value in (None, [], {}):
            continue
        if key == "mold_price" and seed.get("mold_price") is None and not _number_in_text(value, raw_text):
            continue
        if key == "cavities" and seed.get("cavities") is None and not _number_in_text(value, raw_text):
            continue
        if merged.get(key) in (None, [], {}):
            merged[key] = value
        elif key in {"included_operations", "excluded_operations"} and isinstance(value, list):
            merged[key] = list(dict.fromkeys((merged.get(key) or []) + value))
    confidence: dict[str, Any] = {}
    for field in ("mold_price", "lead_time_days", "hot_runner", "cavities", "steel"):
        if merged.get(field) is None:
            confidence[field] = {"value": None, "status": "UNKNOWN"}
        else:
            confidence[field] = {
                "value": merged[field],
                "status": "FOUND",
                "source": "quote_text" if seed.get(field) is not None else "ai_interpretation",
            }
    merged["field_confidence"] = confidence
    return merged


def normalize_manual_payload(payload: dict[str, Any], spec: dict[str, Any], reference: dict[str, Any] | None) -> NormalizedQuote:
    data = dict(payload)
    if "line_items" in data and data["line_items"] and isinstance(data["line_items"][0], dict):
        data["line_items"] = [QuoteLineItem.model_validate(item) for item in data["line_items"]]
    quote = NormalizedQuote.model_validate(data)
    quote.anomalies = detect_anomalies(quote, spec, reference)
    return quote


def _excluded(lower: str, token: str) -> bool:
    return bool(re.search(rf"(exclud|not includ|w/?o).{{0,40}}{re.escape(token)}|{re.escape(token)}.{{0,40}}(exclud|not includ|separate)", lower))


def _amount_near(lower: str, keywords: list[str]) -> float | None:
    for keyword in keywords:
        pattern = rf"{re.escape(keyword)}\D{{0,40}}(?:usd|us\$|\$|rmb|cny|¥|eur|€)?\s*([0-9][0-9,]*(?:\.[0-9]+)?)"
        match = re.search(pattern, lower)
        if match:
            try:
                return float(match.group(1).replace(",", ""))
            except ValueError:
                return None
    return None


def _int_near(lower: str, patterns: list[str], weeks: bool = False) -> int | None:
    for pattern in patterns:
        match = re.search(pattern, lower)
        if match:
            value = int(match.group(1))
            if weeks and "week" in pattern:
                return value * 7
            return value
    return None


def _number_in_text(value: Any, raw_text: str) -> bool:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    compact = raw_text.replace(",", "").replace(" ", "")
    as_int = str(int(number)) if float(number).is_integer() else str(number)
    return as_int in compact
