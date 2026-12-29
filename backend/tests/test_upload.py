from io import BytesIO
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.auth import CurrentUser, get_current_user
from app.core.errors import APIError
from app.db.schema_compat import is_missing_relation, is_unknown_column
from app.i18n.catalog import translate
from app.main import app
from app.services import workflow
from app.services.documents.extract import ingest_file
from app.services.uploads import (
    MAX_UPLOAD_BYTES,
    UploadValidationError,
    storage_content_type,
    storage_object_key,
    validate_upload,
)

STEP_ASCII = b"ISO-10303-21;\nHEADER;\nFILE_NAME('Contenedor redondo CHICO.step','',(''),(''),'','','');\nENDSEC;\nDATA;\nENDSEC;\nEND-ISO-10303-21;\n"
SPACED_NAME = "Contenedor redondo CHICO.step"


def _png() -> bytes:
    from PIL import Image

    buf = BytesIO()
    Image.new("RGB", (8, 8), color=(12, 24, 36)).save(buf, format="PNG")
    return buf.getvalue()


def _pdf() -> bytes:
    import fitz

    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "ABS housing")
    data = doc.tobytes()
    doc.close()
    return data


def _xlsx() -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    wb.active.append(["Steel", "P20"])
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_step_and_stp_are_cad_even_with_unfamiliar_mime():
    for name, mime in [
        (SPACED_NAME, ""),
        ("part.STEP", None),
        ("tool.stp", "application/octet-stream"),
        ("Tool.STP", "text/plain"),
        ("caja.step", "application/x-step"),
    ]:
        extracted = ingest_file(name, STEP_ASCII, mime)
        assert extracted.file_kind == "cad", (name, mime)
        assert extracted.status == "cad_pending"
        assert extracted.cad_status == "not_supported"


def test_pdf_png_and_excel_still_ingest():
    assert ingest_file("drawing.pdf", _pdf(), "application/pdf").file_kind == "pdf"
    assert ingest_file("photo.PNG", _png(), "image/png").file_kind == "image"
    assert ingest_file("bom.xlsx", _xlsx(), None).file_kind == "excel"


def test_validate_upload_accepts_product_types_and_spaced_step():
    for name in [SPACED_NAME, "model.STP", "scan.PDF", "pic.jpg", "notes.txt"]:
        payload = b"ISO-10303-21;" if name.lower().endswith((".step", ".stp")) else b"ok"
        assert validate_upload(name, payload, "en") == name
    assert validate_upload("model.p21", b"ISO-10303-21;", "en") == "model.p21"
    assert validate_upload("pieza.txt", b"ISO-10303-21; HEADER;", "en") == "pieza.step"
    assert validate_upload("notes.txt", b"just notes", "en") == "notes.txt"


def test_validate_upload_rejects_unsupported_and_oversize():
    with pytest.raises(UploadValidationError) as unsupported:
        validate_upload("malware.exe", b"MZ", "en")
    assert unsupported.value.error_code == "FILE_TYPE_NOT_ALLOWED"
    with pytest.raises(UploadValidationError) as huge:
        validate_upload(SPACED_NAME, b"x" * (MAX_UPLOAD_BYTES + 1), "en")
    assert huge.value.error_code == "FILE_TOO_LARGE"
    assert "50" in huge.value.safe_message


def test_storage_key_sanitizes_spaces_and_preserves_original_name():
    key, original = storage_object_key("company-1", "project-9", SPACED_NAME)
    assert original == SPACED_NAME
    assert " " not in key
    assert key.startswith("company-1/project-9/")
    assert key.endswith(".step")
    assert SPACED_NAME not in key
    assert storage_content_type(SPACED_NAME, "") == "application/octet-stream"
    assert storage_content_type(SPACED_NAME, "text/plain") == "application/octet-stream"


def test_schema_compat_detects_missing_original_file_name():
    class Fake(Exception):
        code = "PGRST204"
        message = "Could not find the 'original_file_name' column of 'rfq_files' in the schema cache"

    exc = Fake("Could not find the 'original_file_name' column of 'rfq_files' in the schema cache")
    assert is_unknown_column(exc, ("original_file_name", "source_preserved"))
    assert is_missing_relation(SimpleNamespace(code="PGRST205", args=("Could not find the table 'public.quotation_scenarios' in the schema cache",)), "quotation_scenarios")


def test_insert_rfq_file_retries_without_localization_columns(monkeypatch):
    calls: list[dict] = []

    class FakeError(Exception):
        code = "PGRST204"

        def __init__(self):
            super().__init__("Could not find the 'original_file_name' column of 'rfq_files' in the schema cache")

    class Execute:
        def __init__(self, payload):
            self.payload = payload

        def execute(self):
            calls.append(self.payload)
            if "original_file_name" in self.payload:
                raise FakeError()
            return SimpleNamespace(data=[{**self.payload, "id": "file-1"}])

    class Chain:
        def insert(self, payload):
            return Execute(payload)

    monkeypatch.setattr(workflow, "table", lambda name: Chain())
    row = workflow._insert_rfq_file(
        {
            "file_name": SPACED_NAME,
            "original_file_name": SPACED_NAME,
            "source_preserved": True,
            "original_language": None,
            "storage_path": "c/p/abc.step",
        }
    )
    assert row["id"] == "file-1"
    assert len(calls) == 2
    assert "original_file_name" not in calls[1]
    assert calls[1]["file_name"] == SPACED_NAME


