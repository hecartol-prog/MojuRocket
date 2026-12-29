"""Structured analysis failure records, stage logging, and customer-safe messages."""

from __future__ import annotations

import re
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from app.core.errors import APIError
from app.core.logging import logger
from app.i18n.catalog import translate
from app.models.quotation_scenarios import ScenarioValidationError, TooManyScenariosError
from app.services.ai.errors import AITaskError, classify_ai_exception

MAX_ANALYSIS_ATTEMPTS = 5
RETRYABLE_STATUSES = frozenset({"draft", "uploaded", "extracting", "analysis_failed"})
MOCK_RETRYABLE_STATUSES = frozenset({"pending_review"})

STAGE_PROJECT_LOAD = "project_load"
STAGE_DOCUMENT_LOAD = "document_load"
STAGE_DOCUMENT_EXTRACTION = "document_extraction"
STAGE_DRAWING_ANALYSIS = "drawing_analysis"
STAGE_RFQ_CLASSIFICATION = "rfq_classification"
STAGE_SPEC_EXTRACTION = "spec_extraction"
STAGE_MISSING_INFORMATION = "missing_information"
STAGE_COMPLEXITY_ANALYSIS = "complexity_analysis"
STAGE_COST_DRIVER_ANALYSIS = "cost_driver_analysis"
STAGE_SPEC_PERSISTENCE = "spec_persistence"
STAGE_ANALYSIS_PERSISTENCE = "analysis_persistence"
STAGE_SCENARIO_PERSISTENCE = "scenario_persistence"

_SECRET = re.compile(r"(Bearer\s+|sk-|or-)[A-Za-z0-9._-]+", re.IGNORECASE)


class AnalysisStageError(Exception):
    def __init__(self, stage: str, cause: BaseException, *, file_id: str | None = None, file_name: str | None = None):
        self.stage = stage
        self.cause = cause
        self.file_id = file_id
        self.file_name = file_name
        super().__init__(f"{stage}: {cause}")


def redact_internal(text: str) -> str:
    cleaned = _SECRET.sub("[redacted]", text or "")
    cleaned = re.sub(r"https?://\S+", "[url]", cleaned)
    return cleaned[:2000]


def can_retry_analysis(project: dict[str, Any], analysis: dict[str, Any] | None = None) -> bool:
    """Allow an explicit retry. GET/polling never calls this. Mock production rows may be re-run."""
    status = project.get("status")
    if status in RETRYABLE_STATUSES:
        return True
    if status in MOCK_RETRYABLE_STATUSES and bool((analysis or {}).get("used_mock")):
        return True
    return False


def customer_error_key(code: str) -> str:
    mapping = {
        "AI_PROVIDER_TIMEOUT": "errors.analyze.unavailable",
        "AI_PROVIDER_AUTH_FAILED": "errors.analyze.unavailable",
        "AI_PROVIDER_RATE_LIMITED": "errors.analyze.unavailable",
        "AI_PROVIDER_INVALID_RESPONSE": "errors.analyze.unavailable",
        "AI_PROVIDER_UNAVAILABLE": "errors.analyze.unavailable",
        "AI_PROVIDER_NOT_CONFIGURED": "errors.analyze.unavailable",
        "ai_timeout": "errors.analyze.unavailable",
        "ai_http_error": "errors.analyze.unavailable",
        "ai_provider_unavailable": "errors.analyze.unavailable",
        "ai_invalid_json": "errors.analyze.unavailable",
        "ai_schema_validation": "errors.analyze.unavailable",
        "ai_empty_response": "errors.analyze.unavailable",
        "ai_both_models_failed": "errors.analyze.unavailable",
        "ai_not_configured": "errors.analyze.unavailable",
        "ai_auth_failed": "errors.analyze.unavailable",
        "ai_rate_limited": "errors.analyze.unavailable",
        "document_extraction": "errors.analyze.documents",
        "insufficient_input": "errors.analyze.insufficient",
        "scenario_too_many": "errors.scenarios.tooMany",
        "scenario_invalid": "errors.scenarios.invalid",
        "validation_error": "errors.analyze.validation",
        "retry_limit": "errors.analyze.retryLimit",
    }
    return mapping.get(code, "errors.analyze.generic")


