"""Localize customer-facing presentation strings without changing stored business values."""

from __future__ import annotations

import copy
import re
from typing import Any

from app.i18n.catalog import translate
from app.i18n.locales import normalize_locale
from app.i18n.policy import (
    DEMO_FACTORY_LABEL,
    GENERIC_FACTORY_LABEL,
    GENERIC_FACTORY_NAMES,
    REAL_SUPPLIER_NAME,
    classify_display_name,
)

_DRIVER_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^Mold class (.+)$"), "presentation.driver_mold_class"),
    (re.compile(r"^Mold steel (.+)$"), "presentation.driver_mold_steel"),
    (re.compile(r"^(.+)-cavity layout$"), "presentation.driver_cavity_layout"),
    (re.compile(r"^Hot runner \((.+)\)$"), "presentation.driver_hot_runner_brand"),
    (re.compile(r"^Hot runner system$"), "presentation.driver_hot_runner"),
    (re.compile(r"^(\d+) slide\(s\)$"), "presentation.driver_slides"),
    (re.compile(r"^(\d+) lifter\(s\)$"), "presentation.driver_lifters"),
    (re.compile(r"^(\d+) insert\(s\)$"), "presentation.driver_inserts"),
    (re.compile(r"^Undercuts$"), "presentation.driver_undercuts"),
    (re.compile(r"^High-polish SPI A finish$"), "presentation.driver_spi_a"),
    (re.compile(r"^Texture: (.+)$"), "presentation.driver_texture"),
    (re.compile(r"^Regulated-industry certifications$"), "presentation.driver_certs"),
    (re.compile(r"^Base China tooling envelope for injection molds$"), "presentation.driver_base"),
    (re.compile(r"^Assumed medium envelope because size and weight were not provided\.$"), "presentation.size_unknown"),
    (re.compile(r"^Small part envelope\.$"), "presentation.size_small"),
    (re.compile(r"^Medium part envelope\.$"), "presentation.size_medium"),
    (re.compile(r"^Large part envelope\.$"), "presentation.size_large"),
    (re.compile(r"^Extra-large part envelope\.$"), "presentation.size_xlarge"),
    (re.compile(r"^Mold class not specified; SPI 103 equivalent used\.$"), "presentation.assume_class"),
    (re.compile(r"^Mold steel not specified; mid-grade tool steel assumed\.$"), "presentation.assume_steel"),
    (re.compile(r"^Cavity count inferred from annual volume as (\d+) for costing only — not an extracted specification\.$"), "presentation.assume_cavity_inferred"),
    (re.compile(r"^Cavity count not specified; 1-cavity tooling assumed for costing only\.$"), "presentation.assume_cavity_one"),
    (re.compile(r"^Hot runner requested without brand; mid-tier manifold assumed\.$"), "presentation.assume_hot_runner"),
    (re.compile(r"^Runner system not specified; cold runner assumed\.$"), "presentation.assume_cold_runner"),
    (re.compile(r"^Mold class (.+) inferred from expected mold life using existing SPI class multipliers\.$"), "presentation.assume_class_from_life"),
    (re.compile(r"^Steel grade assumed from mold-life band; this mapping requires calibration against MUJU historical quotes\.$"), "presentation.assume_steel_from_life"),
    (re.compile(r"^Cavity count taken from cavity requirement band \((.+)\) for costing only\.$"), "presentation.assume_cavity_band"),
    (re.compile(r"^Hot runner selected from runner-system preference\.$"), "presentation.assume_runner_hot"),
    (re.compile(r"^Cold runner selected from runner-system preference\.$"), "presentation.assume_runner_cold"),
    (re.compile(r"^Two-color / insert / overmold construction noted; cost impact requires calibration\.$"), "presentation.assume_construction"),
    (re.compile(r"^Family mold noted; cost impact requires calibration\.$"), "presentation.assume_family"),
    (re.compile(r"^Class-A / high appearance mapped to the existing high-polish finish adder\.$"), "presentation.assume_class_a"),
    (re.compile(r"^High cavity count vs low annual volume — tooling may be over-specified\.$"), "presentation.flag_cavities"),
    (re.compile(r"^Class 101 tooling is unusual at this volume — confirm mold life requirement\.$"), "presentation.flag_class_101"),
    (re.compile(r"^Very tight tolerance will raise steel, machining, and tryout cost\.$"), "presentation.flag_tolerance"),
    (re.compile(r"^Demo / seed record — not live factory intelligence$"), "presentation.mock_assessment"),
    (re.compile(r"^MUJU Rocket preliminary assessment$"), "presentation.researched_assessment"),
    (re.compile(r"^Candidate factory$"), "presentation.candidate_factory"),
    (re.compile(r"^Factory$"), "presentation.factory"),
    (re.compile(r"^Injection mold capability$"), "presentation.match_injection"),
    (re.compile(r"^Injection mold capability not listed$"), "presentation.match_injection_missing"),
    (re.compile(r"^Hot runner capability$"), "presentation.match_hot_runner"),
    (re.compile(r"^Hot runner capability not listed for this factory$"), "presentation.match_hot_runner_missing"),
    (re.compile(r"^(.+) experience$"), "presentation.match_material"),
    (re.compile(r"^(.+) experience not confirmed$"), "presentation.match_material_missing"),
    (re.compile(r"^Mold class (.+) capability$"), "presentation.match_class"),
    (re.compile(r"^Mold class (.+) not listed in factory capabilities$"), "presentation.match_class_missing"),
    (re.compile(r"^Mold class not specified on RFQ$"), "presentation.match_class_unspecified"),
    (re.compile(r"^Slide/action tooling indicated by preliminary assessment$"), "presentation.match_slides"),
    (re.compile(r"^Multi-slide tooling experience not verified$"), "presentation.match_slides_unverified"),
    (re.compile(r"^(\d+)-cavity tooling within listed capacity$"), "presentation.match_cavities"),
    (re.compile(r"^Requested cavity count may exceed listed capacity$"), "presentation.match_cavities_exceed"),
    (re.compile(r"^Cavity capacity not verified$"), "presentation.match_cavities_unverified"),
    (re.compile(r"^RFQ steel (.+) — factory steel range not independently verified$"), "presentation.match_steel"),
    (re.compile(r"^Steel grade capability not independently verified$"), "presentation.match_steel_unverified"),
    (re.compile(r"^Listed lead time appears compatible$"), "presentation.match_lead"),
    (re.compile(r"^Lead time compatibility not confirmed$"), "presentation.match_lead_unverified"),
    (re.compile(r"^Reliability scores are MUJU Rocket preliminary assessment, not transaction-verified$"), "presentation.match_reliability_prelim"),
    (re.compile(r"^IATF certification not verified$"), "presentation.match_iatf"),
    (re.compile(r"^(.+) listed$"), "presentation.match_cert"),
    (re.compile(r"^(.+) not verified$"), "presentation.match_cert_missing"),
    (re.compile(r"^Confirm hot runner brand requirement\.$"), "presentation.question_hot_runner_brand"),
    (re.compile(r"^Provide critical tolerances and GD&T if any\.$"), "presentation.question_tolerances"),
    (re.compile(r"^Complexity derived from extracted specification language only\.$"), "presentation.complexity_rationale_spec"),
    (re.compile(r"^RFQ language and fields match injection mold tooling\.$"), "presentation.classify_injection"),
    (re.compile(r"^Which exclusions are acceptable\?$"), "presentation.rec_q_exclusions"),
    (re.compile(r"^Is branded hot runner mandatory\?$"), "presentation.rec_q_hot_runner"),
    (re.compile(r"^Ask the lowest-price factory to include currently excluded operations before comparing apples-to-apples\.$"), "presentation.rec_include_exclusions"),
    (re.compile(r"^Proceed with the recommended factory or request MUJU Rocket managed procurement\.$"), "presentation.rec_next_action"),
    (re.compile(r"^No high-severity quotation anomalies\.$"), "presentation.rec_no_high_anomalies"),
    (re.compile(r"^Review remaining quotation flags before awarding\.$"), "presentation.rec_review_flags"),
    (re.compile(r"^The recommended mold price sits inside the MUJU Rocket reference should-cost range\.$"), "presentation.rec_inside_range"),
    (re.compile(r"^(.+) is recommended based on technical fit, quotation completeness, and risk — not lowest price alone\.$"), "presentation.rec_technical_fit"),
    (re.compile(r"^(.+) is a viable ALTERNATIVE if the recommended factory is unavailable\.$"), "presentation.rec_alternative"),
    (re.compile(r"^(.+) is the lowest price but is not the recommendation because of technical fit, quote completeness, exclusions, or distance from the MUJU Rocket reference should-cost range\.$"), "presentation.rec_lowest_not_recommended"),
    (re.compile(r"^Quote is outside the MUJU Rocket reference range\.$"), "presentation.risk_outside_range"),
    (re.compile(r"^Incomplete quotation\.$"), "presentation.risk_incomplete"),
    (re.compile(r"^RISK FLAG$"), "presentation.risk_flag_label"),
)

