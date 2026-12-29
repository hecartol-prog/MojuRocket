from __future__ import annotations

from datetime import date
from decimal import Decimal, localcontext
from types import SimpleNamespace
from threading import Lock
from concurrent.futures import ThreadPoolExecutor

import pytest
from pydantic import ValidationError

from app.models.engineering_cost import (
    EngineeringComponentInput,
    EngineeringCostRequest,
    EngineeringRateApprovalIn,
    EngineeringRateIn,
)
from app.services.engineering_cost_engine import (
    COST_CATEGORIES,
    calculate_engineering_estimate,
    validate_rate_payload,
)


AS_OF = date(2026, 11, 5)


def _rate(
    category: str = "cnc_machining",
    item_code: str = "test_operation",
    unit: str = "hour",
    amount: str = "1.00",
    *,
    approval_status: str = "approved",
    region_code: str = "TEST",
    currency: str = "USD",
    effective_from: str = "2026-01-01",
) -> dict:
    # Synthetic test-only values verify arithmetic and policy branches; they
    # are not manufacturing-rate data and must never be seeded into production.
    return {
        "id": f"test-{category}-{item_code}-{amount}",
        "category": category,
        "item_code": item_code,
        "unit": unit,
        "unit_rate": amount,
        "currency": currency,
        "region_code": region_code,
        "evidence_type": "internal_verified_rate",
        "source": "unit-test fixture only",
        "source_reference": "not a real rate source",
        "source_date": "2026-01-01",
        "effective_from": effective_from,
        "effective_to": None,
        "approval_status": approval_status,
        "version": "test-v1",
        "active": True,
        "created_at": "2026-01-01T00:00:00Z",
    }


def _component(
    category: str = "cnc_machining",
    *,
    item_code: str = "test_operation",
    quantity: str | None = "1",
    unit: str = "hour",
    input_status: str = "CONFIRMED",
    source_type: str = "operator_verified",
    applicability: str = "applicable",
    **kwargs,
) -> dict:
    row = {
        "component_id": f"{category}-test",
        "category": category,
        "item_code": item_code,
        "description": f"Test-only {category} ledger row",
        "manufacturing_operation": "test operation",
        "applicability": applicability,
        "quantity": quantity,
        "unit": unit,
        "input_status": input_status,
        "source_type": source_type,
        "source_reference": "test-only fixture",
        "source_page": None,
        "explanation": "Synthetic test input; not an engineering estimate.",
        "not_applicable_reason": None,
        "scope_keys": [f"{category}.{item_code}"],
    }
    row.update(kwargs)
    return row


def _calculate(components, rates, required=None, fx=None):
    return calculate_engineering_estimate(
        specification={"part_name": "Test only"},
        specification_provenance={"part_name": {"source": "test_fixture"}},
        components=components,
        required_categories=required or [components[0]["category"]],
        rates=rates,
        fx_observations=fx or [],
        region_code="TEST",
        calculation_date=AS_OF,
        git_sha="test-git-sha",
    )


@pytest.mark.parametrize("category", COST_CATEGORIES)
def test_each_manufacturing_category_is_priced_independently(category):
    component = _component(category)
    rate = _rate(category, item_code=component["item_code"], unit=component["unit"])
    result = _calculate([component], [rate])

    assert result["eligibility"] == "CALCULABLE"
    assert result["total_amount"] == "1.00"
    assert result["ledger"][0]["category"] == category


def test_full_ledger_reconciles_using_test_only_rates_for_all_categories():
    components = []
    rates = []
    for category in COST_CATEGORIES:
        component = _component(category, component_id=category, item_code=category)
        components.append(component)
        rates.append(_rate(category, item_code=category))
    result = _calculate(components, rates, required=list(COST_CATEGORIES))

    assert result["eligibility"] == "CALCULABLE"
    assert result["total_amount"] == "15.00"
    assert sum(Decimal(row["extended_amount"]) for row in result["ledger"]) == Decimal(result["total_amount"])


