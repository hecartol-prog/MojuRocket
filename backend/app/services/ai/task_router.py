import time
from typing import Any

from pydantic import BaseModel

from app.core.config import get_settings
from app.core.logging import logger
from app.models.specs import InjectionMoldSpecification
from app.services.ai.ai_client import AIClient, mock_completion
from app.services.ai.errors import AITaskError, NON_RETRYABLE_KINDS, classify_ai_exception
from app.services.ai.confidence_handler import clamp_confidence, needs_human_review
from app.services.ai.model_registry import model_for
from app.services.ai.retry_handler import with_retry
from app.services.ai.structured_output import (
    ComplexityAnalysis,
    CostDriverIdentification,
    DrawingInterpretation,
    MissingInformation,
    ProcurementRecommendationDraft,
    QuoteAnomalyDetection,
    QuoteNormalizationAI,
    RFQClassification,
    SupplierMatchAssistance,
    parse_json_object,
    validate_structured,
)

PROMPT_VERSION = "v2_explicit_vs_unknown"

TASK_SCHEMAS: dict[str, type[BaseModel]] = {
    "rfq_classification": RFQClassification,
    "spec_extraction": InjectionMoldSpecification,
    "drawing_interpretation": DrawingInterpretation,
    "missing_information": MissingInformation,
    "complexity_analysis": ComplexityAnalysis,
    "cost_driver_identification": CostDriverIdentification,
    "supplier_match_assistance": SupplierMatchAssistance,
    "quote_normalization": QuoteNormalizationAI,
    "quote_anomaly_detection": QuoteAnomalyDetection,
    "recommendation_generation": ProcurementRecommendationDraft,
}

SYSTEM_PROMPTS = {
    "rfq_classification": (
        "You classify manufacturing RFQs. Return JSON only with exactly these keys: "
        "process_code, category, confidence, rationale. "
        "V1 supports process_code=injection_mold (not injection_molding). "
        "category must also be injection_mold. confidence is a number between 0 and 1. "
        "Never invent facts."
    ),
    "spec_extraction": (
        "Extract injection mold specifications from the provided RFQ CONTENT (extracted document text, "
        "buyer notes, and optional drawing interpretation). Return JSON only matching the schema. "
        "Rules: If a field is not explicitly present, return null or [] — NEVER hallucinate. "
        "If cavity count is not specified, cavity_count must be null, not 2. "
        "If a dimension cannot be read, leave it null. Do not estimate geometry. "
        "Distinguish in your own reasoning: EXPLICITLY FOUND vs INFERRED vs UNKNOWN. "
        "Never output inferred manufacturing requirements as facts. "
        "You interpret specifications. You do NOT calculate or invent a mold price. "
        "Source documents may be in any buyer language. Extract CANONICAL technical values "
        "(H13 stays H13, cavity_count is a number, hot_runner is boolean). "
        "Do not store translated labels as the only source of truth."
    ),
    "drawing_interpretation": (
        "Interpret engineering drawings from page images plus any extracted page text. Return JSON only. "
        "Identify dimensions, GD&T, surface finish, notes, section views, and unknown/unreadable areas. "
        "Mark items as explicitly found vs inferred vs unknown. Do not invent dimensions. "
        "If a callout cannot be read reliably, put it in unreadable_areas and leave extracted_dimensions empty for that item."
    ),
    "missing_information": (
        "Identify missing information that a China mold maker would need. Return JSON only. "
        "Do not invent the missing values — only list what is absent. "
        "Write questions_for_buyer in the PRESENTATION LANGUAGE if that instruction is present; otherwise English. "
        "Keep field names and technical codes unchanged."
    ),
    "complexity_analysis": (
        "Score manufacturing complexity 1-5 for an injection mold from the structured spec. Return JSON only. "
        "Do not output a price."
    ),
    "cost_driver_identification": (
        "Identify the main tooling cost drivers from the structured spec. Do not output a price. Return JSON only."
    ),
    "supplier_match_assistance": (
        "List required factory capabilities. Return JSON only. This is candidate discovery, not a ranking."
    ),
    "quote_normalization": (
        "Normalize a factory quotation into the schema. Do not invent prices, inclusions, or cavity counts "
        "that are not in the quote. If uncertain, use null / [] / 'unknown'. Return JSON only. "
        "Map inconsistent terms: Mold/Mould/Tooling → mold price; Hot runner/MoldMaster/Husky → hot_runner."
    ),
    "quote_anomaly_detection": (
        "Detect quote anomalies versus the RFQ and reference cost. Return JSON only. "
        "Do not conclude that the cheapest quote is best."
    ),
    "recommendation_generation": (
        "Write a procurement recommendation narrative. Do not rank solely by price. Return JSON only. "
        "The code will choose the supplier; you explain risks, alternatives, and questions. "
        "Write in the same language as the user payload's PRESENTATION LANGUAGE instruction if present; "
        "otherwise English. Keep steel grades, prices, and proper names unchanged."
    ),
}


