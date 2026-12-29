# ═══════════════════════════════════════════════════════════════
# Intelligence Pipeline — Phase 1
# Connects rfq_classifier, cost_intelligence, capability_matching
# to the production RFQ workflow with fallback guarantees.
# ═══════════════════════════════════════════════════════════════

from __future__ import annotations

from typing import Any

from app.core.logging import logger
from app.db.client import table


# Version identifiers for intelligence modules
CLASSIFIER_VERSION = "rule_v1"
COST_INTELLIGENCE_VERSION = "benchmark_v1"
MATCHING_VERSION = "capability_v1"
MATCHING_FALLBACK_VERSION = "legacy_v1"

# Confidence levels for historical benchmark data
CONFIDENCE_INSUFFICIENT = "insufficient"   # < 3 observations
CONFIDENCE_INDICATIVE = "indicative"       # 3-5 observations
CONFIDENCE_MODERATE = "moderate"           # 6-10 observations
CONFIDENCE_STRONG = "strong"               # 11+ observations

MIN_OBSERVATIONS_FOR_BENCHMARK = 3
OUTLIER_IQR_MULTIPLIER = 2.0  # Very conservative: 2x IQR for outlier removal


def classify_rfq(
    rfq_project_id: str,
    spec: dict[str, Any],
    extracted_text: str = "",
) -> dict[str, Any]:
    """Classify an RFQ using the intended classifier module.
    
    Strategy: rule-based classifier first (always works), then attempt
    AI classification if OpenRouter is available. AI result overrides
    rule-based only if AI confidence > rule confidence.
    
    Returns classification result with version tracking.
    """
    try:
        from app.services.rfq_classifier import classify_rfq_rules, classify_rfq_ai
        
        # Always run rule-based first (deterministic fallback)
        rule_result = classify_rfq_rules(spec, extracted_text)
        
        # Attempt AI classification
        ai_result = None
        try:
            from app.core.config import get_settings
            settings = get_settings()
            if settings.openrouter_api_key:
                ai_result = classify_rfq_ai(spec, extracted_text)
        except Exception as exc:
            logger.warning(
                "classification_ai_failed project=%s error=%s",
                rfq_project_id, exc,
            )
        
        # Choose best result: AI overrides if higher confidence
        if ai_result and ai_result.get("confidence", 0) > rule_result.get("confidence", 0):
            result = ai_result
            method = "ai_with_rule_fallback"
        else:
            result = rule_result
            method = "rule_based"
        
        result["classifier_version"] = CLASSIFIER_VERSION
        result["method"] = method
        
        # Persist classification to rfq_projects
        _persist_classification(rfq_project_id, result)
        
        return result
        
    except Exception as exc:
        logger.error(
            "classification_pipeline_failed project=%s error=%s",
            rfq_project_id, exc,
        )
        return {
            "mold_process_id": None,
            "application_category_id": None,
            "product_family_id": None,
            "confidence": 0.0,
            "method": "failed",
            "classifier_version": CLASSIFIER_VERSION,
            "reasons": [f"Classification failed: {exc}"],
        }


def _persist_classification(
    rfq_project_id: str,
    result: dict[str, Any],
) -> None:
    """Persist classification results to rfq_projects."""
    updates: dict[str, Any] = {}
    if result.get("application_category_id"):
        updates["application_category_id"] = result["application_category_id"]
    if result.get("product_family_id"):
        updates["product_family_id"] = result["product_family_id"]
    
    if updates:
        try:
            table("rfq_projects").update(updates).eq("id", rfq_project_id).execute()
            logger.info(
                "classification_persisted project=%s category=%s family=%s",
                rfq_project_id,
                updates.get("application_category_id"),
                updates.get("product_family_id"),
            )
        except Exception as exc:
            logger.warning(
                "classification_persist_failed project=%s error=%s",
                rfq_project_id, exc,
            )


