from __future__ import annotations

import math
from typing import Any

from app.models.rfq_intake import (
    CAVITY_REQUIREMENT_COUNT,
    resolve_mold_life_shots,
    spi_class_from_shots,
    steel_grade_from_preference,
)
from app.models.specs import CostBenchmark, InjectionMoldSpecification
from app.processes.base import ManufacturingProcess
from app.processes.config import DEFAULT_CONFIG, CostEngineConfig


# ── Re-export backward-compatible names ─────────────────────────────
# These allow existing imports (e.g. in tests) to keep working.
MOLD_CLASS_MULTIPLIER = DEFAULT_CONFIG.mold_class_multiplier
STEEL_MULTIPLIER = DEFAULT_CONFIG.steel_multiplier
CAVITY_MULTIPLIER = DEFAULT_CONFIG.cavity_multiplier


# ── Helper: normalize material name for lookup ─────────────────────

_MATERIAL_ALIASES: dict[str, str] = {
    # PA66 aliases
    "pa66": "pa66", "pa 66": "pa66", "nylon66": "pa66", "nylon 66": "pa66",
    "pa66gf": "pa66_gf", "pa66 gf": "pa66_gf", "pa66-gf": "pa66_gf",
    "pa66gf30": "pa66_gf30", "pa66 gf30": "pa66_gf30", "pa66-gf30": "pa66_gf30",
    "pa66gf15": "pa66_gf15", "pa66 gf15": "pa66_gf15", "pa66-gf15": "pa66_gf15",
    "pa66cf": "pa66_cf", "pa66 cf": "pa66_cf", "pa66-cf": "pa66_cf",
    # PA6 aliases
    "pa6": "pa6", "pa 6": "pa6", "nylon6": "pa6", "nylon 6": "pa6",
    "pa6gf": "pa6_gf", "pa6 gf": "pa6_gf", "pa6-gf": "pa6_gf",
    "pa6gf30": "pa6_gf30", "pa6 gf30": "pa6_gf30", "pa6-gf30": "pa6_gf30",
    "pa6gf15": "pa6_gf15", "pa6 gf15": "pa6_gf15", "pa6-gf15": "pa6_gf15",
    "pa6cf": "pa6_cf", "pa6 cf": "pa6_cf", "pa6-cf": "pa6_cf",
    # Flame retardant aliases
    "abs_fr": "abs_fr", "abs fr": "abs_fr", "abs-fr": "abs_fr",
    "fr_abs": "abs_fr", "fr-abs": "abs_fr",
    "pc_fr": "pc_fr", "pc fr": "pc_fr", "pc-fr": "pc_fr",
    "pbt_fr": "pbt_fr", "pbt fr": "pbt_fr", "pbt-fr": "pbt_fr",
    # PVC aliases
    "pvc": "pvc", "pvc_rigid": "pvc_rigid", "pvc rigid": "pvc_rigid",
    "rigid pvc": "pvc_rigid", "upvc": "upvc", "u-pvc": "upvc",
    # High-temp aliases
    "pps": "pps", "ppsu": "pps",  # PPSU is close enough
    "pek": "pek", "pekk": "pek",
    "pei": "pei", "ultramid": "pei",
    "peek": "peek", "paek": "peek",
    "lcp": "lcp", "liquid crystal polymer": "lcp",
    # Transparent
    "pmma": "pmma", "acrylic": "pmma",
    "pc": "pc", "polycarbonate": "pc",
    "ps_clear": "ps_clear", "ps clear": "ps_clear", "gpps": "ps_clear",
    # Wear
    "pom": "pom", "acetal": "acetal", "delrin": "pom", "copolymer": "pom",
}


def _normalize_material(material: str | None) -> str | None:
    """Normalize a plastic material string to a lookup key."""
    if not material:
        return None
    key = material.strip().lower().replace("  ", " ")
    # Direct match first
    if key in _MATERIAL_ALIASES:
        return _MATERIAL_ALIASES[key]
    # Strip fill descriptors for base match: "PA66 GF30" -> "pa66 gf30"
    compact = key.replace("-", " ").replace("_", " ")
    if compact in _MATERIAL_ALIASES:
        return _MATERIAL_ALIASES[compact]
    return key


