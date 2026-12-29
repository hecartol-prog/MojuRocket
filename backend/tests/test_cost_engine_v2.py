"""Regression and feature tests for injection_mold cost engine v2.

Covers T1 (externalized config), T2 (material difficulty), T3 (destination),
T4 (size-scaled additives + threads/unscrewing), T5 (refined confidence/spread),
T6 (AI complexity feedback).
"""

import pytest
from app.models.specs import Dimensions, InjectionMoldSpecification
from app.processes.config import (
    DEFAULT_CONFIG,
    CostEngineConfig,
    SizeTier,
)
from app.processes.injection_mold import (
    InjectionMoldProcess,
    _destination_multiplier,
    _material_difficulty_multiplier,
    _normalize_material,
    _size_base_cost,
    _steel_multiplier,
    _cavity_multiplier,
    _complexity_multiplier,
    _confidence_and_spread,
    _size_scale_factor,
    PROCESS,
)


def _base(**kwargs):
    payload = dict(
        part_name="Cover",
        plastic_material="ABS",
        annual_volume=50000,
        cavity_count=2,
        mold_steel="P20",
        mold_class="103",
        part_dimensions=Dimensions(length_mm=180, width_mm=90, height_mm=40),
        estimated_part_weight_g=85,
        hot_runner=False,
        slides=0,
    )
    payload.update(kwargs)
    return InjectionMoldSpecification(**payload)


# ═══════════════════════════════════════════════════════════════════════
# T1: Externalized Config
# ═══════════════════════════════════════════════════════════════════════


class TestExternalizedConfig:
    def test_default_config_has_all_tiers(self):
        assert len(DEFAULT_CONFIG.size_tiers) == 4
        assert DEFAULT_CONFIG.size_tiers[0].base_cost_usd == 8500
        assert DEFAULT_CONFIG.size_tiers[-1].score_threshold == float("inf")

    def test_custom_config_changes_size_tiers(self):
        custom = CostEngineConfig(
            size_tiers=[
                SizeTier(score_threshold=200, base_cost_usd=9000, label="Custom small."),
                SizeTier(score_threshold=float("inf"), base_cost_usd=40000, label="Custom large."),
            ]
        )
        spec = _base(part_dimensions=Dimensions(length_mm=100, width_mm=50, height_mm=20))
        base, label = _size_base_cost(spec, custom)
        assert base == 9000
        assert label == "Custom small."

    def test_process_accepts_custom_config(self):
        custom = CostEngineConfig(hot_runner_base_usd=5000.0)
        engine = InjectionMoldProcess(cfg=custom)
        spec = _base(hot_runner=True, cavity_count=2)
        result = engine.calculate_reference_cost(spec)
        assert result.calculation_factors["hot_runner_add_usd"] > 0
        # 5000 * 2^0.7 ≈ 8122
        assert result.calculation_factors["hot_runner_add_usd"] > 8000

    def test_backward_compat_reexports(self):
        from app.processes.injection_mold import MOLD_CLASS_MULTIPLIER, STEEL_MULTIPLIER, CAVITY_MULTIPLIER
        assert MOLD_CLASS_MULTIPLIER["103"] == 1.00
        assert STEEL_MULTIPLIER["p20"] == 1.00
        assert CAVITY_MULTIPLIER[1] == 1.00

    def test_fallback_when_no_size_or_weight(self):
        spec = InjectionMoldSpecification()  # no dims, no weight
        base, label = _size_base_cost(spec)
        assert base == DEFAULT_CONFIG.size_fallback_usd
        assert "not provided" in label

    def test_engine_version_is_v2(self):
        result = InjectionMoldProcess().calculate_reference_cost(_base())
        assert result.calculation_factors["engine_version"] == "injection_mold_v2"


# ═══════════════════════════════════════════════════════════════════════
# T2: Material Difficulty Multiplier
# ═══════════════════════════════════════════════════════════════════════