def classify_analysis_exception(exc: BaseException) -> dict[str, Any]:
    stage = getattr(exc, "stage", None)
    cause = getattr(exc, "cause", exc) if isinstance(exc, AnalysisStageError) else exc
    file_id = getattr(exc, "file_id", None)
    file_name = getattr(exc, "file_name", None)

    if isinstance(cause, TooManyScenariosError):
        return {
            "code": "scenario_too_many",
            "stage": stage or STAGE_SCENARIO_PERSISTENCE,
            "params": {"count": cause.count, "maximum": cause.maximum},
        }
    if isinstance(cause, ScenarioValidationError):
        return {
            "code": getattr(cause, "code", None) or "scenario_invalid",
            "stage": stage or STAGE_SCENARIO_PERSISTENCE,
            "params": getattr(cause, "params", None) or {},
        }
    if isinstance(cause, AITaskError):
        return {
            "code": cause.public_code,
            "stage": stage or _stage_for_ai_task(cause.task),
            "model": cause.model,
            "params": {},
            "ai": cause.as_dict(),
        }
    classified = classify_ai_exception(cause)
    if classified.kind != "provider_unavailable" or "openrouter" in str(cause).lower():
        return classify_analysis_exception(classified)

    message = str(cause).lower()
    if "insufficient" in message:
        code = "insufficient_input"
        stage = stage or STAGE_DOCUMENT_LOAD
    elif "extract" in message or "pdf" in message:
        code = "document_extraction"
        stage = stage or STAGE_DOCUMENT_EXTRACTION
    else:
        code = "analysis_failed"
        stage = stage or "unknown"
    return {"code": code, "stage": stage, "params": {}, "file_id": file_id, "file_name": file_name}


def _stage_for_ai_task(task: str | None) -> str:
    return {
        "rfq_classification": STAGE_RFQ_CLASSIFICATION,
        "spec_extraction": STAGE_SPEC_EXTRACTION,
        "drawing_interpretation": STAGE_DRAWING_ANALYSIS,
        "missing_information": STAGE_MISSING_INFORMATION,
        "complexity_analysis": STAGE_COMPLEXITY_ANALYSIS,
        "cost_driver_identification": STAGE_COST_DRIVER_ANALYSIS,
    }.get(task or "", "unknown")


def customer_message(code: str, locale: str | None, params: dict[str, Any] | None = None) -> str:
    return translate(customer_error_key(code), locale, **(params or {}))


def build_failure_record(
    exc: BaseException,
    *,
    locale: str | None,
    model: str | None = None,
    attempt: int = 1,
) -> dict[str, Any]:
    classified = classify_analysis_exception(exc)
    cause = getattr(exc, "cause", exc)
    internal = redact_internal(f"{type(cause).__name__}: {cause}")
    params = classified.get("params") or {}
    return {
        "code": classified["code"],
        "stage": classified.get("stage") or "unknown",
        "message_internal": internal,
        "message_customer": customer_message(classified["code"], locale, params),
        "message_customer_key": customer_error_key(classified["code"]),
        "at": datetime.now(timezone.utc).isoformat(),
        "model": classified.get("model") or model,
        "file_id": classified.get("file_id") or getattr(exc, "file_id", None),
        "file_name": classified.get("file_name") or getattr(exc, "file_name", None),
        "attempt": attempt,
        "ai": classified.get("ai"),
        "params": params,
    }


