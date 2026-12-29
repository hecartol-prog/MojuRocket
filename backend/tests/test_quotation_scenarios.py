from app.engines.comparison import compare_quotes_by_scenario, compare_quotes_to_reference
from app.models.quotation_scenarios import (
    ADDITIONAL_TECHNICAL_CONFIRMATION,
    MAX_SCENARIOS,
    ScenarioValidationError,
    TooManyScenariosError,
    canonicalize_overrides,
    cartesian_combinations,
    effective_specification,
    english_scenario_name,
    matching_specification,
    overrides_hash,
    scenario_code_for_index,
    scenario_tradeoffs,
    select_combinations,
    supplier_rfq_options_block,
    validate_scenario_drafts,
)
from app.models.specs import Dimensions, InjectionMoldSpecification
from app.processes.injection_mold import InjectionMoldProcess


def _base(**kwargs):
    payload = dict(
        part_name="Cover",
        plastic_material="ABS",
        annual_volume=500000,
        cavity_count=4,
        mold_steel="P20",
        steel_preference="p20",
        mold_class="103",
        part_dimensions=Dimensions(length_mm=120, width_mm=80, height_mm=30),
        estimated_part_weight_g=85,
        runner_system="hot",
        hot_runner=True,
        hot_runner_brand="Yudo",
        hot_runner_gate_type="valve",
        hot_runner_drop_count=4,
        surface_finish="Class A",
    )
    payload.update(kwargs)
    return InjectionMoldSpecification(**payload)


def test_single_configuration_cost_matches_existing_engine():
    spec = _base()
    engine = InjectionMoldProcess()
    direct = engine.calculate_reference_cost(spec)
    via_effective = engine.calculate_reference_cost(effective_specification(spec, {}))
    assert via_effective.estimate_type == "REFERENCE_SHOULD_COST"
    assert via_effective.target_amount == direct.target_amount
    assert via_effective.low_amount == direct.low_amount
    assert via_effective.high_amount == direct.high_amount


def test_four_vs_eight_cavities_two_scenarios():
    combos = cartesian_combinations({"cavity_count": [4, 8]})
    assert len(combos) == 2
    drafts = validate_scenario_drafts([{"overrides": row} for row in combos])
    assert [row["scenario_code"] for row in drafts] == ["A", "B"]
    names = {row["name"] for row in drafts}
    assert "4 Cavities" in names
    assert "8 Cavities" in names
    engine = InjectionMoldProcess()
    base = _base()
    four = engine.calculate_reference_cost(effective_specification(base, combos[0]))
    eight = engine.calculate_reference_cost(effective_specification(base, combos[1]))
    assert eight.target_amount > four.target_amount
    assert four.input_parameters.get("cavity_count") == 4 or four.calculation_factors
    assert base.cavity_count == 4


def test_cavities_times_runner_four_scenarios():
    combos = cartesian_combinations({"cavity_count": [4, 8], "runner_system": ["hot", "cold"]})
    assert len(combos) == 4
    hashes = [overrides_hash(row) for row in combos]
    assert len(set(hashes)) == 4


def test_cavities_runner_steel_eight_scenarios():
    combos = cartesian_combinations(
        {"cavity_count": [4, 8], "runner_system": ["hot", "cold"], "steel_preference": ["p20", "s136"]}
    )
    assert len(combos) == 8
    names = [english_scenario_name(row) for row in combos]
    assert "4 Cavities · Hot Runner · P20" in names
    assert "8 Cavities · Cold Runner · S136" in names


def test_eight_generated_two_removed_leaves_six():
    combos = cartesian_combinations(
        {"cavity_count": [4, 8], "runner_system": ["hot", "cold"], "steel_preference": ["p20", "s136"]}
    )
    assert len(combos) == 8
    drop = {
        overrides_hash({"cavity_count": 4, "runner_system": "cold", "steel_preference": "s136"}),
        overrides_hash({"cavity_count": 8, "runner_system": "cold", "steel_preference": "s136"}),
    }
    keep = [overrides_hash(row) for row in combos if overrides_hash(row) not in drop]
    selected = select_combinations(combos, keep)
    assert len(selected) == 6
    persisted = validate_scenario_drafts([{"overrides": row} for row in selected])
    assert len(persisted) == 6
    assert [row["sort_order"] for row in persisted] == list(range(6))


def test_hot_runner_fields_do_not_contaminate_cold_scenario():
    base = _base(hot_runner_brand="Yudo", hot_runner_gate_type="valve", hot_runner_drop_count=8, runner_system="hot")
    cold = effective_specification(base, {"cavity_count": 4, "runner_system": "cold"})
    hot = effective_specification(base, {"cavity_count": 8, "runner_system": "hot"})
    assert base.hot_runner_brand == "Yudo"
    assert cold.hot_runner is False
    assert cold.runner_system == "cold"
    assert cold.hot_runner_brand is None
    assert cold.hot_runner_gate_type is None
    assert cold.hot_runner_drop_count is None
    assert hot.hot_runner is True
    assert hot.hot_runner_brand == "Yudo"
    assert hot.cavity_count == 8
    assert cold.plastic_material == "ABS"
    assert cold.annual_volume == 500000