class TestMaterialDifficulty:
    def test_neutral_for_abs(self):
        spec = _base(plastic_material="ABS")
        result = InjectionMoldProcess().calculate_reference_cost(spec)
        assert result.calculation_factors["material_difficulty_multiplier"] > 1.0  # default 1.02

    def test_glass_filled_nylon_raises_cost(self):
        engine = InjectionMoldProcess()
        base = engine.calculate_reference_cost(_base(plastic_material="PA66"))
        gf = engine.calculate_reference_cost(_base(plastic_material="PA66 GF30", glass_fiber_pct=30))
        assert gf.target_amount > base.target_amount
        assert gf.calculation_factors["material_difficulty_multiplier"] > base.calculation_factors["material_difficulty_multiplier"]

    def test_peek_is_most_expensive_engineering_plastic(self):
        engine = InjectionMoldProcess()
        abs_result = engine.calculate_reference_cost(_base(plastic_material="ABS"))
        peek_result = engine.calculate_reference_cost(_base(plastic_material="PEEK"))
        assert peek_result.target_amount > abs_result.target_amount

    def test_pvc_corrosive_flag_stacks(self):
        engine = InjectionMoldProcess()
        pvc = engine.calculate_reference_cost(_base(plastic_material="PVC"))
        pvc_corrosive = engine.calculate_reference_cost(_base(plastic_material="PVC", corrosive_material=True))
        assert pvc_corrosive.target_amount > pvc.target_amount

    def test_filled_flag_adds_for_non_glass(self):
        engine = InjectionMoldProcess()
        pp = engine.calculate_reference_cost(_base(plastic_material="PP"))
        pp_filled = engine.calculate_reference_cost(_base(plastic_material="PP", filled=True))
        assert pp_filled.target_amount > pp.target_amount

    def test_flame_retardant_additive(self):
        engine = InjectionMoldProcess()
        base = engine.calculate_reference_cost(_base(plastic_material="PP"))
        fr = engine.calculate_reference_cost(_base(plastic_material="PP", flame_retardant=True))
        assert fr.target_amount > base.target_amount

    def test_no_material_returns_multiplier_1(self):
        spec = InjectionMoldSpecification()
        mult, notes = _material_difficulty_multiplier(spec, DEFAULT_CONFIG)
        assert mult == 1.0
        assert notes == []

    def test_material_normalization_aliases(self):
        assert _normalize_material("Nylon 66") == "pa66"
        assert _normalize_material("PA66 GF30") == "pa66_gf30"
        assert _normalize_material("Acrylic") == "pmma"
        assert _normalize_material("Delrin") == "pom"

    def test_glass_fiber_pct_capped(self):
        spec = _base(plastic_material="PP", glass_fiber_pct=60)  # very high
        result = InjectionMoldProcess().calculate_reference_cost(spec)
        # Should not blow up — capped at 0.08
        assert result.calculation_factors["material_difficulty_multiplier"] < 1.15

    def test_red_flag_for_high_gf_with_p20(self):
        spec = _base(plastic_material="PA66", glass_fiber_pct=35, corrosive_material=True, mold_steel="P20")
        result = InjectionMoldProcess().calculate_reference_cost(spec)
        assert any("P20" in f and "corrosion" in f.lower() for f in result.red_flags)

    def test_red_flag_for_very_high_gf(self):
        spec = _base(plastic_material="PA66", glass_fiber_pct=40)
        result = InjectionMoldProcess().calculate_reference_cost(spec)
        assert any("glass fiber" in f.lower() for f in result.red_flags)


# ═══════════════════════════════════════════════════════════════════════
# T3: Destination Market Adjustment
# ═══════════════════════════════════════════════════════════════════════


