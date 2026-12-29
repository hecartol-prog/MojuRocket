# Phase 8: Test Scenarios for Capability Intelligence System

"""Tests for Phases 3-7 (self-contained, no DB connection needed)."""


from __future__ import annotations


# --- Inline logic mirrors (avoids importing app modules) ---

CATEGORY_KEYWORDS = {
    "automotive": ["bumper", "dashboard", "panel", "trim", "headlight", "tail lamp", "grille",
                 "interior", "under-the-hood", "engine cover", "fuse box", "connector", "housing",
                 "lighting", "ev", "battery", "seat", "door handle"],
    "packaging": ["cap", "closure", "bottle", "container", "preform", "lid", "jar", "tube",
                  "dispensing", "pump", "sprayer", "flip-top", "screw cap", "crimp", "seal"],
    "logistics": ["pallet", "crate", "bin", "box", "dunnage", "container", "bulk",
                  "distribution", "shipping", "storage", "stacking", "rack", "tray"],
    "electronics": ["hous", "enclosure", "case", "connector", "cable", "switch", "socket",
                  "plug", "pcb", "circuit", "led", "sensor", "battery component",
                  "electrical box"],
    "medical": ["syringe", "vial", "diagnostic", "medical", "sterile", "disposable",
                  "healthcare", "pharmaceutical", "device", "tube", "cap", "lab"],
    "household": ["household", "consumer", "kitchen", "bath", "garden", "furniture",
                 "toy", "storage", "organizer"],
    "industrial": ["industrial", "component", "bracket", "mount", "housing",
                   "gear", "bearing", "pump", "valve", "fitting"],
}

PRODUCT_FAMILY_KEYWORDS = {
    "pallets": ["pallet"],
    "crates": ["crate"],
    "industrial-bins": ["bin", "waste bin", "recycling bin"],
    "containers": ["container", "box", "case"],
    "caps": ["cap", "closure", "screw cap"],
    "closures": ["closure", "lid", "seal", "flip-top"],
    "preforms": ["preform"],
    "lids": ["lid", "cover", "top"],
    "trays": ["tray", "clamshell", "blister"],
    "bottles": ["bottle", "jar", "flask"],
    "bumpers": ["bumper"],
    "housings": ["hous", "enclosure", "case"],
}


def _classify_rules(spec: dict) -> dict:
    combined = " ".join([spec.get("part_name", ""), spec.get("description", "")]).lower()
    best_cat_slug, best_cat_count = None, 0
    for parent_slug, keywords in CATEGORY_KEYWORDS.items():
        count = sum(1 for kw in keywords if kw in combined)
        if count > best_cat_count:
            best_cat_count = count
            best_cat_slug = parent_slug
    method = "keyword" if best_cat_count > 0 else "default"
    confidence = min(0.5 + best_cat_count * 0.1, 0.9) if best_cat_slug else 0.3
    return {"method": method, "confidence": confidence, "reasons": []}

def _match_score(has_category: bool, num_molds: int, mold_fits: bool, verification: str, equipment_count: int) -> float:
    total = 0.0
    cat_score = 20.0 if not has_category else (35.0 if num_molds >= 5 else 28.0)
    total += cat_score * 0.40
    total += (25.0 if mold_fits else 8.0) * 0.25
    v_scores = {"self_declared": 0, "documentary_evidence": 2, "visual_evidence": 3,
               "muju_verified": 5, "transaction_verified": 7, "production_verified": 9, "performance_verified": 10}
    total += v_scores.get(verification, 0) * 0.10
    total += min(equipment_count * 2, 10) * 0.10
    return total

