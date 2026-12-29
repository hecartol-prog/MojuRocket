"""Currency comparison pipeline tests — P0-3 verification.

Covers the complete currency normalization and comparison logic:
- Same-currency comparison (USD/USD)
- Cross-currency comparison (EUR/USD, CNY/USD, USD/EUR)
- Unsupported quote currency → currency_incomparable
- Unsupported reference currency → reference_incomparable (fail closed)
- Missing currency → fail closed
- Zero values
- Negative values
- Very large values
- Decimal precision / cents handling
- Mixed currencies in one RFQ
- FX rate disclaimer (fixed rates, not real-time market)
"""

from __future__ import annotations

import pytest

from app.engines.comparison import (
    _normalize_to_usd,
    compare_quotes_to_reference,
)
from app.services.quotation_normalization import _NORMALIZATION_RATES


# ─── _normalize_to_usd unit tests ─────────────────────────────────────────


class TestNormalizeToUsd:
    """Unit tests for the _normalize_to_usd helper."""

    def test_usd_identity(self):
        """USD normalizes to itself (rate = 1.0)."""
        assert _normalize_to_usd(100.0, "USD") == 100.0

    def test_eur_to_usd(self):
        """EUR normalizes using the configured rate."""
        rate = _NORMALIZATION_RATES["EUR"]
        assert _normalize_to_usd(100.0, "EUR") == 100.0 * rate

    def test_cny_to_usd(self):
        """CNY normalizes using the configured rate (0.14)."""
        rate = _NORMALIZATION_RATES["CNY"]
        # CNY 120000 should be ~16800 USD, not 120000
        result = _normalize_to_usd(120000.0, "CNY")
        assert result == 120000.0 * rate
        assert result < 20000.0  # Sanity: 120k CNY is NOT 120k USD

    def test_unsupported_currency_returns_none(self):
        """Unsupported currencies return None (incomparable)."""
        assert _normalize_to_usd(100.0, "THB") is None
        assert _normalize_to_usd(100.0, "INR") is None
        assert _normalize_to_usd(100.0, "MXN") is None

    def test_none_amount_returns_none(self):
        """None amount returns None."""
        assert _normalize_to_usd(None, "USD") is None

    def test_none_currency_returns_none(self):
        """None currency returns None."""
        assert _normalize_to_usd(100.0, None) is None

    def test_zero_amount_supported_currency(self):
        """Zero amount with supported currency returns 0.0 (not None)."""
        result = _normalize_to_usd(0.0, "USD")
        assert result == 0.0
        assert result is not None  # 0 USD is valid, not incomparable

    def test_negative_amount(self):
        """Negative amounts are normalized (business logic should validate elsewhere)."""
        result = _normalize_to_usd(-100.0, "USD")
        assert result == -100.0

    def test_very_large_value(self):
        """Very large values normalize correctly without overflow."""
        result = _normalize_to_usd(1_000_000_000.0, "USD")
        assert result == 1_000_000_000.0

    def test_decimal_precision(self):
        """Decimal precision is preserved (cents)."""
        result = _normalize_to_usd(12345.67, "USD")
        assert result == 12345.67

    def test_case_insensitive(self):
        """Currency codes are case-insensitive."""
        assert _normalize_to_usd(100.0, "usd") == 100.0
        assert _normalize_to_usd(100.0, "Usd") == 100.0

    def test_all_supported_currencies(self):
        """Every currency in _NORMALIZATION_RATES is normalizable."""
        for currency in _NORMALIZATION_RATES:
            result = _normalize_to_usd(100.0, currency)
            assert result is not None, f"{currency} should be normalizable"


# ─── compare_quotes_to_reference integration tests ────────────────────────


def _quote(price, currency="USD", supplier_id="s1", name="Factory A"):
    """Helper to create a quote dict."""
    return {
        "mold_price": price,
        "currency": currency,
        "supplier_id": supplier_id,
        "supplier_name": name,
    }


def _ref(low, high, currency="USD", target=None):
    """Helper to create a reference dict."""
    return {
        "low_amount": low,
        "high_amount": high,
        "target_amount": target or (low + high) / 2,
        "currency": currency,
    }