_FIELD_KEYS = {
    "part_name": "spec.part_name",
    "part_number": "spec.part_number",
    "plastic_material": "spec.plastic_material",
    "cavity_count": "spec.cavity_count",
    "mold_steel": "spec.mold_steel",
    "mold_class": "spec.mold_class",
    "mold_life": "spec.mold_life",
    "hot_runner": "spec.hot_runner",
    "hot_runner_brand": "spec.hot_runner_brand",
    "annual_volume": "spec.annual_volume",
    "part_dimensions": "spec.part_dimensions",
    "estimated_part_weight_g": "spec.part_weight",
    "texture": "spec.texture",
    "tolerance": "spec.tolerance",
    "surface_finish": "spec.surface_finish",
    "slides": "spec.slides",
    "lifters": "spec.lifters",
    "inserts": "spec.inserts",
    "undercuts": "spec.undercuts",
    "certifications": "spec.certifications",
    "color": "spec.color",
    "mold_price": "spec.mold_price",
    "lead_time": "spec.lead_time",
    "order_quantity": "spec.order_quantity",
    "wall_thickness_mm": "spec.wall_thickness",
    "delivery_requirements": "spec.delivery",
    "special_requirements": "spec.special",
    "gd_and_t": "spec.gd_and_t",
    "industry": "spec.industry",
    "production_period": "spec.production_period",
    "tool_completion_date": "spec.tool_completion_date",
    "destination_country": "spec.destination_country",
    "target_delivery_date": "spec.target_delivery_date",
    "mold_life_shots": "spec.mold_life_shots",
    "mold_life_band": "spec.mold_life_band",
    "mold_life_priority": "spec.mold_life_priority",
    "cavity_requirement": "spec.cavity_requirement",
    "family_mold": "spec.family_mold",
    "mold_construction": "spec.mold_construction",
    "runner_system": "spec.runner_system",
    "steel_preference": "spec.steel_preference",
    "material_grade": "spec.material_grade",
    "resin_brand": "spec.resin_brand",
    "gate_type": "spec.gate_type",
    "ejection_type": "spec.ejection_type",
    "appearance_level": "spec.appearance_level",
    "customer_priorities": "spec.customer_priorities",
}

