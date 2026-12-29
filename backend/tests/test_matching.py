from app.engines.matching import score_supplier


def test_matching_not_just_cheapest():
    spec = {"plastic_material": "PC", "mold_class": "101", "hot_runner": True, "slides": 2}
    premium = {
        "manufacturing_processes": ["injection_mold"],
        "mold_capabilities": {"hot_runner": True, "classes": ["101", "102"]},
        "materials": ["PC", "ABS"],
        "technical_rating": 9.2,
        "reliability_rating": 9.1,
        "communication_rating": 9.0,
        "estimated_price_positioning": "premium",
        "lead_time_capability": "6-10 weeks tooling",
    }
    cheap = {
        "manufacturing_processes": ["injection_mold"],
        "mold_capabilities": {"hot_runner": False, "classes": ["104"]},
        "materials": ["PP"],
        "technical_rating": 6.0,
        "reliability_rating": 6.0,
        "communication_rating": 6.0,
        "estimated_price_positioning": "budget",
        "lead_time_capability": "2-5 weeks tooling",
    }
    a = score_supplier(spec, premium)
    b = score_supplier(spec, cheap)
    assert a["total_score"] > b["total_score"]
    assert abs(sum(a["weights"].values()) - 1.0) < 0.001
    assert any("Injection mold" in reason for reason in a["match_reasons"])
    assert a["candidate_only"] is True
    assert a["unknowns"]
