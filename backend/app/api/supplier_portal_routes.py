# ═══════════════════════════════════════════════════════════════════════════
# Supplier Portal Routes — Phase 4
# Capability onboarding, evidence upload, equipment management
# ═══════════════════════════════════════════════════════════════════════════

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import Optional
from app.core.auth import CurrentUser, assert_company_access, require_supplier
from app.db.client import table, insert_audit

router = APIRouter(prefix="/supplier")


# ═══════════════════════════════════════════════════════════════════════════
# HELPERS
# ═══════════════════════════════════════════════════════════════════════════

async def _get_supplier_for_user(user: CurrentUser):
    """Get the supplier record linked to the current user's company.

    Enforces tenant isolation: the supplier's company_id MUST match the
    authenticated user's company_id. Staff users bypass this check.
    """
    if not user.company_id:
        raise HTTPException(403, detail="User has no company association")
    resp = (
        table("suppliers")
        .select("id, company_id, verification_level, capability_score")
        .eq("company_id", user.company_id)
        .execute()
    )
    if not resp.data:
        raise HTTPException(404, detail="No supplier profile found for your company")
    supplier = resp.data[0]
    # Tenant isolation: verify the supplier belongs to the user's company
    assert_company_access(user, supplier["company_id"])
    return supplier


def _audit(user: CurrentUser, action: str, entity_type: str, entity_id: str, detail: str = ""):
    insert_audit(
        actor_id=user.id,
        company_id=user.company_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        metadata={"detail": detail or f"{action} {entity_type}"},
    )


# ═══════════════════════════════════════════════════════════════════════════
# PYDANTIC MODELS
# ═══════════════════════════════════════════════════════════════════════════

class ProcessCapabilityIn(BaseModel):
    mold_process_id: str
    max_mold_length_mm: Optional[float] = None
    max_mold_width_mm: Optional[float] = None
    max_mold_height_mm: Optional[float] = None
    max_mold_weight_kg: Optional[float] = None
    max_part_length_mm: Optional[float] = None
    max_part_width_mm: Optional[float] = None
    max_part_height_mm: Optional[float] = None
    max_part_weight_kg: Optional[float] = None
    max_cavities: Optional[int] = None
    min_cavities: Optional[int] = None
    max_clamping_force_t: Optional[float] = None
    min_clamping_force_t: Optional[float] = None
    first_year_operating: Optional[int] = None
    notes: Optional[str] = None


class ProcessCapabilityPatch(BaseModel):
    mold_process_id: Optional[str] = None
    max_mold_length_mm: Optional[float] = None
    max_mold_width_mm: Optional[float] = None
    max_mold_height_mm: Optional[float] = None
    max_mold_weight_kg: Optional[float] = None
    max_part_length_mm: Optional[float] = None
    max_part_width_mm: Optional[float] = None
    max_part_height_mm: Optional[float] = None
    max_part_weight_kg: Optional[float] = None
    max_cavities: Optional[int] = None
    min_cavities: Optional[int] = None
    max_clamping_force_t: Optional[float] = None
    min_clamping_force_t: Optional[float] = None
    first_year_operating: Optional[int] = None
    is_active: Optional[bool] = None
    notes: Optional[str] = None


class TechnologyTagIn(BaseModel):
    capability_tag_id: str
    notes: Optional[str] = None


class CategoryExperienceIn(BaseModel):
    application_category_id: str
    product_family_id: Optional[str] = None
    mold_process_id: Optional[str] = None
    num_comparable_molds: Optional[int] = 0
    first_year: Optional[int] = None
    highest_cavity_count: Optional[int] = None
    highest_mold_weight_kg: Optional[float] = None
    largest_mold_length_mm: Optional[float] = None
    largest_mold_width_mm: Optional[float] = None
    largest_part_length_mm: Optional[float] = None
    largest_part_width_mm: Optional[float] = None
    export_experience: Optional[bool] = False
    target_markets: Optional[list[str]] = None
    notes: Optional[str] = None