def _material_difficulty_multiplier(
    spec: InjectionMoldSpecification,
    cfg: CostEngineConfig,
) -> tuple[float, list[str]]:
    """Compute a multiplier based on material properties.

    T2: Material difficulty — now uses plastic_material, filled,
    glass_fiber_pct, corrosive_material, abrasive_material, flame_retardant.
    """
    if not spec.plastic_material:
        return 1.0, []

    notes: list[str] = []
    normalized = _normalize_material(spec.plastic_material)

    # Base material lookup
    base_mult = cfg.material_difficulty.get(normalized, cfg.material_default)
    if normalized and normalized in cfg.material_difficulty:
        notes.append(f"Material difficulty factor: {spec.plastic_material} ({normalized}) = {base_mult:.2f}")
    elif normalized:
        notes.append(f"Material {spec.plastic_material} not in difficulty table; default {base_mult:.2f} applied.")

    total_mult = base_mult

    # Glass fiber percentage (overrides base if higher)
    if spec.glass_fiber_pct and spec.glass_fiber_pct > 0:
        gf_add = min(spec.glass_fiber_pct * cfg.glass_fiber_pct_rate, cfg.glass_fiber_pct_cap)
        total_mult += gf_add
        notes.append(f"Glass fiber {spec.glass_fiber_pct}% adds +{gf_add:.3f} to material multiplier.")
    elif spec.filled and normalized and "gf" not in normalized and "cf" not in normalized:
        # Generic filled (non-glass, non-carbon)
        total_mult += cfg.filled_additive
        notes.append(f"Filled material (non-glass/carbon) adds +{cfg.filled_additive:.2f}.")

    # Corrosive material flag
    if spec.corrosive_material:
        total_mult += cfg.corrosive_additive
        notes.append(f"Corrosive material flag adds +{cfg.corrosive_additive:.2f} (steel upgrade likely required).")

    # Abrasive material flag
    if spec.abrasive_material:
        total_mult += cfg.abrasive_additive
        notes.append(f"Abrasive material flag adds +{cfg.abrasive_additive:.2f} (surface treatment impact).")

    # Flame retardant flag
    if spec.flame_retardant and normalized and "fr" not in (normalized or ""):
        total_mult += cfg.flame_retardant_additive
        notes.append(f"Flame retardant flag adds +{cfg.flame_retardant_additive:.2f}.")

    return round(total_mult, 4), notes


def _destination_multiplier(
    destination_country: str | None,
    cfg: CostEngineConfig,
) -> tuple[float, str]:
    """T3: Market adjustment based on destination country."""
    if not destination_country:
        return 1.0, "No destination specified; no market adjustment applied."
    key = destination_country.strip().lower()[:2]
    mult = cfg.destination_multiplier.get(key, cfg.destination_default)
    if key in cfg.destination_multiplier:
        return mult, f"Destination {destination_country} (region {key.upper()}): {mult:.2f}x market adjustment."
    return mult, f"Destination {destination_country}: default {mult:.2f}x market adjustment (region not explicitly calibrated)."


def _size_scale_factor(size_label: str, cfg: CostEngineConfig) -> float:
    """T4: Return a scaling factor for additive items based on size tier."""
    return cfg.size_tier_scale_factor.get(size_label, 1.0)


def _longest_dimension_mm(spec: InjectionMoldSpecification) -> float | None:
    dims = spec.part_dimensions
    if not dims:
        return None
    values = [v for v in (dims.length_mm, dims.width_mm, dims.height_mm) if v is not None]
    return max(values) if values else None


def _size_base_cost(
    spec: InjectionMoldSpecification,
    cfg: CostEngineConfig | None = None,
) -> tuple[float, str]:
    if cfg is None:
        cfg = DEFAULT_CONFIG
    longest = _longest_dimension_mm(spec)
    weight = spec.estimated_part_weight_g
    if longest is None and weight is None:
        return cfg.size_fallback_usd, cfg.size_fallback_label
    score = 0.0
    if longest is not None:
        score += longest
    if weight is not None:
        score += weight * 0.8
    for tier in cfg.size_tiers:
        if score < tier.score_threshold:
            return tier.base_cost_usd, tier.label
    # Should not reach here if inf threshold is last, but safety fallback
    return cfg.size_tiers[-1].base_cost_usd, cfg.size_tiers[-1].label