def test_historical_empty_overrides_equal_base_costing():
    spec = InjectionMoldSpecification(part_name="Legacy", cavity_count=2, mold_steel="P20")
    effective = effective_specification(spec, None)
    assert effective.part_name == "Legacy"
    assert effective.cavity_count == 2
    engine = InjectionMoldProcess()
    assert engine.calculate_reference_cost(effective).target_amount == engine.calculate_reference_cost(spec).target_amount


def test_base_spec_edit_does_not_lose_overrides():
    base = _base(plastic_material="ABS", annual_volume=500000)
    overrides = {"cavity_count": 8, "steel_preference": "s136"}
    first = effective_specification(base, overrides)
    edited = base.model_copy(update={"plastic_material": "PC", "annual_volume": 750000, "surface_finish": "SPI A2"})
    second = effective_specification(edited, overrides)
    assert first.plastic_material == "ABS"
    assert second.plastic_material == "PC"
    assert second.annual_volume == 750000
    assert second.surface_finish == "SPI A2"
    assert second.cavity_count == 8
    assert second.mold_steel == "S136"
    assert canonicalize_overrides(overrides)["cavity_count"] == 8


def test_too_many_combinations_are_not_silently_truncated():
    combos = cartesian_combinations(
        {
            "cavity_count": [2, 4, 8, 16],
            "runner_system": ["hot", "cold"],
            "steel_preference": ["p20", "s136"],
        }
    )
    assert len(combos) == 16
    try:
        select_combinations(combos, None)
        assert False, "expected TooManyScenariosError"
    except TooManyScenariosError as exc:
        assert exc.count == 16
        assert exc.maximum == MAX_SCENARIOS
        assert "16 quotation configurations" in str(exc)
        assert str(MAX_SCENARIOS) in str(exc)


def test_validation_rejects_duplicates_and_invalid_values():
    try:
        validate_scenario_drafts(
            [
                {"overrides": {"cavity_count": 4}},
                {"overrides": {"cavity_count": 4, "cavity_requirement": "4"}},
            ]
        )
        assert False, "expected duplicate error"
    except ScenarioValidationError:
        pass
    try:
        canonicalize_overrides({"cavity_count": 0})
        assert False
    except ScenarioValidationError:
        pass
    try:
        canonicalize_overrides({"mold_life_shots": -1})
        assert False
    except ScenarioValidationError:
        pass
    try:
        canonicalize_overrides({"steel_preference": "other"})
        assert False
    except ScenarioValidationError:
        pass
    other = canonicalize_overrides({"steel_preference": "other", "steel_other": "Custom 1.2316"})
    assert other["mold_steel"] == "Custom 1.2316"


def test_matching_uses_union_of_hot_runner_and_max_cavities():
    base = _base(hot_runner=False, runner_system="cold", cavity_count=4)
    drafts = validate_scenario_drafts(
        [
            {"overrides": {"cavity_count": 4, "runner_system": "cold"}},
            {"overrides": {"cavity_count": 8, "runner_system": "hot"}},
        ]
    )
    matched = matching_specification(base, drafts)
    assert matched.hot_runner is True
    assert matched.cavity_count == 8
    assert base.hot_runner is False
    assert base.cavity_count == 4


def test_supplier_rfq_block_lists_each_option():
    drafts = validate_scenario_drafts(
        [
            {"overrides": {"cavity_count": 4, "runner_system": "hot", "steel_preference": "p20"}},
            {"overrides": {"cavity_count": 8, "runner_system": "cold", "steel_preference": "s136"}},
        ]
    )
    block = supplier_rfq_options_block(drafts)
    assert "REQUESTED QUOTATION OPTIONS" in block
    assert "Option A" in block
    assert "Option B" in block
    assert "4" in block
    assert "Hot runner" in block
    assert "P20" in block
    assert "S136" in block
    assert "each requested configuration separately" in block.lower()


