from __future__ import annotations

from unittest.mock import MagicMock
import pytest
from fastapi import HTTPException

from app.core.auth import CurrentUser
from app.models.factory_quote import (
    FactoryQuotationCreate,
    FactoryQuoteRevisionCreate,
    FactoryQuoteReviewCreate,
    FactoryQuoteSupplierAliasCreate,
    FactoryQuoteLineItemCreate,
)
from app.services import factory_quotation_service


def _staff_user(user_id: str = "staff-01") -> CurrentUser:
    return CurrentUser(
        id=user_id,
        email="operator@example.com",
        full_name="Moju Staff",
        role="muju_staff",
        company_id="company-internal",
        company_name="Moju HQ",
    )


def _admin_user(user_id: str = "admin-01") -> CurrentUser:
    return CurrentUser(
        id=user_id,
        email="admin@example.com",
        full_name="Moju Admin",
        role="muju_admin",
        company_id="company-internal",
        company_name="Moju HQ",
    )


def test_create_factory_quotation_requires_existing_rfq(monkeypatch):
    """Factory quote creation must fail closed if rfq_project does not exist."""
    staff = _staff_user()

    def mock_table(name):
        m = MagicMock()
        if name == "rfq_projects":
            m.select.return_value.eq.return_value.execute.return_value.data = []
        return m

    monkeypatch.setattr(factory_quotation_service, "table", mock_table)

    payload = FactoryQuotationCreate(
        rfq_project_id="non-existent-proj",
        supplier_name_raw="Dongguan Precision Tooling",
        currency="USD",
    )

    with pytest.raises(HTTPException) as exc_info:
        factory_quotation_service.create_factory_quotation(staff, payload)

    assert exc_info.value.status_code == 404
    assert "RFQ project non-existent-proj not found" in exc_info.value.detail


def test_create_factory_quotation_resolves_confirmed_alias(monkeypatch):
    """When supplier_name matches a confirmed alias, auto-link the supplier_id."""
    staff = _staff_user()

    def mock_table(name):
        m = MagicMock()
        if name == "rfq_projects":
            m.select.return_value.eq.return_value.execute.return_value.data = [
                {"id": "proj-1", "company_id": "buyer-comp-1"}
            ]
        elif name == "factory_quote_supplier_aliases":
            m.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = [
                {"supplier_id": "supp-confirmed-123"}
            ]
        elif name == "factory_quotations":
            def mock_insert(row):
                r = MagicMock()
                r.execute.return_value.data = [{"id": "quote-999", **row}]
                return r
            m.insert = mock_insert
        return m

    monkeypatch.setattr(factory_quotation_service, "table", mock_table)

    payload = FactoryQuotationCreate(
        rfq_project_id="proj-1",
        supplier_name_raw="Dongguan Precision Tooling Ltd.",
        currency="USD",
    )

    res = factory_quotation_service.create_factory_quotation(staff, payload)
    assert res["supplier_id"] == "supp-confirmed-123"
    assert res["rfq_project_id"] == "proj-1"
    assert res["company_id"] == "buyer-comp-1"


def test_upload_quote_document_fail_closed_on_storage_error(monkeypatch):
    """Document upload must fail closed with 502 if storage upload fails."""
    staff = _staff_user()

    def mock_table(name):
        m = MagicMock()
        if name == "factory_quotations":
            m.select.return_value.eq.return_value.execute.return_value.data = [
                {"id": "quote-1", "rfq_project_id": "proj-1", "company_id": "comp-1"}
            ]
        return m

    class FailingStorage:
        def from_(self, bucket):
            class Bucket:
                def upload(self, path, data, options):
                    raise RuntimeError("S3 timeout")
            return Bucket()

    class FailingSupabase:
        storage = FailingStorage()

    monkeypatch.setattr(factory_quotation_service, "table", mock_table)
    monkeypatch.setattr(factory_quotation_service, "get_supabase", lambda: FailingSupabase())

    with pytest.raises(HTTPException) as exc_info:
        factory_quotation_service.upload_quote_document(
            user=staff,
            quotation_id="quote-1",
            filename="factory_quote.pdf",
            mime_type="application/pdf",
            file_bytes=b"%PDF mock",
        )

    assert exc_info.value.status_code == 502
    assert "Failed to persist factory quotation document" in exc_info.value.detail