def _cavity_multiplier(cavities: int | None, cfg: CostEngineConfig | None = None) -> float:
    if cfg is None:
        cfg = DEFAULT_CONFIG
    if not cavities or cavities < 1:
        return 1.0
    table = cfg.cavity_multiplier
    if cavities in table:
        return table[cavities]
    # interpolate between known points
    keys = sorted(table)
    for high in keys:
        if cavities <= high:
            low = max(k for k in keys if k <= cavities) if any(k <= cavities for k in keys) else keys[0]
            if low == high:
                return table[high]
            span = high - low
            ratio = (cavities - low) / span
            return table[low] + ratio * (table[high] - table[low])
    return table[keys[-1]] + (cavities - keys[-1]) * cfg.cavity_extrapolation_rate


def _steel_multiplier(steel: str | None, cfg: CostEngineConfig | None = None) -> float:
    if cfg is None:
        cfg = DEFAULT_CONFIG
    if not steel:
        return cfg.steel_default
    normalized = steel.lower().replace(" ", "").replace("-", "")
    compact = normalized.replace(".", "")
    for name, mult in sorted(cfg.steel_multiplier.items(), key=lambda item: len(item[0]), reverse=True):
        if name in normalized or name.replace(".", "") in compact:
            return mult
    return cfg.steel_unrecognized


def _prepare_spec_for_costing(
    spec: InjectionMoldSpecification,
    cfg: CostEngineConfig | None = None,
) -> tuple[InjectionMoldSpecification, list[str], dict[str, Any]]:
    """Map structured RFQ fields onto existing cost inputs. Do not invent extra multipliers."""
    if cfg is None:
        cfg = DEFAULT_CONFIG
    assumptions: list[str] = []
    meta: dict[str, Any] = {
        "mold_class_source": "specified" if spec.mold_class else None,
        "steel_source": "specified" if spec.mold_steel else None,
        "cavity_source_override": None,
        "uncalibrated_inferences": [],
        "mold_life_shots_resolved": None,
    }
    updates: dict[str, Any] = {}

    if spec.hot_runner is None and spec.runner_system == "hot":
        updates["hot_runner"] = True
        assumptions.append("Hot runner selected from runner-system preference.")
    elif spec.hot_runner is None and spec.runner_system == "cold":
        updates["hot_runner"] = False
        assumptions.append("Cold runner selected from runner-system preference.")

    if spec.cavity_count is None and spec.cavity_requirement in CAVITY_REQUIREMENT_COUNT:
        updates["cavity_count"] = CAVITY_REQUIREMENT_COUNT[spec.cavity_requirement]
        meta["cavity_source_override"] = "cavity_requirement_band"
        assumptions.append(
            f"Cavity count taken from cavity requirement band ({spec.cavity_requirement}) for costing only."
        )

    if not spec.mold_steel:
        preferred = steel_grade_from_preference(spec.steel_preference)
        if preferred:
            updates["mold_steel"] = preferred
            meta["steel_source"] = "preference"
        elif spec.steel_other:
            updates["mold_steel"] = spec.steel_other
            meta["steel_source"] = "preference"

    shots = resolve_mold_life_shots(spec)
    meta["mold_life_shots_resolved"] = shots
    if spec.mold_class is None and shots is not None:
        inferred_class = spi_class_from_shots(shots)
        updates["mold_class"] = inferred_class
        meta["mold_class_source"] = "inferred_from_mold_life"
        assumptions.append(
            f"Mold class {inferred_class} inferred from expected mold life using existing SPI class multipliers."
        )

    working_steel = updates.get("mold_steel") or spec.mold_steel
    if not working_steel and shots is not None:
        if shots <= 100_000:
            inferred_steel = "P20"
        elif shots >= 1_000_000:
            inferred_steel = "H13"
        else:
            inferred_steel = "718H"
        updates["mold_steel"] = inferred_steel
        meta["steel_source"] = "inferred_from_mold_life_uncalibrated"
        meta["uncalibrated_inferences"].append("steel_from_mold_life")
        assumptions.append(
            "Steel grade assumed from mold-life band; this mapping requires calibration against MUJU historical quotes."
        )

    construction = spec.mold_construction
    if construction in {"two_shot", "insert", "overmold"}:
        meta["uncalibrated_inferences"].append(f"construction_{construction}")
        assumptions.append(
            "Two-color / insert / overmold construction noted; cost impact requires calibration."
        )
    if spec.family_mold:
        meta["uncalibrated_inferences"].append("family_mold")
        assumptions.append("Family mold noted; cost impact requires calibration.")

    if updates:
        spec = spec.model_copy(update=updates)
    return spec, assumptions, meta


