# ═══════════════════════════════════════════════════════════════
# RFQ Classifier — Phase 1 (connected to production workflow)
# Classifies RFQs into taxonomy (process, category, product family)
# Uses AI (OpenRouter) or rule-based fallback
# ═══════════════════════════════════════════════════════════════

from __future__ import annotations

from typing import Any

from app.core.logging import logger
from app.db.client import table

# Version identifier for intelligence versioning
CLASSIFIER_VERSION = "rule_v1"


# ═══════════════════════════════════════════════════════════════
# RULE-BASED CLASSIFICATION (no AI required)
# ═══════════════════════════════════════════════════════════════

# Keyword → application_category_id or product_family_id mappings
CATEGORY_KEYWORDS: dict[str, list[str]] = {
    "automotive": ["bumper", "dashboard", "panel", "trim", "headlight", "tail lamp", "grille", "interior", "under-the-hood", "engine cover", "fuse box", "connector", "housing", "lighting", "ev", "battery", "seat", "door handle"],
    "packaging": ["cap", "closure", "bottle", "container", "preform", "lid", "jar", "tube", "dispensing", "pump", "sprayer", "flip-top", "screw cap", "crimp", "seal"],
    "logistics": ["pallet", "crate", "bin", "box", "dunnage", "container", "bulk", "distribution", "shipping", "storage", "stacking", "rack"],
    "electronics": ["hous", "enclosure", "case", "connector", "cable", "switch", "socket", "plug", "pcb", "circuit", "led", "sensor", "battery component", "electrical box"],
    "medical": ["syringe", "vial", "diagnostic", "medical", "sterile", "disposable", "healthcare", "pharmaceutical", "device", "tube", "cap", "lab"],
    "appliance": ["appliance", "washer", "dryer", "refrigerator", "dishwasher", "microwave", "vacuum", "air conditioner", "oven", "blender"],
    "industrial": ["industrial", "component", "bracket", "mount", "housing", "gear", "bearing", "pump", "valve", "fitting"],
    "household": ["household", "consumer", "kitchen", "bath", "garden", "furniture", "toy", "storage", "organizer"],
    "aerospace": ["aerospace", "aircraft", "aviation", "turbine", "panel", "duct", "bracket"],
    "cosmetics": ["cosmetic", "beauty", "cream", "lipstick", "compact", "palette", "pump", "sprayer"],
    "food": ["food", "disposable", "cutlery", "plate", "cup", "tray", "clamshell", "takeaway", "lid", "straw"],
}

PRODUCT_FAMILY_KEYWORDS: dict[str, list[str]] = {
    "pallets": ["pallet"],
    "crates": ["crate"],
    "industrial-bins": ["bin", "waste bin", "recycling bin"],
    "containers": ["container", "box", "case"],
    "caps": ["cap", "closure", "screw cap"],
    "closures": ["closure", "lid", "seal", "flip-top"],
    "preforms": ["preform", "pet preform"],
    "lids": ["lid", "cover", "top"],
    "trays": ["tray", "clamshell", "blister"],
    "bottles": ["bottle", "jar", "flask"],
    "bumpers": ["bumper"],
    "housings": ["hous", "enclosure", "case"],
    "connectors": ["connector", "plug", "socket"],
}


def _load_taxonomy_cache() -> dict[str, Any]:
    """Load all taxonomy data for lookup."""
    cat_resp = table("application_categories").select("id, name, slug, parent_id").eq("is_active", True).execute()
    pf_resp = table("product_families").select("id, name, slug").eq("is_active", True).execute()
    mp_resp = table("mold_processes").select("id, code, name").eq("is_active", True).execute()
    return {
        "categories": {c["slug"]: c for c in cat_resp.data},
        "categories_by_name": {c["name"].lower(): c for c in cat_resp.data},
        "product_families": {pf["slug"]: pf for pf in pf_resp.data},
        "product_families_by_name": {pf["name"].lower(): pf for pf in pf_resp.data},
        "mold_processes": {mp["code"]: mp for mp in mp_resp.data},
    }