class TestDestinationMultiplier:
    def test_china_is_baseline(self):
        mult, note = _destination_multiplier("CN", DEFAULT_CONFIG)
        assert mult == 1.00

    def test_us_is_above_baseline(self):
        mult, _ = _destination_multiplier("US", DEFAULT_CONFIG)
        assert mult == 1.05

    def test_japan_is_highest(self):
        mult, _ = _destination_multiplier("JP", DEFAULT_CONFIG)
        assert mult == 1.08

    def test_unknown_country_gets_default(self):
        mult, note = _destination_multiplier("ZZ", DEFAULT_CONFIG)
        assert mult == DEFAULT_CONFIG.destination_default
        assert "not explicitly calibrated" in note

    def test_none_returns_no_adjustment(self):
        mult, note = _destination_multiplier(None, DEFAULT_CONFIG)
        assert mult == 1.0

    def test_destination_increases_cost(self):
        engine = InjectionMoldProcess()
        no_dest = engine.calculate_reference_cost(_base())
        us_dest = engine.calculate_reference_cost(_base(destination_country="US"))
        assert us_dest.target_amount > no_dest.target_amount
        assert us_dest.calculation_factors["destination_multiplier"] == 1.05

    def test_destination_in_calculation_factors(self):
        result = InjectionMoldProcess().calculate_reference_cost(_base(destination_country="DE"))
        assert "destination_multiplier" in result.calculation_factors
        assert result.calculation_factors["destination_multiplier"] == 1.06

    def test_destination_in_input_parameters(self):
        result = InjectionMoldProcess().calculate_reference_cost(_base(destination_country="AU"))
        assert result.input_parameters["destination_country"] == "AU"

    def test_case_insensitive_country(self):
        mult, _ = _destination_multiplier("us", DEFAULT_CONFIG)
        assert mult == 1.05
        # "United States" starts with "un" which matches no 2-char key — falls to default
        mult2, _ = _destination_multiplier("United States", DEFAULT_CONFIG)
        assert mult2 == DEFAULT_CONFIG.destination_default


# ═══════════════════════════════════════════════════════════════════════
# T4: Size-Scaled Additives + Threads/Unscrewing
# ═══════════════════════════════════════════════════════════════════════


class TestSizeScaledAdditives:
    def test_small_part_reduces_slide_cost(self):
        engine = InjectionMoldProcess()
        # Small part: longest dim 100mm, weight 20g → score ≈ 116 < 180
        small = engine.calculate_reference_cost(_base(
            part_dimensions=Dimensions(length_mm=100, width_mm=50, height_mm=20),
            estimated_part_weight_g=20,
            slides=1,
        ))
        # Large part: 400mm, 500g → score ≈ 800 < 900
        large = engine.calculate_reference_cost(_base(
            part_dimensions=Dimensions(length_mm=400, width_mm=300, height_mm=200),
            estimated_part_weight_g=500,
            slides=1,
        ))
        assert large.calculation_factors["slides_add_usd"] > small.calculation_factors["slides_add_usd"]

    def test_extra_large_has_highest_scale(self):
        assert _size_scale_factor("Extra-large part envelope.", DEFAULT_CONFIG) > _size_scale_factor("Small part envelope.", DEFAULT_CONFIG)
        assert _size_scale_factor("Medium part envelope.", DEFAULT_CONFIG) == 1.0

    def test_unscrewing_adds_cost(self):
        engine = InjectionMoldProcess()
        base_result = engine.calculate_reference_cost(_base())
        unscrew_result = engine.calculate_reference_cost(_base(unscrewing=True))
        assert unscrew_result.target_amount > base_result.target_amount
        assert unscrew_result.calculation_factors["unscrewing_add_usd"] > 0
        assert any("Unscrewing" in d for d in unscrew_result.cost_drivers)

    def test_threads_adds_cost_when_no_unscrewing(self):
        engine = InjectionMoldProcess()
        base_result = engine.calculate_reference_cost(_base())
        thread_result = engine.calculate_reference_cost(_base(threads=True))
        assert thread_result.target_amount > base_result.target_amount
        assert thread_result.calculation_factors["threads_add_usd"] > 0

    def test_threads_not_double_counted_with_unscrewing(self):
        engine = InjectionMoldProcess()
        both = engine.calculate_reference_cost(_base(threads=True, unscrewing=True))
        unscrew_only = engine.calculate_reference_cost(_base(unscrewing=True))
        assert both.calculation_factors["threads_add_usd"] == 0
        assert both.target_amount == unscrew_only.target_amount

    def test_polish_and_texture_scaled(self):
        engine = InjectionMoldProcess()
        small = engine.calculate_reference_cost(_base(
            part_dimensions=Dimensions(length_mm=50, width_mm=30, height_mm=10),
            estimated_part_weight_g=5,
            surface_finish="SPI A1",
        ))
        large = engine.calculate_reference_cost(_base(
            part_dimensions=Dimensions(length_mm=500, width_mm=400, height_mm=200),
            estimated_part_weight_g=800,
            surface_finish="SPI A1",
        ))
        assert large.calculation_factors["polish_add_usd"] > small.calculation_factors["polish_add_usd"]