def _complexity_multiplier(
    analysis: dict[str, Any] | None,
    cfg: CostEngineConfig | None = None,
) -> tuple[float, str]:
    if cfg is None:
        cfg = DEFAULT_CONFIG
    if not analysis:
        return 1.0, "medium"
    complexity = analysis.get("complexity") or {}
    if isinstance(complexity, str):
        label = complexity.lower()
        score = {"low": 1, "medium": 3, "high": 4, "very_high": 5}.get(label, 3)
    else:
        score = int(complexity.get("score") or 3)
        label = str(complexity.get("label") or "medium")
    score = max(cfg.complexity_score_min, min(score, cfg.complexity_score_max))
    return cfg.complexity_intercept + cfg.complexity_slope * score, label


def _confidence_and_spread(
    spec: InjectionMoldSpecification,
    analysis: dict[str, Any] | None,
    target: float,
    material_mult: float,
    destination_mult: float,
    cfg: CostEngineConfig | None = None,
) -> tuple[float, float, float, float]:
    """T5: Refined confidence and spread calculation.

    Returns (confidence, spread, low, high).
    Confidence now accounts for:
      - Missing critical fields (weighted)
      - Absence of dimensions (heavier penalty)
      - Absence of runner system info
      - Material specified (bonus)
      - Destination specified (bonus)
      - How far material/destination multipliers deviate from 1.0 (uncertainty proxy)
    Spread uses a quadratic curve instead of linear, producing a
    narrower band for well-specified RFQs and wider for sparse ones.
    """
    if cfg is None:
        cfg = DEFAULT_CONFIG

    missing = spec.missing_critical_fields()
    missing_ratio = len(missing) / cfg.critical_field_count

    # --- Confidence ---
    confidence = cfg.confidence_base
    confidence -= cfg.confidence_per_missing * len(missing)

    if spec.part_dimensions is None:
        confidence -= cfg.confidence_no_dims_penalty
    if spec.hot_runner is None:
        confidence -= cfg.confidence_no_runner_penalty

    # Bonus for material info (T2)
    if spec.plastic_material:
        confidence += 2.0
    # Bonus for destination info (T3)
    if spec.destination_country:
        confidence += 1.0
    # Penalty for material multiplier uncertainty
    if material_mult > 1.04:
        confidence -= min((material_mult - 1.0) * 10, 4.0)
    # Penalty for destination uncertainty
    if destination_mult > 1.04:
        confidence -= min((destination_mult - 1.0) * 5, 2.0)

    # T6: AI analysis quality bonus — if AI provided a detailed analysis, slightly boost confidence
    if analysis and isinstance(analysis.get("complexity"), dict):
        ai_score = analysis["complexity"].get("score")
        if ai_score is not None and isinstance(ai_score, (int, float)):
            confidence += 1.5  # AI analysis adds structured data

    confidence = max(cfg.confidence_floor, min(confidence, cfg.confidence_ceil))

    # --- Spread (quadratic curve) ---
    # At missing_ratio=0: spread = SPREAD_BASE (12%)
    # At missing_ratio=1: spread = SPREAD_BASE + SPREAD_PER_MISSING_RATIO (30%)
    # Quadratic shape: rises slowly at first, accelerates for sparse specs
    spread = cfg.spread_base + cfg.spread_per_missing_ratio * (missing_ratio ** 1.4)

    # Widen spread if multipliers are uncertain
    mult_uncertainty = abs(material_mult - 1.0) + abs(destination_mult - 1.0)
    spread += mult_uncertainty * 0.5
    spread = min(spread, 0.45)  # cap at 45%

    low = round(target * (1 - spread), -2)
    high = round(target * (1 + spread), -2)
    target_rounded = round(target, -2)

    return round(confidence, 1), spread, float(low), float(target_rounded), float(high)