def test_replace_quotation_scenarios_skips_missing_table(monkeypatch):
    class FakeError(Exception):
        code = "PGRST205"

        def __init__(self):
            super().__init__("Could not find the table 'public.quotation_scenarios' in the schema cache")

    class Chain:
        def update(self, payload):
            raise FakeError()

        def eq(self, *args, **kwargs):
            return self

    monkeypatch.setattr(workflow, "table", lambda name: Chain())
    assert workflow.replace_quotation_scenarios("p1", "c1", []) == []


def _client_with_user() -> TestClient:
    user = CurrentUser(
        id="user-1",
        email="buyer@example.com",
        full_name="Buyer",
        role="buyer",
        company_id="company-1",
        company_name="Buyer Co",
    )
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def test_upload_route_requires_auth_and_preserves_step_filename():
    bare = TestClient(app)
    response = bare.post(
        "/api/v1/projects/project-1/files",
        files={"file": (SPACED_NAME, STEP_ASCII, "application/octet-stream")},
    )
    assert response.status_code == 401
    assert "token" in response.json()["message"].lower() or response.json()["error_code"]

    stored: dict = {}

    def fake_upload(path, data, options=None):
        stored["path"] = path
        stored["options"] = options
        stored["size"] = len(data)

    storage = SimpleNamespace(upload=fake_upload)
    client = _client_with_user()
    try:
        with (
            patch("app.services.workflow.get_project", return_value={"id": "project-1", "company_id": "company-1"}),
            patch("app.services.workflow.add_file", return_value={"id": "file-1", "file_name": SPACED_NAME, "storage_path": "x"}) as add_file,
            patch("app.db.client.get_supabase", return_value=SimpleNamespace(storage=SimpleNamespace(from_=lambda name: storage))),
        ):
            ok = client.post(
                "/api/v1/projects/project-1/files",
                files={"file": (SPACED_NAME, STEP_ASCII, "text/plain")},
                headers={"Authorization": "Bearer test-token", "X-Muju-Locale": "en"},
            )
        assert ok.status_code == 200, ok.text
        assert stored["size"] == len(STEP_ASCII)
        assert " " not in stored["path"]
        assert stored["path"].endswith(".step")
        assert stored["options"]["content-type"] == "application/octet-stream"
        assert add_file.call_args.args[2] == SPACED_NAME
    finally:
        app.dependency_overrides.clear()


def test_upload_route_rejects_exe_and_does_not_fake_success():
    client = _client_with_user()
    try:
        with patch("app.services.workflow.get_project", return_value={"id": "project-1", "company_id": "company-1"}):
            response = client.post(
                "/api/v1/projects/project-1/files",
                files={"file": ("payload.exe", b"MZ", "application/octet-stream")},
                headers={"Authorization": "Bearer test-token"},
            )
        assert response.status_code == 415
        body = response.json()
        assert body["error_code"] == "FILE_TYPE_NOT_ALLOWED"
        assert "exe" in body["message"].lower() or "allowed" in body["message"].lower()
    finally:
        app.dependency_overrides.clear()


def test_upload_storage_failure_is_not_recorded_as_success():
    client = _client_with_user()

    def boom(*args, **kwargs):
        raise RuntimeError("new row violates row-level security policy")

    storage = SimpleNamespace(upload=boom)
    try:
        with (
            patch("app.services.workflow.get_project", return_value={"id": "project-1", "company_id": "company-1"}),
            patch("app.services.workflow.add_file") as add_file,
            patch("app.db.client.get_supabase", return_value=SimpleNamespace(storage=SimpleNamespace(from_=lambda name: storage))),
        ):
            response = client.post(
                "/api/v1/projects/project-1/files",
                files={"file": (SPACED_NAME, STEP_ASCII, "application/octet-stream")},
                headers={"Authorization": "Bearer test-token"},
            )
        assert add_file.call_count == 0
        assert response.status_code in {403, 502}
        body = response.json()
        assert body["error_code"] in {"STORAGE_PERMISSION_DENIED", "STORAGE_UNAVAILABLE"}
        assert body["details"].get("reference_id")
        assert "row-level" not in body["message"].lower()
        assert "supabase" not in body["message"].lower()
    finally:
        app.dependency_overrides.clear()


def test_unknown_upload_message_exists_in_catalog():
    assert "Upload failed" in translate("errors.upload.unknown", "en")
    assert "{limit_mb}" in translate("errors.upload.tooLarge", "en")
    with pytest.raises(APIError):
        raise UploadValidationError(415, "FILE_TYPE_NOT_ALLOWED", "nope")
