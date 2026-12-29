from __future__ import annotations

import json

import fitz

from app.engines.recommendation import build_recommendation
from app.engines.report import build_customer_report_pdf
from app.i18n.locales import SUPPORTED_LOCALE_CODES
from app.i18n.present import (
    localize_comparison,
    localize_cost,
    localize_matches,
    localize_quotes,
    localize_recommendation,
)

DEMO_NAME = {
    "en": "Factory A",
    "es": "Fábrica A",
    "pt": "Fábrica A",
    "fr": "Usine A",
    "it": "Fabbrica A",
    "de": "Fabrik A",
    "ru": "Фабрика A",
    "zh-CN": "工厂 A",
}

CUSTOMER_UI_ENGLISH = (
    "Factory A",
    "Factory B",
    "Factory C",
    "Candidate factory",
    "RISK FLAG",
    "Download report",
    "Pending review",
    "Request for Quotation",
    "Analyze RFQ",
    "Within reference",
    "Review exclusions",
    "Technical fit",
    "Quote completeness",
    "Next action",
    "Supplier quotation",
    "Lead time",
    "Mold life",
    "Hot runner",
    "Mold steel",
)

REAL_SUPPLIER = "Hengda Precision Molds"

SOURCE_KEYS = {
    "company_name",
    "supplier_id",
    "id",
    "decision",
    "presentation",
    "note_code",
    "name_kind",
    "currency",
    "original_currency",
    "identity_revealed",
    "data_provenance",
}


def _customer_text(value: object, *, parent: str | None = None) -> str:
    chunks: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            if key in SOURCE_KEYS:
                continue
            chunks.append(_customer_text(child, parent=key))
        return "\n".join(chunks)
    if isinstance(value, list):
        return "\n".join(_customer_text(item, parent=parent) for item in value)
    if isinstance(value, str):
        return value
    return ""


def _engine_payload() -> dict:
    built = build_recommendation(
        matches=[
            {"supplier_id": "a", "total_score": 92},
            {"supplier_id": "b", "total_score": 70},
        ],
        quotes=[
            {"supplier_id": "a", "mold_price": 20000, "lead_time_days": 40, "anomalies": []},
            {"supplier_id": "b", "mold_price": 14800, "lead_time_days": 28, "anomalies": []},
        ],
        suppliers_by_id={
            "a": {"company_name": "Factory A"},
            "b": {"company_name": REAL_SUPPLIER},
        },
        reference={"low_amount": 18000, "target_amount": 20000, "high_amount": 22000},
        spec={"plastic_material": "ABS", "mold_steel": "H13"},
    )
    return built


def _visible_blob(locale: str) -> str:
    built = _engine_payload()
    rec = localize_recommendation({"payload": built["payload"], "comparison": built["comparison"]}, locale)
    matches = localize_matches(
        [
            {
                "supplier_id": "a",
                "company_name": "Factory A",
                "identity_revealed": True,
                "total_score": 92,
                "assessment_label": "MUJU Rocket preliminary assessment",
                "match_reasons": ["Injection mold capability", "Hot runner capability"],
                "unknowns": ["Lead time compatibility not confirmed"],
            },
            {
                "supplier_id": "b",
                "company_name": REAL_SUPPLIER,
                "identity_revealed": True,
                "total_score": 70,
                "assessment_label": "MUJU Rocket preliminary assessment",
                "match_reasons": [],
                "unknowns": [],
            },
        ],
        locale,
    )
    quotes = localize_quotes(
        [
            {"supplier_name": "Factory A", "mold_price": 20000, "anomalies": []},
            {"supplier_name": REAL_SUPPLIER, "mold_price": 14800, "anomalies": []},
        ],
        locale,
    )
    cost = localize_cost(
        {
            "disclaimer": "This is a MUJU Rocket reference estimate based on the available RFQ information. It is not a supplier quotation. Actual factories determine actual market prices.",
            "cost_drivers": ["Mold steel H13", "Hot runner system"],
            "assumptions": ["Small part envelope."],
            "red_flags": [],
            "missing_information": ["tolerance"],
            "complexity": "medium",
        },
        locale,
    )
    comparison = localize_comparison(built["comparison"], locale)
    payload = {
        "recommendation": rec,
        "matches": matches,
        "quotes": quotes,
        "cost": cost,
        "comparison": comparison,
    }
    return json.dumps(payload, ensure_ascii=False), _customer_text(payload)


def _pdf_text(data: bytes) -> str:
    doc = fitz.open(stream=data, filetype="pdf")
    try:
        return "\n".join(page.get_text() for page in doc)
    finally:
        doc.close()


def test_demo_factory_localizes_and_real_supplier_does_not():
    for locale in SUPPORTED_LOCALE_CODES:
        raw, visible = _visible_blob(locale)
        assert REAL_SUPPLIER in raw
        assert "H13" in visible
        assert DEMO_NAME[locale] in visible
        if locale != "en":
            assert "Factory A" not in visible
            assert "Factory B" not in visible
            assert "Factory C" not in visible
            assert "Candidate factory" not in visible


def test_customer_facing_english_does_not_leak_into_localized_outputs():
    for locale in SUPPORTED_LOCALE_CODES:
        if locale == "en":
            continue
        _, visible = _visible_blob(locale)
        for phrase in CUSTOMER_UI_ENGLISH:
            assert phrase not in visible, f"{locale} leaked {phrase}"


def test_pdf_customer_text_is_localized_and_keeps_canonical_spec():
    built = _engine_payload()
    payload = {
        "specification": {"part_name": "Housing", "plastic_material": "ABS", "cavity_count": 4, "mold_steel": "H13"},
        "cost": {
            "low_amount": 10000,
            "high_amount": 14000,
            "target_amount": 12000,
            "confidence": 70,
            "currency": "USD",
            "cost_drivers": ["Mold steel H13"],
            "assumptions": ["Small part envelope."],
            "disclaimer": "This is a MUJU Rocket reference estimate based on the available RFQ information. It is not a supplier quotation. Actual factories determine actual market prices.",
        },
        "recommendation": {"payload": built["payload"]},
        "quotes": [
            {"supplier_name": "Factory A", "mold_price": 12500, "lead_time_days": 30, "anomalies": [], "original_currency": "CNY"},
            {"supplier_name": REAL_SUPPLIER, "mold_price": 14800, "lead_time_days": 32, "anomalies": [], "original_currency": "USD"},
        ],
    }
    for code in SUPPORTED_LOCALE_CODES:
        pdf = build_customer_report_pdf(payload, locale=code)
        assert pdf.startswith(b"%PDF")
        text = _pdf_text(pdf)
        assert "H13" in text
        assert "ABS" in text
        assert "USD" in text or "CNY" in text
        assert REAL_SUPPLIER in text
        assert DEMO_NAME[code] in text or (code == "ru" and "A" in text)
        if code != "en":
            assert "Factory A" not in text
            assert "Candidate factory" not in text
            assert "Download report" not in text
