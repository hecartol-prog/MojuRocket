from types import SimpleNamespace

import httpx
import pytest

from app.core.config import get_settings
from app.core.errors import APIError, error_payload
from app.i18n.catalog import flatten_catalog, translate
from app.i18n.locales import SUPPORTED_LOCALE_CODES
from app.i18n.status import customer_status_for
from app.models.quotation_scenarios import (
    MAX_SCENARIOS,
    ScenarioValidationError,
    TooManyScenariosError,
    cartesian_combinations,
    validate_scenario_drafts,
)
from app.services.ai.ai_client import AIClient
from app.services.ai.errors import AITaskError, classify_ai_exception
from app.services.ai.retry_handler import with_retry
from app.services.ai.structured_output import RFQClassification, parse_json_object, validate_structured
from app.services.ai.task_router import run_task
from app.services.analysis_diagnostics import (
    AnalysisStageError,
    build_failure_record,
    has_usable_analysis_input,
    public_analysis_error,
    scenario_api_error,
)
from app.services.documents.extract import ingest_file
from app.services import workflow


def test_customer_status_distinguishes_analysis_failed():
    assert customer_status_for("analysis_failed") == "analysis_failed"
    assert customer_status_for("draft") == "submitted"
    assert customer_status_for("extracting") == "under_review"


def test_project_creation_error_envelope():
    err = APIError(502, "project_create_failed", "Could not create the project. Please try again.")
    payload = error_payload(err)
    assert payload["error_code"] == "project_create_failed"
    assert "create" in payload["message"].lower()
    assert "Traceback" not in payload["message"]


def test_upload_error_includes_filename_not_storage_url():
    err = APIError(
        502,
        "upload_failed",
        translate("errors.upload.failed", "en", filename="drawing.step"),
        {"filename": "drawing.step"},
    )
    assert err.details["filename"] == "drawing.step"
    assert "drawing.step" in err.safe_message
    assert "supabase" not in err.safe_message.lower()


def test_unsupported_file_status():
    extracted = ingest_file("blob.bin", b"\x00\x01\x02\x03", "application/octet-stream")
    assert extracted.status in {"unsupported", "failed", "ok"}


def test_failed_pdf_extraction_is_failed_not_ok():
    extracted = ingest_file("broken.pdf", b"this is not a pdf", "application/pdf")
    assert extracted.status == "failed"
    assert extracted.error


def test_step_upload_is_cad_pending_not_rejected():
    cad = ingest_file("tool.step", b"ISO-10303-21; HEADER; ENDSEC;", "application/step")
    assert cad.file_kind == "cad"
    assert cad.status == "cad_pending"
    assert cad.cad_status == "not_supported"
    assert "not extracted" in cad.text.lower() or "not invented" in cad.text.lower()


def test_step_alone_without_rfq_is_not_usable():
    files = [
        {
            "extracted_text": "CAD file received (tool.step, 12 bytes). Full CAD intelligence is not supported in V1. Geometry values were not extracted.",
            "extraction_status": "cad_pending",
            "cad_status": "not_supported",
            "file_name": "tool.step",
        }
    ]
    assert has_usable_analysis_input(files, "", None) is False
    assert has_usable_analysis_input(files, "", {"cavity_count": 4, "mold_steel": "P20"}) is True


def test_failed_pdf_can_continue_with_structured_rfq():
    files = [{"extracted_text": "", "extraction_status": "failed", "file_name": "scan.pdf"}]
    assert has_usable_analysis_input(files, "", {"part_name": "Cover", "plastic_material": "ABS"}) is True
    assert has_usable_analysis_input(files, "", None) is False


def test_analyze_start_error_is_not_generic_analysis_failed():
    err = APIError(502, "analyze_start_failed", translate("errors.analyze.startFailed", "en"))
    assert "start" in err.safe_message.lower() or "iniciar" in err.safe_message.lower() or "démarrer" in err.safe_message.lower()
    assert "Analysis failed. Try again." not in err.safe_message