_ANOMALY_KEYS = {
    "missing_mold_price": "presentation.anomaly_missing_mold_price",
    "hot_runner_excluded": "presentation.anomaly_hot_runner_excluded",
    "texture_excluded": "presentation.anomaly_texture_excluded",
    "cavity_mismatch": "presentation.anomaly_cavity_mismatch",
    "currency_mismatch": "presentation.anomaly_currency_mismatch",
    "suspiciously_low": "presentation.anomaly_suspiciously_low",
    "suspiciously_high": "presentation.anomaly_suspiciously_high",
    "unrealistic_lead_time": "presentation.anomaly_unrealistic_lead_time",
    "excluded_costs": "presentation.anomaly_excluded_costs",
    "incomplete_quote": "presentation.anomaly_incomplete_quote",
}

_COMPLEXITY_KEYS = {
    "low": "presentation.complexity_low",
    "medium": "presentation.complexity_medium",
    "high": "presentation.complexity_high",
    "very_high": "presentation.complexity_very_high",
}

_PROVENANCE_KEYS = {
    "MOCK": "presentation.provenance_mock",
    "MUJU_RESEARCHED": "presentation.provenance_researched",
    "USER_PROVIDED": "presentation.provenance_user",
    "TRANSACTION_VERIFIED": "presentation.provenance_verified",
}

