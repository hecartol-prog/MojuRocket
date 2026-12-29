from app.models.specs import Dimensions, InjectionMoldSpecification
from app.processes.injection_mold import InjectionMoldProcess


def test_reference_cost_is_not_a_factory_quote():
    spec = InjectionMoldSpecification(
        part_name="Cover",
        plastic_material="ABS",
        annual_volume=50000,
        cavity_count=2,
        mold_steel="P20",
        mold_class="103",
        part_dimensions=Dimensions(length_mm=180, width_mm=90, height_mm=40),
        estimated_part_weight_g=85,
        hot_runner=True,
        slides=1,
    )
    result = InjectionMoldProcess().calculate_reference_cost(spec, {"complexity": {"score": 3, "label": "medium"}})
    assert result.estimate_type == "REFERENCE_SHOULD_COST"
    assert result.low_amount < result.target_amount < result.high_amount
    assert 35 <= result.confidence <= 92
    assert any("Hot runner" in d for d in result.cost_drivers)


def test_missing_fields_widen_range_and_lower_confidence():
    empty = InjectionMoldSpecification()
    filled = InjectionMoldSpecification(
        part_name="Gear",
        plastic_material="PA66",
        annual_volume=200000,
        cavity_count=4,
        mold_steel="S136",
        mold_class="101",
        part_dimensions=Dimensions(length_mm=40, width_mm=40, height_mm=15),
        estimated_part_weight_g=12,
        hot_runner=True,
    )
    engine = InjectionMoldProcess()
    a = engine.calculate_reference_cost(empty)
    b = engine.calculate_reference_cost(filled)
    assert a.high_amount / a.low_amount > b.high_amount / b.low_amount
    assert a.confidence < b.confidence
    assert "part_name" in a.missing_information


def test_does_not_hallucinate_blank_spec_fields():
    spec = InjectionMoldSpecification()
    assert spec.part_name is None
    assert spec.plastic_material is None
    assert spec.cavity_count is None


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


def test_material_and_steel_changes_move_the_range():
    engine = InjectionMoldProcess()
    p20 = engine.calculate_reference_cost(_base(mold_steel="P20"))
    s136 = engine.calculate_reference_cost(_base(mold_steel="S136"))
    assert s136.target_amount > p20.target_amount
    assert p20.calculation_factors["steel_multiplier"] == 1.0
    assert s136.calculation_factors["steel_multiplier"] > 1.0


def test_cavity_and_slide_and_hot_runner_changes():
    engine = InjectionMoldProcess()
    one = engine.calculate_reference_cost(_base(cavity_count=1, hot_runner=False, slides=0))
    two = engine.calculate_reference_cost(_base(cavity_count=2, hot_runner=False, slides=0))
    slides = engine.calculate_reference_cost(_base(cavity_count=2, hot_runner=False, slides=2))
    hot = engine.calculate_reference_cost(_base(cavity_count=2, hot_runner=True, slides=0))
    assert two.target_amount > one.target_amount
    assert slides.target_amount > two.target_amount
    assert hot.target_amount > two.target_amount
    assert slides.calculation_factors["slides_add_usd"] == 3600


def test_complexity_changes_and_audit_trail():
    engine = InjectionMoldProcess()
    low = engine.calculate_reference_cost(_base(), {"complexity": {"score": 1, "label": "low"}})
    high = engine.calculate_reference_cost(_base(), {"complexity": {"score": 5, "label": "high"}})
    assert high.target_amount > low.target_amount
    assert low.calculation_factors["complexity_multiplier"] < high.calculation_factors["complexity_multiplier"]
    assert "cavity_count_specified" in low.input_parameters
    assert "This is a MUJU Rocket reference estimate" in low.disclaimer