def test_background_exception_sets_analysis_failed_not_draft(monkeypatch):
    updates: list[dict] = []

    class Chain:
        def update(self, payload):
            updates.append(payload)
            return self

        def eq(self, *args, **kwargs):
            return self

        def execute(self):
            return SimpleNamespace(data=[])

        def insert(self, payload):
            return self

        def select(self, *args, **kwargs):
            return self

        def single(self):
            return self

    monkeypatch.setattr(workflow, "table", lambda name: Chain())
    monkeypatch.setattr(
        workflow,
        "get_project",
        lambda project_id, user: {"id": project_id, "company_id": "c1", "analysis_attempt": 1, "status": "extracting"},
    )
    monkeypatch.setattr(workflow, "insert_audit", lambda **kwargs: None)
    monkeypatch.setattr(workflow, "analyze_project", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("boom")))

    user = SimpleNamespace(id="u1", company_id="c1", is_staff=False, preferred_language="en")
    workflow.analyze_project_safe(user, "p1", "notes")
    statuses = [row.get("status") for row in updates if "status" in row]
    assert "analysis_failed" in statuses
    assert "draft" not in statuses
    error_row = next(row for row in updates if row.get("analysis_error"))
    assert error_row["analysis_error"]["code"]
    assert "boom" in error_row["analysis_error"]["message_internal"]
    assert "Traceback" not in error_row["analysis_error"]["message_customer"]


def test_ai_timeout_is_classified():
    err = classify_ai_exception(TimeoutError("OpenRouter timeout"), task="spec_extraction", model="openai/gpt-4o-mini")
    assert err.kind == "timeout"
    record = build_failure_record(err, locale="en", attempt=1)
    assert record["code"] == "AI_PROVIDER_TIMEOUT"
    assert "OpenRouter" not in record["message_customer"]
    assert "temporarily unavailable" in record["message_customer"]


def test_ai_http_error_is_classified():
    request = httpx.Request("POST", "https://example.invalid/chat/completions")
    response = httpx.Response(429, request=request)
    exc = httpx.HTTPStatusError("Too Many Requests", request=request, response=response)
    err = classify_ai_exception(exc, task="spec_extraction")
    assert err.kind == "rate_limited"
    assert err.http_status == 429
    assert err.public_code == "AI_PROVIDER_RATE_LIMITED"


def test_invalid_ai_json_and_schema():
    with pytest.raises(ValueError, match="Malformed JSON"):
        parse_json_object("not json at all")
    with pytest.raises(ValueError, match="Empty"):
        parse_json_object("   ")
    with pytest.raises(ValueError, match="Structured output failed validation"):
        validate_structured(RFQClassification, ["not", "an", "object"])


def test_missing_openrouter_uses_mock_and_flags_review():
    result = run_task("rfq_classification", "ABS housing mold")
    assert result.used_mock is True
    assert result.needs_human_review is True
    assert result.model == "mock"


def test_ai_provider_failure_does_not_silently_mock(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    get_settings.cache_clear()
    monkeypatch.setattr(AIClient, "enabled", True, raising=False)

    def boom(self, **kwargs):
        raise TimeoutError("OpenRouter timeout")

    monkeypatch.setattr(AIClient, "complete_json", boom)
    try:
        with pytest.raises(AITaskError) as caught:
            run_task("rfq_classification", "ABS housing mold")
        assert caught.value.kind in {"timeout", "both_models_failed"}
    finally:
        get_settings.cache_clear()


def test_timeout_is_not_retried():
    calls = {"n": 0}

    def boom():
        calls["n"] += 1
        raise TimeoutError("OpenRouter timeout")

    with pytest.raises(TimeoutError):
        with_retry(boom, attempts=3)
    assert calls["n"] == 1


def test_scenario_validation_is_not_generic_analysis_failed():
    with pytest.raises(TooManyScenariosError) as too_many:
        validate_scenario_drafts([{"overrides": {"cavity_count": i}} for i in range(1, 16)])
    assert too_many.value.count == 15
    assert too_many.value.maximum == MAX_SCENARIOS
    api_err = scenario_api_error(too_many.value, "en")
    assert api_err.error_code == "scenario_too_many"
    assert "12" in api_err.safe_message
    assert "16" in api_err.safe_message or "15" in api_err.safe_message
    assert "Analysis failed" not in api_err.safe_message


def test_valid_multi_option_four_eight_hot_cold_p20_s136():
    combos = cartesian_combinations(
        {
            "cavity_count": [4, 8],
            "runner_system": ["hot", "cold"],
            "steel_preference": ["p20", "s136"],
        }
    )
    assert len(combos) == 8
    drafts = validate_scenario_drafts([{"overrides": row} for row in combos])
    steels = {row["overrides"]["mold_steel"] for row in drafts}
    runners = {row["overrides"]["runner_system"] for row in drafts}
    cavities = {row["overrides"]["cavity_count"] for row in drafts}
    assert steels == {"P20", "S136"}
    assert runners == {"hot", "cold"}
    assert cavities == {4, 8}


def test_retry_reuses_intake_and_does_not_reset_to_draft(monkeypatch):
    store = {
        "status": "analysis_failed",
        "analysis_attempt": 1,
        "analysis_intake": {"notes": "ABS cover", "buyer_spec": {"cavity_count": 4}, "buyer_confirmed": True},
        "company_id": "c1",
        "id": "p1",
    }
    updates: list[dict] = []

    class Chain:
        def update(self, payload):
            updates.append(payload)
            store.update({k: v for k, v in payload.items() if k != "analysis_error" or v is not None})
            if payload.get("status") == "analysis_failed":
                store["status"] = "analysis_failed"
            return self

        def eq(self, *args, **kwargs):
            return self

        def execute(self):
            return SimpleNamespace(data=[])

        def insert(self, payload):
            return self

        def select(self, *args, **kwargs):
            return self

        def single(self):
            return self

    monkeypatch.setattr(workflow, "table", lambda name: Chain())
    monkeypatch.setattr(workflow, "get_project", lambda project_id, user: dict(store))
    monkeypatch.setattr(workflow, "insert_audit", lambda **kwargs: None)
    monkeypatch.setattr(workflow, "analyze_project", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("again")))
    user = SimpleNamespace(id="u1", company_id="c1", is_staff=False, preferred_language="en")
    workflow.persist_analysis_intake("p1", notes="ABS cover", buyer_spec={"cavity_count": 4}, buyer_confirmed=True, locale="en", attempt=2)
    workflow.analyze_project_safe(user, "p1")
    assert store["analysis_intake"]["buyer_spec"]["cavity_count"] == 4
    assert any(row.get("status") == "analysis_failed" for row in updates)
    assert all(row.get("status") != "draft" for row in updates)