class CategoryExperiencePatch(BaseModel):
    application_category_id: Optional[str] = None
    product_family_id: Optional[str] = None
    mold_process_id: Optional[str] = None
    num_comparable_molds: Optional[int] = None
    first_year: Optional[int] = None
    highest_cavity_count: Optional[int] = None
    highest_mold_weight_kg: Optional[float] = None
    largest_mold_length_mm: Optional[float] = None
    largest_mold_width_mm: Optional[float] = None
    largest_part_length_mm: Optional[float] = None
    largest_part_width_mm: Optional[float] = None
    export_experience: Optional[bool] = None
    target_markets: Optional[list[str]] = None
    is_active: Optional[bool] = None
    notes: Optional[str] = None


class EquipmentIn(BaseModel):
    equipment_type_id: str
    machine_count: Optional[int] = 1
    brand: Optional[str] = None
    model: Optional[str] = None
    year_manufactured: Optional[int] = None
    condition: Optional[str] = None
    attributes: Optional[dict] = None
    notes: Optional[str] = None


class EquipmentPatch(BaseModel):
    equipment_type_id: Optional[str] = None
    machine_count: Optional[int] = None
    brand: Optional[str] = None
    model: Optional[str] = None
    year_manufactured: Optional[int] = None
    condition: Optional[str] = None
    attributes: Optional[dict] = None
    is_active: Optional[bool] = None
    notes: Optional[str] = None


class EvidenceIn(BaseModel):
    evidence_type: str
    capability_scope: Optional[str] = "general"
    scope_ref_id: Optional[str] = None
    title: str
    description: Optional[str] = None
    evidence_date: Optional[str] = None
    confidential: Optional[bool] = False


class HistoricalQuotationIn(BaseModel):
    application_category_id: Optional[str] = None
    product_family_id: Optional[str] = None
    mold_process_id: Optional[str] = None
    mold_length_mm: Optional[float] = None
    mold_width_mm: Optional[float] = None
    mold_height_mm: Optional[float] = None
    mold_weight_kg: Optional[float] = None
    cavities: Optional[int] = None
    material: Optional[str] = None
    mold_steel: Optional[str] = None
    hot_runner: Optional[bool] = None
    mold_technologies: Optional[list[str]] = None
    surface_requirements: Optional[str] = None
    part_length_mm: Optional[float] = None
    part_width_mm: Optional[float] = None
    part_height_mm: Optional[float] = None
    part_weight_g: Optional[float] = None
    estimated_shots: Optional[int] = None
    lead_time_days: Optional[int] = None
    quoted_price: Optional[float] = None
    currency: Optional[str] = "USD"
    quotation_date: Optional[str] = None
    internal_notes: Optional[str] = None


# ═══════════════════════════════════════════════════════════════════════════
# 1. SUPPLIER PROFILE / DASHBOARD
# ═══════════════════════════════════════════════════════════════════════════

@router.get("/profile")
async def get_supplier_profile(user: CurrentUser = Depends(require_supplier)):
    """Get the supplier profile with capability summary."""
    supplier = await _get_supplier_for_user(user)
    sid = supplier["id"]

    # Count capabilities by verification level
    proc_resp = table("supplier_process_capabilities").select("id, verification_level, mold_processes(code, name)").eq("supplier_id", sid).execute()
    tag_resp = table("supplier_technology_tags").select("id, verification_level, technical_capability_tags(name, group_code)").eq("supplier_id", sid).execute()
    cat_resp = table("supplier_category_experience").select("id, verification_level, application_categories(name), product_families(name)").eq("supplier_id", sid).eq("is_active", True).execute()
    eq_resp = table("supplier_equipments").select("id, equipment_types(name, category), brand, model").eq("supplier_id", sid).eq("is_active", True).execute()
    ev_resp = table("supplier_evidence").select("id, evidence_type, title, verification_level").eq("supplier_id", sid).eq("is_active", True).execute()

    return {
        "data": {
            **supplier,
            "process_capabilities": proc_resp.data,
            "technology_tags": tag_resp.data,
            "category_experience": cat_resp.data,
            "equipments": eq_resp.data,
            "evidence_count": len(ev_resp.data),
        }
    }


