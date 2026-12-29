from dataclasses import dataclass

from app.core.config import get_settings


@dataclass(frozen=True)
class ModelChoice:
    primary: str
    fallback: str
    role: str


def model_for(task: str) -> ModelChoice:
    settings = get_settings()
    mapping = {
        "rfq_classification": (settings.model_fast, "fast"),
        "spec_extraction": (settings.model_extraction, "extraction"),
        "drawing_interpretation": (settings.model_vision, "vision"),
        "missing_information": (settings.model_extraction, "extraction"),
        "complexity_analysis": (settings.model_fast, "fast"),
        "cost_driver_identification": (settings.model_fast, "fast"),
        "supplier_match_assistance": (settings.model_fast, "fast"),
        "quote_normalization": (settings.model_normalization, "normalization"),
        "quote_anomaly_detection": (settings.model_normalization, "normalization"),
        "recommendation_generation": (settings.ai_model_recommendation, "recommendation"),
    }
    primary, role = mapping.get(task, (settings.model_extraction, "extraction"))
    return ModelChoice(primary=primary, fallback=settings.ai_model_fallback, role=role)