_ANOMALY_CAVITY = re.compile(r"Quote cavities (.+) differ from RFQ (.+)\.")
_ANOMALY_CURRENCY = re.compile(r"Quote currency (.+) was not converted")
_ANOMALY_LOW = re.compile(r"Mold price is (\d+)% below")
_ANOMALY_EXCLUDES = re.compile(r"^Quote excludes: (.+)$")
_ANOMALY_INCOMPLETE = re.compile(r"^Incomplete quotation: (.+)$")


def locale_of(*candidates: str | None) -> str:
    for value in candidates:
        if value:
            return normalize_locale(value)
    return "en"


def presentation_language_instruction(locale: str) -> str:
    code = normalize_locale(locale)
    return (
        f"PRESENTATION LANGUAGE: {code}. Write customer-facing natural-language explanations in this language. "
        "Keep steel grades, standards, prices, part numbers, Incoterms, and company names unchanged."
    )


def localize_phrase(text: str | None, locale: str) -> str:
    if not text:
        return ""
    code = normalize_locale(locale)
    for pattern, key in _DRIVER_PATTERNS:
        match = pattern.match(text)
        if match:
            groups = match.groups()
            kwargs = {f"v{i + 1}": value for i, value in enumerate(groups)}
            if len(groups) == 1:
                kwargs["value"] = groups[0]
            return translate(key, code, **kwargs)
    return text


def localize_phrases(items: list[str] | None, locale: str) -> list[str]:
    return [localize_phrase(item, locale) for item in (items or [])]


def localize_field_name(name: str, locale: str) -> str:
    key = _FIELD_KEYS.get(name)
    if key:
        return translate(key, locale)
    return name


def localize_complexity_label(label: str | None, locale: str) -> str:
    if not label:
        return ""
    key = _COMPLEXITY_KEYS.get(str(label).lower())
    if not key:
        return localize_phrase(label, locale) or str(label)
    return translate(key, locale)


def comparison_note(row: dict[str, Any], locale: str) -> str:
    code = normalize_locale(locale)
    position = row.get("note_code") or row.get("position") or "unknown"
    pct = row.get("note_pct")
    if position == "within_range":
        note = translate("presentation.note_within", code)
    elif position == "below_range":
        note = translate("presentation.note_below", code, pct=pct if pct is not None else "—")
    elif position == "above_range":
        note = translate("presentation.note_above", code, pct=pct if pct is not None else "—")
    elif position == "not_quoted":
        note = translate("presentation.note_not_quoted", code)
    else:
        note = translate("presentation.note_unknown", code)
    exclusions = row.get("exclusions") or []
    if exclusions and position == "below_range":
        localized_exclusions = [localize_phrase(str(item), locale) for item in exclusions]
        note = f"{note} {translate('presentation.exclusions_prefix', code, list=', '.join(localized_exclusions))}"
    return note