# ═══════════════════════════════════════════════════════════════════════════
# 2. PROCESS CAPABILITIES
# ═══════════════════════════════════════════════════════════════════════════

@router.get("/capabilities/processes")
async def list_process_capabilities(user: CurrentUser = Depends(require_supplier)):
    supplier = await _get_supplier_for_user(user)
    resp = (
        table("supplier_process_capabilities")
        .select("*, mold_processes(code, name)")
        .eq("supplier_id", supplier["id"])
        .order("created_at")
        .execute()
    )
    return {"data": resp.data}


@router.post("/capabilities/processes")
async def create_process_capability(body: ProcessCapabilityIn, user: CurrentUser = Depends(require_supplier)):
    supplier = await _get_supplier_for_user(user)
    payload = {**body.model_dump(exclude_unset=True), "supplier_id": supplier["id"]}
    resp = table("supplier_process_capabilities").insert(payload).execute()
    if not resp.data:
        raise HTTPException(500, detail="Failed to create process capability")
    _audit(user, "create", "supplier_process_capability", resp.data[0]["id"])
    return {"data": resp.data[0]}


@router.patch("/capabilities/processes/{item_id}")
async def patch_process_capability(item_id: str, body: ProcessCapabilityPatch, user: CurrentUser = Depends(require_supplier)):
    supplier = await _get_supplier_for_user(user)
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(400, detail="No fields to update")
    resp = (
        table("supplier_process_capabilities")
        .update(updates)
        .eq("id", item_id)
        .eq("supplier_id", supplier["id"])
        .execute()
    )
    if not resp.data:
        raise HTTPException(404, detail="Capability not found")
    _audit(user, "update", "supplier_process_capability", item_id)
    return {"data": resp.data[0]}


@router.delete("/capabilities/processes/{item_id}")
async def delete_process_capability(item_id: str, user: CurrentUser = Depends(require_supplier)):
    supplier = await _get_supplier_for_user(user)
    resp = (
        table("supplier_process_capabilities")
        .delete()
        .eq("id", item_id)
        .eq("supplier_id", supplier["id"])
        .execute()
    )
    if not resp.data:
        raise HTTPException(404, detail="Capability not found")
    _audit(user, "delete", "supplier_process_capability", item_id)
    return {"status": "deleted", "id": item_id}


# ═══════════════════════════════════════════════════════════════════════════
# 3. TECHNOLOGY TAGS
# ═══════════════════════════════════════════════════════════════════════════

@router.get("/capabilities/tags")
async def list_technology_tags(user: CurrentUser = Depends(require_supplier)):
    supplier = await _get_supplier_for_user(user)
    resp = (
        table("supplier_technology_tags")
        .select("*, technical_capability_tags(name, group_code, code)")
        .eq("supplier_id", supplier["id"])
        .execute()
    )
    return {"data": resp.data}


@router.post("/capabilities/tags")
async def add_technology_tag(body: TechnologyTagIn, user: CurrentUser = Depends(require_supplier)):
    supplier = await _get_supplier_for_user(user)
    payload = {**body.model_dump(exclude_unset=True), "supplier_id": supplier["id"]}
    resp = table("supplier_technology_tags").insert(payload).execute()
    if not resp.data:
        raise HTTPException(500, detail="Failed to add technology tag")
    _audit(user, "create", "supplier_technology_tag", resp.data[0]["id"])
    return {"data": resp.data[0]}


@router.delete("/capabilities/tags/{item_id}")
async def remove_technology_tag(item_id: str, user: CurrentUser = Depends(require_supplier)):
    supplier = await _get_supplier_for_user(user)
    resp = (
        table("supplier_technology_tags")
        .delete()
        .eq("id", item_id)
        .eq("supplier_id", supplier["id"])
        .execute()
    )
    if not resp.data:
        raise HTTPException(404, detail="Tag not found")
    _audit(user, "delete", "supplier_technology_tag", item_id)
    return {"status": "deleted", "id": item_id}