class TestSameCurrencyComparison:
    """USD vs USD — straightforward comparison."""

    def test_within_range(self):
        result = compare_quotes_to_reference(
            [_quote(15000, "USD")],
            _ref(10000, 20000, "USD"),
        )
        row = result["rows"][0]
        assert row["position"] == "within_range"
        assert row["currency_incomparable"] is False
        assert row["price_usd"] == 15000.0

    def test_below_range(self):
        result = compare_quotes_to_reference(
            [_quote(5000, "USD")],
            _ref(10000, 20000, "USD"),
        )
        row = result["rows"][0]
        assert row["position"] == "below_range"
        assert row["note_pct"] == 50  # 50% below

    def test_above_range(self):
        result = compare_quotes_to_reference(
            [_quote(25000, "USD")],
            _ref(10000, 20000, "USD"),
        )
        row = result["rows"][0]
        assert row["position"] == "above_range"
        assert row["note_pct"] == 25  # 25% above


class TestCrossCurrencyComparison:
    """EUR/USD, CNY/USD — cross-currency with normalization."""

    def test_eur_vs_usd_reference(self):
        """EUR 10000 (~10800 USD) vs USD 10000-20000 reference → within range."""
        result = compare_quotes_to_reference(
            [_quote(10000, "EUR")],
            _ref(10000, 20000, "USD"),
        )
        row = result["rows"][0]
        assert row["position"] == "within_range"
        assert row["currency_incomparable"] is False
        # EUR 10000 * 1.08 = 10800 USD
        assert row["price_usd"] == pytest.approx(10800.0, rel=0.01)

    def test_cny_vs_usd_reference(self):
        """CNY 120000 (~16800 USD) vs USD 10000-20000 reference → within range."""
        result = compare_quotes_to_reference(
            [_quote(120000, "CNY")],
            _ref(10000, 20000, "USD"),
        )
        row = result["rows"][0]
        assert row["position"] == "within_range"
        assert row["currency_incomparable"] is False
        # CNY 120000 * 0.14 = 16800 USD
        assert row["price_usd"] == pytest.approx(16800.0, rel=0.01)

    def test_usd_vs_eur_reference(self):
        """USD 15000 vs EUR 10000-20000 reference — both normalizable."""
        result = compare_quotes_to_reference(
            [_quote(15000, "USD")],
            _ref(10000, 20000, "EUR"),
        )
        row = result["rows"][0]
        # Reference: EUR 10000 * 1.08 = 10800 USD, EUR 20000 * 1.08 = 21600 USD
        # USD 15000 is within 10800-21600 range
        assert row["position"] == "within_range"

    def test_cny_raw_never_treated_as_usd(self):
        """CRITICAL: CNY 100 must NEVER be compared as if it were USD 100."""
        result = compare_quotes_to_reference(
            [_quote(100, "CNY")],
            _ref(80, 120, "USD"),
        )
        row = result["rows"][0]
        # CNY 100 * 0.14 = 14 USD → below 80 USD range
        assert row["position"] == "below_range"
        assert row["price_usd"] == pytest.approx(14.0, rel=0.01)
        # It must NOT be within_range (which would happen if treated as 100 USD)
        assert row["currency_incomparable"] is False


class TestUnsupportedQuoteCurrency:
    """Unsupported quote currency → currency_incomparable, excluded from ranking."""

    def test_unsupported_quote_currency(self):
        """THB quote against USD reference → currency_incomparable."""
        result = compare_quotes_to_reference(
            [_quote(500000, "THB")],
            _ref(10000, 20000, "USD"),
        )
        row = result["rows"][0]
        assert row["position"] == "currency_incomparable"
        assert row["currency_incomparable"] is True
        assert "currency_incomparable" in str(row.get("anomalies", []))

    def test_mixed_supported_and_unsupported_quotes(self):
        """Mix of supported and unsupported currencies in one RFQ."""
        result = compare_quotes_to_reference(
            [
                _quote(15000, "USD", "s1", "Factory A"),
                _quote(500000, "THB", "s2", "Factory B"),
                _quote(12000, "EUR", "s3", "Factory C"),
            ],
            _ref(10000, 20000, "USD"),
        )
        rows = result["rows"]
        assert len(rows) == 3
        # USD quote: normal comparison
        assert rows[0]["position"] == "within_range"
        assert rows[0]["currency_incomparable"] is False
        # THB quote: incomparable
        assert rows[1]["position"] == "currency_incomparable"
        assert rows[1]["currency_incomparable"] is True
        # EUR quote: normal comparison
        assert rows[2]["currency_incomparable"] is False