def test_public_error_hides_internal_from_buyers():
    record = build_failure_record(RuntimeError("OpenRouter returned HTTP 429 during spec_extraction"), locale="en")
    buyer = public_analysis_error(record, staff=False)
    staff = public_analysis_error(record, staff=True)
    assert buyer is not None and "message_internal" not in buyer
    assert staff is not None and "OpenRouter" in (staff.get("message_internal") or "")
    assert "429" not in (buyer.get("message_customer") or "")


def test_localized_failure_messages_exist_in_all_languages():
    keys = [
        "errors.analyze.generic",
        "errors.analyze.ai",
        "errors.analyze.timeout",
        "errors.analyze.unavailable",
        "errors.project.createFailed",
        "errors.upload.failed",
        "errors.upload.unknown",
        "errors.upload.tooLarge",
        "errors.upload.typeNotAllowed",
        "errors.scenarios.tooMany",
        "errors.scenarios.steelOther",
    ]
    for locale in SUPPORTED_LOCALE_CODES:
        catalog = flatten_catalog(locale)
        for key in keys:
            assert catalog.get(key), (locale, key)
            assert "Analysis failed. Try again." not in catalog[key]


def test_frontend_failure_keys_exist():
    from pathlib import Path
    import json

    root = Path(__file__).resolve().parents[2] / "frontend" / "messages"
    keys = [
        ("wizard", "createFailed"),
        ("wizard", "uploadFailed"),
        ("wizard", "uploadFailedUnknown"),
        ("wizard", "fileTooLarge"),
        ("wizard", "fileTypeNotAllowed"),
        ("wizard", "analyzeStartFailed"),
        ("wizard", "submitFailed"),
        ("wizard", "submitSuccessTitle"),
        ("specification", "approveFailed"),
        ("common", "signInAgain"),
        ("rfq", "analysisFailedTitle"),
        ("rfq", "tryAnalysisAgain"),
        ("status", "analysis_failed"),
        ("service", "analysis_failed"),
    ]
    for code in SUPPORTED_LOCALE_CODES:
        data = json.loads((root / f"{code}.json").read_text(encoding="utf-8"))
        for section, key in keys:
            assert data[section][key], (code, section, key)


def test_retry_limit_constant():
    from app.services.analysis_diagnostics import MAX_ANALYSIS_ATTEMPTS

    assert MAX_ANALYSIS_ATTEMPTS == 5


def test_analysis_stage_error_preserves_cause():
    wrapped = AnalysisStageError("spec_extraction", AITaskError("timeout", task="spec_extraction", internal="deadline"))
    record = build_failure_record(wrapped, locale="es")
    assert record["stage"] == "spec_extraction"
    assert record["code"] == "AI_PROVIDER_TIMEOUT"
    assert record["message_customer"]
    assert "deadline" in record["message_internal"]