# ═══════════════════════════════════════════════════════════════════════════
# 4. CATEGORY EXPERIENCE
# ═══════════════════════════════════════════════════════════════════════════

@router.get("/capabilities/experience")
async def list_category_experience(user: CurrentUser = Depends(require_supplier)):
    supplier = await _get_supplier_for_user(user)
    resp = (
        table("supplier_category_experience")
        .select("*, application_categories(name, slug), product_families(name, slug), mold_processes(name)")
        .eq("supplier_id", supplier["id"])
        .order("created_at")
        .execute()
    )
    return {"data": resp.data}


@router.post("/capabilities/experience")
async def create_category_experience(body: CategoryExperienceIn, user: CurrentUser = Depends(require_supplier)):
    supplier = await _get_supplier_for_user(user)
    payload = {**body.model_dump(exclude_unset=True), "supplier_id": supplier["id"]}
    resp = table("supplier_category_experience").insert(payload).execute()
    if not resp.data:
        raise HTTPException(500, detail="Failed to create category experience")
    _audit(user, "create", "supplier_category_experience", resp.data[0]["id"])
    return {"data": resp.data[0]}


@router.patch("/capabilities/experience/{item_id}")
async def patch_category_experience(item_id: str, body: CategoryExperiencePatch, user: CurrentUser = Depends(require_supplier)):
    supplier = await _get_supplier_for_user(user)
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(400, detail="No fields to update")
    resp = (
        table("supplier_category_experience")
        .update(updates)
        .eq("id", item_id)
        .eq("supplier_id", supplier["id"])
        .execute()
    )
    if not resp.data:
        raise HTTPException(404, detail="Experience record not found")
    _audit(user, "update", "supplier_category_experience", item_id)
    return {"data": resp.data[0]}


@router.delete("/capabilities/experience/{item_id}")
async def delete_category_experience(item_id: str, user: CurrentUser = Depends(require_supplier)):
    supplier = await _get_supplier_for_user(user)
    resp = (
        table("supplier_category_experience")
        .delete()
        .eq("id", item_id)
        .eq("supplier_id", supplier["id"])
        .execute()
    )
    if not resp.data:
        raise HTTPException(404, detail="Experience record not found")
    _audit(user, "delete", "supplier_category_experience", item_id)
    return {"status": "deleted", "id": item_id}


# ═══════════════════════════════════════════════════════════════════════════
# 5. EQUIPMENT
# ═══════════════════════════════════════════════════════════════════════════

@router.get("/equipments")
async def list_equipments(user: CurrentUser = Depends(require_supplier)):
    supplier = await _get_supplier_for_user(user)
    resp = (
        table("supplier_equipments")
        .select("*, equipment_types(name, category, code, attribute_schema)")
        .eq("supplier_id", supplier["id"])
        .order("created_at")
        .execute()
    )
    return {"data": resp.data}


@router.post("/equipments")
async def create_equipment(body: EquipmentIn, user: CurrentUser = Depends(require_supplier)):
    supplier = await _get_supplier_for_user(user)
    payload = {**body.model_dump(exclude_unset=True), "supplier_id": supplier["id"]}
    resp = table("supplier_equipments").insert(payload).execute()
    if not resp.data:
        raise HTTPException(500, detail="Failed to create equipment")
    _audit(user, "create", "supplier_equipment", resp.data[0]["id"])
    return {"data": resp.data[0]}


@router.patch("/equipments/{item_id}")
async def patch_equipment(item_id: str, body: EquipmentPatch, user: CurrentUser = Depends(require_supplier)):
    supplier = await _get_supplier_for_user(user)
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(400, detail="No fields to update")
    resp = (
        table("supplier_equipments")
        .update(updates)
        .eq("id", item_id)
        .eq("supplier_id", supplier["id"])
        .execute()
    )
    if not resp.data:
        raise HTTPException(404, detail="Equipment not found")
    _audit(user, "update", "supplier_equipment", item_id)
    return {"data": resp.data[0]}