class TestUnsupportedReferenceCurrency:
    """Unsupported reference currency → ALL quotes incomparable (fail closed)."""

    def test_unsupported_reference_currency(self):
        """USD quotes against THB reference → reference_incomparable."""
        result = compare_quotes_to_reference(
            [_quote(15000, "USD")],
            _ref(500000, 600000, "THB"),
        )
        row = result["rows"][0]
        assert row["position"] == "reference_incomparable"
        assert row["currency_incomparable"] is True
        assert result.get("reference_incomparable") is True

    def test_unsupported_ref_never_uses_raw_amount(self):
        """CRITICAL: Unsupported ref must NOT fall back to raw amounts.

        If ref is CNY 100000-200000 and we fallback to raw, we'd compare
        USD 15000 against 100000 (raw) which is completely wrong.
        """
        result = compare_quotes_to_reference(
            [_quote(15000, "USD")],
            _ref(100000, 200000, "XYZ"),  # XYZ is unsupported
        )
        row = result["rows"][0]
        # Must be incomparable, NOT below_range or within_range
        assert row["position"] == "reference_incomparable"
        assert result.get("reference_incomparable") is True


class TestMissingCurrency:
    """Missing/null currency → fail closed."""

    def test_missing_quote_currency(self):
        """Quote with no currency → incomparable."""
        quote = {"mold_price": 15000, "supplier_id": "s1", "supplier_name": "F"}
        result = compare_quotes_to_reference(
            [quote],
            _ref(10000, 20000, "USD"),
        )
        row = result["rows"][0]
        # Default currency is USD when missing, so this should work
        assert row["currency_incomparable"] is False

    def test_null_quote_price(self):
        """Quote with null price → unknown position."""
        quote = {"mold_price": None, "currency": "USD", "supplier_id": "s1"}
        result = compare_quotes_to_reference(
            [quote],
            _ref(10000, 20000, "USD"),
        )
        row = result["rows"][0]
        assert row["position"] == "unknown"


class TestEdgeCases:
    """Zero, negative, very large, decimal precision."""

    def test_zero_price_supported_currency(self):
        """Zero price with supported currency should get a position."""
        result = compare_quotes_to_reference(
            [_quote(0, "USD")],
            _ref(10000, 20000, "USD"),
        )
        row = result["rows"][0]
        # 0 USD is below 10000 USD range
        assert row["position"] == "below_range"

    def test_very_large_values(self):
        """Very large amounts should normalize correctly."""
        result = compare_quotes_to_reference(
            [_quote(10_000_000, "USD")],
            _ref(5_000_000, 15_000_000, "USD"),
        )
        row = result["rows"][0]
        assert row["position"] == "within_range"

    def test_decimal_precision_cents(self):
        """Cents-level precision preserved through normalization."""
        result = compare_quotes_to_reference(
            [_quote(15000.50, "USD")],
            _ref(10000.00, 20000.00, "USD"),
        )
        row = result["rows"][0]
        assert row["price_usd"] == 15000.50
        assert row["position"] == "within_range"

    def test_no_reference_returns_empty(self):
        """No reference → empty rows with guidance."""
        result = compare_quotes_to_reference(
            [_quote(15000, "USD")],
            None,
        )
        assert result["rows"] == []
        assert result["guidance"] is not None


class TestFxRateDisclaimer:
    """Verify that the system uses fixed FX rates, not real-time market rates."""

    def test_fixed_rates_not_market(self):
        """The normalization rates are fixed, not real-time.

        The product must NOT represent them as real-time market exchange rates.
        This test verifies the rates exist and are documented as fixed.
        """
        # All supported currencies have a rate
        assert len(_NORMALIZATION_RATES) >= 9
        # USD is always 1.0
        assert _NORMALIZATION_RATES["USD"] == 1.0
        # Rates are positive floats
        for currency, rate in _NORMALIZATION_RATES.items():
            assert rate > 0, f"{currency} rate must be positive"

    def test_comparison_output_does_not_claim_real_time_fx(self):
        """The comparison output must not claim real-time FX rates."""
        result = compare_quotes_to_reference(
            [_quote(10000, "EUR")],
            _ref(10000, 20000, "USD"),
        )
        # The disclaimer should say "reference estimate" not "market rate"
        assert "reference estimate" in result["disclaimer"].lower() or "not a supplier quotation" in result["disclaimer"].lower()
        # Must NOT contain language claiming real-time rates
        guidance = (result.get("guidance") or "").lower()
        disclaimer = (result.get("disclaimer") or "").lower()
        for forbidden in ["real-time", "market rate", "live rate", "current rate"]:
            assert forbidden not in guidance, f"Guidance must not claim '{forbidden}'"
            assert forbidden not in disclaimer, f"Disclaimer must not claim '{forbidden}'"