def public_analysis_error(record: dict[str, Any] | None, *, staff: bool) -> dict[str, Any] | None:
    if not record:
        return None
    public = {
        "code": record.get("code"),
        "stage": record.get("stage"),
        "message_customer": record.get("message_customer"),
        "message_customer_key": record.get("message_customer_key"),
        "at": record.get("at"),
        "attempt": record.get("attempt"),
        "file_name": record.get("file_name"),
        "params": record.get("params") or {},
    }
    if staff:
        public["message_internal"] = record.get("message_internal")
        public["model"] = record.get("model")
        public["file_id"] = record.get("file_id")
        public["ai"] = record.get("ai")
    return public


def scenario_api_error(exc: ScenarioValidationError, locale: str | None) -> APIError:
    if isinstance(exc, TooManyScenariosError):
        params = {"count": exc.count, "maximum": exc.maximum}
        return APIError(
            400,
            "scenario_too_many",
            translate("errors.scenarios.tooMany", locale, **params),
            params,
        )
    code = getattr(exc, "code", None) or "scenario_invalid"
    params = getattr(exc, "params", None) or {}
    key = {
        "scenario_cavity": "errors.scenarios.cavity",
        "scenario_life": "errors.scenarios.life",
        "scenario_drops": "errors.scenarios.drops",
        "scenario_steel_other": "errors.scenarios.steelOther",
        "scenario_empty": "errors.scenarios.empty",
        "scenario_duplicate": "errors.scenarios.duplicate",
        "scenario_fields": "errors.scenarios.fields",
    }.get(code, "errors.scenarios.invalid")
    return APIError(400, code, translate(key, locale, **params), params)


def has_usable_analysis_input(
    files: list[dict[str, Any]],
    extra_text: str,
    buyer_spec: dict[str, Any] | None,
) -> bool:
    if (extra_text or "").strip():
        return True
    if buyer_spec:
        useful = {
            key: value
            for key, value in buyer_spec.items()
            if value not in (None, "", [], {}, False)
        }
        if useful:
            return True
    for row in files:
        text = (row.get("extracted_text") or "").strip()
        status = row.get("extraction_status") or "ok"
        cad = row.get("cad_status")
        meta = row.get("extraction_metadata") or {}
        if status == "cad_pending" or cad in {"not_supported", "cad_pending"}:
            continue
        if status == "failed":
            continue
        if status == "unsupported" and not text:
            continue
        if text and "geometry was not extracted" not in text.lower() and "full cad intelligence is not supported" not in text.lower():
            return True
        if meta.get("vision_pages") or meta.get("has_drawing_pages"):
            return True
        if (row.get("file_name") or "").lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff")):
            return True
    return False


@contextmanager
def log_stage(
    project_id: str,
    stage: str,
    *,
    company_id: str | None = None,
    user_id: str | None = None,
    model: str | None = None,
) -> Iterator[None]:
    started = time.monotonic()
    logger.info(
        "analysis_stage_start project_id=%s company_id=%s user_id=%s stage=%s model=%s",
        project_id,
        company_id,
        user_id,
        stage,
        model,
    )
    try:
        yield
    except Exception as exc:  # noqa: BLE001
        duration_ms = int((time.monotonic() - started) * 1000)
        logger.exception(
            "analysis_stage_failed project_id=%s company_id=%s user_id=%s stage=%s model=%s duration_ms=%s error=%s",
            project_id,
            company_id,
            user_id,
            stage,
            model,
            duration_ms,
            redact_internal(f"{type(exc).__name__}: {exc}"),
        )
        if isinstance(exc, (AnalysisStageError, AITaskError, ScenarioValidationError, APIError)):
            raise
        raise AnalysisStageError(stage, exc) from exc
    duration_ms = int((time.monotonic() - started) * 1000)
    logger.info(
        "analysis_stage_ok project_id=%s company_id=%s user_id=%s stage=%s model=%s duration_ms=%s success=true",
        project_id,
        company_id,
        user_id,
        stage,
        model,
        duration_ms,
    )
