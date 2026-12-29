from app.engines.comparison import compare_quotes_to_reference
from app.engines.normalization import merge_normalization, parse_quote_text
from app.engines.normalization import detect_anomalies, normalize_manual_payload
from app.models.specs import NormalizedQuote


def test_low_price_and_exclusions_are_flagged():
    quote = NormalizedQuote(
        mold_price=8000,
        cavities=1,
        hot_runner="excluded",
        excluded_operations=["texture", "hot runner"],
        lead_time_days=10,
    )
    spec = {"hot_runner": True, "cavity_count": 2, "texture": "MT-11010"}
    reference = {"low_amount": 18000, "target_amount": 21000, "high_amount": 24000}
    flags = detect_anomalies(quote, spec, reference)
    codes = {f["code"] for f in flags}
    assert "suspiciously_low" in codes
    assert "hot_runner_excluded" in codes
    assert "cavity_mismatch" in codes
    assert "excluded_costs" in codes


def test_normalize_manual_payload_validates():
    result = normalize_manual_payload(
        {"mold_price": 21000, "cavities": 2, "hot_runner": "Yudo included", "lead_time_days": 45},
        {"hot_runner": True, "cavity_count": 2},
        {"low_amount": 18000, "target_amount": 21000, "high_amount": 24000},
    )
    assert result.mold_price == 21000
    assert result.anomalies == []


def test_inconsistent_terminology_and_exclusions():
    raw = (
        "Mould: USD 16,000\n"
        "Hot runner = separate / excluded\n"
        "T1: 30 days\n"
        "Electrodes excluded"
    )
    parsed = parse_quote_text(raw)
    assert parsed["mold_price"] == 16000
    assert parsed["hot_runner"] == "excluded"
    assert parsed["lead_time_days"] == 30
    assert any(item["category"] == "hot_runner" for item in parsed["line_items"])


def test_currency_is_preserved_not_silently_converted():
    parsed = parse_quote_text("Tooling RMB 120,000 including steel, T1 40 days")
    assert parsed["original_currency"] == "CNY"
    assert parsed["currency"] == "CNY"
    assert parsed["mold_price"] == 120000


def test_missing_values_stay_unknown():
    parsed = parse_quote_text("Please find our quotation attached.")
    assert parsed["mold_price"] is None
    assert parsed["cavities"] is None
    merged = merge_normalization(parsed, {"mold_price": 999999, "cavities": 8}, "Please find our quotation attached.")
    assert merged["mold_price"] is None
    assert merged["cavities"] is None
    assert merged["field_confidence"]["mold_price"]["status"] == "UNKNOWN"


def test_included_vs_excluded_hot_runner():
    included = parse_quote_text("Tooling $18,500 includes MoldMaster, T1 45 days")
    excluded = parse_quote_text("Tooling $13,900 excludes hot runner and electrodes, 35 days")
    assert included["hot_runner"] == "included"
    assert excluded["hot_runner"] == "excluded"


def test_incomplete_quote_is_flagged():
    quote = NormalizedQuote(mold_price=18000)
    flags = detect_anomalies(quote, {}, {"low_amount": 14000, "target_amount": 17000, "high_amount": 20000})
    assert "incomplete_quote" in {f["code"] for f in flags}


def test_comparison_does_not_crown_the_cheapest():
    reference = {"low_amount": 14500, "target_amount": 17100, "high_amount": 19800}
    quotes = [
        {"supplier_id": "a", "supplier_name": "Factory A", "mold_price": 15900, "anomalies": []},
        {"supplier_id": "c", "supplier_name": "Factory C", "mold_price": 11900, "excluded_operations": ["hot runner"], "anomalies": []},
        {"supplier_id": "d", "supplier_name": "Factory D", "mold_price": 24800, "anomalies": []},
    ]
    result = compare_quotes_to_reference(quotes, reference)
    by_name = {row["name"]: row for row in result["rows"]}
    assert by_name["Factory A"]["position"] == "within_range"
    assert by_name["Factory C"]["position"] == "below_range"
    assert "not" in by_name["Factory C"]["note"].lower() or "review exclusions" in by_name["Factory C"]["note"].lower()
    assert by_name["Factory D"]["position"] == "above_range"
    assert "cheapest" not in result["guidance"].lower() or "does not automatically recommend the lowest" in result["guidance"].lower()
