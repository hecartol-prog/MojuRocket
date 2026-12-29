from app.models.rfq_intake import (
    BUYER_ENTERED,
    compute_rfq_completeness,
    merge_buyer_over_extracted,
)
from app.models.specs import Dimensions, InjectionMoldSpecification
from app.processes.injection_mold import InjectionMoldProcess


def test_empty_spec_still_valid_with_extended_fields():
    spec = InjectionMoldSpecification()
    assert spec.part_name is None
    assert spec.mold_life_band is None
    assert spec.customer_priorities == []
    assert spec.missing_critical_fields()


def test_buyer_values_win_and_conflicts_are_recorded():
    extracted = {
        "plastic_material": "ABS",
        "cavity_count": 2,
        "mold_steel": "P20",
        "part_dimensions": {"length_mm": 100, "width_mm": 40, "height_mm": 20},
    }
    buyer = InjectionMoldSpecification(
        plastic_material="PC/ABS",
        cavity_count=4,
        mold_life_band="500k",
        part_dimensions=Dimensions(length_mm=120, width_mm=None, height_mm=None),
    )
    merged, conflicts = merge_buyer_over_extracted(extracted, buyer)
    assert merged["plastic_material"] == "PC/ABS"
    assert merged["cavity_count"] == 4
    assert merged["mold_steel"] == "P20"
    assert merged["mold_life_band"] == "500k"
    assert merged["part_dimensions"]["length_mm"] == 120
    assert merged["part_dimensions"]["width_mm"] == 40
    fields = {item["field"] for item in conflicts}
    assert "plastic_material" in fields
    assert "cavity_count" in fields
    assert "part_dimensions.length_mm" in fields
    assert all(item["resolution"] == BUYER_ENTERED for item in conflicts)


def test_completeness_is_weighted_not_a_field_count():
    thin = InjectionMoldSpecification(part_name="Cover", industry="automotive")
    rich = InjectionMoldSpecification(
        part_name="Cover",
        plastic_material="ABS",
        annual_volume=80000,
        cavity_requirement="4",
        mold_life_band="500k",
        runner_system="hot",
        mold_steel="S136",
        estimated_part_weight_g=40,
        cosmetic_part=True,
        slides=1,
    )
    a = compute_rfq_completeness(thin)
    b = compute_rfq_completeness(rich)
    assert a["score"] < 40
    assert a["level"] == "basic"
    assert "mold_life" in a["missing_high_impact"]
    assert a["recommend_before_cost"] is True
    assert b["score"] > a["score"]
    assert b["level"] in {"sourcing", "detailed"}
    assert b["recommend_before_cost"] is False
    assert b["score"] == sum(b["weights"][k] for k, ok in b["coverage"].items() if ok)


def test_mold_life_moves_cost_via_existing_spi_class():
    engine = InjectionMoldProcess()
    prototype = engine.calculate_reference_cost(
        InjectionMoldSpecification(
            part_name="Cover",
            plastic_material="ABS",
            annual_volume=50000,
            cavity_count=2,
            mold_steel="P20",
            mold_life_band="prototype",
            part_dimensions=Dimensions(length_mm=180, width_mm=90, height_mm=40),
            estimated_part_weight_g=85,
        )
    )
    million = engine.calculate_reference_cost(
        InjectionMoldSpecification(
            part_name="Cover",
            plastic_material="ABS",
            annual_volume=50000,
            cavity_count=2,
            mold_steel="P20",
            mold_life_band="1m_plus",
            part_dimensions=Dimensions(length_mm=180, width_mm=90, height_mm=40),
            estimated_part_weight_g=85,
        )
    )
    assert million.target_amount > prototype.target_amount
    assert prototype.calculation_factors["class_multiplier"] == 0.70
    assert million.calculation_factors["class_multiplier"] == 1.60
    assert prototype.calculation_factors["mold_class_source"] == "inferred_from_mold_life"
    assert million.calculation_factors["life_cost_impact"] == "spi_class_multipliers"
    assert any("SPI class multipliers" in item for item in prototype.assumptions)


def test_explicit_mold_class_is_not_overwritten_by_life():
    engine = InjectionMoldProcess()
    result = engine.calculate_reference_cost(
        InjectionMoldSpecification(
            part_name="Cover",
            plastic_material="ABS",
            cavity_count=1,
            mold_steel="P20",
            mold_class="103",
            mold_life_band="1m_plus",
        )
    )
    assert result.input_parameters["mold_class_used"] == "103"
    assert result.calculation_factors["mold_class_source"] == "specified"


def test_718h_is_not_matched_as_718():
    engine = InjectionMoldProcess()
    steel_718 = engine.calculate_reference_cost(InjectionMoldSpecification(mold_steel="718", cavity_count=1))
    steel_718h = engine.calculate_reference_cost(InjectionMoldSpecification(mold_steel="718H", cavity_count=1))
    steel_12738 = engine.calculate_reference_cost(InjectionMoldSpecification(mold_steel="1.2738", cavity_count=1))
    assert steel_718.calculation_factors["steel_multiplier"] == 1.15
    assert steel_718h.calculation_factors["steel_multiplier"] == 1.18
    assert steel_12738.calculation_factors["steel_multiplier"] == 1.18


def test_uncalibrated_steel_inference_is_flagged():
    result = InjectionMoldProcess().calculate_reference_cost(
        InjectionMoldSpecification(mold_life_band="500k", cavity_count=2)
    )
    assert result.calculation_factors["steel_source"] == "inferred_from_mold_life_uncalibrated"
    assert "steel_from_mold_life" in result.calculation_factors["uncalibrated_inferences"]
    assert any("requires calibration" in item for item in result.assumptions)