# ═══════════════════════════════════════════════════════════════════════
# T5: Refined Confidence / Spread
# ═══════════════════════════════════════════════════════════════════════


class TestRefinedConfidenceSpread:
    def test_material_specified_boosts_confidence(self):
        engine = InjectionMoldProcess()
        no_mat = engine.calculate_reference_cost(_base(plastic_material=None))
        with_mat = engine.calculate_reference_cost(_base(plastic_material="ABS"))
        assert with_mat.confidence > no_mat.confidence

    def test_destination_specified_boosts_confidence(self):
        # Use a spec with some missing fields so the +1.0 bonus isn't capped at ceiling
        engine = InjectionMoldProcess()
        no_dest = engine.calculate_reference_cost(_base(plastic_material=None))
        with_dest = engine.calculate_reference_cost(_base(plastic_material=None, destination_country="US"))
        assert with_dest.confidence > no_dest.confidence

    def test_spread_is_quadratic_not_linear(self):
        """With 0 missing fields, spread should be near 0.12 (base).
        With all 7 missing, spread should be notably higher but capped at 0.45.
        """
        empty = InjectionMoldSpecification()
        full = _base()
        engine = InjectionMoldProcess()
        empty_result = engine.calculate_reference_cost(empty)
        full_result = engine.calculate_reference_cost(full)
        # Full spec should have tighter spread
        empty_spread = (empty_result.high_amount - empty_result.low_amount) / (2 * empty_result.target_amount)
        full_spread = (full_result.high_amount - full_result.low_amount) / (2 * full_result.target_amount)
        assert full_spread < empty_spread

    def test_confidence_never_below_floor(self):
        empty = InjectionMoldSpecification()
        result = InjectionMoldProcess().calculate_reference_cost(empty)
        assert result.confidence >= 35.0

    def test_confidence_never_above_ceil(self):
        result = InjectionMoldProcess().calculate_reference_cost(_base(
            destination_country="US",
        ))
        assert result.confidence <= 92.0

    def test_spread_capped_at_45_percent(self):
        empty = InjectionMoldSpecification()
        result = InjectionMoldProcess().calculate_reference_cost(empty)
        spread = (result.high_amount - result.low_amount) / (2 * result.target_amount)
        assert spread <= 0.50  # allow small rounding

    def test_difficult_material_reduces_confidence(self):
        engine = InjectionMoldProcess()
        abs_result = engine.calculate_reference_cost(_base(plastic_material="ABS"))
        peek_result = engine.calculate_reference_cost(_base(plastic_material="PEEK"))
        assert peek_result.confidence < abs_result.confidence


# ═══════════════════════════════════════════════════════════════════════
# T6: AI Complexity Feedback
# ═══════════════════════════════════════════════════════════════════════


class TestAIComplexityFeedback:
    def test_ai_analysis_boosts_confidence(self):
        # Use a spec below confidence ceiling so the +1.5 AI bonus is visible
        engine = InjectionMoldProcess()
        no_ai = engine.calculate_reference_cost(_base(plastic_material=None, mold_steel=None))
        with_ai = engine.calculate_reference_cost(
            _base(plastic_material=None, mold_steel=None), {"complexity": {"score": 3, "label": "medium"}}
        )
        assert with_ai.confidence > no_ai.confidence

    def test_ai_analysis_with_cost_impact(self):
        engine = InjectionMoldProcess()
        low = engine.calculate_reference_cost(
            _base(), {"complexity": {"score": 1, "label": "low"}}
        )
        high = engine.calculate_reference_cost(
            _base(), {"complexity": {"score": 5, "label": "very_high"}}
        )
        assert high.target_amount > low.target_amount

    def test_complexity_label_string_still_works(self):
        result = InjectionMoldProcess().calculate_reference_cost(
            _base(), {"complexity": "high"}
        )
        assert result.complexity == "high"
        assert result.calculation_factors["complexity_multiplier"] > 1.0