def test_not_quoted_never_becomes_zero():
    scenarios = [
        {"id": "s1", "scenario_code": "A", "name": "4 Cavities · Hot Runner · P20"},
        {"id": "s2", "scenario_code": "B", "name": "8 Cavities · Hot Runner · P20"},
        {"id": "s3", "scenario_code": "C", "name": "4 Cavities · Cold Runner · S136"},
        {"id": "s4", "scenario_code": "D", "name": "8 Cavities · Cold Runner · S136"},
    ]
    quotes = [
        {"supplier_id": "a", "quotation_scenario_id": "s1", "mold_price": 8500},
        {"supplier_id": "a", "quotation_scenario_id": "s2", "mold_price": 11800},
        {"supplier_id": "a", "quotation_scenario_id": "s3", "mold_price": 7900},
        {"supplier_id": "b", "quotation_scenario_id": "s1", "mold_price": 9100},
        {"supplier_id": "b", "quotation_scenario_id": "s2", "mold_price": 12400},
    ]
    references = {
        "s1": {"low_amount": 7000, "target_amount": 8500, "high_amount": 10000, "currency": "USD"},
        "s2": {"low_amount": 10000, "target_amount": 12000, "high_amount": 14000, "currency": "USD"},
        "s3": {"low_amount": 6500, "target_amount": 8000, "high_amount": 9500, "currency": "USD"},
        "s4": {"low_amount": 9000, "target_amount": 11000, "high_amount": 13000, "currency": "USD"},
    }
    result = compare_quotes_by_scenario(
        quotes,
        references,
        scenarios,
        {"a": {"company_name": "Factory A"}, "b": {"company_name": "Factory B"}},
        supplier_ids=["a", "b"],
    )
    by_id = {group["quotation_scenario_id"]: group for group in result["groups"]}
    four_hot = {row["name"]: row for row in by_id["s1"]["rows"]}
    assert four_hot["Factory A"]["mold_price"] == 8500
    assert four_hot["Factory B"]["mold_price"] == 9100
    eight_hot = {row["name"]: row for row in by_id["s2"]["rows"]}
    assert eight_hot["Factory A"]["mold_price"] == 11800
    missing = {row["name"]: row for row in by_id["s4"]["rows"]}
    assert missing["Factory A"]["position"] == "not_quoted"
    assert missing["Factory A"]["mold_price"] is None
    assert missing["Factory A"]["mold_price"] != 0
    assert missing["Factory B"]["position"] == "not_quoted"
    # 4-cavity prices must not appear in the 8-cavity group
    eight_prices = {row["mold_price"] for row in by_id["s2"]["rows"] if row["mold_price"] is not None}
    assert 8500 not in eight_prices
    assert 9100 not in eight_prices


def test_legacy_comparison_unchanged_without_scenarios():
    reference = {"low_amount": 14500, "target_amount": 17100, "high_amount": 19800}
    quotes = [
        {"supplier_id": "a", "supplier_name": "Factory A", "mold_price": 15900, "anomalies": []},
    ]
    result = compare_quotes_to_reference(quotes, reference)
    assert result["rows"][0]["position"] == "within_range"


def test_tradeoffs_require_confirmation_and_do_not_invent_claims():
    scenarios = [
        {
            "id": "s1",
            "name": "4 Cavities · Cold Runner · P20",
            "overrides": {"cavity_count": 4, "runner_system": "cold", "steel_preference": "p20"},
        },
        {
            "id": "s2",
            "name": "8 Cavities · Hot Runner · S136",
            "overrides": {
                "cavity_count": 8,
                "runner_system": "hot",
                "steel_preference": "s136",
                "mold_life_shots": 1_000_000,
            },
        },
    ]
    costs = [
        {"quotation_scenario_id": "s1", "target_amount": 9000, "low_amount": 8000, "high_amount": 10000},
        {"quotation_scenario_id": "s2", "target_amount": 16000, "low_amount": 14000, "high_amount": 18000},
    ]
    result = scenario_tradeoffs(scenarios, costs, _base())
    assert result["lowest_cost_scenario_id"] == "s1"
    assert result["highest_capacity_scenario_id"] == "s2"
    assert any(ADDITIONAL_TECHNICAL_CONFIRMATION in note for note in result["notes"])
    assert result["insufficient_information"] is True
    joined = " ".join(result["notes"]).lower()
    assert "guaranteed" not in joined
    assert "will last" not in joined


def test_scenario_codes_and_names_are_human_readable():
    assert scenario_code_for_index(0) == "A"
    assert scenario_code_for_index(25) == "Z"
    assert scenario_code_for_index(26) == "AA"
    name = english_scenario_name(
        {"cavity_count": 8, "runner_system": "hot", "steel_preference": "s136", "mold_life_band": "1m"}
    )
    assert name == "8 Cavities · Hot Runner · S136 · 1,000,000 shots"
    assert "s8" not in name.lower()


def test_supplier_rfq_email_includes_common_and_options():
    from app.services.email.templates import render_email
    from app.models.quotation_scenarios import common_requirements_lines, supplier_rfq_options_block, validate_scenario_drafts

    spec = _base()
    drafts = validate_scenario_drafts(
        [
            {"overrides": {"cavity_count": 4, "runner_system": "hot", "steel_preference": "p20"}},
            {"overrides": {"cavity_count": 8, "runner_system": "cold", "steel_preference": "s136"}},
        ]
    )
    common = "\n".join(common_requirements_lines(spec))
    options_section = "\n\n" + supplier_rfq_options_block(drafts)
    subject, body = render_email(
        "supplier_rfq",
        "en",
        title="Housing mold",
        options_instruction=". Quote each requested configuration separately",
        common_requirements=common,
        options_section=options_section,
    )
    assert "Housing mold" in subject
    assert "COMMON REQUIREMENTS" in body
    assert "ABS" in body
    assert "REQUESTED QUOTATION OPTIONS" in body
    assert "Option A" in body
    assert "Option B" in body
    assert "each requested configuration separately" in body
    _, single = render_email(
        "supplier_rfq",
        "en",
        title="Housing mold",
        options_instruction=" against the attached specification",
        common_requirements=common,
        options_section="",
    )
    assert "attached specification" in single
    assert "REQUESTED QUOTATION OPTIONS" not in single