class TaskResult:
    def __init__(
        self,
        task: str,
        data: BaseModel,
        model: str,
        used_mock: bool,
        review: bool,
        prompt_version: str = PROMPT_VERSION,
        error: str | None = None,
        # P1-1 fix: AI telemetry completeness
        requested_model: str | None = None,
        fallback_used: bool = False,
        fallback_reason: str | None = None,
        latency_ms: float | None = None,
        tokens: dict[str, int] | None = None,
        cost_usd: float | None = None,
    ) -> None:
        self.task = task
        self.data = data
        self.model = model  # actual model that served the request
        self.used_mock = used_mock
        self.needs_human_review = review
        self.prompt_version = prompt_version
        self.error = error
        # P1-1: Telemetry fields for audit/analysis
        self.requested_model = requested_model or model
        self.fallback_used = fallback_used
        self.fallback_reason = fallback_reason
        self.latency_ms = latency_ms
        # Token usage and estimated cost.
        # cost_usd is populated from OpenRouter's response when available.
        # If cost_usd is None, it means the provider does not supply cost
        # metadata in its response — we do NOT fabricate or estimate cost.
        self.tokens = tokens  # {"prompt": N, "completion": N, "total": N}
        self.cost_usd = cost_usd  # None = provider_does_not_supply_cost


def run_task(
    task: str,
    user_payload: str,
    images: list[tuple[str, bytes]] | None = None,
) -> TaskResult:
    schema = TASK_SCHEMAS[task]
    models = model_for(task)
    client = AIClient()
    settings = get_settings()
    payload_text = user_payload
    if images:
        payload_text = f"{user_payload}\n\nVISION_PAGES: {len(images)}"

    if settings.allow_mock_ai:
        raw = mock_completion(task, payload_text)
        data = validate_structured(schema, parse_json_object(raw))
        logger.info(
            "ai_task_complete task=%s provider=mock model=mock used_mock=true env=%s",
            task,
            settings.app_env,
        )
        return TaskResult(task, data, "mock", True, True, PROMPT_VERSION)

    if not client.enabled:
        logger.error(
            "ai_task_blocked task=%s provider=openrouter reason=not_configured env=%s",
            task,
            settings.app_env,
        )
        raise AITaskError(
            "not_configured",
            task=task,
            model=models.primary,
            internal="OPENROUTER_API_KEY is not configured.",
        )

    def _complete(model_name: str) -> tuple[BaseModel, dict[str, Any]]:
        raw, usage = client.complete_json(
            model=model_name,
            system=SYSTEM_PROMPTS[task],
            user=payload_text,
            images=images if task == "drawing_interpretation" else None,
        )
        payload = parse_json_object(raw)
        return validate_structured(schema, payload), usage

    last_error: AITaskError | None = None
    for attempt_idx, model_name in enumerate((models.primary, models.fallback)):
        try:
            t0 = time.monotonic()
            data, usage = with_retry(lambda m=model_name: _complete(m), attempts=2)
            latency_ms = (time.monotonic() - t0) * 1000
            confidence = 0.8
            if hasattr(data, "confidence"):
                confidence = clamp_confidence(getattr(data, "confidence"))
            fallback_used = attempt_idx > 0
            fallback_reason = ("primary_model_failed" if fallback_used else None)
            # Extract token usage from OpenRouter response
            tokens = None
            cost_usd = None
            if usage:
                prompt_t = usage.get("prompt_tokens") or 0
                completion_t = usage.get("completion_tokens") or 0
                tokens = {"prompt": prompt_t, "completion": completion_t, "total": prompt_t + completion_t}
                # OpenRouter may return cost in the usage metadata.
                # Check for 'total_cost' or 'cost' fields (OpenRouter-specific).
                # If not present, cost_usd remains None — we do NOT fabricate cost.
                raw_cost = usage.get("total_cost") or usage.get("cost")
                if raw_cost is not None:
                    try:
                        cost_usd = float(raw_cost)
                    except (ValueError, TypeError):
                        cost_usd = None
            logger.info(
                "ai_task_complete task=%s provider=openrouter model=%s requested_model=%s fallback=%s latency_ms=%.0f tokens=%s cost=%s used_mock=false",
                task, model_name, models.primary, fallback_used, latency_ms, tokens, cost_usd,
            )
            return TaskResult(
                task,
                data,
                model_name,
                False,
                needs_human_review(confidence, 0, False),
                PROMPT_VERSION,
                requested_model=models.primary,
                fallback_used=fallback_used,
                fallback_reason=fallback_reason,
                latency_ms=latency_ms,
                tokens=tokens,
                cost_usd=cost_usd,
            )
        except Exception as exc:  # noqa: BLE001
            last_error = classify_ai_exception(exc, task=task, model=model_name)
            if last_error.kind in NON_RETRYABLE_KINDS:
                raise last_error
            continue

    if last_error is None:
        last_error = AITaskError("both_models_failed", task=task, internal="No model attempt completed.")
    raise AITaskError(
        "both_models_failed",
        task=task,
        model=f"{models.primary}+{models.fallback}",
        http_status=last_error.http_status,
        internal=last_error.internal or str(last_error),
    ) from last_error


class OpenRouterProvider:
    """AIProvider abstraction. Swap the gateway by replacing this class, not business logic."""

    def extract_specification(self, rfq_text: str) -> TaskResult:
        return run_task("spec_extraction", rfq_text)

    def analyze_drawing(self, text: str, images: list[tuple[str, bytes]] | None = None) -> TaskResult:
        return run_task("drawing_interpretation", text, images=images)

    def normalize_quote(self, raw_text: str) -> TaskResult:
        return run_task("quote_normalization", raw_text)

    def generate_recommendation(self, payload: str) -> TaskResult:
        return run_task("recommendation_generation", payload)

    def classify_rfq(self, rfq_text: str) -> TaskResult:
        return run_task("rfq_classification", rfq_text)


def get_ai_provider() -> OpenRouterProvider:
    return OpenRouterProvider()
