"""Externalized calibration tables for the injection mold cost engine.

All multipliers and tier thresholds live here so they can be tuned,
versioned, and eventually loaded from database or admin UI without
touching calculation logic.
"""

from __future__ import annotations

from dataclasses import dataclass, field


# ── Size Base Cost Tiers ──────────────────────────────────────────────
# Each tier defines an upper bound for the composite score and the
# base cost in USD.  The score is: longest_dimension_mm + part_weight_g * 0.8
# Tiers are evaluated in order; the first matching tier wins.


@dataclass(frozen=True)
class SizeTier:
    score_threshold: float
    base_cost_usd: float
    label: str


DEFAULT_SIZE_TIERS: list[SizeTier] = [
    SizeTier(score_threshold=180, base_cost_usd=8500, label="Small part envelope."),
    SizeTier(score_threshold=420, base_cost_usd=14500, label="Medium part envelope."),
    SizeTier(score_threshold=900, base_cost_usd=23000, label="Large part envelope."),
    SizeTier(score_threshold=float("inf"), base_cost_usd=36000, label="Extra-large part envelope."),
]

# Fallback when neither dimensions nor weight are provided.
DEFAULT_SIZE_FALLBACK_USD: float = 16000.0
DEFAULT_SIZE_FALLBACK_LABEL: str = "Assumed medium envelope because size and weight were not provided."

# ── Mold Class Multipliers (SPI 101-105) ─────────────────────────────

MOLD_CLASS_MULTIPLIER: dict[str, float] = {
    "101": 1.60,
    "102": 1.35,
    "103": 1.00,
    "104": 0.85,
    "105": 0.70,
}

# ── Steel Grade Multipliers ─────────────────────────────────────────
# Keys matched longest-first against a normalized steel string.

STEEL_MULTIPLIER: dict[str, float] = {
    "p20": 1.00,
    "718h": 1.18,
    "718": 1.15,
    "nak80": 1.25,
    "s136": 1.35,
    "h13": 1.32,
    "1.2344": 1.30,
    "2344": 1.30,
    "1.2738": 1.18,
    "12738": 1.18,
    "1.2316": 1.35,
    "12316": 1.35,
    "1.2311": 1.00,
    "12311": 1.00,
}

# Default multiplier when steel is not specified.
STEEL_DEFAULT_MULTIPLIER: float = 1.05
# Fallback when steel is specified but not recognized.
STEEL_UNRECOGNIZED_MULTIPLIER: float = 1.08

# ── Cavity Multipliers ───────────────────────────────────────────────

CAVITY_MULTIPLIER: dict[int, float] = {
    1: 1.00,
    2: 1.35,
    4: 1.75,
    8: 2.40,
    16: 3.20,
    32: 4.40,
}
# Linear extrapolation rate per cavity beyond the highest known key.
CAVITY_EXTRAPOLATION_RATE: float = 0.08

# ── Complexity Multiplier ────────────────────────────────────────────
# Maps AI complexity score (1-5) to a multiplier via: intercept + slope * score
COMPLEXITY_INTERCEPT: float = 0.88
COMPLEXITY_SLOPE: float = 0.12
COMPLEXITY_SCORE_MIN: int = 1
COMPLEXITY_SCORE_MAX: int = 5

# ── Hot Runner ───────────────────────────────────────────────────────
HOT_RUNNER_BASE_USD: float = 2800.0
HOT_RUNNER_CAVITY_EXPONENT: float = 0.7
HOT_RUNNER_PREMIUM_BRANDS: list[str] = [
    "husky", "mold-masters", "moldmasters", "synventive",
]
HOT_RUNNER_PREMIUM_FACTOR: float = 1.35

# ── Flat Additive Items (per unit) ───────────────────────────────────
SLIDE_COST_USD: float = 1800.0
LIFTER_COST_USD: float = 1200.0
INSERT_COST_USD: float = 800.0
UNDERCUT_COST_USD: float = 1500.0
POLISH_COST_USD: float = 1800.0
TEXTURE_COST_USD: float = 1200.0

# ── Certification ────────────────────────────────────────────────────
CERTIFICATION_MULTIPLIER: float = 1.08
CERTIFICATION_KEYWORDS: list[str] = ["iatf", "medical", "iso 13485"]