def test_add_quotation_revision_increments_revision_number(monkeypatch):
    """Subsequent supplier revisions must auto-increment revision_number and link prior revision."""
    staff = _staff_user()

    def mock_table(name):
        m = MagicMock()
        if name == "factory_quotations":
            m.select.return_value.eq.return_value.execute.return_value.data = [{"id": "quote-1"}]
        elif name == "factory_quotation_revisions":
            # existing rev 1
            m.select.return_value.eq.return_value.order.return_value.limit.return_value.execute.return_value.data = [
                {"id": "rev-1", "revision_number": 1}
            ]
            def mock_insert(row):
                r = MagicMock()
                r.execute.return_value.data = [{"id": "rev-2", **row}]
                return r
            m.insert = mock_insert
        elif name == "factory_quotation_line_items":
            m.insert.return_value.execute.return_value.data = []
        return m

    monkeypatch.setattr(factory_quotation_service, "table", mock_table)

    payload = FactoryQuoteRevisionCreate(
        currency="USD",
        mold_price=18000.0,
        part_price=1.25,
        lead_time_days=30,
        line_items=[
            FactoryQuoteLineItemCreate(
                line_index=0,
                item_type="mold",
                description="4-cavity injection mold",
                quantity=1,
                unit_price=18000.0,
                currency="USD",
            )
        ],
    )

    rev = factory_quotation_service.add_quotation_revision(staff, "quote-1", payload)
    assert rev["revision_number"] == 2
    assert rev["supersedes_revision_id"] == "rev-1"
    assert rev["mold_price"] == 18000.0


def test_record_review_event_updates_status(monkeypatch):
    """Staff review event records the audit and sets quotation status to reviewed."""
    staff = _staff_user()

    updated_status = {}

    def mock_table(name):
        m = MagicMock()
        if name == "factory_quotation_revisions":
            m.select.return_value.eq.return_value.execute.return_value.data = [
                {"id": "rev-1", "quotation_id": "quote-1"}
            ]
        elif name == "factory_quote_review_events":
            def mock_insert(row):
                r = MagicMock()
                r.execute.return_value.data = [{"id": "review-1", **row}]
                return r
            m.insert = mock_insert
        elif name == "factory_quotations":
            def mock_update(payload):
                updated_status.update(payload)
                r = MagicMock()
                r.eq.return_value.execute.return_value.data = [{}]
                return r
            m.update = mock_update
        return m

    monkeypatch.setattr(factory_quotation_service, "table", mock_table)

    payload = FactoryQuoteReviewCreate(
        decision="accepted",
        verified_fields={"mold_price": 18000.0, "steel": "H13", "lead_time_days": 30},
        review_notes="Verified against drawing tolerance sheet",
    )

    event = factory_quotation_service.record_review_event(staff, "rev-1", payload)
    assert event["decision"] == "accepted"
    assert updated_status.get("status") == "reviewed"


def test_confirm_supplier_alias_role_gate(monkeypatch):
    """Regular staff cannot confirm aliases; requires admin role."""
    staff = _staff_user()
    admin = _admin_user()

    def mock_table(name):
        m = MagicMock()
        if name == "suppliers":
            m.select.return_value.eq.return_value.execute.return_value.data = [{"id": "supp-1"}]
        elif name == "factory_quote_supplier_aliases":
            m.select.return_value.eq.return_value.execute.return_value.data = []
            def mock_insert(row):
                r = MagicMock()
                r.execute.return_value.data = [{"id": "alias-1", **row}]
                return r
            m.insert = mock_insert
        return m

    monkeypatch.setattr(factory_quotation_service, "table", mock_table)

    payload = FactoryQuoteSupplierAliasCreate(
        supplier_id="supp-1",
        alias_name="Shenzhen QuickMold Co.",
    )

    # 1. Staff must be forbidden (403)
    with pytest.raises(HTTPException) as exc_info:
        factory_quotation_service.confirm_supplier_alias(staff, payload)
    assert exc_info.value.status_code == 403

    # 2. Admin succeeds
    alias = factory_quotation_service.confirm_supplier_alias(admin, payload)
    assert alias["alias_name"] == "Shenzhen QuickMold Co."
    assert alias["alias_normalized_key"] == "shenzhen_quickmold_co"
    assert alias["status"] == "confirmed"


def test_create_factory_quotation_rejects_company_mismatch(monkeypatch):
    """Caller-supplied company_id must match the RFQ project's owning company."""
    staff = _staff_user()

    def mock_table(name):
        m = MagicMock()
        if name == "rfq_projects":
            m.select.return_value.eq.return_value.execute.return_value.data = [
                {"id": "proj-1", "company_id": "buyer-comp-1"}
            ]
        return m

    monkeypatch.setattr(factory_quotation_service, "table", mock_table)

    payload = FactoryQuotationCreate(
        rfq_project_id="proj-1",
        company_id="other-comp-999",
        supplier_name_raw="Shenzhen QuickMold Co.",
        currency="USD",
    )

    with pytest.raises(HTTPException) as exc_info:
        factory_quotation_service.create_factory_quotation(staff, payload)

    assert exc_info.value.status_code == 400
    assert "does not match" in exc_info.value.detail


