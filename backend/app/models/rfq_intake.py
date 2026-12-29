"""Structured RFQ intake helpers: buyer/extract merge, provenance, completeness.

Field values that drive pricing stay on InjectionMoldSpecification (JSONB spec).
None means the buyer selected “not sure” or left the field blank.
"""

from __future__ import annotations

from typing import Any

from app.models.specs import Dimensions, InjectionMoldSpecification

BUYER_ENTERED = "buyer_entered"
DOCUMENT_EXTRACTED = "document_extracted"
OPERATOR_CONFIRMED = "operator_confirmed"
AI_INFERRED = "ai_inferred"

# Weighted by relevance to China mold cost and supplier matching — not a field count.
COMPLETENESS_WEIGHTS: dict[str, int] = {
    "mold_life": 18,
    "cavities": 14,
    "material": 14,
    "size_weight": 12,
    "runner": 10,
    "steel": 8,
    "volume": 10,
    "quality": 8,
    "complexity": 6,
}

HIGH_IMPACT_ORDER = (
    "mold_life",
    "cavities",
    "material",
    "size_weight",
    "runner",
    "steel",
    "volume",
    "quality",
    "complexity",
)

LIFE_BAND_SHOTS: dict[str, int] = {
    "prototype": 10_000,
    "50k": 50_000,
    "100k": 100_000,
    "250k": 250_000,
    "500k": 500_000,
    "1m": 1_000_000,
    "1m_plus": 1_500_000,
}

CAVITY_REQUIREMENT_COUNT: dict[str, int] = {
    "1": 1,
    "2": 2,
    "4": 4,
    "8": 8,
    "16": 16,
    "32_plus": 32,
}

STEEL_PREFERENCE_GRADE: dict[str, str] = {
    "p20": "P20",
    "718": "718",
    "718h": "718H",
    "s136": "S136",
    "h13": "H13",
    "nak80": "NAK80",
    "2344": "1.2344",
    "12738": "1.2738",
    "12316": "1.2316",
}

UNSURE_TOKENS = {"unsure", "not_sure", "unknown", "no_preference"}


def is_provided(value: Any) -> bool:
    if value is None:
        return False
    if value == "":
        return False
    if value == [] or value == {}:
        return False
    return True


def _merge_dimensions(extracted: Any, buyer: Any) -> tuple[Any, list[dict[str, Any]]]:
    conflicts: list[dict[str, Any]] = []
    extracted_dict = extracted if isinstance(extracted, dict) else None
    buyer_dict = buyer if isinstance(buyer, dict) else None
    if buyer_dict is None:
        return extracted, conflicts
    if extracted_dict is None:
        return buyer_dict, conflicts
    merged = dict(extracted_dict)
    for key, buyer_val in buyer_dict.items():
        if not is_provided(buyer_val):
            continue
        existing = merged.get(key)
        if is_provided(existing) and existing != buyer_val:
            conflicts.append(
                {
                    "field": f"part_dimensions.{key}",
                    "extracted": existing,
                    "buyer": buyer_val,
                    "resolution": BUYER_ENTERED,
                }
            )
        merged[key] = buyer_val
    return merged, conflicts