def test_unapproved_rate_produces_provisional_not_confirmed_estimate():
    result = _calculate(
        [_component()],
        [_rate(approval_status="unapproved")],
    )

    assert result["eligibility"] == "PROVISIONAL"
    assert result["total_amount"] == "1.00"
    assert result["ledger"][0]["amount_status"] == "configured"
    assert any("unapproved" in reason for reason in result["eligibility_reasons"])


def test_missing_rate_produces_insufficient_data_and_no_total():
    result = _calculate([_component()], [])

    assert result["eligibility"] == "INSUFFICIENT DATA"
    assert result["total_amount"] is None
    assert result["ledger"][0]["status"] == "missing_rate"
    assert result["missing_data"]


def test_missing_category_is_not_silently_zeroed():
    result = calculate_engineering_estimate(
        specification={},
        specification_provenance={},
        components=[_component()],
        required_categories=["cnc_machining", "mold_steel"],
        rates=[_rate()],
        fx_observations=[],
        region_code="TEST",
        calculation_date=AS_OF,
    )

    assert result["eligibility"] == "INSUFFICIENT DATA"
    assert result["total_amount"] is None
    assert any("mold_steel" in item for item in result["missing_data"])


def test_unknown_quantity_is_not_silently_zeroed():
    component = _component(quantity=None, input_status="UNKNOWN", source_type=None, source_reference=None)
    result = _calculate([component], [_rate()])

    assert result["eligibility"] == "INSUFFICIENT DATA"
    assert result["total_amount"] is None
    assert result["ledger"][0]["status"] == "missing_quantity"


def test_inferred_input_stays_provisional():
    component = _component(input_status="INFERRED", source_type="ai_inferred")
    result = _calculate([component], [_rate()])

    assert result["eligibility"] == "PROVISIONAL"
    assert result["ledger"][0]["input_status"] == "INFERRED"


def test_ai_input_cannot_be_marked_confirmed():
    with pytest.raises(ValidationError, match="Confirmed inputs require|cannot be marked confirmed"):
        EngineeringComponentInput.model_validate(
            _component(source_type="ai_extracted", input_status="CONFIRMED")
        )


def test_confirmed_input_requires_authoritative_source_reference():
    with pytest.raises(ValidationError, match="Confirmed inputs require"):
        EngineeringComponentInput.model_validate(
            _component(source_type="engineering_assumption", input_status="CONFIRMED")
        )


def test_explicit_not_applicable_is_recorded_without_creating_a_zero_price():
    component = _component(
        category="hot_runner",
        applicability="not_applicable",
        quantity=None,
        input_status="CONFIRMED",
        not_applicable_reason="Approved specification confirms cold runner.",
    )
    component["source_type"] = "customer_drawing"
    result = _calculate([component], [])

    assert result["eligibility"] == "CALCULABLE"
    assert result["total_amount"] == "0.00"
    assert result["ledger"][0]["amount"] is None
    assert result["ledger"][0]["applicability"] == "not_applicable"


def test_dated_fx_conversion_to_usd_is_traceable():
    component = _component()
    rate = _rate(currency="CNY", amount="14.00")
    fx = [{
        "id": "fx-test-1",
        "base_currency": "USD",
        "quote_currency": "CNY",
        "exchange_rate": "7.0",
        "rate_direction": "quote_per_base",
        "effective_date": "2026-11-01",
        "effective_to": None,
        "source": "test fixture",
        "source_reference": "not a real FX source",
        "source_version": "test-v1",
        "retrieved_at": "2026-11-01T00:00:00Z",
        "rate_type": "reference",
    }]
    result = _calculate([component], [rate], fx=fx)

    assert result["eligibility"] == "CALCULABLE"
    assert result["total_amount"] == "2.00"
    assert result["ledger"][0]["fx_observation_id"] == "fx-test-1"
    assert result["fx_snapshots"][0]["exchange_rate"] == "7.0"


def test_reverse_dated_fx_pair_converts_foreign_base_to_usd():
    fx = [{
        "id": "fx-test-reverse",
        "base_currency": "CNY",
        "quote_currency": "USD",
        "exchange_rate": "0.14",
        "rate_direction": "quote_per_base",
        "effective_date": "2026-11-01",
        "source": "test fixture",
        "source_reference": "not a real FX source",
        "source_version": "test-v1",
        "retrieved_at": "2026-11-01T00:00:00Z",
        "rate_type": "reference",
    }]
    result = _calculate([_component()], [_rate(currency="CNY", amount="14")], fx=fx)

    assert result["eligibility"] == "CALCULABLE"
    assert result["total_amount"] == "1.96"
    assert result["fx_snapshots"][0]["id"] == "fx-test-reverse"