def test_upload_quote_document_validates_empty_extension_and_opaque_key(monkeypatch):
    """Document upload rejects empty/bad extensions and never puts raw filenames in storage keys."""
    staff = _staff_user()

    with pytest.raises(HTTPException) as empty_exc:
        factory_quotation_service.upload_quote_document(
            user=staff,
            quotation_id="quote-1",
            filename="quote.pdf",
            mime_type="application/pdf",
            file_bytes=b"",
        )
    assert empty_exc.value.status_code == 400

    with pytest.raises(HTTPException) as ext_exc:
        factory_quotation_service.upload_quote_document(
            user=staff,
            quotation_id="quote-1",
            filename="malware.exe",
            mime_type="application/pdf",
            file_bytes=b"MZ...",
        )
    assert ext_exc.value.status_code == 400

    uploaded_paths = []

    def mock_table(name):
        m = MagicMock()
        if name == "factory_quotations":
            m.select.return_value.eq.return_value.execute.return_value.data = [
                {"id": "quote-1", "rfq_project_id": "proj-1", "company_id": "comp-1"}
            ]
        elif name == "factory_quote_documents":
            def mock_insert(row):
                r = MagicMock()
                r.execute.return_value.data = [{"id": "doc-1", **row}]
                return r
            m.insert = mock_insert
        return m

    class MockStorage:
        def from_(self, bucket):
            class Bucket:
                def upload(self, path, data, options):
                    uploaded_paths.append((path, options))
                    return {"path": path}
            return Bucket()

    class MockSupabase:
        storage = MockStorage()

    monkeypatch.setattr(factory_quotation_service, "table", mock_table)
    monkeypatch.setattr(factory_quotation_service, "get_supabase", lambda: MockSupabase())

    doc = factory_quotation_service.upload_quote_document(
        user=staff,
        quotation_id="quote-1",
        filename="../../secret factory quote!!.pdf",
        mime_type="text/plain",
        file_bytes=b"%PDF-1.4 valid",
    )

    assert len(uploaded_paths) == 1
    path, opts = uploaded_paths[0]
    assert path.startswith("comp-1/proj-1/factory_quotes/")
    assert path.endswith(".pdf")
    assert "secret" not in path
    assert ".." not in path
    assert opts["content-type"] == "application/pdf"
    assert doc["mime_type"] == "application/pdf"
    assert doc["original_filename"] == "secret factory quote!!.pdf"


def test_list_and_detail_factory_quotations(monkeypatch):
    """Staff can list filtered quotations and retrieve complete detail bundle."""
    sample_quote = {
        "id": "quote-1",
        "rfq_project_id": "proj-1",
        "company_id": "comp-1",
        "supplier_name_raw": "Ningbo Precision Mold",
        "currency": "USD",
        "status": "parsed",
    }

    def mock_table(name):
        m = MagicMock()
        if name == "factory_quotations":
            m.select.return_value.order.return_value.eq.return_value.range.return_value.execute.return_value.data = [sample_quote]
            m.select.return_value.eq.return_value.execute.return_value.data = [sample_quote]
        elif name == "factory_quote_documents":
            m.select.return_value.eq.return_value.order.return_value.execute.return_value.data = [{"id": "doc-1"}]
        elif name == "factory_quotation_revisions":
            m.select.return_value.eq.return_value.order.return_value.execute.return_value.data = [{"id": "rev-1", "revision_number": 1}]
        elif name == "factory_quotation_line_items":
            m.select.return_value.in_.return_value.order.return_value.execute.return_value.data = [{"id": "li-1"}]
        elif name == "factory_quote_extraction_runs":
            m.select.return_value.in_.return_value.order.return_value.execute.return_value.data = [{"id": "run-1"}]
        elif name == "factory_quote_extracted_fields":
            m.select.return_value.in_.return_value.execute.return_value.data = [{"id": "fld-1", "field_name": "mold_price"}]
        elif name == "factory_quote_review_events":
            m.select.return_value.in_.return_value.order.return_value.execute.return_value.data = []
        return m

    monkeypatch.setattr(factory_quotation_service, "table", mock_table)

    listed = factory_quotation_service.list_factory_quotations(rfq_project_id="proj-1")
    assert len(listed["items"]) == 1
    assert listed["items"][0]["id"] == "quote-1"

    detail = factory_quotation_service.get_factory_quotation_detail("quote-1")
    assert detail["quotation"]["id"] == "quote-1"
    assert len(detail["documents"]) == 1
    assert len(detail["revisions"]) == 1
    assert len(detail["extracted_fields"]) == 1


