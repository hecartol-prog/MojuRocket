"""Quotation scenarios: overrides on one base InjectionMoldSpecification.

One RFQ keeps a single base spec. Each scenario stores only fields that differ.
effective_specification(base, overrides) is the only merge used by costing.
"""

from __future__ import annotations

import hashlib
import json
from itertools import product
from typing import Any

from app.models.rfq_intake import (
    CAVITY_REQUIREMENT_COUNT,
    LIFE_BAND_SHOTS,
    steel_grade_from_preference,
)
from app.models.specs import InjectionMoldSpecification

MAX_SCENARIOS = 12

SCENARIO_OVERRIDE_FIELDS: frozenset[str] = frozenset(
    {
        "cavity_count",
        "cavity_requirement",
        "runner_system",
        "hot_runner",
        "hot_runner_brand",
        "hot_runner_gate_type",
        "hot_runner_drop_count",
        "cold_runner_type",
        "steel_preference",
        "steel_other",
        "mold_steel",
        "mold_life",
        "mold_life_shots",
        "mold_life_band",
        "gate_type",
        "ejection_type",
        "appearance_level",
        "class_a_surface",
        "surface_finish",
    }
)

DIMENSION_ORDER: tuple[str, ...] = (
    "cavity_count",
    "runner_system",
    "steel_preference",
    "mold_life_band",
    "hot_runner_brand",
    "hot_runner_gate_type",
    "hot_runner_drop_count",
    "gate_type",
    "ejection_type",
    "appearance_level",
)

HOT_RUNNER_FIELDS = ("hot_runner_brand", "hot_runner_gate_type", "hot_runner_drop_count")

CAVITY_COUNT_TO_REQUIREMENT = {value: key for key, value in CAVITY_REQUIREMENT_COUNT.items()}
SHOTS_TO_LIFE_BAND = {value: key for key, value in LIFE_BAND_SHOTS.items()}

ADDITIONAL_TECHNICAL_CONFIRMATION = "Additional technical confirmation required."


