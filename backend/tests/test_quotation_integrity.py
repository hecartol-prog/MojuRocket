from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock
import pytest
from fastapi import HTTPException

from app.core.auth import CurrentUser
from app.services import workflow


def _make_staff_user(user_id: str = "staff-1", company_id: str = "comp-1") -> CurrentUser:
    return CurrentUser(
        id=user_id,
        email="operator@example.com",
        full_name="Moju Operator",
        role="muju_admin",
        company_id=company_id,
        company_name="Moju Operator",
    )


def test_ingest_quote_fails_closed_when_storage_fails(monkeypatch):
    """When quote file storage fails, ingest_quote must raise 502 and abort DB insert."""
    staff = _make_staff_user()
    project_id = "proj-123"
    supplier_id = "supp-456"

    # Mock get_project
    monkeypatch.setattr(
        workflow,
        "get_project",
        lambda pid, user: {"id": pid, "company_id": user.company_id},
    )

    # Mock extract_text_from_bytes
    monkeypatch.setattr(
        workflow,
        "extract_text_from_bytes",
        lambda fname, data, mime: "Mock extracted quote text",
    )

    # Mock get_supabase storage upload to raise an exception
    class FailingStorage:
        def from_(self, bucket):
            class Bucket:
                def upload(self, path, data, options):
                    raise RuntimeError("S3 bucket storage connection timed out")
            return Bucket()

    class FailingSupabase:
        storage = FailingStorage()

    monkeypatch.setattr("app.db.client.get_supabase", lambda: FailingSupabase())

    # Assert ingest_quote raises 502 Bad Gateway
    with pytest.raises(HTTPException) as exc_info:
        workflow.ingest_quote(
            user=staff,
            project_id=project_id,
            supplier_id=supplier_id,
            payload={"mime_type": "application/pdf"},
            filename="factory_quote.pdf",
            data=b"%PDF-1.4 mock data",
        )

    assert exc_info.value.status_code == 502
    assert "Failed to persist quotation document in storage" in exc_info.value.detail


def test_ingest_quote_sanitizes_filename_and_generates_unique_storage_path(monkeypatch):
    """Storage path must not use raw unescaped filename or allow traversal."""
    staff = _make_staff_user()
    project_id = "proj-123"
    supplier_id = "supp-456"

    uploaded_paths = []

    monkeypatch.setattr(
        workflow,
        "get_project",
        lambda pid, user: {"id": pid, "company_id": user.company_id},
    )
    monkeypatch.setattr(
        workflow,
        "extract_text_from_bytes",
        lambda fname, data, mime: "Mock extracted text",
    )

    class MockStorage:
        def from_(self, bucket):
            class Bucket:
                def upload(self, path, data, options):
                    uploaded_paths.append(path)
                    return {"path": path}
            return Bucket()

    class MockSupabase:
        storage = MockStorage()

    monkeypatch.setattr("app.db.client.get_supabase", lambda: MockSupabase())

    inserted_records = []
    class MockTable:
        def insert(self, record):
            class Exec:
                def execute(self):
                    record_with_id = {"id": "quote-999", **record}
                    inserted_records.append(record_with_id)
                    class Data:
                        data = [record_with_id]
                    return Data()
            return Exec()

    monkeypatch.setattr(workflow, "table", lambda t: MockTable())
    monkeypatch.setattr(workflow, "set_status", lambda pid, status: None)

    quote = workflow.ingest_quote(
        user=staff,
        project_id=project_id,
        supplier_id=supplier_id,
        payload={"mime_type": "application/pdf"},
        filename="../../../dangerous quote file name??.pdf",
        data=b"%PDF-1.4 safe data",
    )

    assert len(uploaded_paths) == 1
    storage_path = uploaded_paths[0]
    # Path traversal ../ must be stripped and non-alphanumeric chars replaced
    assert ".." not in storage_path
    assert "??" not in storage_path
    assert storage_path.startswith("comp-1/proj-123/")
    assert "dangerous_quote_file_name" in storage_path
    assert quote["storage_path"] == storage_path