def _load_category_map(taxonomy: dict) -> dict[str, str]:
    """Build slug → id map for top-level categories."""
    return {c["slug"]: c["id"] for c in taxonomy["categories"].values() if c.get("parent_id") is None}


def classify_rfq_rules(spec: dict[str, Any], extracted_text: str = "") -> dict[str, Any]:
    """
    Rule-based RFQ classification into taxonomy.
    Returns { mold_process_id, application_category_id, product_family_id, confidence, method }.
    """
    taxonomy = _load_taxonomy_cache()
    category_map = _load_category_map(taxonomy)
    
    # Combine all text sources for keyword matching
    text_parts = [
        spec.get("part_name", ""),
        spec.get("description", ""),
        extracted_text,
        spec.get("plastic_material", ""),
        " ".join(spec.get("notes", [])),
    ]
    combined = " ".join(text_parts).lower()
    
    # Default: plastic_injection
    mold_process_id = taxonomy["mold_processes"].get("plastic_injection", {}).get("id")
    application_category_id: str | None = None
    product_family_id: str | None = None
    confidence = 0.3
    method = "default"
    reasons: list[str] = []
    
    # Try category classification
    best_cat_slug: str | None = None
    best_cat_count = 0
    for parent_slug, keywords in CATEGORY_KEYWORDS.items():
        count = sum(1 for kw in keywords if kw in combined)
        if count > best_cat_count:
            best_cat_count = count
            best_cat_slug = parent_slug
    
    if best_cat_slug and best_cat_count > 0:
        # Find matching category (top-level or sub)
        # First try exact slug match
        cat = taxonomy["categories"].get(best_cat_slug)
        if cat:
            application_category_id = cat["id"]
            confidence = min(0.5 + best_cat_count * 0.1, 0.9)
            method = "keyword"
            reasons.append(f"Matched to category '{best_cat_slug}' via {best_cat_count} keyword(s)")
        else:
            # Try by name lookup in sub-categories
            for slug, cat_data in taxonomy["categories"].items():
                if best_cat_slug in slug or (cat_data.get("parent_id") and best_cat_slug in taxonomy["categories"].get(
                    next((s for s, c in taxonomy["categories"].items() if c["id"] == cat_data.get("parent_id")), "")
                , {}).get("slug", "")):
                    application_category_id = cat_data["id"]
                    confidence = min(0.4 + best_cat_count * 0.1, 0.85)
                    method = "keyword"
                    reasons.append(f"Matched to sub-category '{slug}'")
                    break
    
    # Try product family classification
    best_pf_slug: str | None = None
    best_pf_count = 0
    for pf_slug, keywords in PRODUCT_FAMILY_KEYWORDS.items():
        count = sum(1 for kw in keywords if kw in combined)
        if count > best_pf_count:
            best_pf_count = count
            best_pf_slug = pf_slug
    
    if best_pf_slug and best_pf_count > 0:
        pf = taxonomy["product_families"].get(best_pf_slug)
        if pf:
            product_family_id = pf["id"]
            confidence = max(confidence, min(0.5 + best_pf_count * 0.15, 0.9))
            method = "keyword"
            reasons.append(f"Matched to product family '{best_pf_slug}'")
    
    return {
        "mold_process_id": mold_process_id,
        "application_category_id": application_category_id,
        "product_family_id": product_family_id,
        "confidence": round(confidence, 2),
        "method": method,
        "reasons": reasons,
        "classifier_version": CLASSIFIER_VERSION,
    }


