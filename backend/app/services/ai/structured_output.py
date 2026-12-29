from __future__ import annotations

import json
from typing import Any

from app.models.specs import InjectionMoldSpecification, specification_from_payload
from pydantic import BaseModel, Field, ValidationError, model_validator

_PROCESS_ALIASES = {
    "injection_mold": "injection_mold",
    "injection_molding": "injection_mold",
    "injection_moulding": "injection_mold",
    "injection_mould": "injection_mold",
    "injectionmold": "injection_mold",
    "mold": "injection_mold",
    "mould": "injection_mold",
}


def _normalize_process(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        return "injection_mold"
    key = value.strip().lower().replace("-", "_").replace(" ", "_")
    return _PROCESS_ALIASES.get(key, "injection_mold")


def _as_float(value: Any, default: float) -> float:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return default
    return default


def _as_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    raw: Any = value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        raw = int(value.strip())
    elif isinstance(value, bool):
        raw = default
    elif isinstance(value, float):
        raw = int(value)
    if not isinstance(raw, int):
        raw = default
    return min(maximum, max(minimum, raw))


class RFQClassification(BaseModel):
    process_code: str = "injection_mold"
    category: str = "injection_mold"
    confidence: float = 0.7
    rationale: str = "Classified from RFQ content."

    @model_validator(mode="before")
    @classmethod
    def coerce_aliases(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        raw = out.get("process_code") or out.get("classification") or out.get("category") or out.get("process")
        code = _normalize_process(raw)
        out["process_code"] = code
        category = out.get("category")
        out["category"] = _normalize_process(category) if category else code
        out["confidence"] = _as_float(out.get("confidence"), 0.7)
        if not str(out.get("rationale") or "").strip():
            out["rationale"] = f"RFQ classified as {code}."
        return out


class MissingInformation(BaseModel):
    missing_fields: list[str] = Field(default_factory=list)
    questions_for_buyer: list[str] = Field(default_factory=list)
    blocks_quoting: bool = False


class ComplexityAnalysis(BaseModel):
    score: int = Field(default=3, ge=1, le=5)
    label: str = "medium"
    rationale: str = "Complexity scored from the structured specification."

    @model_validator(mode="before")
    @classmethod
    def coerce_score(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        labels = {1: "very_low", 2: "low", 3: "medium", 4: "high", 5: "very_high"}
        out["score"] = _as_int(out.get("score", out.get("complexity")), 3, 1, 5)
        if not str(out.get("label") or "").strip():
            out["label"] = labels[out["score"]]
        if not str(out.get("rationale") or "").strip():
            out["rationale"] = "Complexity scored from the structured specification."
        return out


class CostDriverIdentification(BaseModel):
    drivers: list[str] = Field(default_factory=list)
    notes: str | None = None


class DrawingInterpretation(BaseModel):
    observations: list[str] = Field(default_factory=list)
    extracted_dimensions: dict[str, Any] = Field(default_factory=dict)
    unreadable_areas: list[str] = Field(default_factory=list)
    confidence: float = 0.2
    explicitly_found: list[str] = Field(default_factory=list)
    inferred: list[str] = Field(default_factory=list)
    unknown: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def coerce_confidence(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        out["confidence"] = _as_float(out.get("confidence"), 0.2)
        return out


class SupplierMatchAssistance(BaseModel):
    required_capabilities: list[str] = Field(default_factory=list)
    disqualifiers: list[str] = Field(default_factory=list)
    notes: str | None = None


class QuoteNormalizationAI(BaseModel):
    mold_price: float | None = None
    part_price: float | None = None
    material: str | None = None
    steel: str | None = None
    cavities: int | None = None
    hot_runner: str | None = None
    included_operations: list[str] = Field(default_factory=list)
    excluded_operations: list[str] = Field(default_factory=list)
    surface_treatment: str | None = None
    texture: str | None = None
    inspection: str | None = None
    packaging: str | None = None
    lead_time_days: int | None = None
    payment_terms: str | None = None
    warranty: str | None = None
    tooling_life: str | None = None
    certifications: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    exceptions: list[str] = Field(default_factory=list)


class QuoteAnomalyDetection(BaseModel):
    anomalies: list[str] = Field(default_factory=list)
    severity: str = "info"


class ProcurementRecommendationDraft(BaseModel):
    recommended_reason: str
    alternative_reason: str
    risks: list[str] = Field(default_factory=list)
    negotiation_opportunities: list[str] = Field(default_factory=list)
    questions_for_buyer: list[str] = Field(default_factory=list)
    next_action: str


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


def parse_json_object(raw: str) -> dict[str, Any]:
    if raw is None or not str(raw).strip():
        raise ValueError("Empty model response")
    text = str(raw).strip()
    if text.startswith("```"):
        lines = text.split("\n")
        text = "\n".join(lines[1:-1] if lines[-1].startswith("```") else lines[1:])
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            try:
                parsed = json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                raise ValueError(f"Malformed JSON from model: {exc}") from exc
        else:
            raise ValueError(f"Malformed JSON from model: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError("Model JSON must be an object")
    return parsed


def validate_structured(schema: type[BaseModel], payload: dict[str, Any]) -> BaseModel:
    try:
        if schema is InjectionMoldSpecification:
            return specification_from_payload(payload)
        return schema.model_validate(payload)
    except ValidationError as exc:
        raise ValueError(f"Structured output failed validation: {exc}") from exc