def test_automated_normalization_does_not_mark_human_reviewed(monkeypatch):
    """Automated normalization must set reviewed=False and reviewed_by=None."""
    staff = _make_staff_user()
    project_id = "proj-123"
    quote_id = "quote-123"

    monkeypatch.setattr(
        workflow,
        "get_project",
        lambda pid, user: {"id": pid, "company_id": user.company_id},
    )

    fake_quote = {
        "id": quote_id,
        "supplier_id": "supp-1",
        "raw_text": "Tooling Price: $15,000 USD, 4 cavities, Steel: P20",
    }
    fake_spec = {"spec": {"part_name": "Housing", "cavity_count": 4}}

    class MockQuery:
        def select(self, *args):
            return self
        def eq(self, *args):
            return self
        def is_(self, *args):
            return self
        def single(self):
            return self
        def execute(self):
            class Res:
                data = fake_quote if "raw_text" in str(fake_quote) else fake_spec
            return Res()

    def mock_table(name):
        if name == "supplier_quotes":
            m = MagicMock()
            m.select.return_value.eq.return_value.single.return_value.execute.return_value.data = fake_quote
            return m
        elif name == "rfq_specifications":
            m = MagicMock()
            m.select.return_value.eq.return_value.single.return_value.execute.return_value.data = fake_spec
            return m
        elif name == "normalized_quotes":
            m = MagicMock()
            # query existing -> none
            m.select.return_value.eq.return_value.is_.return_value.execute.return_value.data = []
            def mock_insert(row):
                m_exec = MagicMock()
                saved_row = {"id": "norm-1", **row}
                m_exec.execute.return_value.data = [saved_row]
                return m_exec
            m.insert = mock_insert
            return m
        return MagicMock()

    monkeypatch.setattr(workflow, "table", mock_table)
    monkeypatch.setattr(workflow, "list_active_scenarios", lambda pid: [])
    monkeypatch.setattr(workflow, "latest_costs_by_scenario", lambda pid: {})
    monkeypatch.setattr(workflow, "set_status", lambda pid, status: None)

    # Run automated normalization (manual=None)
    result = workflow.normalize_quote(
        user=staff,
        project_id=project_id,
        quote_id=quote_id,
        manual=None,
    )

    assert result["reviewed"] is False
    assert result["reviewed_by"] is None
    assert result["normalization_model"] in {"mock", "text_heuristics"}


def test_manual_normalization_marks_human_reviewed(monkeypatch):
    """Manual operator normalization must set reviewed=True and reviewed_by=user.id."""
    staff = _make_staff_user()
    project_id = "proj-123"
    quote_id = "quote-123"

    monkeypatch.setattr(
        workflow,
        "get_project",
        lambda pid, user: {"id": pid, "company_id": user.company_id},
    )

    fake_quote = {
        "id": quote_id,
        "supplier_id": "supp-1",
        "raw_text": "Tooling Price: $15,000 USD",
    }
    fake_spec = {"spec": {"part_name": "Housing", "cavity_count": 4}}

    def mock_table(name):
        if name == "supplier_quotes":
            m = MagicMock()
            m.select.return_value.eq.return_value.single.return_value.execute.return_value.data = fake_quote
            return m
        elif name == "rfq_specifications":
            m = MagicMock()
            m.select.return_value.eq.return_value.single.return_value.execute.return_value.data = fake_spec
            return m
        elif name == "normalized_quotes":
            m = MagicMock()
            m.select.return_value.eq.return_value.is_.return_value.execute.return_value.data = []
            def mock_insert(row):
                m_exec = MagicMock()
                saved_row = {"id": "norm-1", **row}
                m_exec.execute.return_value.data = [saved_row]
                return m_exec
            m.insert = mock_insert
            return m
        return MagicMock()

    monkeypatch.setattr(workflow, "table", mock_table)
    monkeypatch.setattr(workflow, "list_active_scenarios", lambda pid: [])
    monkeypatch.setattr(workflow, "latest_costs_by_scenario", lambda pid: {})
    monkeypatch.setattr(workflow, "set_status", lambda pid, status: None)
    monkeypatch.setattr(workflow, "insert_audit", lambda **kwargs: None)

    # Run manual operator normalization
    result = workflow.normalize_quote(
        user=staff,
        project_id=project_id,
        quote_id=quote_id,
        manual={"mold_price": 14500, "currency": "USD", "lead_time_days": 35},
    )

    assert result["reviewed"] is True
    assert result["reviewed_by"] == staff.id
    assert result["normalization_model"] == "manual"