def test_missing_or_future_fx_observation_blocks_foreign_currency_rate():
    future_fx = [{
        "id": "future",
        "base_currency": "USD",
        "quote_currency": "CNY",
        "exchange_rate": "7",
        "rate_direction": "quote_per_base",
        "effective_date": "2026-11-06",
        "source": "test fixture",
        "source_reference": "not a real FX source",
        "retrieved_at": "2026-11-06T00:00:00Z",
        "rate_type": "reference",
        "source_version": "test-v1",
    }]
    result = _calculate([_component()], [_rate(currency="CNY")], fx=future_fx)

    assert result["eligibility"] == "INSUFFICIENT DATA"
    assert result["total_amount"] is None
    assert result["ledger"][0]["status"] == "missing_fx"


def test_historical_fx_observation_is_selected_by_effective_date():
    fx = [
        {
            "id": "old",
            "base_currency": "USD",
            "quote_currency": "CNY",
            "exchange_rate": "5",
            "rate_direction": "quote_per_base",
            "effective_date": "2026-10-01",
            "source": "test fixture",
            "source_reference": "old test observation",
            "retrieved_at": "2026-10-01T00:00:00Z",
            "rate_type": "reference",
            "source_version": "test-v1",
        },
        {
            "id": "current",
            "base_currency": "USD",
            "quote_currency": "CNY",
            "exchange_rate": "7",
            "rate_direction": "quote_per_base",
            "effective_date": "2026-11-01",
            "source": "test fixture",
            "source_reference": "current test observation",
            "retrieved_at": "2026-11-01T00:00:00Z",
            "rate_type": "reference",
            "source_version": "test-v1",
        },
    ]
    result = _calculate([_component()], [_rate(currency="CNY", amount="14")], fx=fx)
    assert result["fx_snapshots"][0]["id"] == "current"
    assert result["total_amount"] == "2.00"


def test_quantity_unit_conversion_is_applied_and_recorded():
    component = _component(quantity="500", unit="g")
    rate = _rate(unit="kg", amount="2.00")
    result = _calculate([component], [rate])

    assert result["total_amount"] == "1.00"
    assert result["ledger"][0]["rate_quantity"] == "0.500"
    assert result["ledger"][0]["rate_unit"] == "kg"


def test_unsupported_unit_conversion_is_rejected():
    component = _component(unit="day")
    rate = _rate(unit="hour")
    with pytest.raises(ValueError, match="Unsupported unit conversion"):
        _calculate([component], [rate])


def test_duplicate_scope_keys_block_double_counting():
    first = _component(component_id="runner-set", category="hot_runner", scope_keys=["hot_runner_manifold"])
    second = _component(component_id="manifold", category="hot_runner", scope_keys=["hot_runner_manifold"])
    with pytest.raises(ValueError, match="Duplicate cost scope"):
        _calculate([first, second], [_rate("hot_runner", item_code="test_operation")])


def test_scope_keys_are_canonicalized_before_duplicate_check():
    with pytest.raises(ValidationError, match="unique after normalization"):
        EngineeringComponentInput.model_validate(
            _component(scope_keys=["Hot_Runner.Manifold", "hot_runner.manifold"])
        )


def test_region_and_effective_date_are_required_for_rate_selection():
    component = _component()
    wrong_region = _rate(region_code="OTHER")
    not_yet_effective = _rate(region_code="TEST", effective_from="2026-11-06")
    result = _calculate([component], [wrong_region, not_yet_effective])
    assert result["eligibility"] == "INSUFFICIENT DATA"


def test_equal_priority_matching_rates_are_rejected_as_ambiguous():
    first = _rate(amount="1.00")
    second = {**_rate(amount="2.00"), "id": "second-rate"}
    with pytest.raises(ValueError, match="Ambiguous active rates"):
        _calculate([_component()], [first, second])


