# ═══════════════════════════════════════════════════════════════
# Capability-Based Matching — Phase 1 (connected to production workflow)
# Matches RFQs against suppliers using structured capability data
# (replaces/supplements the legacy JSONB-based matching engine)
# ═══════════════════════════════════════════════════════════════

from __future__ import annotations

from typing import Any

from app.core.logging import logger
from app.db.client import table

# Version identifier for intelligence versioning
MATCHING_VERSION = "capability_v1"


def match_suppliers_by_capability(rfq_id: str) -> dict[str, Any]:
    """Match an RFQ against suppliers using structured capability data.

    Scoring dimensions (evidence-based, not fake AI scores):
    1. Category match: supplier has experience in RFQ's category (0-40 pts)
    2. Size fit: RFQ mold/part size within supplier's max capacity (0-25 pts)
    3. Tonnage fit: RFQ clamping requirements within supplier range (0-15 pts)
    4. Technology match: supplier has required technology tags (0-10 pts)
    5. Verification bonus: higher verification = bonus (0-10 pts)
    6. Equipment fit: supplier has relevant equipment for the job (0-10 pts)
    7. Historical data: supplier has contributed quotations (0-5 pts)
    """
    # Load RFQ with classification
    rfq_resp = (
        table("rfq_projects")
        .select("id, application_category_id, product_family_id, rfq_specifications(spec)")
        .eq("id", rfq_id)
        .execute()
    )
    if not rfq_resp.data:
        return {"error": "RFQ not found", "matches": []}

    rfq = rfq_resp.data[0]
    spec = _extract_rfq_spec(rfq.get("rfq_specifications"))

    cat_id = rfq.get("application_category_id")
    pf_id = rfq.get("product_family_id")

    # Extract RFQ requirements
    mold_l = _num(spec.get("mold_length_mm"))
    mold_w = _num(spec.get("mold_width_mm"))
    mold_h = _num(spec.get("mold_height_mm"))
    cavities = _num(spec.get("cavity_count"))
    tonnage = _num(spec.get("clamping_force_ton"))
    part_l = _num(spec.get("part_length_mm"))
    part_w = _num(spec.get("part_width_mm"))
    hot_runner = spec.get("hot_runner")

    # Get all suppliers with capabilities for the RFQ's category
    if cat_id:
        exp_resp = (
            table("supplier_category_experience")
            .select("supplier_id, verification_level, num_comparable_molds, highest_cavity_count, export_experience, highest_mold_weight_kg, largest_mold_length_mm, largest_mold_width_mm")
            .eq("application_category_id", cat_id)
            .eq("is_active", True)
            .execute()
        )
        category_suppliers = {r["supplier_id"]: r for r in exp_resp.data}
    else:
        category_suppliers = {}

    if not category_suppliers:
        # Fallback: get all suppliers with process capabilities
        proc_resp = (
            table("supplier_process_capabilities")
            .select("supplier_id, verification_level, max_mold_length_mm, max_mold_width_mm, max_mold_height_mm, max_clamping_force_t, min_clamping_force_t, max_cavities, max_part_length_mm, max_part_width_mm")
            .eq("is_active", True)
            .execute()
        )
        category_suppliers = {r["supplier_id"]: r for r in proc_resp.data}

    if not category_suppliers:
        return {"matches": [], "total": 0, "rfq_id": rfq_id}

    # Get process capabilities for these suppliers
    supplier_ids = list(category_suppliers.keys())
    if not supplier_ids:
        return {"matches": [], "total": 0, "rfq_id": rfq_id}

    proc_resp = (
        table("supplier_process_capabilities")
        .select("supplier_id, max_mold_length_mm, max_mold_width_mm, max_mold_height_mm, max_part_length_mm, max_part_width_mm, max_clamping_force_t, min_clamping_force_t, max_cavities")
        .in_("supplier_id", supplier_ids)
        .eq("is_active", True)
        .execute()
    )
    proc_caps = {}
    for r in proc_resp.data:
        proc_caps.setdefault(r["supplier_id"], []).append(r)

    # Get technology tags
    tags_resp = (
        table("supplier_technology_tags")
        .select("supplier_id, technical_capability_tags(code)")
        .in_("supplier_id", supplier_ids)
        .execute()
    )
    supplier_tags: dict[str, set[str]] = {}
    for r in tags_resp.data:
        sid = r["supplier_id"]
        tag_code = (r.get("technical_capability_tags") or {}).get("code")
        if tag_code:
            supplier_tags.setdefault(sid, set()).add(tag_code)

    # Get verification levels
    supp_resp = (
        table("suppliers")
        .select("id, company_name, verification_level, capability_score, data_provenance")
        .in_("id", supplier_ids)
        .execute()
    )
    supp_info = {r["id"]: r for r in supp_resp.data}

    # Get equipment counts
    eq_resp = (
        table("supplier_equipments")
        .select("supplier_id")
        .in_("supplier_id", supplier_ids)
        .eq("is_active", True)
        .execute()
    )
    eq_counts: dict[str, int] = {}
    for r in eq_resp.data:
        eq_counts[r["supplier_id"]] = eq_counts.get(r["supplier_id"], 0) + 1

    # Get quotation counts
    hist_resp = (
        table("historical_quotations")
        .select("supplier_id")
        .in_("supplier_id", supplier_ids)
        .eq("is_active", True)
        .execute()
    )
    hist_counts: dict[str, int] = {}
    for r in hist_resp.data:
        hist_counts[r["supplier_id"]] = hist_counts.get(r["supplier_id"], 0) + 1

    # Score each supplier
    VERIFICATION_SCORES = {
        "self_declared": 0,
        "documentary_evidence": 2,
        "visual_evidence": 3,
        "muju_verified": 5,
        "transaction_verified": 7,
        "production_verified": 9,
        "performance_verified": 10,
    }

    matches = []
    for sid, cat_exp in category_suppliers.items():
        info = supp_info.get(sid, {})
        scores: dict[str, Any] = {}
        reasons: list[str] = []
        total = 0.0

        # 1. Category match (0-40)
        cat_score = 20.0  # Base: they're in the category
        if cat_exp.get("num_comparable_molds", 0) >= 5:
            cat_score = 35.0
            reasons.append(f"{cat_exp['num_comparable_molds']} comparable molds in category")
        elif cat_exp.get("num_comparable_molds", 0) >= 1:
            cat_score = 28.0
            reasons.append(f"{cat_exp['num_comparable_molds']} comparable mold(s)")
        elif not cat_id:
            cat_score = 10.0  # No classification, low confidence
        scores["category_match"] = round(cat_score, 1)
        total += cat_score * 0.40

        # 2. Size fit (0-25)
        best_proc = _best_process(proc_caps.get(sid, []))
        size_score = 15.0  # Default mid
        if best_proc and mold_l and mold_w:
            max_l = _num(best_proc.get("max_mold_length_mm"))
            max_w = _num(best_proc.get("max_mold_width_mm"))
            if max_l and max_w:
                if mold_l <= max_l and mold_w <= max_w:
                    size_score = 25.0
                    reasons.append("Mold size within capacity")
                elif mold_l <= max_l * 0.9 or mold_w <= max_w * 0.9:
                    size_score = 18.0
                    reasons.append("Mold size near capacity limit")
                else:
                    size_score = 8.0
                    reasons.append("Mold size may exceed capacity")
        scores["size_fit"] = round(size_score, 1)
        total += size_score * 0.25

        # 3. Tonnage fit (0-15)
        tonnage_score = 10.0
        if best_proc and tonnage:
            max_t = _num(best_proc.get("max_clamping_force_t"))
            min_t = _num(best_proc.get("min_clamping_force_t"))
            if max_t and tonnage <= max_t:
                tonnage_score = 15.0
                reasons.append(f"Tonnage {tonnage}t within {max_t}t max")
            elif min_t and tonnage >= min_t:
                tonnage_score = 12.0
                reasons.append("Tonnage within range")
            else:
                tonnage_score = 5.0
                reasons.append("Tonnage outside declared range")
        scores["tonnage_fit"] = round(tonnage_score, 1)
        total += tonnage_score * 0.15

        # 4. Technology match (0-10)
        tech_score = 5.0
        tags = supplier_tags.get(sid, set())
        if hot_runner and "hot_runner" in tags:
            tech_score = 8.0
            reasons.append("Hot runner capability")
        if cavities and cavities >= 4 and ("stack_mold" in tags or "family_mold" in tags):
            tech_score = min(tech_score + 2, 10)
            reasons.append("Multi-cavity technology")
        scores["technology_match"] = round(tech_score, 1)
        total += tech_score * 0.10

        # 5. Verification bonus (0-10)
        vlevel = (cat_exp.get("verification_level") or info.get("verification_level") or "self_declared")
        v_score = VERIFICATION_SCORES.get(vlevel, 0)
        scores["verification"] = v_score
        total += v_score * 0.10

        # 6. Equipment fit (0-10)
        eq_count = eq_counts.get(sid, 0)
        eq_score = min(eq_count * 2, 10)
        scores["equipment"] = round(eq_score, 1)
        total += eq_score * 0.10

        # 7. Historical data (0-5)
        h_count = hist_counts.get(sid, 0)
        h_score = min(h_count, 5)
        scores["historical_data"] = round(h_score, 1)
        total += h_score * 0.05

        matches.append({
            "supplier_id": sid,
            "supplier_name": info.get("company_name"),
            "data_provenance": info.get("data_provenance"),
            "verification_level": vlevel,
            "capability_score": info.get("capability_score"),
            "total_score": round(total, 1),
            "scores": scores,
            "match_reasons": reasons,
        })

    matches.sort(key=lambda m: m["total_score"], reverse=True)
    logger.info(f"Capability matching for RFQ {rfq_id}: {len(matches)} candidates")

    return {
        "rfq_id": rfq_id,
        "category_id": cat_id,
        "total": len(matches),
        "matches": matches[:50],  # Top 50
        "matching_version": MATCHING_VERSION,
    }


def _num(val: Any) -> float | None:
    """Safely convert to float."""
    if val is None:
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


def _extract_rfq_spec(relation: Any) -> dict[str, Any]:
    """Unwrap Supabase's nested rfq_specifications(spec) relation."""
    row: Any = relation
    if isinstance(row, list):
        row = row[0] if row else {}
    if not isinstance(row, dict):
        return {}
    nested = row.get("spec")
    return nested if isinstance(nested, dict) else row


def _best_process(caps: list[dict]) -> dict | None:
    """Return the process capability with the largest mold capacity."""
    if not caps:
        return None
    def sort_key(c: dict) -> float:
        return _num(c.get("max_mold_length_mm")) or 0
    return max(caps, key=sort_key)