@router.delete("/equipments/{item_id}")
async def delete_equipment(item_id: str, user: CurrentUser = Depends(require_supplier)):
    supplier = await _get_supplier_for_user(user)
    resp = (
        table("supplier_equipments")
        .delete()
        .eq("id", item_id)
        .eq("supplier_id", supplier["id"])
        .execute()
    )
    if not resp.data:
        raise HTTPException(404, detail="Equipment not found")
    _audit(user, "delete", "supplier_equipment", item_id)
    return {"status": "deleted", "id": item_id}


# ═══════════════════════════════════════════════════════════════════════════
# 6. EVIDENCE
# ═══════════════════════════════════════════════════════════════════════════

@router.get("/evidence")
async def list_evidence(user: CurrentUser = Depends(require_supplier)):
    supplier = await _get_supplier_for_user(user)
    resp = (
        table("supplier_evidence")
        .select("*, evidence_attachments(id, file_name, mime_type, file_size, created_at)")
        .eq("supplier_id", supplier["id"])
        .order("created_at", desc=True)
        .execute()
    )
    return {"data": resp.data}


@router.post("/evidence")
async def create_evidence(body: EvidenceIn, user: CurrentUser = Depends(require_supplier)):
    supplier = await _get_supplier_for_user(user)
    payload = {
        **body.model_dump(exclude_unset=True),
        "supplier_id": supplier["id"],
        "uploaded_by": user.id,
    }
    resp = table("supplier_evidence").insert(payload).execute()
    if not resp.data:
        raise HTTPException(500, detail="Failed to create evidence record")
    _audit(user, "create", "supplier_evidence", resp.data[0]["id"], body.title)
    return {"data": resp.data[0]}


@router.delete("/evidence/{item_id}")
async def delete_evidence(item_id: str, user: CurrentUser = Depends(require_supplier)):
    supplier = await _get_supplier_for_user(user)
    resp = (
        table("supplier_evidence")
        .delete()
        .eq("id", item_id)
        .eq("supplier_id", supplier["id"])
        .execute()
    )
    if not resp.data:
        raise HTTPException(404, detail="Evidence not found")
    _audit(user, "delete", "supplier_evidence", item_id)
    return {"status": "deleted", "id": item_id}


# ═══════════════════════════════════════════════════════════════════════════
# 7. HISTORICAL QUOTATIONS (supplier-contributed)
# ═══════════════════════════════════════════════════════════════════════════

@router.get("/quotations")
async def list_quotations(user: CurrentUser = Depends(require_supplier)):
    supplier = await _get_supplier_for_user(user)
    resp = (
        table("historical_quotations")
        .select("*, application_categories(name), product_families(name), mold_processes(name)")
        .eq("supplier_id", supplier["id"])
        .order("quotation_date", desc=True)
        .execute()
    )
    return {"data": resp.data}


@router.post("/quotations")
async def create_quotation(body: HistoricalQuotationIn, user: CurrentUser = Depends(require_supplier)):
    supplier = await _get_supplier_for_user(user)
    payload = {**body.model_dump(exclude_unset=True), "supplier_id": supplier["id"]}
    resp = table("historical_quotations").insert(payload).execute()
    if not resp.data:
        raise HTTPException(500, detail="Failed to create quotation")
    _audit(user, "create", "historical_quotation", resp.data[0]["id"])
    return {"data": resp.data[0]}


@router.delete("/quotations/{item_id}")
async def delete_quotation(item_id: str, user: CurrentUser = Depends(require_supplier)):
    supplier = await _get_supplier_for_user(user)
    resp = (
        table("historical_quotations")
        .delete()
        .eq("id", item_id)
        .eq("supplier_id", supplier["id"])
        .execute()
    )
    if not resp.data:
        raise HTTPException(404, detail="Quotation not found")
    _audit(user, "delete", "historical_quotation", item_id)
    return {"status": "deleted", "id": item_id}