def test_equal_priority_fx_observations_are_rejected_as_ambiguous():
    first = {
        "id": "fx-1",
        "base_currency": "USD",
        "quote_currency": "CNY",
        "exchange_rate": "7",
        "rate_direction": "quote_per_base",
        "observed_at": "2026-11-01T00:00:00Z",
        "effective_date": "2026-11-01",
        "source": "test fixture",
        "source_reference": "synthetic",
        "source_version": "test-v1",
        "retrieved_at": "2026-11-01T00:00:00Z",
        "rate_type": "reference",
    }
    second = {**first, "id": "fx-2", "exchange_rate": "8"}
    with pytest.raises(ValueError, match="Ambiguous FX observations"):
        _calculate([_component()], [_rate(currency="CNY")], fx=[first, second])


def test_identical_snapshots_are_reproducible_and_rate_revision_changes_hash():
    components = [_component()]
    original = _calculate(components, [_rate(amount="1.00")])
    repeated = _calculate(components, [_rate(amount="1.00")])
    revised = _calculate(components, [_rate(amount="2.00")])

    assert original["content_hash"] == repeated["content_hash"]
    assert original["content_hash"] != revised["content_hash"]
    assert original["total_amount"] == "1.00"
    assert revised["total_amount"] == "2.00"


def test_snapshot_freezes_input_provenance_rate_approval_and_calculation_policy():
    component = _component(source_page="page 3", explanation="Engineer verified")
    unapproved = _calculate([component], [_rate(approval_status="unapproved")])
    approved_rate = _rate(approval_status="approved")
    approved_rate.update({"approved_by": "admin-1", "approved_at": "2026-11-05T00:00:00Z", "approval_reason": "Reviewed source"})
    approved = _calculate([component], [approved_rate])

    assert unapproved["engineering_inputs"][0]["source_page"] == "page 3"
    assert unapproved["rate_snapshots"][0]["approval_status"] == "unapproved"
    assert approved["rate_snapshots"][0]["approved_by"] == "admin-1"
    assert approved["calculation_config_version"] == "ledger_config_v1"
    assert approved["calculation_policy"]["rounding"]["mode"] == "ROUND_HALF_UP"
    assert approved["content_hash"] != unapproved["content_hash"]


def test_unknown_build_identifier_is_provisional_and_decimal_context_is_fixed():
    component = _component(quantity="1234")
    rate = _rate(amount="2.00")
    with localcontext() as context:
        context.prec = 3
        result = calculate_engineering_estimate(
            specification={},
            specification_provenance={},
            components=[component],
            required_categories=["cnc_machining"],
            rates=[rate],
            fx_observations=[],
            region_code="TEST",
            calculation_date=AS_OF,
            git_sha="unknown",
        )

    assert result["total_amount"] == "2468.00"
    assert result["eligibility"] == "PROVISIONAL"
    assert any("build identifier" in reason for reason in result["eligibility_reasons"])


def test_buyer_snapshot_omits_private_specification_and_source_evidence():
    from app.api.routes import _buyer_safe_engineering_snapshot

    snapshot = {
        "specification": {"part_name": "restricted"},
        "specification_provenance": {"part_name": {"source": "private source"}},
        "engineering_inputs": [{"source_reference": "confidential drawing"}],
        "rate_snapshots": [{"source_reference": "factory quote"}],
        "fx_snapshots": [{"source_reference": "private FX source"}],
        "ledger": [{
            "component_id": "line-1",
            "quantity": "10",
            "unit": "hour",
            "rate_source_reference": "factory quote",
            "input_source_reference": "confidential drawing",
            "extended_amount": "10.00",
        }],
    }

    result = _buyer_safe_engineering_snapshot(snapshot)

    assert "specification" not in result
    assert "specification_provenance" not in result
    assert "engineering_inputs" not in result
    assert result["rate_snapshots"] == []
    assert result["fx_snapshots"] == []
    assert "rate_source_reference" not in result["ledger"][0]
    assert "input_source_reference" not in result["ledger"][0]