def test_get_factory_quotation_detail_404_when_missing(monkeypatch):
    def mock_table(name):
        m = MagicMock()
        m.select.return_value.eq.return_value.execute.return_value.data = []
        return m

    monkeypatch.setattr(factory_quotation_service, "table", mock_table)

    with pytest.raises(HTTPException) as exc_info:
        factory_quotation_service.get_factory_quotation_detail("missing-quote")
    assert exc_info.value.status_code == 404


def test_run_revision_extraction_records_fields_without_marking_reviewed(monkeypatch):
    """Extraction run persists field evidence and sets status='parsed', never 'reviewed'."""
    from app.models.factory_quote import FactoryQuoteExtractionRequest

    staff = _staff_user()
    updated_statuses: list[dict] = []
    inserted_fields: list[dict] = []

    def mock_table(name):
        m = MagicMock()
        if name == "factory_quotation_revisions":
            m.select.return_value.eq.return_value.execute.return_value.data = [
                {"id": "rev-1", "quotation_id": "quote-1"}
            ]
        elif name == "factory_quote_documents":
            m.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = [
                {"id": "doc-1", "quotation_id": "quote-1", "storage_path": "c/p/f/x.pdf", "original_filename": "q.pdf", "mime_type": "application/pdf"}
            ]
        elif name == "factory_quote_extraction_runs":
            def mock_insert(row):
                r = MagicMock()
                r.execute.return_value.data = [{"id": "run-1", **row}]
                return r
            m.insert = mock_insert
        elif name == "factory_quote_extracted_fields":
            def mock_insert_fields(rows):
                inserted_fields.extend(rows)
                r = MagicMock()
                r.execute.return_value.data = rows
                return r
            m.insert = mock_insert_fields
        elif name == "factory_quotations":
            m.select.return_value.eq.return_value.execute.return_value.data = [{"status": "received"}]
            def mock_update(row):
                updated_statuses.append(row)
                r = MagicMock()
                r.eq.return_value.execute.return_value.data = [{}]
                return r
            m.update = mock_update
        return m

    monkeypatch.setattr(factory_quotation_service, "table", mock_table)

    result = factory_quotation_service.run_revision_extraction(
        staff,
        "rev-1",
        FactoryQuoteExtractionRequest(
            document_id="doc-1",
            parser_type="heuristic",
            raw_text_override="Tooling Price: $16,500 USD, 4 cavities, Steel: H13, Lead time: 30 days",
        ),
    )

    assert result["run"]["status"] == "completed"
    field_names = {f["field_name"] for f in inserted_fields}
    assert "mold_price" in field_names
    assert "steel" in field_names
    assert updated_statuses == [{"status": "parsed"}]


def test_confirm_supplier_alias_rejects_duplicate_key(monkeypatch):
    """Duplicate normalized alias key must fail with 409 Conflict."""
    admin = _admin_user()

    def mock_table(name):
        m = MagicMock()
        if name == "suppliers":
            m.select.return_value.eq.return_value.execute.return_value.data = [{"id": "supp-1"}]
        elif name == "factory_quote_supplier_aliases":
            m.select.return_value.eq.return_value.execute.return_value.data = [{"id": "existing-alias"}]
        return m

    monkeypatch.setattr(factory_quotation_service, "table", mock_table)

    payload = FactoryQuoteSupplierAliasCreate(supplier_id="supp-1", alias_name="Shenzhen QuickMold Co.")
    with pytest.raises(HTTPException) as exc_info:
        factory_quotation_service.confirm_supplier_alias(admin, payload)
    assert exc_info.value.status_code == 409


def test_add_quotation_revision_rejects_foreign_document_id(monkeypatch):
    """document_id linked to a revision must belong to the same quotation."""
    staff = _staff_user()

    def mock_table(name):
        m = MagicMock()
        if name == "factory_quotations":
            m.select.return_value.eq.return_value.execute.return_value.data = [{"id": "quote-1"}]
        elif name == "factory_quote_documents":
            m.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = []
        return m

    monkeypatch.setattr(factory_quotation_service, "table", mock_table)

    payload = FactoryQuoteRevisionCreate(document_id="doc-other-quote", currency="USD")
    with pytest.raises(HTTPException) as exc_info:
        factory_quotation_service.add_quotation_revision(staff, "quote-1", payload)
    assert exc_info.value.status_code == 400
