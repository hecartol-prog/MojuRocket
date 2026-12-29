from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

from app.services.payments.stripe_billing import _address_payload, create_invoice, tax_enabled


def test_address_payload_whitelists_stripe_fields():
    assert _address_payload({"line1": "1 Main", "country": "US", "secret": "drop"}) == {
        "line1": "1 Main", "country": "US"
    }


def test_address_payload_empty():
    assert _address_payload(None) is None
    assert _address_payload({}) is None


def test_tax_enabled(monkeypatch):
    monkeypatch.setenv("STRIPE_TAX_ENABLED", "true")
    assert tax_enabled() is True
    monkeypatch.setenv("STRIPE_TAX_ENABLED", "false")
    assert tax_enabled() is False


def test_invoice_rejects_non_positive_amount():
    with pytest.raises(HTTPException):
        create_invoice(company_id="c", customer_id="cus", amount_cents=0, currency="USD", description="x")


def test_invoice_rejects_invalid_collection_method():
    with pytest.raises(HTTPException):
        create_invoice(company_id="c", customer_id="cus", amount_cents=100, currency="USD", description="x", collection_method="bad")


def test_invoice_rejects_invalid_due_days():
    with pytest.raises(HTTPException):
        create_invoice(company_id="c", customer_id="cus", amount_cents=100, currency="USD", description="x", due_days=0)


def test_invoice_uses_server_amount_and_tax_setting(monkeypatch):
    monkeypatch.setenv("STRIPE_TAX_ENABLED", "true")
    client = MagicMock()
    client.invoices.create.return_value = MagicMock(id="in_1", status="draft")
    client.invoices.finalize_invoice.return_value = MagicMock(
        id="in_1", status="open", hosted_invoice_url="https://invoice.example", invoice_pdf="https://pdf.example"
    )
    db = MagicMock()
    db.table.return_value.insert.return_value.execute.return_value.data = [{"id": "row_1"}]
    with patch("app.services.payments.stripe_billing._client", return_value=client), patch(
        "app.services.payments.stripe_billing.get_supabase", return_value=db
    ):
        result = create_invoice(company_id="c", customer_id="cus", amount_cents=12500, currency="USD", description="RFQ service")
    assert result["record"]["id"] == "row_1"
    invoice_args = client.invoices.create.call_args.args[0]
    assert invoice_args["automatic_tax"] == {"enabled": True}
    item_args = client.invoice_items.create.call_args.args[0]
    assert item_args["amount"] == 12500
    assert item_args["currency"] == "usd"