class InjectionMoldProcess(ManufacturingProcess):
    process_code = "injection_mold"
    display_name = "Injection Mold"
    spec_model = InjectionMoldSpecification

    def __init__(self, cfg: CostEngineConfig | None = None) -> None:
        self._cfg = cfg or DEFAULT_CONFIG

    def calculate_reference_cost(
        self,
        spec: InjectionMoldSpecification,
        analysis: dict[str, Any] | None = None,
    ) -> CostBenchmark:
        cfg = self._cfg
        original_class = spec.mold_class
        original_steel = spec.mold_steel
        original_cavities = spec.cavity_count
        spec, mapped_assumptions, mapping_meta = _prepare_spec_for_costing(spec, cfg)

        assumptions: list[str] = list(mapped_assumptions)
        drivers: list[str] = []
        red_flags: list[str] = []

        # ── Size base ────────────────────────────────────────────────
        base, size_note = _size_base_cost(spec, cfg)
        assumptions.append(size_note)
        size_scale = _size_scale_factor(size_note, cfg)

        # ── Mold class ───────────────────────────────────────────────
        mold_class = (spec.mold_class or "103").replace("SPI", "").strip()
        class_mult = cfg.mold_class_multiplier.get(mold_class, 1.0)
        if spec.mold_class is None:
            mapping_meta["mold_class_source"] = "default_103"
            assumptions.append("Mold class not specified; SPI 103 equivalent used.")
        else:
            drivers.append(f"Mold class {spec.mold_class}")

        # ── Steel ───────────────────────────────────────────────────
        steel_mult = _steel_multiplier(spec.mold_steel, cfg)
        if spec.mold_steel:
            drivers.append(f"Mold steel {spec.mold_steel}")
            if not mapping_meta.get("steel_source"):
                mapping_meta["steel_source"] = "specified"
        else:
            mapping_meta["steel_source"] = "default_mid_grade"
            assumptions.append("Mold steel not specified; mid-grade tool steel assumed.")

        # ── Cavities ────────────────────────────────────────────────
        cavities = spec.cavity_count
        if cavities is None and spec.annual_volume:
            if spec.annual_volume >= 500_000:
                cavities = 8
            elif spec.annual_volume >= 100_000:
                cavities = 4
            elif spec.annual_volume >= 20_000:
                cavities = 2
            else:
                cavities = 1
            cavity_source = "inferred_from_volume"
            assumptions.append(f"Cavity count inferred from annual volume as {cavities} for costing only — not an extracted specification.")
        elif cavities is None:
            cavities = 1
            cavity_source = "assumed_1"
            assumptions.append("Cavity count not specified; 1-cavity tooling assumed for costing only.")
        else:
            cavity_source = mapping_meta.get("cavity_source_override") or "specified"
            drivers.append(f"{cavities}-cavity layout")

        cav_mult = _cavity_multiplier(cavities, cfg)
        complexity_mult, complexity_label = _complexity_multiplier(analysis, cfg)

        # ── T2: Material difficulty multiplier ──────────────────────
        material_mult, material_notes = _material_difficulty_multiplier(spec, cfg)
        assumptions.extend(material_notes)
        if material_mult > 1.02:
            drivers.append(f"Material difficulty {material_mult:.2f}x ({spec.plastic_material})")

        # ── Core multiplicative cost ────────────────────────────────
        target = base * class_mult * steel_mult * cav_mult * complexity_mult * material_mult

        # ── Hot runner ──────────────────────────────────────────────
        hot_runner_add = 0.0
        if spec.hot_runner:
            hr = cfg.hot_runner_base_usd * (cavities ** cfg.hot_runner_cavity_exponent)
            if spec.hot_runner_brand:
                brand = spec.hot_runner_brand.lower()
                if any(b in brand for b in cfg.hot_runner_premium_brands):
                    hr *= cfg.hot_runner_premium_factor
                    drivers.append(f"Hot runner ({spec.hot_runner_brand})")
                else:
                    drivers.append(f"Hot runner ({spec.hot_runner_brand})")
            else:
                assumptions.append("Hot runner requested without brand; mid-tier manifold assumed.")
                drivers.append("Hot runner system")
            hot_runner_add = hr
            target += hr
        elif spec.hot_runner is None:
            assumptions.append("Runner system not specified; cold runner assumed.")

        # ── T4: Size-scaled additive items ───────────────────────────
        slides = spec.slides or 0
        lifters = spec.lifters or 0
        inserts = spec.inserts or 0

        slide_add = cfg.slide_cost_usd * slides * size_scale
        lifter_add = cfg.lifter_cost_usd * lifters * size_scale
        insert_add = cfg.insert_cost_usd * inserts * size_scale
        undercut_add = cfg.undercut_cost_usd * size_scale if spec.undercuts else 0.0
        polish_add = 0.0
        texture_add = 0.0

        if slides:
            target += slide_add
            drivers.append(f"{slides} slide(s)")
        if lifters:
            target += lifter_add
            drivers.append(f"{lifters} lifter(s)")
        if inserts:
            target += insert_add
            drivers.append(f"{inserts} insert(s)")
        if spec.undercuts:
            target += undercut_add
            drivers.append("Undercuts")

        # ── T4: Thread and unscrewing additives ─────────────────────
        if spec.unscrewing:
            unscrewing_add = cfg.unscrewing_cost_usd * size_scale
            target += unscrewing_add
            drivers.append("Unscrewing mechanism")
        else:
            unscrewing_add = 0.0

        if spec.threads and not spec.unscrewing:
            threads_add = cfg.threads_cost_usd * size_scale
            target += threads_add
            drivers.append("Molded-in threads")
        elif spec.threads and spec.unscrewing:
            threads_add = 0.0  # already covered by unscrewing
        else:
            threads_add = 0.0

        # ── Surface finish (polish / texture) ──────────────────────
        finish = (spec.surface_finish or "").upper()
        applied_polish = False
        if "A-1" in finish or "A1" in finish or "SPI A" in finish:
            polish_add = cfg.polish_cost_usd * size_scale
            target += polish_add
            drivers.append("High-polish SPI A finish")
            applied_polish = True
        elif spec.class_a_surface:
            polish_add = cfg.polish_cost_usd * size_scale
            target += polish_add
            drivers.append("High-polish SPI A finish")
            applied_polish = True
            assumptions.append("Class-A / high appearance mapped to the existing high-polish finish adder.")
        elif spec.texture:
            texture_add = cfg.texture_cost_usd * size_scale
            target += texture_add
            drivers.append(f"Texture: {spec.texture}")

        # ── Certification ───────────────────────────────────────────
        if spec.certifications:
            if any(kw in " ".join(c.lower() for c in spec.certifications) for kw in cfg.certification_keywords):
                target *= cfg.certification_multiplier
                drivers.append("Regulated-industry certifications")

        # ── T3: Destination market adjustment ───────────────────────
        dest_mult, dest_note = _destination_multiplier(spec.destination_country, cfg)
        assumptions.append(dest_note)
        if dest_mult != 1.0:
            target *= dest_mult
            drivers.append(f"Destination adjustment {dest_mult:.2f}x")

        # ── T5: Refined confidence and spread ───────────────────────
        confidence, spread, low, target_rounded, high = _confidence_and_spread(
            spec, analysis, target, material_mult, dest_mult, cfg
        )

        # ── Red flags ───────────────────────────────────────────────
        if spec.annual_volume and spec.annual_volume < 1000 and (spec.cavity_count or 1) > 4:
            red_flags.append("High cavity count vs low annual volume — tooling may be over-specified.")
        if spec.mold_class == "101" and spec.annual_volume and spec.annual_volume < 50000:
            red_flags.append("Class 101 tooling is unusual at this volume — confirm mold life requirement.")
        if spec.tight_tolerances or (
            spec.tolerance and any(t in spec.tolerance.lower() for t in ("±0.02", "+/-0.02", "0.01"))
        ):
            red_flags.append("Very tight tolerance will raise steel, machining, and tryout cost.")
        # T2 material red flags
        if spec.glass_fiber_pct and spec.glass_fiber_pct > 30:
            red_flags.append(f"High glass fiber content ({spec.glass_fiber_pct}%) will significantly accelerate mold wear.")
        if spec.corrosive_material and spec.mold_steel and spec.mold_steel.upper() == "P20":
            red_flags.append("Corrosive material with P20 steel — consider upgrading to S136 or stainless for corrosion resistance.")

        if not drivers:
            drivers.append("Base China tooling envelope for injection molds")

        input_parameters = {
            "part_name": spec.part_name,
            "plastic_material": spec.plastic_material,
            "material_grade": spec.material_grade,
            "resin_brand": spec.resin_brand,
            "annual_volume": spec.annual_volume,
            "cavity_count_specified": original_cavities,
            "cavity_requirement": spec.cavity_requirement,
            "cavities_used_for_calc": cavities,
            "cavity_source": cavity_source,
            "mold_steel": spec.mold_steel,
            "mold_steel_specified": original_steel,
            "steel_preference": spec.steel_preference,
            "mold_class_specified": original_class,
            "mold_class_used": mold_class,
            "mold_life": spec.mold_life,
            "mold_life_shots": spec.mold_life_shots,
            "mold_life_band": spec.mold_life_band,
            "mold_life_priority": spec.mold_life_priority,
            "runner_system": spec.runner_system,
            "hot_runner": spec.hot_runner,
            "hot_runner_brand": spec.hot_runner_brand,
            "hot_runner_gate_type": spec.hot_runner_gate_type,
            "mold_construction": spec.mold_construction,
            "family_mold": spec.family_mold,
            "customer_priorities": spec.customer_priorities,
            "slides": spec.slides,
            "lifters": spec.lifters,
            "inserts": spec.inserts,
            "undercuts": spec.undercuts,
            "surface_finish": spec.surface_finish,
            "texture": spec.texture,
            "class_a_surface": spec.class_a_surface,
            "tight_tolerances": spec.tight_tolerances,
            "certifications": spec.certifications,
            "part_dimensions": spec.part_dimensions.model_dump() if spec.part_dimensions else None,
            "estimated_part_weight_g": spec.estimated_part_weight_g,
            "has_supplier_quote": spec.has_supplier_quote,
            "buyer_confirmed_review": spec.buyer_confirmed_review,
            # T2 fields
            "filled": spec.filled,
            "glass_fiber_pct": spec.glass_fiber_pct,
            "flame_retardant": spec.flame_retardant,
            "corrosive_material": spec.corrosive_material,
            "abrasive_material": spec.abrasive_material,
            "threads": spec.threads,
            "unscrewing": spec.unscrewing,
            # T3 fields
            "destination_country": spec.destination_country,
        }
        calculation_factors = {
            "engine_version": "injection_mold_v2",
            "size_base_usd": base,
            "size_note": size_note,
            "size_scale_factor": size_scale,
            "class_multiplier": class_mult,
            "steel_multiplier": steel_mult,
            "cavity_multiplier": cav_mult,
            "complexity_multiplier": complexity_mult,
            "complexity_label": complexity_label,
            "material_difficulty_multiplier": material_mult,
            "destination_multiplier": dest_mult,
            "hot_runner_add_usd": hot_runner_add,
            "slides_add_usd": slide_add,
            "lifters_add_usd": lifter_add,
            "inserts_add_usd": insert_add,
            "undercut_add_usd": undercut_add,
            "unscrewing_add_usd": unscrewing_add,
            "threads_add_usd": threads_add,
            "polish_add_usd": polish_add,
            "texture_add_usd": texture_add,
            "missing_ratio": len(spec.missing_critical_fields()) / cfg.critical_field_count,
            "spread": spread,
            "target_before_round": target,
            "life_cost_impact": "spi_class_multipliers",
            "mold_life_shots_resolved": mapping_meta.get("mold_life_shots_resolved"),
            "mold_class_source": mapping_meta.get("mold_class_source"),
            "steel_source": mapping_meta.get("steel_source"),
            "uncalibrated_inferences": mapping_meta.get("uncalibrated_inferences") or [],
            "class_a_polish_applied": applied_polish,
        }

        return CostBenchmark(
            low_amount=low,
            target_amount=target_rounded,
            high_amount=high,
            confidence=confidence,
            complexity=complexity_label,
            cost_drivers=drivers,
            assumptions=assumptions,
            missing_information=spec.missing_critical_fields(),
            red_flags=red_flags,
            input_parameters=input_parameters,
            calculation_factors=calculation_factors,
        )


PROCESS = InjectionMoldProcess()