def test_matched_rate_evidence_is_snapshotted_when_fx_is_missing():
    result = _calculate([_component()], [_rate(currency="CNY")])

    assert result["eligibility"] == "INSUFFICIENT DATA"
    assert result["rate_snapshots"][0]["id"] is not None
    assert result["rate_snapshots"][0]["version"] == "test-v1"


def test_rate_payload_requires_evidence_and_unapproved_by_default():
    payload = {
        "category": "cnc_machining",
        "item_code": "cnc_3axis",
        "unit": "hour",
        "unit_rate": "25.5",
        "currency": "USD",
        "region_code": "TEST",
        "evidence_type": "machine_rate_card",
        "source": "test only",
        "source_reference": "not a real source",
        "source_date": "2026-01-01",
        "effective_from": "2026-01-01",
        "effective_to": None,
        "version": "test-v1",
        "assumptions": None,
    }
    validated = validate_rate_payload(payload)
    assert validated["approval_status"] == "unapproved"
    assert validated["unit_rate"] == "25.5"


def test_rate_approval_requires_a_reason():
    with pytest.raises(ValidationError, match="Approval reason"):
        EngineeringRateApprovalIn(reason="     ")
    assert EngineeringRateApprovalIn(reason="Reviewed rate sheet").reason == "Reviewed rate sheet"


def test_zero_rate_is_rejected_instead_of_masking_missing_cost():
    with pytest.raises(ValidationError):
        EngineeringRateIn.model_validate({
            "category": "cnc_machining",
            "item_code": "zero",
            "unit": "hour",
            "unit_rate": 0,
            "currency": "USD",
            "region_code": "TEST",
            "evidence_type": "machine_rate_card",
            "source": "test",
            "source_reference": "test",
            "source_date": "2026-01-01",
            "effective_from": "2026-01-01",
            "version": "v1",
        })


def test_request_requires_explicit_disposition_for_every_category():
    with pytest.raises(ValidationError, match="Every cost category"):
        EngineeringCostRequest(region_code="TEST", components=[], required_categories=["cnc_machining"])


class _FakeResult:
    def __init__(self, data):
        self.data = data


class _FakeQuery:
    def __init__(self, store, table_name):
        self.store = store
        self.table_name = table_name
        self.filters = []
        self.sort = None
        self.limit_count = None
        self.insert_row = None

    def select(self, *_args, **_kwargs):
        return self

    def eq(self, key, value):
        self.filters.append((key, value))
        return self

    def order(self, key, desc=False):
        self.sort = (key, desc)
        return self

    def limit(self, count):
        self.limit_count = count
        return self

    def insert(self, row):
        self.insert_row = row
        return self

    def execute(self):
        rows = self.store.setdefault(self.table_name, [])
        if self.insert_row is not None:
            row = {**self.insert_row, "id": f"stored-{len(rows) + 1}"}
            rows.append(row)
            return _FakeResult([row])
        selected = [
            row for row in rows
            if all(row.get(key) == value for key, value in self.filters)
        ]
        if self.sort:
            key, desc = self.sort
            selected.sort(key=lambda row: row.get(key) or 0, reverse=desc)
        if self.limit_count is not None:
            selected = selected[:self.limit_count]
        return _FakeResult(selected)


class _FakeDatabase:
    def __init__(self, rates):
        self.store = {
            "engineering_rate_registry": rates,
            "engineering_fx_observations": [],
            "engineering_cost_estimates": [],
        }
        self.lock = Lock()

    def table(self, name):
        return _FakeQuery(self.store, name)

    def persist_estimate(self, _function_name, params):
        assert _function_name == "persist_engineering_cost_estimate_atomic"
        estimate = params["p_estimate"]
        with self.lock:
            rows = self.store["engineering_cost_estimates"]
            for existing in rows:
                if (
                    existing["rfq_project_id"] == estimate["rfq_project_id"]
                    and existing["content_hash"] == estimate["content_hash"]
                ):
                    return SimpleNamespace(data=[existing])
            revision = max(
                (row["revision"] for row in rows if row["rfq_project_id"] == estimate["rfq_project_id"]),
                default=0,
            ) + 1
            row = {**estimate, "revision": revision, "id": f"stored-{len(rows) + 1}"}
            rows.append(row)
            return SimpleNamespace(data=[row])