def classify_rfq_ai(spec: dict[str, Any], extracted_text: str = "") -> dict[str, Any]:
    """
    AI-based classification using OpenRouter.
    Falls back to rule-based if AI fails.
    """
    try:
        from app.core.config import get_settings
        settings = get_settings()
        
        if not settings.openrouter_api_key:
            logger.warning("OpenRouter not configured, falling back to rule-based classification")
            return classify_rfq_rules(spec, extracted_text)
        
        import httpx
        import json
        
        taxonomy = _load_taxonomy_cache()
        category_names = list({c["name"]: None for c in taxonomy["categories"].values()})
        family_names = list({pf["name"]: None for pf in taxonomy["product_families"].values()})
        
        prompt = f"""You are a manufacturing classification expert. Classify this RFQ into the most appropriate category and product family.

Available categories: {', '.join(category_names)}
Available product families: {', '.join(family_names)}

RFQ details:
- Part name: {spec.get('part_name', 'N/A')}
- Description: {spec.get('description', 'N/A')}
- Material: {spec.get('plastic_material', 'N/A')}
- Cavity count: {spec.get('cavity_count', 'N/A')}
- Estimated shots: {spec.get('estimated_annual_volume', 'N/A')}
- Additional context: {extracted_text[:500] if extracted_text else 'N/A'}

Respond in JSON format only:
{{"application_category": "<category name from list above or null>", "product_family": "<family name from list above or null>", "confidence": <0.0-1.0>, "reasoning": "<brief explanation>"}}"""
        
        resp = httpx.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {settings.openrouter_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": settings.openrouter_model or "google/gemini-2.0-flash-001",
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.1,
                "max_tokens": 200,
            },
            timeout=15.0,
        )
        
        if resp.status_code != 200:
            logger.warning(f"OpenRouter returned {resp.status_code}, falling back to rules")
            return classify_rfq_rules(spec, extracted_text)
        
        content = resp.json()["choices"][0]["message"]["content"].strip()
        # Strip markdown code fences if present
        if content.startswith("```"):
            content = content.split("\n", 1)[1].rsplit("```", 1)[0].strip()
        result = json.loads(content)
        
        # Map names back to IDs
        application_category_id = None
        if result.get("application_category"):
            cat = taxonomy["categories_by_name"].get(result["application_category"].lower())
            if cat:
                application_category_id = cat["id"]
        
        product_family_id = None
        if result.get("product_family"):
            pf = taxonomy["product_families_by_name"].get(result["product_family"].lower())
            if pf:
                product_family_id = pf["id"]
        
        mold_process_id = taxonomy["mold_processes"].get("plastic_injection", {}).get("id")
        
        return {
            "mold_process_id": mold_process_id,
            "application_category_id": application_category_id,
            "product_family_id": product_family_id,
            "confidence": round(result.get("confidence", 0.5), 2),
            "method": "ai",
            "reasons": [result.get("reasoning", "AI classified")],
            "classifier_version": CLASSIFIER_VERSION,
        }
    except Exception as e:
        logger.warning(f"AI classification failed: {e}, falling back to rules")
        return classify_rfq_rules(spec, extracted_text)


def classify_and_update_rfq(rfq_id: str, spec: dict[str, Any], extracted_text: str = "", use_ai: bool = True) -> dict[str, Any]:
    """Classify an RFQ and update rfq_projects with taxonomy IDs."""
    if use_ai:
        result = classify_rfq_ai(spec, extracted_text)
    else:
        result = classify_rfq_rules(spec, extracted_text)
    
    # Ensure version is present
    result.setdefault("classifier_version", CLASSIFIER_VERSION)
    
    # Update the RFQ with classification results
    updates: dict[str, Any] = {}
    if result.get("application_category_id"):
        updates["application_category_id"] = result["application_category_id"]
    if result.get("product_family_id"):
        updates["product_family_id"] = result["product_family_id"]
    
    if updates:
        table("rfq_projects").update(updates).eq("id", rfq_id).execute()
        logger.info(f"RFQ {rfq_id} classified: category={updates.get('application_category_id')}, family={updates.get('product_family_id')}, method={result['method']}")
    
    return result