def localize_anomaly(item: Any, locale: str) -> Any:
    if not isinstance(item, dict):
        return localize_phrase(str(item), locale)
    out = dict(item)
    code = out.get("code")
    message = str(out.get("message") or "")
    if code == "cavity_mismatch":
        match = _ANOMALY_CAVITY.search(message)
        quote_cav, rfq_cav = (match.group(1), match.group(2)) if match else ("—", "—")
        out["message"] = translate("presentation.anomaly_cavity_mismatch", locale, quote=quote_cav, rfq=rfq_cav)
    elif code == "currency_mismatch":
        match = _ANOMALY_CURRENCY.search(message)
        currency = match.group(1) if match else out.get("currency") or "—"
        out["message"] = translate("presentation.anomaly_currency_mismatch", locale, currency=currency)
    elif code == "suspiciously_low":
        match = _ANOMALY_LOW.search(message)
        pct = match.group(1) if match else out.get("pct") or "—"
        out["message"] = translate("presentation.anomaly_suspiciously_low", locale, pct=pct)
    elif code == "excluded_costs":
        match = _ANOMALY_EXCLUDES.search(message)
        listed = match.group(1) if match else ", ".join(str(x) for x in (out.get("exclusions") or []))
        out["message"] = translate("presentation.anomaly_excluded_costs", locale, list=listed)
    elif code == "incomplete_quote":
        match = _ANOMALY_INCOMPLETE.search(message)
        listed = match.group(1) if match else ", ".join(str(x) for x in (out.get("missing") or []))
        out["message"] = translate("presentation.anomaly_incomplete_quote", locale, list=listed)
    elif code in _ANOMALY_KEYS:
        out["message"] = translate(_ANOMALY_KEYS[code], locale)
    else:
        out["message"] = localize_phrase(message, locale) or message
    return out


def localize_anomalies(items: list[Any] | None, locale: str) -> list[Any]:
    return [localize_anomaly(item, locale) for item in (items or [])]


def localize_cost(cost: dict[str, Any] | None, locale: str) -> dict[str, Any] | None:
    if not cost:
        return cost
    out = dict(cost)
    out["disclaimer"] = translate("presentation.disclaimer", locale)
    out["cost_drivers"] = localize_phrases(cost.get("cost_drivers") or [], locale)
    out["assumptions"] = localize_phrases(cost.get("assumptions") or [], locale)
    out["red_flags"] = localize_phrases(cost.get("red_flags") or [], locale)
    out["missing_information"] = [localize_field_name(name, locale) for name in (cost.get("missing_information") or [])]
    complexity = cost.get("complexity")
    if isinstance(complexity, str):
        out["complexity_label"] = localize_complexity_label(complexity, locale)
        out["complexity"] = complexity
    return out


def localize_comparison(comparison: dict[str, Any] | None, locale: str) -> dict[str, Any] | None:
    if not comparison:
        return comparison
    out = dict(comparison)
    out["disclaimer"] = translate("presentation.disclaimer", locale)
    out["guidance"] = translate("presentation.guidance", locale)
    rows = []
    for row in comparison.get("rows") or []:
        item = dict(row)
        if item.get("name"):
            item["name"] = localize_display_name(item.get("name"), locale, identity_revealed=True)
        item["note"] = comparison_note(item, locale)
        if item.get("anomalies"):
            item["anomalies"] = localize_anomalies(item.get("anomalies"), locale)
        if item.get("exclusions"):
            item["exclusions"] = [localize_phrase(str(x), locale) for x in item["exclusions"]]
        rows.append(item)
    out["rows"] = rows
    if comparison.get("groups"):
        groups = []
        for group in comparison["groups"]:
            grouped = dict(group)
            grouped_rows = []
            for row in group.get("rows") or []:
                item = dict(row)
                if item.get("name"):
                    item["name"] = localize_display_name(item.get("name"), locale, identity_revealed=True)
                item["note"] = comparison_note(item, locale)
                grouped_rows.append(item)
            grouped["rows"] = grouped_rows
            groups.append(grouped)
        out["groups"] = groups
    return out


def localize_matches(matches: list[dict[str, Any]], locale: str) -> list[dict[str, Any]]:
    out = []
    for index, match in enumerate(matches, start=1):
        item = dict(match)
        kind = display_name_kind(item.get("company_name"), identity_revealed=bool(item.get("identity_revealed")))
        item["name_kind"] = kind
        item["mask_label"] = translate("presentation.candidate_factory", locale)
        if kind == "real":
            item["display_name"] = item.get("company_name")
        elif kind == "demo":
            item["display_name"] = localize_display_name(item.get("company_name"), locale)
        else:
            item["display_name"] = translate("presentation.candidate_factory_n", locale, n=index)
        assessment = item.get("assessment_label") or ""
        item["assessment_label"] = localize_phrase(assessment, locale) or assessment
        provenance = (item.get("data_provenance") or "").upper()
        if provenance in _PROVENANCE_KEYS:
            item["data_provenance_label"] = translate(_PROVENANCE_KEYS[provenance], locale)
        item["match_reasons"] = localize_phrases(item.get("match_reasons") or [], locale)
        item["unknowns"] = localize_phrases(item.get("unknowns") or [], locale)
        out.append(item)
    return out


