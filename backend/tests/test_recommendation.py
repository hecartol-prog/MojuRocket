from app.engines.recommendation import build_recommendation


def test_recommendation_not_lowest_price():
    matches = [
        {"supplier_id": "a", "total_score": 88},
        {"supplier_id": "b", "total_score": 70},
    ]
    quotes = [
        {
            "supplier_id": "a",
            "mold_price": 21500,
            "lead_time_days": 45,
            "anomalies": [],
        },
        {
            "supplier_id": "b",
            "mold_price": 15000,
            "lead_time_days": 20,
            "anomalies": [{"severity": "high", "message": "14% below range", "code": "suspiciously_low"}],
        },
    ]
    suppliers = {
        "a": {"company_name": "Factory B"},
        "b": {"company_name": "Factory C"},
    }
    reference = {"low_amount": 18000, "target_amount": 21000, "high_amount": 24000}
    rec = build_recommendation(
        matches=matches,
        quotes=quotes,
        suppliers_by_id=suppliers,
        reference=reference,
        spec={"plastic_material": "ABS"},
    )
    assert rec["recommended_supplier_id"] == "a"
    assert rec["lowest_price_supplier_id"] == "b"
    assert rec["payload"]["lowest_price_risk"]
    assert rec["payload"]["presentation"]["why_recommended_codes"]
    assert rec["payload"]["presentation"]["alternative_reason_code"] == "alternative"


def test_incomplete_quote_gets_risk_flag():
    rec = build_recommendation(
        matches=[{"supplier_id": "a", "total_score": 80}, {"supplier_id": "b", "total_score": 80}],
        quotes=[
            {"supplier_id": "a", "mold_price": 18000, "lead_time_days": 40, "anomalies": []},
            {
                "supplier_id": "b",
                "mold_price": 17500,
                "anomalies": [{"code": "incomplete_quote", "severity": "medium", "message": "Incomplete quotation"}],
            },
        ],
        suppliers_by_id={"a": {"company_name": "Complete Co"}, "b": {"company_name": "Sparse Co"}},
        reference={"low_amount": 16000, "target_amount": 18000, "high_amount": 20000},
        spec={},
    )
    flags = rec["payload"]["risk_flags"]
    assert any(flag["supplier"] == "Sparse Co" for flag in flags)
    assert rec["recommended_supplier_id"] == "a"


def test_outside_range_gets_anomaly_flag():
    rec = build_recommendation(
        matches=[{"supplier_id": "a", "total_score": 70}],
        quotes=[{"supplier_id": "a", "mold_price": 9000, "lead_time_days": 30, "anomalies": []}],
        suppliers_by_id={"a": {"company_name": "Cheap Co"}},
        reference={"low_amount": 16000, "target_amount": 18000, "high_amount": 20000},
        spec={},
    )
    assert any(flag["reason"].lower().find("reference") >= 0 for flag in rec["payload"]["risk_flags"])


def test_multi_scenario_recommendation_does_not_mix_configurations():
    from app.engines.recommendation import build_multi_scenario_recommendation

    scenarios = [
        {"id": "s1", "scenario_code": "A", "name": "4 Cavities · Hot Runner · P20", "overrides": {"cavity_count": 4, "runner_system": "hot"}},
        {"id": "s2", "scenario_code": "B", "name": "8 Cavities · Hot Runner · P20", "overrides": {"cavity_count": 8, "runner_system": "hot"}},
    ]
    rec = build_multi_scenario_recommendation(
        matches=[{"supplier_id": "a", "total_score": 80}, {"supplier_id": "b", "total_score": 70}],
        quotes=[
            {"supplier_id": "a", "quotation_scenario_id": "s1", "mold_price": 8500, "anomalies": []},
            {"supplier_id": "b", "quotation_scenario_id": "s1", "mold_price": 9100, "anomalies": []},
            {"supplier_id": "a", "quotation_scenario_id": "s2", "mold_price": 11800, "anomalies": []},
        ],
        suppliers_by_id={"a": {"company_name": "Factory A"}, "b": {"company_name": "Factory B"}},
        spec={"plastic_material": "ABS", "annual_volume": 500000},
        scenarios=scenarios,
        costs=[
            {"quotation_scenario_id": "s1", "low_amount": 7000, "target_amount": 8500, "high_amount": 10000},
            {"quotation_scenario_id": "s2", "low_amount": 10000, "target_amount": 12000, "high_amount": 14000},
        ],
    )
    groups = {row["quotation_scenario_id"]: row for row in rec["payload"]["scenario_groups"]}
    assert groups["s2"]["not_quoted"] is False
    assert rec["payload"]["tradeoffs"]["notes"]
    assert any("Additional technical confirmation required." in note for note in rec["payload"]["tradeoffs"]["notes"])
    eight_rows = [row for row in rec["comparison"]["groups"][1]["rows"]]
    by_name = {row["name"]: row for row in eight_rows}
    assert by_name["Factory B"]["position"] == "not_quoted"
    assert by_name["Factory B"]["mold_price"] is None
    assert 8500 not in {row["mold_price"] for row in eight_rows}
