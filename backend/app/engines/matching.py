"""
⚠️  LEGACY MATCHING ENGINE — DEPRECATED

This module is deprecated in favor of ``app.services.capability_matching``
which performs structured, capability-based supplier scoring.

It is kept **only** as a fallback when structured capability data is
unavailable (e.g. suppliers lacking capability vectors in the database).

Do not add new features here.  New matching logic belongs in
``app.services.capability_matching`` or
``app.services.intelligence_pipeline.match_suppliers_by_capability()``.
"""

from __future__ import annotations

from typing import Any


DEFAULT_WEIGHTS = {
    "technical_fit": 0.30,
    "process_capability": 0.20,
    "material_experience": 0.10,
    "complexity_fit": 0.10,
    "historical_performance": 0.15,
    "price_competitiveness": 0.10,
    "lead_time_capability": 0.05,
}


def _clip(value: float) -> float:
    return max(0.0, min(100.0, value))


def score_supplier(spec: dict[str, Any], supplier: dict[str, Any], weights: dict[str, float] | None = None) -> dict[str, Any]:
    weights = {**DEFAULT_WEIGHTS, **(weights or {})}
    capabilities = supplier.get("mold_capabilities") or {}
    materials = [m.lower() for m in (supplier.get("materials") or [])]
    processes = supplier.get("manufacturing_processes") or []
    certifications = [c.lower() for c in (supplier.get("certifications") or [])]
    reasons: list[str] = []
    unknowns: list[str] = []

    process_capability = 95.0 if "injection_mold" in processes else 20.0
    if "injection_mold" in processes:
        reasons.append("Injection mold capability")
    else:
        unknowns.append("Injection mold capability not listed")
    if capabilities.get("hot_runner") is False and spec.get("hot_runner") is True:
        process_capability -= 25
        unknowns.append("Hot runner capability not listed for this factory")
    elif spec.get("hot_runner") and capabilities.get("hot_runner"):
        reasons.append("Hot runner capability")

    material = (spec.get("plastic_material") or "").lower()
    if not material:
        material_experience = 55.0
        unknowns.append("RFQ plastic material not specified")
    elif any(material in m or m in material for m in materials):
        material_experience = 90.0
        reasons.append(f"{spec.get('plastic_material')} experience")
    else:
        material_experience = 40.0
        unknowns.append(f"{spec.get('plastic_material')} experience not confirmed")

    requested_class = str(spec.get("mold_class") or "")
    classes = capabilities.get("classes") or []
    technical_fit = 70.0
    if requested_class and requested_class in classes:
        technical_fit = 92.0
        reasons.append(f"Mold class {requested_class} capability")
    elif requested_class:
        technical_fit = 60.0
        unknowns.append(f"Mold class {requested_class} not listed in factory capabilities")
    else:
        unknowns.append("Mold class not specified on RFQ")

    if spec.get("slides") and spec.get("slides", 0) >= 2:
        if (supplier.get("technical_rating") or 0) >= 8.5:
            technical_fit += 4
            reasons.append("Slide/action tooling indicated by preliminary assessment")
        else:
            technical_fit -= 6
            unknowns.append("Multi-slide tooling experience not verified")
    if spec.get("cavity_count") and spec.get("cavity_count") >= 2:
        max_cav = capabilities.get("max_cavities")
        if max_cav and spec["cavity_count"] <= max_cav:
            reasons.append(f"{spec['cavity_count']}-cavity tooling within listed capacity")
        elif max_cav:
            unknowns.append("Requested cavity count may exceed listed capacity")
        else:
            unknowns.append("Cavity capacity not verified")

    if spec.get("mold_steel"):
        reasons.append(f"RFQ steel {spec['mold_steel']} — factory steel range not independently verified")
        unknowns.append("Steel grade capability not independently verified")

    technical_fit = _clip(technical_fit)

    technical_rating = float(supplier.get("technical_rating") or 7)
    complexity_fit = _clip(50 + (technical_rating - 7) * 12)

    historical = float(supplier.get("reliability_rating") or 7) * 6 + float(supplier.get("communication_rating") or 7) * 4
    historical_performance = _clip(historical)
    provenance = (supplier.get("data_provenance") or "MUJU_RESEARCHED").upper()
    if provenance in {"MOCK", "MUJU_RESEARCHED", "USER_PROVIDED"}:
        unknowns.append("Reliability scores are MUJU Rocket preliminary assessment, not transaction-verified")

    positioning = (supplier.get("estimated_price_positioning") or "mid").lower()
    price_map = {"budget": 88.0, "aggressive": 82.0, "mid": 70.0, "premium": 55.0}
    price_competitiveness = price_map.get(positioning, 70.0)

    lead = (supplier.get("lead_time_capability") or "").lower()
    if "2-5" in lead or "3-6" in lead:
        lead_time_capability = 85.0
        reasons.append("Listed lead time appears compatible")
    elif "4-8" in lead or "5-7" in lead:
        lead_time_capability = 75.0
        reasons.append("Listed lead time appears compatible")
    else:
        lead_time_capability = 65.0
        unknowns.append("Lead time compatibility not confirmed")

    needed_certs = [c.lower() for c in (spec.get("certifications") or [])]
    for cert in needed_certs:
        if any(cert in existing or existing in cert for existing in certifications):
            reasons.append(f"{cert} listed")
        else:
            unknowns.append(f"{cert} not verified")
    if any("iatf" in c for c in needed_certs) and not any("iatf" in c for c in certifications):
        unknowns.append("IATF certification not verified")

    scores = {
        "technical_fit": round(technical_fit, 1),
        "process_capability": round(_clip(process_capability), 1),
        "material_experience": round(material_experience, 1),
        "complexity_fit": round(complexity_fit, 1),
        "historical_performance": round(historical_performance, 1),
        "price_competitiveness": round(price_competitiveness, 1),
        "lead_time_capability": round(lead_time_capability, 1),
    }
    total = sum(scores[k] * weights[k] for k in scores)
    return {
        "scores": scores,
        "total_score": round(total, 2),
        "weights": weights,
        "match_reasons": reasons,
        "unknowns": unknowns,
        "candidate_only": True,
        "data_provenance": provenance,
    }