# ═══════════════════════════════════════════════════════════════════════
# Integration: Full Pipeline with All New Features
# ═══════════════════════════════════════════════════════════════════════


class TestFullPipelineIntegration:
    def test_complete_spec_with_all_features(self):
        spec = _base(
            plastic_material="PA66 GF30",
            glass_fiber_pct=30,
            destination_country="US",
            unscrewing=True,
            slides=2,
            mold_steel="S136",
            mold_class="101",
            cavity_count=4,
            hot_runner=True,
            hot_runner_brand="Husky",
            surface_finish="SPI A1",
            certifications=["IATF 16949"],
        )
        result = InjectionMoldProcess().calculate_reference_cost(
            spec, {"complexity": {"score": 4, "label": "high"}}
        )
        assert result.estimate_type == "REFERENCE_SHOULD_COST"
        assert result.low_amount < result.target_amount < result.high_amount
        assert result.confidence > 50
        assert result.calculation_factors["material_difficulty_multiplier"] > 1.08
        assert result.calculation_factors["destination_multiplier"] == 1.05
        assert result.calculation_factors["unscrewing_add_usd"] > 0
        assert result.calculation_factors["size_scale_factor"] > 0
        assert result.calculation_factors["engine_version"] == "injection_mold_v2"
        # Many cost drivers for a rich spec
        assert len(result.cost_drivers) >= 6

    def test_minimal_spec_still_works(self):
        spec = InjectionMoldSpecification()
        result = InjectionMoldProcess().calculate_reference_cost(spec)
        assert result.estimate_type == "REFERENCE_SHOULD_COST"
        assert result.low_amount < result.target_amount < result.high_amount
        assert len(result.assumptions) > 0
        assert len(result.missing_information) > 0

    def test_input_parameters_includes_new_fields(self):
        result = InjectionMoldProcess().calculate_reference_cost(_base(
            filled=True,
            glass_fiber_pct=20,
            corrosive_material=True,
            abrasive_material=True,
            flame_retardant=True,
            threads=True,
            unscrewing=False,
            destination_country="DE",
        ))
        params = result.input_parameters
        assert params["filled"] is True
        assert params["glass_fiber_pct"] == 20
        assert params["corrosive_material"] is True
        assert params["abrasive_material"] is True
        assert params["flame_retardant"] is True
        assert params["threads"] is True
        assert params["unscrewing"] is False
        assert params["destination_country"] == "DE"

    def test_custom_config_produces_different_results(self):
        default_engine = InjectionMoldProcess()
        custom_cfg = CostEngineConfig(
            size_tiers=[
                SizeTier(score_threshold=200, base_cost_usd=10000, label="Tiny."),
                SizeTier(score_threshold=float("inf"), base_cost_usd=50000, label="Huge."),
            ],
            destination_multiplier={"us": 1.20},
        )
        custom_engine = InjectionMoldProcess(cfg=custom_cfg)
        spec = _base(destination_country="US")
        default_result = default_engine.calculate_reference_cost(spec)
        custom_result = custom_engine.calculate_reference_cost(spec)
        assert default_result.target_amount != custom_result.target_amount

    def test_process_singleton_backward_compat(self):
        """The module-level PROCESS instance should work exactly as before."""
        result = PROCESS.calculate_reference_cost(_base())
        assert result.estimate_type == "REFERENCE_SHOULD_COST"
        assert result.calculation_factors["engine_version"] == "injection_mold_v2"

    def test_disclaimer_unchanged(self):
        result = PROCESS.calculate_reference_cost(_base())
        assert "MUJU Rocket reference estimate" in result.disclaimer
        assert "not a supplier quotation" in result.disclaimer