def test_persisted_estimates_are_idempotent_and_prior_snapshots_are_immutable(monkeypatch):
    from app.services import engineering_cost as persistence

    db = _FakeDatabase([_rate(effective_from="2020-01-01")])
    monkeypatch.setattr(persistence, "table", db.table)
    monkeypatch.setattr(persistence, "rpc_call", db.persist_estimate)
    monkeypatch.setattr(
        persistence,
        "get_settings",
        lambda: SimpleNamespace(git_sha="test-sha", build_time="test-build"),
    )
    kwargs = {
        "project": {"id": "project-1", "company_id": "company-1"},
        "specification_row": {"id": "spec-1", "spec": {"part_name": "test"}, "field_provenance": {}},
        "components": [_component()],
        "required_categories": ["cnc_machining"],
        "region_code": "TEST",
        "actor_id": "staff-1",
    }

    first = persistence.calculate_for_project(**kwargs)
    repeated = persistence.calculate_for_project(**kwargs)
    assert first["id"] == repeated["id"]
    assert len(db.store["engineering_cost_estimates"]) == 1

    db.store["engineering_rate_registry"][0] = {
        **_rate(
        amount="2.00",
        effective_from="2020-01-01",
        ),
        "version": "test-v2",
    }
    second = persistence.calculate_for_project(**kwargs)

    assert second["revision"] == 2
    assert first["calculation_snapshot"]["total_amount"] == "1.00"
    assert second["calculation_snapshot"]["total_amount"] == "2.00"
    assert first["calculation_snapshot"]["rate_snapshots"][0]["unit_rate"] == "1.00"
    assert second["calculation_snapshot"]["rate_snapshots"][0]["version"] == "test-v2"


def test_concurrent_distinct_estimates_receive_unique_sequential_revisions(monkeypatch):
    from app.services import engineering_cost as persistence

    db = _FakeDatabase([_rate(effective_from="2020-01-01")])
    monkeypatch.setattr(persistence, "table", db.table)
    monkeypatch.setattr(persistence, "rpc_call", db.persist_estimate)
    monkeypatch.setattr(
        persistence,
        "get_settings",
        lambda: SimpleNamespace(git_sha="test-sha", build_time="test-build"),
    )
    base = {
        "project": {"id": "project-concurrent", "company_id": "company-1"},
        "specification_row": {"id": "spec-1", "spec": {}, "field_provenance": {}},
        "required_categories": ["cnc_machining"],
        "region_code": "TEST",
        "actor_id": "staff-1",
    }
    requests = [
        {**base, "components": [_component(quantity=str(quantity))]}
        for quantity in range(1, 9)
    ]

    with ThreadPoolExecutor(max_workers=8) as executor:
        estimates = list(executor.map(
            lambda request: persistence.calculate_for_project(**request),
            requests,
        ))

    assert sorted(row["revision"] for row in estimates) == list(range(1, 9))
    assert len({row["content_hash"] for row in estimates}) == 8
    assert len(db.store["engineering_cost_estimates"]) == 8


def test_concurrent_identical_estimates_are_idempotent(monkeypatch):
    from app.services import engineering_cost as persistence

    db = _FakeDatabase([_rate(effective_from="2020-01-01")])
    monkeypatch.setattr(persistence, "table", db.table)
    monkeypatch.setattr(persistence, "rpc_call", db.persist_estimate)
    monkeypatch.setattr(
        persistence,
        "get_settings",
        lambda: SimpleNamespace(git_sha="test-sha", build_time="test-build"),
    )
    kwargs = {
        "project": {"id": "project-identical", "company_id": "company-1"},
        "specification_row": {"id": "spec-1", "spec": {}, "field_provenance": {}},
        "components": [_component()],
        "required_categories": ["cnc_machining"],
        "region_code": "TEST",
        "actor_id": "staff-1",
    }

    with ThreadPoolExecutor(max_workers=8) as executor:
        estimates = list(executor.map(lambda _i: persistence.calculate_for_project(**kwargs), range(8)))

    assert len({row["id"] for row in estimates}) == 1
    assert len(db.store["engineering_cost_estimates"]) == 1
