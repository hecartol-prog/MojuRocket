from pathlib import Path

from app.i18n.catalog import empty_keys, flatten_catalog, missing_keys, translate
from app.i18n.glossary import GLOSSARY, term
from app.i18n.locales import SUPPORTED_LOCALE_CODES, normalize_locale, parse_accept_language
from app.i18n.status import customer_status_for
from app.i18n.present import (
    localize_anomaly,
    localize_display_name,
    localize_phrase,
    localize_recommendation,
    presentation_language_instruction,
)
from app.i18n.policy import DEMO_FACTORY_LABEL, REAL_SUPPLIER_NAME, classify_display_name
from app.engines.report import build_customer_report_pdf


def test_presentation_localizes_known_cost_driver():
    assert "P20" in localize_phrase("Mold steel P20", "es")
    assert "acero" in localize_phrase("Mold steel P20", "es").lower() or "Acero" in localize_phrase("Mold steel P20", "es")
    assert "PRESENTATION LANGUAGE: de" in presentation_language_instruction("de")


def test_locale_registry_includes_simplified_chinese():
    assert "zh-CN" in SUPPORTED_LOCALE_CODES
    assert normalize_locale("zh-CN") == "zh-CN"
    assert normalize_locale("zh") == "zh-CN"
    assert normalize_locale("zh-Hans") == "zh-CN"


def test_accept_language_prefers_supported_then_english():
    assert parse_accept_language("es-MX,es;q=0.9,en;q=0.8") == "es"
    assert parse_accept_language("zh-CN,zh;q=0.9") == "zh-CN"
    assert parse_accept_language("zh;q=0.9") == "zh-CN"


def test_catalogs_cover_every_supported_locale():
    english = flatten_catalog("en")
    assert english
    for code in SUPPORTED_LOCALE_CODES:
        missing = missing_keys(code)
        assert missing == [], missing


def test_english_fallback_for_unknown_key():
    assert translate("report.title", "en").startswith("MOJU")
    assert translate("does.not.exist", "es") == "⟦does.not.exist⟧"


def test_catalogs_have_no_empty_translations():
    for code in SUPPORTED_LOCALE_CODES:
        assert empty_keys(code) == [], empty_keys(code)


def test_glossary_keeps_steel_grade_identity():
    assert "H13" not in GLOSSARY["hot_runner"]["es"]
    assert term("hot_runner", "de") == "Heißkanal"
    assert term("rfq", "es") == "Solicitud de cotización (RFQ)"
    assert term("rfq", "it") == "Richiesta di offerta (RFQ)"
    assert term("rfq", "de") == "Angebotsanfrage (RFQ)"
    assert term("factory", "it") == "fabbrica"
    assert term("factory", "de") == "Fabrik"
    assert term("factory", "ru") == "фабрика"
    assert term("factory", "zh-CN") == "工厂"
    assert term("rfq", "zh-CN") == "询价单（RFQ）"
    assert term("lifter", "pt") == "expulsor angular"
    assert term("confidence", "es") == "nivel de certeza"


def test_name_policy_distinguishes_demo_from_legal_identity():
    assert classify_display_name("Factory A") == DEMO_FACTORY_LABEL
    assert classify_display_name("Hengda Precision Molds") == REAL_SUPPLIER_NAME
    assert localize_display_name("Hengda Precision Molds", "es") == "Hengda Precision Molds"
    assert localize_display_name("Factory A", "it") == "Fabbrica A"
    assert localize_display_name("Factory A", "de") == "Fabrik A"
    assert localize_display_name("Factory A", "ru") == "Фабрика A"
    assert localize_display_name("Factory A", "zh-CN") == "工厂 A"


def test_customer_status_hides_internal_extracting():
    assert customer_status_for("extracting") == "under_review"
    assert customer_status_for("analysis_failed") == "analysis_failed"
    assert customer_status_for("recommended") == "recommendation_ready"


def test_match_reason_and_anomaly_localization_keeps_canonical_values():
    steel = localize_phrase("RFQ steel P20 — factory steel range not independently verified", "es")
    assert "P20" in steel
    assert "Factory" not in steel
    anomaly = localize_anomaly({"code": "hot_runner_excluded", "message": "Hot runner excluded from quote"}, "de")
    assert "Heißkanal" in anomaly["message"]
    rec = localize_recommendation(
        {
            "payload": {
                "recommended_name": "Factory A",
                "recommended_reason": "The recommended mold price sits inside the MUJU Rocket reference should-cost range.",
                "next_action": "Proceed with the recommended factory or request MUJU Rocket managed procurement.",
            }
        },
        "es",
    )
    assert rec["payload"]["recommended_name"] == "Fábrica A"
    assert "Factory A" not in rec["payload"]["recommended_name"]
    assert "referencia" in rec["payload"]["recommended_reason"].lower()


def test_report_generates_for_supported_locales_and_keeps_canonical_spec():
    payload = {
        "specification": {"part_name": "Housing", "plastic_material": "ABS", "cavity_count": 4, "mold_steel": "H13"},
        "cost": {"low_amount": 10000, "high_amount": 14000, "target_amount": 12000, "confidence": 70, "cost_drivers": ["H13"]},
        "recommendation": {"payload": {"recommended_reason": "Technical fit", "recommended_name": "Factory A"}},
        "quotes": [{"supplier_name": "Factory A", "mold_price": 12500, "lead_time_days": 30, "anomalies": [], "original_currency": "CNY"}],
    }
    for code in SUPPORTED_LOCALE_CODES:
        pdf = build_customer_report_pdf(payload, locale=code)
        assert pdf.startswith(b"%PDF")
    assert "H13" in localize_phrase("Mold steel H13", "ru")
    assert "ABS" in translate("report.summaryLine", "es", part="Housing", material="ABS", cavities=4)
    assert "USD" in translate("report.costLine", "es", currency="USD", low=1, high=2, target=1, confidence=70)
    assert "referencia" in translate("report.section3", "es").lower()
    assert translate("report.summaryLine", "de", part="Housing", material="ABS", cavities=4).startswith("Teil")
    assert localize_display_name("Factory A", "es") == "Fábrica A"


def test_frontend_locale_files_exist():
    root = Path(__file__).resolve().parents[2] / "frontend" / "messages"
    for code in SUPPORTED_LOCALE_CODES:
        assert (root / f"{code}.json").exists(), code