def localize_quotes(quotes: list[dict[str, Any]], locale: str) -> list[dict[str, Any]]:
    out = []
    for quote in quotes:
        item = dict(quote)
        item["supplier_name"] = localize_display_name(
            item.get("supplier_name"),
            locale,
            identity_revealed=item.get("supplier_name") not in GENERIC_FACTORY_NAMES,
        )
        if item.get("anomalies"):
            item["anomalies"] = localize_anomalies(item.get("anomalies"), locale)
        out.append(item)
    return out


def localize_analysis(analysis: dict[str, Any] | None, locale: str) -> dict[str, Any] | None:
    if not analysis:
        return analysis
    out = copy.deepcopy(analysis)
    missing = out.get("missing_information")
    if isinstance(missing, dict):
        missing["missing_fields"] = [localize_field_name(name, locale) for name in (missing.get("missing_fields") or [])]
        missing["questions_for_buyer"] = localize_phrases(missing.get("questions_for_buyer") or [], locale)
    elif isinstance(missing, list):
        out["missing_information"] = [localize_field_name(name, locale) for name in missing]
    complexity = out.get("complexity")
    if isinstance(complexity, dict):
        if complexity.get("label"):
            complexity["label"] = localize_complexity_label(str(complexity["label"]), locale)
        if complexity.get("rationale"):
            complexity["rationale"] = localize_phrase(str(complexity["rationale"]), locale)
    classification = out.get("classification")
    if isinstance(classification, dict) and classification.get("rationale"):
        classification["rationale"] = localize_phrase(str(classification["rationale"]), locale)
    return out


DEMO_FACTORY_KEYS = {
    "Factory A": "presentation.demo_factory_a",
    "Factory B": "presentation.demo_factory_b",
    "Factory C": "presentation.demo_factory_c",
}

GENERIC_FACTORY_KEYS = {
    "Factory": "presentation.factory",
    "Candidate factory": "presentation.candidate_factory",
}

_KIND = {
    DEMO_FACTORY_LABEL: "demo",
    GENERIC_FACTORY_LABEL: "generic",
    REAL_SUPPLIER_NAME: "real",
}

_REASON_KEYS = {
    "technical_fit": "presentation.rec_technical_fit",
    "inside_range": "presentation.rec_inside_range",
    "no_high_anomalies": "presentation.rec_no_high_anomalies",
    "review_flags": "presentation.rec_review_flags",
    "alternative": "presentation.rec_alternative",
    "lowest_not_recommended": "presentation.rec_lowest_not_recommended",
    "include_exclusions": "presentation.rec_include_exclusions",
    "q_exclusions": "presentation.rec_q_exclusions",
    "q_hot_runner": "presentation.rec_q_hot_runner",
    "next_action": "presentation.rec_next_action",
    "risk_outside_range": "presentation.risk_outside_range",
    "risk_incomplete": "presentation.risk_incomplete",
}


def display_name_kind(name: str | None, *, identity_revealed: bool = True) -> str:
    return _KIND[classify_display_name(name, identity_revealed=identity_revealed)]


def localize_display_name(name: str | None, locale: str, *, identity_revealed: bool = True) -> str:
    if not identity_revealed or not name:
        return translate("presentation.candidate_factory", locale)
    key = DEMO_FACTORY_KEYS.get(name) or GENERIC_FACTORY_KEYS.get(name)
    if key:
        return translate(key, locale)
    return name


def render_reason_code(code: str | None, locale: str, *, value: str = "") -> str:
    key = _REASON_KEYS.get(code or "")
    if not key:
        return ""
    return translate(key, locale, value=value)