# ── Confidence / Spread ──────────────────────────────────────────────
CONFIDENCE_BASE: float = 90.0
CONFIDENCE_PER_MISSING_FIELD: float = 8.0
CONFIDENCE_NO_DIMS_PENALTY: float = 6.0
CONFIDENCE_NO_RUNNER_PENALTY: float = 3.0
CONFIDENCE_FLOOR: float = 35.0
CONFIDENCE_CEIL: float = 92.0
SPREAD_BASE: float = 0.12
SPREAD_PER_MISSING_RATIO: float = 0.18
CRITICAL_FIELD_COUNT: int = 7

# ── Material Difficulty Multipliers ──────────────────────────────────
# Materials that accelerate tool wear or require special steel treatment.
MATERIAL_DIFFICULTY_MULTIPLIER: dict[str, float] = {
    # Glass-fiber filled nylons — very abrasive
    "pa66_gf": 1.08,
    "pa6_gf": 1.08,
    "pa66_gf30": 1.10,
    "pa6_gf30": 1.10,
    "pa66_gf15": 1.06,
    "pa6_gf15": 1.06,
    # Carbon fiber filled
    "pa66_cf": 1.10,
    "pa6_cf": 1.10,
    # Flame-retardant grades — corrosive to standard steels
    "abs_fr": 1.05,
    "pc_fr": 1.05,
    "pbt_fr": 1.05,
    # High-temperature engineering plastics
    "pps": 1.06,
    "pek": 1.08,
    "pei": 1.07,
    "peek": 1.10,
    "lcp": 1.08,
    # PVC family — corrosive
    "pvc": 1.06,
    "pvc_rigid": 1.08,
    "upvc": 1.08,
    # Transparent / optical — higher finish requirements
    "pmma": 1.05,
    "pc": 1.04,
    "ps_clear": 1.03,
    # High-wear materials
    "pom": 1.04,
    "acetal": 1.04,
}
# Default multiplier when material is specified but not in the table.
MATERIAL_DEFAULT_MULTIPLIER: float = 1.02

# Dynamic modifiers applied on top of the base material multiplier.
FILLED_ADDITIVE: float = 0.04  # generic filled (not glass/carbon)
GLASS_FIBER_PCT_RATE: float = 0.002  # per percentage point of glass fiber
GLASS_FIBER_PCT_CAP: float = 0.08  # maximum additive from glass fiber %
CORROSIVE_ADDITIVE: float = 0.05
ABRASIVE_ADDITIVE: float = 0.06
FLAME_RETARDANT_ADDITIVE: float = 0.03

# ── Market / Destination Adjustment ──────────────────────────────────
# Multiplier applied to final cost based on destination market.
# China base = 1.00; other markets reflect logistics, compliance, duty.
DESTINATION_MULTIPLIER: dict[str, float] = {
    # East Asia
    "cn": 1.00,
    "hk": 1.00,
    "tw": 1.02,
    "jp": 1.08,
    "kr": 1.06,
    # Southeast Asia
    "sg": 1.03,
    "my": 1.02,
    "th": 1.02,
    "vn": 1.01,
    "id": 1.02,
    "ph": 1.02,
    # Americas
    "us": 1.05,
    "ca": 1.05,
    "mx": 1.03,
    "br": 1.04,
    # Europe
    "de": 1.06,
    "fr": 1.06,
    "it": 1.05,
    "es": 1.05,
    "uk": 1.06,
    "pl": 1.04,
    "nl": 1.05,
    # Middle East & Africa
    "ae": 1.04,
    "sa": 1.04,
    "za": 1.05,
    # Oceania
    "au": 1.06,
    "nz": 1.07,
}
DESTINATION_DEFAULT_MULTIPLIER: float = 1.03

# ── Size-Scaled Additive Factors ─────────────────────────────────────
# Additive items scale with the size tier to reflect that larger molds
# require bigger slides, lifters, etc.
SIZE_TIER_SCALE_FACTOR: dict[str, float] = {
    "Small part envelope.": 0.80,
    "Medium part envelope.": 1.00,
    "Large part envelope.": 1.20,
    "Extra-large part envelope.": 1.45,
}

# ── Thread / Unscrewing Additives ────────────────────────────────────
UNSREWING_COST_USD: float = 3500.0
THREADS_COST_USD: float = 1200.0