# ═══════════════════════════════════════════════════════════════════════════
# 8. REFERENCE DATA (taxonomy lookups for dropdowns)
# ═══════════════════════════════════════════════════════════════════════════

@router.get("/reference/mold-processes")
async def ref_mold_processes(user: CurrentUser = Depends(require_supplier)):
    resp = table("mold_processes").select("id, code, name").eq("is_active", True).order("sort_order").execute()
    return {"data": resp.data}


@router.get("/reference/categories")
async def ref_categories(user: CurrentUser = Depends(require_supplier)):
    resp = table("application_categories").select("id, parent_id, name, slug").eq("is_active", True).order("sort_order").execute()
    return {"data": resp.data}


@router.get("/reference/product-families")
async def ref_product_families(user: CurrentUser = Depends(require_supplier)):
    resp = table("product_families").select("id, name, slug").eq("is_active", True).order("sort_order").execute()
    return {"data": resp.data}


@router.get("/reference/capability-tags")
async def ref_capability_tags(user: CurrentUser = Depends(require_supplier)):
    resp = table("technical_capability_tags").select("id, group_code, code, name").eq("is_active", True).order("group_code", "sort_order").execute()
    return {"data": resp.data}


@router.get("/reference/equipment-types")
async def ref_equipment_types(user: CurrentUser = Depends(require_supplier)):
    resp = table("equipment_types").select("id, category, code, name, attribute_schema").eq("is_active", True).order("category", "sort_order").execute()
    return {"data": resp.data}


@router.get("/reference/evidence-types")
async def ref_evidence_types(user: CurrentUser = Depends(require_supplier)):
    """Return static list of evidence types from the enum."""
    return {
        "data": [
            "purchase_order", "supplier_quotation", "customer_rfq", "technical_drawing",
            "machine_specification", "equipment_photograph", "mold_photograph",
            "finished_part_photograph", "factory_video", "inspection_report",
            "project_record", "invoice", "certification_document", "other",
        ]
    }


# ═══════════════════════════════════════════════════════════════
# 9. MONETIZATION — Retired Credits, Membership-based Access
# ═══════════════════════════════════════════════════════════════
# Year-1: Credits are DISABLED. Active membership = unlimited access.
# ═══════════════════════════════════════════════════════════════

@router.get("/credits/balance")
async def get_credit_balance_endpoint(user: CurrentUser = Depends(require_supplier)):
    """DEPRECATED: Returns membership status instead of credits."""
    supplier = await _get_supplier_for_user(user)
    from app.services.supplier_monetization import check_rfq_access
    access = check_rfq_access(supplier["id"], "", "view_details")
    return {"data": access, "deprecated": True, "message": "Credits are retired. Membership provides unlimited access."}


@router.get("/credits/history")
async def get_credit_history_endpoint(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(require_supplier),
):
    """Read-only historical credit records (no new transactions in Year-1)."""
    supplier = await _get_supplier_for_user(user)
    from app.services.supplier_monetization import get_credit_history
    history = get_credit_history(supplier["id"], limit=limit, offset=offset)
    return {"data": history, "note": "Historical records only. Credits are not consumed in Year-1."}


@router.get("/credits/check-rfq-access/{rfq_request_id}")
async def check_rfq_access_endpoint(
    rfq_request_id: str,
    action: str = Query("view_details"),
    user: CurrentUser = Depends(require_supplier),
):
    """Check RFQ access — membership-based in Year-1."""
    supplier = await _get_supplier_for_user(user)
    from app.services.supplier_monetization import check_rfq_access
    result = check_rfq_access(supplier["id"], rfq_request_id, action)
    return {"data": result}


@router.post("/credits/spend")
async def spend_credits_endpoint(
    body: dict,
    user: CurrentUser = Depends(require_supplier),
):
    """DISABLED in Year-1. Credits are not consumed."""
    raise HTTPException(402, detail="Credit system is retired. Active membership provides unlimited access.")