class ScenarioValidationError(ValueError):
    """Buyer-visible scenario validation failure."""

    def __init__(self, message: str, code: str = "scenario_invalid", params: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.params = params or {}


class TooManyScenariosError(ScenarioValidationError):
    def __init__(self, count: int, maximum: int = MAX_SCENARIOS):
        self.count = count
        self.maximum = maximum
        super().__init__(
            f"Your selected options create {count} quotation configurations. "
            f"MUJU currently supports a maximum of {maximum}. Please reduce the number of combinations.",
            code="scenario_too_many",
            params={"count": count, "maximum": maximum},
        )


def scenario_code_for_index(index: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA. Never expose internal UUIDs as names."""
    if index < 0:
        raise ValueError("scenario index must be >= 0")
    n = index + 1
    chars: list[str] = []
    while n:
        n, remainder = divmod(n - 1, 26)
        chars.append(chr(ord("A") + remainder))
    return "".join(reversed(chars))


def _is_blank(value: Any) -> bool:
    if value is None:
        return True
    if value == "":
        return True
    return False


def _normalize_scalar(value: Any) -> Any:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        return value.strip()
    return value


def canonicalize_overrides(overrides: dict[str, Any] | None) -> dict[str, Any]:
    """Stable, whitelist-only override dict. Related fields are synced."""
    raw = dict(overrides or {})
    unknown = sorted(key for key in raw if key not in SCENARIO_OVERRIDE_FIELDS)
    if unknown:
        raise ScenarioValidationError(
            f"Unsupported scenario fields: {', '.join(unknown)}",
            code="scenario_fields",
            params={"fields": ", ".join(unknown)},
        )

    cleaned: dict[str, Any] = {}
    for key in sorted(SCENARIO_OVERRIDE_FIELDS):
        if key not in raw:
            continue
        value = _normalize_scalar(raw[key])
        if _is_blank(value):
            continue
        cleaned[key] = value

    if "cavity_count" in cleaned:
        count = int(cleaned["cavity_count"])
        if count < 1:
            raise ScenarioValidationError("Cavity count must be positive.", code="scenario_cavity")
        cleaned["cavity_count"] = count
        if "cavity_requirement" not in cleaned and count in CAVITY_COUNT_TO_REQUIREMENT:
            cleaned["cavity_requirement"] = CAVITY_COUNT_TO_REQUIREMENT[count]
    elif "cavity_requirement" in cleaned:
        req = str(cleaned["cavity_requirement"])
        if req in CAVITY_REQUIREMENT_COUNT:
            cleaned["cavity_count"] = CAVITY_REQUIREMENT_COUNT[req]

    if "mold_life_shots" in cleaned:
        shots = int(cleaned["mold_life_shots"])
        if shots < 1:
            raise ScenarioValidationError("Mold life / expected shots must be positive.", code="scenario_life")
        cleaned["mold_life_shots"] = shots
        cleaned.setdefault("mold_life", str(shots))
        if "mold_life_band" not in cleaned and shots in SHOTS_TO_LIFE_BAND:
            cleaned["mold_life_band"] = SHOTS_TO_LIFE_BAND[shots]
    elif "mold_life_band" in cleaned:
        band = str(cleaned["mold_life_band"])
        if band in LIFE_BAND_SHOTS:
            cleaned["mold_life_shots"] = LIFE_BAND_SHOTS[band]
            cleaned.setdefault("mold_life", str(LIFE_BAND_SHOTS[band]))

    if "hot_runner_drop_count" in cleaned:
        drops = int(cleaned["hot_runner_drop_count"])
        if drops < 1:
            raise ScenarioValidationError("Hot runner drop count must be positive.", code="scenario_drops")
        cleaned["hot_runner_drop_count"] = drops

    runner = cleaned.get("runner_system")
    if runner == "hot" or cleaned.get("hot_runner") is True:
        cleaned["runner_system"] = "hot"
        cleaned["hot_runner"] = True
        cleaned.pop("cold_runner_type", None)
    elif runner == "cold" or cleaned.get("hot_runner") is False:
        cleaned["runner_system"] = "cold"
        cleaned["hot_runner"] = False
        for field in HOT_RUNNER_FIELDS:
            cleaned.pop(field, None)

    preference = cleaned.get("steel_preference")
    if isinstance(preference, str):
        preference = preference.strip().lower().replace(" ", "").replace(".", "")
        cleaned["steel_preference"] = preference
        if preference == "other":
            if _is_blank(cleaned.get("steel_other")):
                raise ScenarioValidationError(
                    "Steel “Other” requires a description.",
                    code="scenario_steel_other",
                )
            cleaned.setdefault("mold_steel", cleaned["steel_other"])
        else:
            grade = steel_grade_from_preference(preference)
            if grade:
                cleaned.setdefault("mold_steel", grade)
            if preference not in {"other"}:
                cleaned.pop("steel_other", None)

    if "class_a_surface" in cleaned and not isinstance(cleaned["class_a_surface"], bool):
        cleaned["class_a_surface"] = str(cleaned["class_a_surface"]).lower() in {"true", "1", "yes"}

    if not cleaned:
        raise ScenarioValidationError(
            "Each quotation option must change at least one specification.",
            code="scenario_empty",
        )

    return {key: cleaned[key] for key in sorted(cleaned)}


def overrides_hash(overrides: dict[str, Any]) -> str:
    canonical = canonicalize_overrides(overrides)
    payload = json.dumps(canonical, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _apply_dependency_cleanup(spec: InjectionMoldSpecification) -> InjectionMoldSpecification:
    updates: dict[str, Any] = {}
    runner = spec.runner_system
    if runner == "cold" or spec.hot_runner is False:
        updates["runner_system"] = "cold"
        updates["hot_runner"] = False
        updates["hot_runner_brand"] = None
        updates["hot_runner_gate_type"] = None
        updates["hot_runner_drop_count"] = None
    elif runner == "hot" or spec.hot_runner is True:
        updates["runner_system"] = "hot"
        updates["hot_runner"] = True
        updates["cold_runner_type"] = None

    if spec.steel_preference and spec.steel_preference != "other":
        updates["steel_other"] = None
        grade = steel_grade_from_preference(spec.steel_preference)
        if grade and not spec.mold_steel:
            updates["mold_steel"] = grade
    if spec.steel_preference == "other" and spec.steel_other and not spec.mold_steel:
        updates["mold_steel"] = spec.steel_other

    if spec.cavity_count is None and spec.cavity_requirement in CAVITY_REQUIREMENT_COUNT:
        updates["cavity_count"] = CAVITY_REQUIREMENT_COUNT[spec.cavity_requirement]
    if spec.cavity_count and not spec.cavity_requirement and spec.cavity_count in CAVITY_COUNT_TO_REQUIREMENT:
        updates["cavity_requirement"] = CAVITY_COUNT_TO_REQUIREMENT[spec.cavity_count]

    if spec.mold_life_shots and not spec.mold_life:
        updates["mold_life"] = str(spec.mold_life_shots)
    if spec.mold_life_band in LIFE_BAND_SHOTS and not spec.mold_life_shots:
        updates["mold_life_shots"] = LIFE_BAND_SHOTS[spec.mold_life_band]
        if not spec.mold_life:
            updates["mold_life"] = str(LIFE_BAND_SHOTS[spec.mold_life_band])

    if not updates:
        return spec
    return spec.model_copy(update=updates)


def effective_specification(
    base: InjectionMoldSpecification | dict[str, Any],
    overrides: dict[str, Any] | None,
) -> InjectionMoldSpecification:
    """BASE + overrides → effective spec. Never mutates the base specification."""
    if isinstance(base, InjectionMoldSpecification):
        model = base.model_copy(deep=True)
    else:
        model = InjectionMoldSpecification.model_validate(base)
    canonical = canonicalize_overrides(overrides) if overrides else {}
    if canonical:
        model = model.model_copy(update=canonical)
    return _apply_dependency_cleanup(model)


def expand_dimension_value(dimension: str, value: Any) -> dict[str, Any]:
    """Turn one selected comparison value into a partial override dict."""
    if dimension == "cavity_count":
        count = int(value)
        return canonicalize_overrides({"cavity_count": count})
    if dimension == "runner_system":
        token = str(value).strip().lower()
        return canonicalize_overrides({"runner_system": token})
    if dimension == "steel_preference":
        if isinstance(value, dict):
            return canonicalize_overrides(value)
        token = str(value).strip()
        if token.lower().startswith("other:"):
            return canonicalize_overrides({"steel_preference": "other", "steel_other": token.split(":", 1)[1]})
        return canonicalize_overrides({"steel_preference": token})
    if dimension == "mold_life_band":
        token = str(value).strip()
        if token.startswith("shots:"):
            return canonicalize_overrides({"mold_life_shots": int(token.split(":", 1)[1])})
        return canonicalize_overrides({"mold_life_band": token})
    if dimension == "hot_runner_brand":
        return {"hot_runner_brand": str(value).strip()}
    if dimension == "hot_runner_gate_type":
        return {"hot_runner_gate_type": str(value).strip()}
    if dimension == "hot_runner_drop_count":
        return {"hot_runner_drop_count": int(value)}
    if dimension == "gate_type":
        return canonicalize_overrides({"gate_type": str(value).strip()})
    if dimension == "ejection_type":
        return canonicalize_overrides({"ejection_type": str(value).strip()})
    if dimension == "appearance_level":
        token = str(value).strip()
        if token in {"class_a", "class-a"}:
            return canonicalize_overrides({"class_a_surface": True, "appearance_level": "high"})
        return canonicalize_overrides({"appearance_level": token})
    raise ScenarioValidationError(f"Unsupported comparison dimension: {dimension}")


def cartesian_combinations(dimension_values: dict[str, list[Any]]) -> list[dict[str, Any]]:
    """Deterministic cartesian product of selected dimension values."""
    ordered = [(key, dimension_values[key]) for key in DIMENSION_ORDER if key in dimension_values and dimension_values[key]]
    extra = [(key, values) for key, values in dimension_values.items() if key not in DIMENSION_ORDER and values]
    ordered.extend(sorted(extra, key=lambda item: item[0]))
    if not ordered:
        return []
    axes = []
    for dimension, values in ordered:
        parts = [expand_dimension_value(dimension, value) for value in values]
        axes.append(parts)
    combos: list[dict[str, Any]] = []
    seen: set[str] = set()
    for bundle in product(*axes):
        merged: dict[str, Any] = {}
        for part in bundle:
            merged.update(part)
        runner = merged.get("runner_system")
        if runner == "cold" or merged.get("hot_runner") is False:
            for field in HOT_RUNNER_FIELDS:
                merged.pop(field, None)
        try:
            canonical = canonicalize_overrides(merged)
        except ScenarioValidationError:
            continue
        digest = overrides_hash(canonical)
        if digest in seen:
            continue
        seen.add(digest)
        combos.append(canonical)
    return combos


def select_combinations(
    combinations: list[dict[str, Any]],
    selected_hashes: list[str] | None,
    maximum: int = MAX_SCENARIOS,
) -> list[dict[str, Any]]:
    """Keep explicit user selection. Never silently truncate."""
    if selected_hashes is None:
        if len(combinations) > maximum:
            raise TooManyScenariosError(len(combinations), maximum)
        return combinations
    wanted = set(selected_hashes)
    chosen = [combo for combo in combinations if overrides_hash(combo) in wanted]
    if len(chosen) > maximum:
        raise TooManyScenariosError(len(chosen), maximum)
    return chosen


def english_scenario_name(overrides: dict[str, Any]) -> str:
    canonical = canonicalize_overrides(overrides)
    parts: list[str] = []
    if "cavity_count" in canonical:
        parts.append(f"{canonical['cavity_count']} Cavities")
    runner = canonical.get("runner_system")
    if runner == "hot" or canonical.get("hot_runner") is True:
        parts.append("Hot Runner")
    elif runner == "cold" or canonical.get("hot_runner") is False:
        parts.append("Cold Runner")
    steel = canonical.get("mold_steel") or steel_grade_from_preference(canonical.get("steel_preference")) or canonical.get(
        "steel_other"
    )
    if steel:
        parts.append(str(steel))
    shots = canonical.get("mold_life_shots")
    if shots:
        parts.append(f"{int(shots):,} shots")
    if canonical.get("hot_runner_brand"):
        parts.append(str(canonical["hot_runner_brand"]))
    if canonical.get("hot_runner_gate_type"):
        parts.append(str(canonical["hot_runner_gate_type"]).replace("_", " ").title())
    if canonical.get("hot_runner_drop_count"):
        parts.append(f"{canonical['hot_runner_drop_count']} drops")
    if canonical.get("gate_type"):
        parts.append(str(canonical["gate_type"]))
    if canonical.get("ejection_type"):
        parts.append(str(canonical["ejection_type"]))
    if canonical.get("class_a_surface") is True:
        parts.append("Class A")
    elif canonical.get("appearance_level"):
        parts.append(str(canonical["appearance_level"]).replace("_", " ").title())
    if canonical.get("surface_finish") and "class_a_surface" not in canonical:
        parts.append(str(canonical["surface_finish"]))
    return " · ".join(parts) if parts else "Quotation option"


def validate_scenario_drafts(drafts: list[dict[str, Any]], maximum: int = MAX_SCENARIOS) -> list[dict[str, Any]]:
    if len(drafts) > maximum:
        raise TooManyScenariosError(len(drafts), maximum)
    prepared: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, draft in enumerate(drafts):
        canonical = canonicalize_overrides(draft.get("overrides") or draft)
        digest = overrides_hash(canonical)
        if digest in seen:
            raise ScenarioValidationError("Duplicate quotation options are not allowed.", code="scenario_duplicate")
        seen.add(digest)
        name = str(draft.get("name") or "").strip() or english_scenario_name(canonical)
        prepared.append(
            {
                "scenario_code": scenario_code_for_index(index),
                "name": name,
                "description": (str(draft["description"]).strip() if draft.get("description") else None),
                "overrides": canonical,
                "overrides_hash": digest,
                "sort_order": int(draft.get("sort_order") if draft.get("sort_order") is not None else index),
                "status": "active",
            }
        )
    prepared.sort(key=lambda row: (row["sort_order"], row["scenario_code"]))
    for index, row in enumerate(prepared):
        row["scenario_code"] = scenario_code_for_index(index)
        row["sort_order"] = index
    return prepared


def matching_specification(
    base: InjectionMoldSpecification | dict[str, Any],
    scenarios: list[dict[str, Any]] | None,
) -> InjectionMoldSpecification:
    """Project-level matching spec: base plus the union of more-demanding scenario flags."""
    if isinstance(base, InjectionMoldSpecification):
        working = base.model_copy(deep=True)
    else:
        working = InjectionMoldSpecification.model_validate(base)
    if not scenarios:
        return working
    needs_hot = working.hot_runner is True or working.runner_system == "hot"
    max_cavities = working.cavity_count
    for row in scenarios:
        overrides = row.get("overrides") or {}
        effective = effective_specification(working, overrides)
        if effective.hot_runner is True or effective.runner_system == "hot":
            needs_hot = True
        if effective.cavity_count:
            max_cavities = max(max_cavities or 0, effective.cavity_count)
    updates: dict[str, Any] = {}
    if needs_hot:
        updates["hot_runner"] = True
    if max_cavities:
        updates["cavity_count"] = max_cavities
    return working.model_copy(update=updates) if updates else working


def common_requirements_lines(spec: InjectionMoldSpecification | dict[str, Any]) -> list[str]:
    model = spec if isinstance(spec, InjectionMoldSpecification) else InjectionMoldSpecification.model_validate(spec)
    lines: list[str] = []
    if model.part_name:
        lines.append(f"Part: {model.part_name}")
    if model.part_number:
        lines.append(f"Part number: {model.part_number}")
    if model.plastic_material:
        lines.append(f"Plastic: {model.plastic_material}")
    if model.annual_volume:
        lines.append(f"Annual volume: {model.annual_volume}")
    dims = model.part_dimensions
    if dims and any(v is not None for v in (dims.length_mm, dims.width_mm, dims.height_mm)):
        lines.append(
            "Part dimensions: "
            f"{dims.length_mm or '—'} × {dims.width_mm or '—'} × {dims.height_mm or '—'} mm"
        )
    if model.surface_finish:
        lines.append(f"Surface finish: {model.surface_finish}")
    elif model.class_a_surface:
        lines.append("Surface finish: Class A")
    if model.estimated_part_weight_g:
        lines.append(f"Part weight: {model.estimated_part_weight_g} g")
    if model.destination_country:
        lines.append(f"Destination: {model.destination_country}")
    return lines


def override_lines(overrides: dict[str, Any]) -> list[str]:
    canonical = canonicalize_overrides(overrides)
    labels: list[tuple[str, str]] = []
    if "cavity_count" in canonical:
        labels.append(("Cavities", str(canonical["cavity_count"])))
    if canonical.get("runner_system") == "hot" or canonical.get("hot_runner") is True:
        labels.append(("Runner", "Hot runner"))
    elif canonical.get("runner_system") == "cold" or canonical.get("hot_runner") is False:
        labels.append(("Runner", "Cold runner"))
    steel = canonical.get("mold_steel") or steel_grade_from_preference(canonical.get("steel_preference")) or canonical.get(
        "steel_other"
    )
    if steel:
        labels.append(("Steel", str(steel)))
    if canonical.get("mold_life_shots"):
        labels.append(("Mold life", f"{int(canonical['mold_life_shots']):,} shots"))
    elif canonical.get("mold_life"):
        labels.append(("Mold life", str(canonical["mold_life"])))
    if canonical.get("hot_runner_brand"):
        labels.append(("Hot runner brand", str(canonical["hot_runner_brand"])))
    if canonical.get("hot_runner_gate_type"):
        labels.append(("Hot runner gate", str(canonical["hot_runner_gate_type"])))
    if canonical.get("hot_runner_drop_count"):
        labels.append(("Hot runner drops", str(canonical["hot_runner_drop_count"])))
    if canonical.get("gate_type"):
        labels.append(("Gate type", str(canonical["gate_type"])))
    if canonical.get("ejection_type"):
        labels.append(("Ejection", str(canonical["ejection_type"])))
    if canonical.get("class_a_surface") is True:
        labels.append(("Surface", "Class A"))
    elif canonical.get("appearance_level"):
        labels.append(("Appearance", str(canonical["appearance_level"])))
    if canonical.get("surface_finish"):
        labels.append(("Surface finish", str(canonical["surface_finish"])))
    return [f"{label}: {value}" for label, value in labels]


def supplier_rfq_options_block(scenarios: list[dict[str, Any]]) -> str:
    if not scenarios:
        return ""
    chunks = ["REQUESTED QUOTATION OPTIONS", "Please quote each requested configuration separately."]
    for row in scenarios:
        code = row.get("scenario_code") or ""
        name = row.get("name") or english_scenario_name(row.get("overrides") or {})
        chunks.append(f"Option {code} — {name}")
        for line in override_lines(row.get("overrides") or {}):
            chunks.append(f"- {line}")
        chunks.append("")
    return "\n".join(chunks).strip()


def scenario_tradeoffs(
    scenarios: list[dict[str, Any]],
    costs: list[dict[str, Any]],
    base: InjectionMoldSpecification | dict[str, Any],
) -> dict[str, Any]:
    """Deterministic configuration trade-offs. Never invent engineering conclusions."""
    confirmation = ADDITIONAL_TECHNICAL_CONFIRMATION
    if not scenarios or not costs:
        return {
            "lowest_cost_scenario_id": None,
            "best_value_scenario_id": None,
            "highest_capacity_scenario_id": None,
            "notes": [confirmation] if scenarios else [],
            "insufficient_information": bool(scenarios),
        }

    cost_by_id = {row.get("quotation_scenario_id"): row for row in costs if row.get("quotation_scenario_id")}
    priced = [row for row in scenarios if cost_by_id.get(row.get("id"))]
    notes: list[str] = []
    lowest_id = None
    best_value_id = None
    highest_id = None

    if priced:
        lowest = min(priced, key=lambda row: float(cost_by_id[row["id"]].get("target_amount") or 0))
        lowest_id = lowest["id"]
        notes.append(f"Lowest-cost configuration: {lowest.get('name') or english_scenario_name(lowest.get('overrides') or {})}.")

        def value_key(row: dict[str, Any]) -> tuple[float, float]:
            effective = effective_specification(base, row.get("overrides") or {})
            target = float(cost_by_id[row["id"]].get("target_amount") or 0)
            cavities = effective.cavity_count or 1
            return (target / max(cavities, 1), target)

        best = min(priced, key=value_key)
        best_value_id = best["id"]
        notes.append(
            f"Best-value configuration on a per-cavity reference-cost basis: {best.get('name') or english_scenario_name(best.get('overrides') or {})}."
        )

    capacity_ranked: list[tuple[int, int, dict[str, Any]]] = []
    for row in scenarios:
        effective = effective_specification(base, row.get("overrides") or {})
        cavities = effective.cavity_count or 0
        shots = effective.mold_life_shots or 0
        capacity_ranked.append((cavities, shots, row))
    if capacity_ranked:
        capacity_ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
        highest = capacity_ranked[0][2]
        highest_id = highest.get("id")
        notes.append(
            f"Highest-production-capacity configuration: {highest.get('name') or english_scenario_name(highest.get('overrides') or {})}."
        )

    cavity_rows = []
    for row in priced:
        effective = effective_specification(base, row.get("overrides") or {})
        if effective.cavity_count:
            cavity_rows.append((effective.cavity_count, float(cost_by_id[row["id"]].get("target_amount") or 0), row))
    unique_cavities = {item[0] for item in cavity_rows}
    if len(unique_cavities) >= 2:
        notes.append(
            "Whether additional cavities are economically justified depends on annual volume, cycle time, and mold price. "
            + confirmation
        )

    steels = set()
    lives = set()
    runners = set()
    for row in scenarios:
        effective = effective_specification(base, row.get("overrides") or {})
        if effective.mold_steel:
            steels.add(effective.mold_steel)
        if effective.mold_life_shots:
            lives.add(effective.mold_life_shots)
        if effective.runner_system:
            runners.add(effective.runner_system)
        elif effective.hot_runner is True:
            runners.add("hot")
        elif effective.hot_runner is False:
            runners.add("cold")
    if len(steels) >= 2 or (steels and len(lives) >= 2):
        notes.append(
            "A higher-grade steel is typically selected when mold-life expectations increase. "
            + confirmation
        )
    if "hot" in runners and "cold" in runners:
        notes.append(
            "A hot runner can reduce material waste and may improve cycle efficiency; whether it adds value depends on production volume. "
            + confirmation
        )

    notes.append(confirmation)
    # Deduplicate while preserving order
    unique_notes: list[str] = []
    for note in notes:
        if note not in unique_notes:
            unique_notes.append(note)
    return {
        "lowest_cost_scenario_id": lowest_id,
        "best_value_scenario_id": best_value_id,
        "highest_capacity_scenario_id": highest_id,
        "notes": unique_notes,
        "insufficient_information": True,
    }