def augment_reference_cost(
    benchmark: Any,
    rfq_project_id: str,
    spec: dict[str, Any],
    analysis: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Augment the deterministic reference cost with historical intelligence.
    
    Architecture: ENGINEERING COST MODEL + AVAILABLE HISTORICAL INTELLIGENCE
    → MUJU REFERENCE COST + RANGE + CONFIDENCE + COST DRIVERS + ASSUMPTIONS
    
    The deterministic cost remains the anchor. Historical data only
    provides benchmark context — it NEVER replaces the engineering model.
    """
    result = {
        "benchmark_available": False,
        "historical_intelligence": None,
        "cost_intelligence_version": COST_INTELLIGENCE_VERSION,
    }
    
    try:
        from app.services.cost_intelligence import get_benchmark_price
        from app.models.specs import specification_from_payload
        
        # Extract classification from spec/project
        # Get category and product family from the project
        project = (
            table("rfq_projects")
            .select("application_category_id, product_family_id")
            .eq("id", rfq_project_id)
            .single()
            .execute()
            .data
        )
        
        cat_id = (project or {}).get("application_category_id")
        pf_id = (project or {}).get("product_family_id")
        
        if not cat_id and not pf_id:
            result["historical_intelligence"] = {
                "status": "no_classification",
                "message": "RFQ not classified; cannot query historical benchmarks",
            }
            return result
        
        # Query historical benchmarks
        cavities = spec.get("cavity_count")
        mold_steel = spec.get("mold_steel")
        hot_runner = spec.get("hot_runner")
        
        benchmark_data = get_benchmark_price(
            application_category_id=cat_id,
            product_family_id=pf_id,
            cavities=cavities,
            mold_steel=mold_steel,
            hot_runner=hot_runner,
        )
        
        if not benchmark_data.get("benchmark_available"):
            result["historical_intelligence"] = {
                "status": "no_data",
                "message": benchmark_data.get("message", "No benchmark data"),
                "observations": 0,
            }
            return result
        
        count = benchmark_data.get("count", 0)
        
        # Apply sample-size confidence
        if count < MIN_OBSERVATIONS_FOR_BENCHMARK:
            confidence_level = CONFIDENCE_INSUFFICIENT
        elif count <= 5:
            confidence_level = CONFIDENCE_INDICATIVE
        elif count <= 10:
            confidence_level = CONFIDENCE_MODERATE
        else:
            confidence_level = CONFIDENCE_STRONG
        
        # Outlier filtering (IQR method)
        p25 = benchmark_data.get("p25", 0)
        p75 = benchmark_data.get("p75", 0)
        iqr = p75 - p25
        lower_fence = p25 - OUTLIER_IQR_MULTIPLIER * iqr
        upper_fence = p75 + OUTLIER_IQR_MULTIPLIER * iqr
        
        # Currency normalization check
        benchmark_currency = benchmark_data.get("currency", "USD")
        cost_currency = getattr(benchmark, "currency", "USD") if benchmark else "USD"
        currency_mismatch = benchmark_currency != cost_currency
        
        if currency_mismatch:
            # Do NOT compare across currencies without normalization
            result["historical_intelligence"] = {
                "status": "currency_mismatch",
                "message": f"Benchmark currency ({benchmark_currency}) differs from cost currency ({cost_currency}); cross-currency comparison disabled",
                "observations": count,
                "confidence_level": CONFIDENCE_INSUFFICIENT,
                "benchmark_currency": benchmark_currency,
                "cost_currency": cost_currency,
            }
            result["benchmark_available"] = True  # Data exists but not comparable
            return result
        
        # Compare deterministic cost to historical benchmarks
        target_amount = getattr(benchmark, "target_amount", None) if benchmark else None
        comparison = None
        if target_amount and benchmark_data.get("p50"):
            p50 = benchmark_data["p50"]
            ratio = target_amount / p50 if p50 > 0 else None
            percentile = None
            if ratio is not None:
                # Rough percentile estimate from position relative to p25/p50/p75
                min_p = benchmark_data.get("min", 0)
                max_p = benchmark_data.get("max", 0)
                if max_p > min_p:
                    percentile = round((target_amount - min_p) / (max_p - min_p) * 100, 1)
                    percentile = max(0, min(100, percentile))
            
            comparison = {
                "target_vs_p50_ratio": round(ratio, 3) if ratio else None,
                "estimated_percentile": percentile,
                "p50": p50,
                "p25": p25,
                "p75": p75,
            }
        
        result["benchmark_available"] = True
        result["historical_intelligence"] = {
            "status": "available",
            "observations": count,
            "confidence_level": confidence_level,
            "benchmark_p25": p25,
            "benchmark_p50": benchmark_data.get("p50"),
            "benchmark_p75": p75,
            "benchmark_min": benchmark_data.get("min"),
            "benchmark_max": benchmark_data.get("max"),
            "benchmark_avg": benchmark_data.get("avg"),
            "range_ratio": benchmark_data.get("range_ratio"),
            "outlier_fences": {
                "lower": round(lower_fence, 2),
                "upper": round(upper_fence, 2),
            },
            "comparison": comparison,
            "currency": benchmark_currency,
        }
        
        return result
        
    except Exception as exc:
        logger.error(
            "cost_intelligence_failed project=%s error=%s",
            rfq_project_id, exc,
        )
        result["historical_intelligence"] = {
            "status": "error",
            "message": f"Historical intelligence unavailable: {exc}",
        }
        return result


def match_suppliers_by_capability(
    rfq_project_id: str,
    spec: dict[str, Any],
    user_company_id: str,
) -> dict[str, Any]:
    """Match suppliers using the capability intelligence engine.
    
    Primary: capability_matching.py (structured capability tables)
    Fallback: engines/matching.py (legacy JSONB scoring)
    
    Returns matches with evidence-based scoring and version tracking.
    """
    fallback_reason = "capability_no_matches"
    try:
        from app.services.capability_matching import match_suppliers_by_capability as capability_match
        
        result = capability_match(rfq_project_id)
        matches = result.get("matches", [])
        
        if matches:
            # Enrich with evidence distinction
            for match in matches:
                match["matching_version"] = MATCHING_VERSION
                match["evidence_tier"] = _classify_evidence_tier(match)
                match["data_provenance"] = _assess_data_provenance(match)
            
            result["matching_version"] = MATCHING_VERSION
            result["matching_engine"] = "capability"
            result["fallback_used"] = False
            result["used_capability_engine"] = True
            return result
        
        # No matches from capability engine — fall through to legacy
        logger.info(
            "capability_matching_no_results project=%s, falling back to legacy",
            rfq_project_id,
        )
        
    except Exception as exc:
        fallback_reason = f"capability_error:{type(exc).__name__}"
        logger.warning(
            "capability_matching_failed project=%s error=%s, falling back to legacy",
            rfq_project_id, exc,
        )
    
    # Legacy fallback
    return _legacy_match_fallback(
        rfq_project_id,
        spec,
        user_company_id,
        fallback_reason=fallback_reason,
    )


def _legacy_match_fallback(
    rfq_project_id: str,
    spec: dict[str, Any],
    user_company_id: str,
    *,
    fallback_reason: str = "explicit_legacy_request",
) -> dict[str, Any]:
    """Fallback to legacy matching engine when capability data is unavailable."""
    try:
        from app.engines.matching import score_supplier
        from app.models.quotation_scenarios import matching_specification
        
        # Get suppliers with injection_mold capability
        suppliers = (
            table("suppliers")
            .select("*")
            .contains("manufacturing_processes", ["injection_mold"])
            .execute()
            .data
            or []
        )
        
        # Get weight profile
        weights_row = (
            table("matching_weight_profiles")
            .select("*")
            .eq("process_code", "injection_mold")
            .limit(1)
            .execute()
        )
        weights = None
        if weights_row.data:
            w = weights_row.data[0]
            weights = {
                "technical_fit": float(w["technical_fit"]),
                "process_capability": float(w["process_capability"]),
                "material_experience": float(w["material_experience"]),
                "complexity_fit": float(w["complexity_fit"]),
                "historical_performance": float(w["historical_performance"]),
                "price_competitiveness": float(w["price_competitiveness"]),
                "lead_time_capability": float(w["lead_time_capability"]),
            }
        
        scenarios = _list_active_scenarios(rfq_project_id)
        match_spec = matching_specification(spec, scenarios).model_dump()
        
        matches = []
        for supplier in suppliers:
            scored = score_supplier(match_spec, supplier, weights)
            matches.append({
                "supplier_id": supplier["id"],
                "supplier_name": supplier.get("company_name"),
                "verification_level": supplier.get("verification_status", "unverified"),
                "total_score": scored["total_score"],
                "scores": scored["scores"],
                "match_reasons": scored.get("match_reasons", []),
                "unknowns": scored.get("unknowns", []),
                "matching_version": MATCHING_FALLBACK_VERSION,
                "evidence_tier": "claimed_only",
                "data_provenance": supplier.get("data_provenance", "MUJU_RESEARCHED"),
            })
        
        matches.sort(key=lambda m: m["total_score"], reverse=True)
        
        return {
            "rfq_id": rfq_project_id,
            "total": len(matches),
            "matches": matches[:50],
            "matching_version": MATCHING_FALLBACK_VERSION,
            "matching_engine": "legacy",
            "fallback_used": True,
            "fallback_reason": fallback_reason,
            "used_capability_engine": False,
        }
        
    except Exception as exc:
        logger.error(
            "legacy_matching_failed project=%s error=%s",
            rfq_project_id, exc,
        )
        return {
            "rfq_id": rfq_project_id,
            "total": 0,
            "matches": [],
            "matching_version": "failed",
            "matching_engine": "failed",
            "fallback_used": True,
            "fallback_reason": fallback_reason,
            "used_capability_engine": False,
            "error": str(exc),
        }


# Public canonical entrypoint. The compatibility name above remains available
# while buyer and admin callers converge on this observable result contract.
run_supplier_matching = match_suppliers_by_capability


def _list_active_scenarios(project_id: str) -> list[dict[str, Any]]:
    """Load active quotation scenarios for a project."""
    try:
        rows = (
            table("quotation_scenarios")
            .select("*")
            .eq("rfq_project_id", project_id)
            .eq("status", "active")
            .order("sort_order")
            .execute()
            .data
            or []
        )
    except Exception:
        return []
    return rows


def _classify_evidence_tier(match: dict[str, Any]) -> str:
    """Classify a supplier match into an evidence tier.
    
    Distinguishes:
    - verified: transaction_verified or higher
    - evidence_backed: documentary_evidence or visual_evidence
    - claimed_only: self_declared or no verification
    """
    vlevel = (match.get("verification_level") or "").lower()
    
    if vlevel in ("transaction_verified", "production_verified", "performance_verified"):
        return "verified"
    elif vlevel in ("documentary_evidence", "visual_evidence", "muju_verified"):
        return "evidence_backed"
    else:
        return "claimed_only"


def _assess_data_provenance(match: dict[str, Any]) -> str:
    """Assess whether the match is based on real or demo data."""
    provenance = (match.get("data_provenance") or "").upper()
    
    if provenance == "MOCK":
        return "demo_seeded"
    elif provenance in ("MUJU_RESEARCHED", "USER_PROVIDED"):
        return "researched"
    elif provenance == "TRANSACTION_VERIFIED":
        return "verified"
    else:
        return provenance.lower() if provenance else "unknown"


def normalize_currency(
    amount: float | None,
    source_currency: str,
    target_currency: str = "USD",
) -> tuple[float | None, str]:
    """Normalize an amount to a target currency.
    
    IMPORTANT: This is a STUB implementation. In production, this
    should integrate with an FX rate provider. For now, it only
    allows same-currency comparisons and explicitly marks
    cross-currency as unsupported.
    
    Returns (normalized_amount, status_message).
    """
    if amount is None:
        return None, "no_amount"
    
    if source_currency.upper() == target_currency.upper():
        return amount, "same_currency"
    
    # Cross-currency normalization NOT supported without FX rates
    return None, f"cross_currency_unsupported_{source_currency}_to_{target_currency}"