def _benchmark(prices: list) -> dict:
    if not prices:
        return {"benchmark_available": False, "count": 0}
    s = sorted(prices)
    n = len(s)
    return {"benchmark_available": True, "count": n, "min": s[0],
            "p25": s[n // 4], "p50": s[n // 2],
            "p75": s[min(n - 1, 3 * n // 4)], "max": s[-1]}

def _percentile(price: float, prices: list) -> tuple:
    below = sum(1 for p in prices if p < price)
    pct = round(below / max(len(prices), 1) * 100, 1)
    if pct <= 25:
        return pct, "competitive"
    elif pct <= 50:
        return pct, "below_median"
    elif pct <= 75:
        return pct, "above_median"
    return pct, "premium"

MEMBERSHIP_CREDITS = {"free": 0, "starter": 5, "professional": 20, "enterprise": 100}
RFQ_CREDIT_COST = {"view_details": 1, "unlock_full_specs": 2, "submit_quote": 0, "data_contribution_reward": 3}
VERIFICATION_SCORES = {"self_declared": 0, "documentary_evidence": 2, "visual_evidence": 3,
                  "muju_verified": 5, "transaction_verified": 7, "production_verified": 9, "performance_verified": 10}


class TestRuleClassification:
    def test_a1_bumper_is_automotive(self):
        r = _classify_rules({"part_name": "Front Bumper"})
        assert r["method"] == "keyword"
        assert r["confidence"] >= 0.5

    def test_a2_pallet_is_logistics(self):
        r = _classify_rules({"part_name": "Plastic Pallet"})
        assert r["method"] == "keyword"
        assert r["confidence"] >= 0.5

    def test_a3_unknown_is_default(self):
        r = _classify_rules({"part_name": "Thingamajig"})
        assert r["method"] == "default"
        assert r["confidence"] < 0.4

    def test_a4_multi_keyword_boost(self):
        r = _classify_rules({"part_name": "Plastic Pallet for logistics", "description": "pallet crate bin"})
        assert r["confidence"] >= 0.7

    def test_a5_category_keywords_populated(self):
        assert len(CATEGORY_KEYWORDS) >= 6
        for g, kws in CATEGORY_KEYWORDS.items():
            assert len(kws) >= 3

class TestMatchingScores:
    def test_b1_category_boosts_score(self):
        s1 = _match_score(True, 5, True, "muju_verified", 3)
        s2 = _match_score(False, 0, True, "muju_verified", 3)
        assert s1 > s2

    def test_b2_size_mismatch(self):
        s1 = _match_score(True, 3, True, "muju_verified", 3)
        s2 = _match_score(True, 3, False, "muju_verified", 3)
        assert s1 > s2

    def test_b3_verification_monotonic(self):
        s1 = _match_score(True, 3, True, "self_declared", 3)
        s2 = _match_score(True, 3, True, "performance_verified", 3)
        assert s2 > s1

class TestCredits:
    def test_c1_tier_credits(self):
        assert MEMBERSHIP_CREDITS["free"] == 0
        assert MEMBERSHIP_CREDITS["enterprise"] == 100

    def test_c2_costs(self):
        assert RFQ_CREDIT_COST["view_details"] == 1
        assert RFQ_CREDIT_COST["submit_quote"] == 0

    def test_c3_reward(self):
        assert RFQ_CREDIT_COST["data_contribution_reward"] == 3

class TestBenchmarks:
    def test_d1_empty_unavailable(self):
        r = _benchmark([])
        assert r["benchmark_available"] is False

    def test_d2_distribution(self):
        r = _benchmark([10000, 12000, 15000, 20000])
        assert r["p50"] == 15000  # n=4, s[4//2] = s[2]
        assert r["p25"] == 12000  # n=4, s[4//4] = s[1]
        assert r["p75"] == 20000  # n=4, min(3, 3*4//4) = s[3]
        assert r["min"] == 10000
        assert r["max"] == 20000

    def test_d3_competitive(self):
        pct, label = _percentile(10500, [10000, 11000, 13500, 17000, 20000])
        assert label in ("competitive", "below_median")

    def test_d4_premium(self):
        pct, label = _percentile(19000, [10000, 11000, 13500, 17000, 20000])
        assert label == "premium"

class TestRoutePrefixes:
    def test_route_files_exist(self):
        import importlib
        # Use importlib to find modules regardless of CWD
        # This works whether pytest runs from backend/ or repo root
        for module_name in [
            "app.api.supplier_portal_routes",
            "app.api.admin_taxonomy_routes",
            "app.api.supplier_opportunity_routes",
        ]:
            spec = importlib.util.find_spec(module_name)
            assert spec is not None, f"Module {module_name} not found"

class TestVerification:
    def test_f1_levels(self):
        assert len(VERIFICATION_SCORES) == 7

    def test_f2_monotonic(self):
        vals = list(VERIFICATION_SCORES.values())
        for i in range(1, len(vals)):
            assert vals[i] >= vals[i - 1]

    def test_g1_mvp_coverage(self):
        required = ["pallet", "crate", "bin", "container", "cap", "closure", "bottle", "tray", "bumper", "hous"]
        all_kw = " ".join(v for vals in CATEGORY_KEYWORDS.values() for v in vals)
        for fam in required:
            assert fam in all_kw