def merge_buyer_over_extracted(
    extracted: dict[str, Any] | InjectionMoldSpecification,
    buyer: dict[str, Any] | InjectionMoldSpecification | None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Buyer-entered values win. Extracted values fill only empty buyer fields.

    Conflicts are recorded; extracted data never silently overwrites the buyer.
    """
    extracted_dict = extracted.model_dump() if isinstance(extracted, InjectionMoldSpecification) else dict(extracted)
    if not buyer:
        return extracted_dict, []
    buyer_dict = buyer.model_dump() if isinstance(buyer, InjectionMoldSpecification) else dict(buyer)
    merged = dict(extracted_dict)
    conflicts: list[dict[str, Any]] = []
    for key, buyer_val in buyer_dict.items():
        if not is_provided(buyer_val):
            continue
        if key == "part_dimensions":
            nested, nested_conflicts = _merge_dimensions(merged.get(key), buyer_val)
            merged[key] = nested
            conflicts.extend(nested_conflicts)
            continue
        existing = merged.get(key)
        if is_provided(existing) and existing != buyer_val:
            conflicts.append(
                {
                    "field": key,
                    "extracted": existing,
                    "buyer": buyer_val,
                    "resolution": BUYER_ENTERED,
                }
            )
        merged[key] = buyer_val
    return merged, conflicts


def apply_buyer_provenance(
    field_provenance: dict[str, Any],
    buyer: dict[str, Any] | InjectionMoldSpecification | None,
) -> dict[str, Any]:
    provenance = dict(field_provenance or {})
    if not buyer:
        return provenance
    buyer_dict = buyer.model_dump() if isinstance(buyer, InjectionMoldSpecification) else dict(buyer)
    for key, value in buyer_dict.items():
        if not is_provided(value):
            continue
        provenance[key] = {
            "value": value,
            "source": BUYER_ENTERED,
            "confidence": 1.0,
            "extraction_method": BUYER_ENTERED,
        }
    return provenance


def _quality_present(spec: InjectionMoldSpecification) -> bool:
    return any(
        [
            is_provided(spec.surface_finish),
            is_provided(spec.texture),
            is_provided(spec.tolerance),
            spec.cosmetic_part is not None,
            spec.visible_surface is not None,
            spec.class_a_surface is not None,
            spec.tight_tolerances is not None,
            (spec.appearance_level not in (None, *UNSURE_TOKENS)),
        ]
    )


def _complexity_present(spec: InjectionMoldSpecification) -> bool:
    return any(
        [
            spec.slides is not None,
            spec.lifters is not None,
            spec.inserts is not None,
            spec.undercuts is not None,
            spec.side_actions is not None,
            spec.threads is not None,
            spec.unscrewing is not None,
            (spec.mold_construction not in (None, *UNSURE_TOKENS)),
            spec.family_mold is not None,
        ]
    )


def _dims_present(spec: InjectionMoldSpecification) -> bool:
    dims = spec.part_dimensions
    if isinstance(dims, Dimensions):
        return any(v is not None for v in (dims.length_mm, dims.width_mm, dims.height_mm))
    if isinstance(dims, dict):
        return any(is_provided(dims.get(k)) for k in ("length_mm", "width_mm", "height_mm"))
    return False


def aspect_coverage(spec: InjectionMoldSpecification) -> dict[str, bool]:
    life_ok = bool(
        spec.mold_life_shots
        or (spec.mold_life_band not in (None, *UNSURE_TOKENS))
        or is_provided(spec.mold_life)
    )
    cavities_ok = spec.cavity_count is not None or (
        spec.cavity_requirement not in (None, *UNSURE_TOKENS)
    )
    material_ok = is_provided(spec.plastic_material)
    size_ok = _dims_present(spec) or spec.estimated_part_weight_g is not None
    runner_ok = spec.hot_runner is not None or (spec.runner_system not in (None, *UNSURE_TOKENS))
    steel_ok = is_provided(spec.mold_steel) or (
        spec.steel_preference not in (None, *UNSURE_TOKENS)
    )
    volume_ok = spec.annual_volume is not None or spec.order_quantity is not None
    return {
        "mold_life": life_ok,
        "cavities": cavities_ok,
        "material": material_ok,
        "size_weight": size_ok,
        "runner": runner_ok,
        "steel": steel_ok,
        "volume": volume_ok,
        "quality": _quality_present(spec),
        "complexity": _complexity_present(spec),
    }


def completeness_level(score: int, coverage: dict[str, bool]) -> str:
    if not coverage.get("mold_life") or not coverage.get("cavities"):
        if score < 40:
            return "basic"
        return "preliminary"
    if score >= 85:
        return "detailed"
    if score >= 65:
        return "sourcing"
    if score >= 40:
        return "preliminary"
    return "basic"


def compute_rfq_completeness(spec: InjectionMoldSpecification | dict[str, Any] | None) -> dict[str, Any]:
    if spec is None:
        model = InjectionMoldSpecification()
    elif isinstance(spec, InjectionMoldSpecification):
        model = spec
    else:
        model = InjectionMoldSpecification.model_validate(spec)

    coverage = aspect_coverage(model)
    score = sum(weight for aspect, weight in COMPLETENESS_WEIGHTS.items() if coverage.get(aspect))
    missing = [aspect for aspect in HIGH_IMPACT_ORDER if not coverage.get(aspect)]
    level = completeness_level(score, coverage)
    # A size/weight basis is required before the $16k envelope fallback can
    # become a customer-facing or payable commercial amount.
    recommend_before_cost = (
        (not coverage["mold_life"])
        or (not coverage["cavities"])
        or (not coverage["size_weight"])
    )
    return {
        "score": score,
        "level": level,
        "missing_high_impact": missing,
        "coverage": coverage,
        "recommend_before_cost": recommend_before_cost,
        "weights": dict(COMPLETENESS_WEIGHTS),
    }


def resolve_mold_life_shots(spec: InjectionMoldSpecification) -> int | None:
    if spec.mold_life_shots and spec.mold_life_shots > 0:
        return spec.mold_life_shots
    if spec.mold_life_band and spec.mold_life_band in LIFE_BAND_SHOTS:
        return LIFE_BAND_SHOTS[spec.mold_life_band]
    if spec.mold_life:
        digits = "".join(ch for ch in str(spec.mold_life) if ch.isdigit())
        if digits:
            return int(digits)
    return None


def spi_class_from_shots(shots: int) -> str:
    """Map expected shots onto the existing SPI class table (101–105)."""
    if shots <= 10_000:
        return "105"
    if shots <= 100_000:
        return "104"
    if shots <= 500_000:
        return "103"
    if shots <= 1_000_000:
        return "102"
    return "101"


def steel_grade_from_preference(preference: str | None) -> str | None:
    if not preference:
        return None
    return STEEL_PREFERENCE_GRADE.get(preference.strip().lower().replace(" ", "").replace(".", ""))