@dataclass
class CostEngineConfig:
    """Single entry-point for all calibration values.

    Replace any field to customise the engine without editing
    calculation logic.  Frozen dataclass fields inside are safe
    to share across requests.
    """

    size_tiers: list[SizeTier] = field(default_factory=lambda: list(DEFAULT_SIZE_TIERS))
    size_fallback_usd: float = DEFAULT_SIZE_FALLBACK_USD
    size_fallback_label: str = DEFAULT_SIZE_FALLBACK_LABEL
    mold_class_multiplier: dict[str, float] = field(default_factory=lambda: dict(MOLD_CLASS_MULTIPLIER))
    steel_multiplier: dict[str, float] = field(default_factory=lambda: dict(STEEL_MULTIPLIER))
    steel_default: float = STEEL_DEFAULT_MULTIPLIER
    steel_unrecognized: float = STEEL_UNRECOGNIZED_MULTIPLIER
    cavity_multiplier: dict[int, float] = field(default_factory=lambda: dict(CAVITY_MULTIPLIER))
    cavity_extrapolation_rate: float = CAVITY_EXTRAPOLATION_RATE
    complexity_intercept: float = COMPLEXITY_INTERCEPT
    complexity_slope: float = COMPLEXITY_SLOPE
    complexity_score_min: int = COMPLEXITY_SCORE_MIN
    complexity_score_max: int = COMPLEXITY_SCORE_MAX
    hot_runner_base_usd: float = HOT_RUNNER_BASE_USD
    hot_runner_cavity_exponent: float = HOT_RUNNER_CAVITY_EXPONENT
    hot_runner_premium_brands: list[str] = field(default_factory=lambda: list(HOT_RUNNER_PREMIUM_BRANDS))
    hot_runner_premium_factor: float = HOT_RUNNER_PREMIUM_FACTOR
    slide_cost_usd: float = SLIDE_COST_USD
    lifter_cost_usd: float = LIFTER_COST_USD
    insert_cost_usd: float = INSERT_COST_USD
    undercut_cost_usd: float = UNDERCUT_COST_USD
    polish_cost_usd: float = POLISH_COST_USD
    texture_cost_usd: float = TEXTURE_COST_USD
    certification_multiplier: float = CERTIFICATION_MULTIPLIER
    certification_keywords: list[str] = field(default_factory=lambda: list(CERTIFICATION_KEYWORDS))
    confidence_base: float = CONFIDENCE_BASE
    confidence_per_missing: float = CONFIDENCE_PER_MISSING_FIELD
    confidence_no_dims_penalty: float = CONFIDENCE_NO_DIMS_PENALTY
    confidence_no_runner_penalty: float = CONFIDENCE_NO_RUNNER_PENALTY
    confidence_floor: float = CONFIDENCE_FLOOR
    confidence_ceil: float = CONFIDENCE_CEIL
    spread_base: float = SPREAD_BASE
    spread_per_missing_ratio: float = SPREAD_PER_MISSING_RATIO
    critical_field_count: int = CRITICAL_FIELD_COUNT
    # T2: Material
    material_difficulty: dict[str, float] = field(default_factory=lambda: dict(MATERIAL_DIFFICULTY_MULTIPLIER))
    material_default: float = MATERIAL_DEFAULT_MULTIPLIER
    filled_additive: float = FILLED_ADDITIVE
    glass_fiber_pct_rate: float = GLASS_FIBER_PCT_RATE
    glass_fiber_pct_cap: float = GLASS_FIBER_PCT_CAP
    corrosive_additive: float = CORROSIVE_ADDITIVE
    abrasive_additive: float = ABRASIVE_ADDITIVE
    flame_retardant_additive: float = FLAME_RETARDANT_ADDITIVE
    # T3: Destination
    destination_multiplier: dict[str, float] = field(default_factory=lambda: dict(DESTINATION_MULTIPLIER))
    destination_default: float = DESTINATION_DEFAULT_MULTIPLIER
    # T4: Size scaling + threads/unscrewing
    size_tier_scale_factor: dict[str, float] = field(default_factory=lambda: dict(SIZE_TIER_SCALE_FACTOR))
    unscrewing_cost_usd: float = UNSREWING_COST_USD
    threads_cost_usd: float = THREADS_COST_USD


# Module-level default instance — used by the cost engine unless overridden.
DEFAULT_CONFIG = CostEngineConfig()