def _localized_or_phrase(text: str | None, locale: str) -> str:
    return localize_phrase(text, locale) or (text or "")


def localize_recommendation(rec: dict[str, Any] | None, locale: str) -> dict[str, Any] | None:
    if not rec:
        return rec
    out = copy.deepcopy(rec)
    payload = out.get("payload")
    if not isinstance(payload, dict):
        return out
    payload["recommended_name"] = localize_display_name(payload.get("recommended_name"), locale)
    payload["alternative_name"] = localize_display_name(payload.get("alternative_name"), locale)
    payload["lowest_price_name"] = localize_display_name(payload.get("lowest_price_name"), locale)
    pres = payload.get("presentation") if isinstance(payload.get("presentation"), dict) else {}
    rec_name = payload.get("recommended_name") or ""
    alt_name = payload.get("alternative_name") or ""
    low_name = payload.get("lowest_price_name") or ""

    why_codes = pres.get("why_recommended_codes") or []
    if why_codes:
        payload["why_recommended"] = [render_reason_code(code, locale, value=rec_name) for code in why_codes]
        payload["recommended_reason"] = " ".join(item for item in payload["why_recommended"] if item)
    else:
        payload["recommended_reason"] = _localized_or_phrase(payload.get("recommended_reason"), locale)
        payload["why_recommended"] = localize_phrases(payload.get("why_recommended") or [], locale)

    if pres.get("alternative_reason_code"):
        payload["alternative_reason"] = render_reason_code(pres["alternative_reason_code"], locale, value=alt_name)
    else:
        payload["alternative_reason"] = _localized_or_phrase(payload.get("alternative_reason"), locale)

    if pres.get("lowest_price_reason_code"):
        payload["lowest_price_risk"] = render_reason_code(pres["lowest_price_reason_code"], locale, value=low_name)
        payload["risks"] = [payload["lowest_price_risk"]] if payload.get("lowest_price_risk") else []
    else:
        payload["lowest_price_risk"] = _localized_or_phrase(payload.get("lowest_price_risk"), locale)
        payload["risks"] = localize_phrases(payload.get("risks") or [], locale)

    if pres.get("next_action_code"):
        payload["next_action"] = render_reason_code(pres["next_action_code"], locale)
    else:
        payload["next_action"] = _localized_or_phrase(payload.get("next_action"), locale)

    if pres.get("negotiation_codes"):
        payload["negotiation_opportunities"] = [
            render_reason_code(code, locale) for code in pres["negotiation_codes"]
        ]
    else:
        payload["negotiation_opportunities"] = localize_phrases(payload.get("negotiation_opportunities") or [], locale)

    if pres.get("question_codes"):
        payload["questions_for_buyer"] = [render_reason_code(code, locale) for code in pres["question_codes"]]
    else:
        payload["questions_for_buyer"] = localize_phrases(payload.get("questions_for_buyer") or [], locale)

    flags = []
    for flag in payload.get("risk_flags") or []:
        if not isinstance(flag, dict):
            flags.append(localize_phrase(str(flag), locale))
            continue
        item = dict(flag)
        item["label"] = translate("presentation.risk_flag_label", locale)
        item["supplier"] = localize_display_name(item.get("supplier"), locale)
        if item.get("reason_code"):
            item["reason"] = render_reason_code(item.get("reason_code"), locale, value=item["supplier"])
        else:
            item["reason"] = _localized_or_phrase(item.get("reason"), locale)
        flags.append(item)
    payload["risk_flags"] = flags
    if payload.get("disclaimer"):
        payload["disclaimer"] = translate("presentation.disclaimer", locale)
    if payload.get("comparison"):
        payload["comparison"] = localize_comparison(payload.get("comparison"), locale)
    if payload.get("price_comparison"):
        payload["price_comparison"] = (
            localize_comparison({"rows": payload.get("price_comparison") or []}, locale) or {}
        ).get("rows") or []
    out["payload"] = payload
    if out.get("comparison"):
        out["comparison"] = localize_comparison(out.get("comparison"), locale)
    return out
