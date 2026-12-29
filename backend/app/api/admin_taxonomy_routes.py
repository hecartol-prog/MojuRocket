# ═══════════════════════════════════════════════════════════════════════════
# Admin Taxonomy Management Routes — Phase 3
# CRUD for mold_processes, application_categories, product_families,
# product_family_categories, technical_capability_tags, equipment_types
# ═══════════════════════════════════════════════════════════════════════════

from fastapi import APIRouter, Depends, Query, HTTPException
from pydantic import BaseModel
from typing import Optional, Any
from app.core.auth import CurrentUser, require_staff, require_admin
from app.db.client import table, insert_audit

router = APIRouter(prefix="/admin/taxonomy")


# ═══════════════════════════════════════════════════════════════════════════
# PYDANTIC MODELS
# ═══════════════════════════════════════════════════════════════════════════

class MoldProcessIn(BaseModel):
    code: str
    name: str
    description: Optional[str] = None
    sort_order: Optional[int] = 0
    is_active: Optional[bool] = True


class MoldProcessPatch(BaseModel):
    code: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None
    sort_order: Optional[int] = None
    is_active: Optional[bool] = None


class CategoryIn(BaseModel):
    parent_id: Optional[str] = None
    name: str
    slug: str
    description: Optional[str] = None
    sort_order: Optional[int] = 0
    is_active: Optional[bool] = True
    mold_process_id: Optional[str] = None


class CategoryPatch(BaseModel):
    parent_id: Optional[str] = None
    name: Optional[str] = None
    slug: Optional[str] = None
    description: Optional[str] = None
    sort_order: Optional[int] = None
    is_active: Optional[bool] = None
    mold_process_id: Optional[str] = None


class ProductFamilyIn(BaseModel):
    name: str
    slug: str
    description: Optional[str] = None
    sort_order: Optional[int] = 0
    is_active: Optional[bool] = True


class ProductFamilyPatch(BaseModel):
    name: Optional[str] = None
    slug: Optional[str] = None
    description: Optional[str] = None
    sort_order: Optional[int] = None
    is_active: Optional[bool] = None


class ProductFamilyCategoryLink(BaseModel):
    product_family_id: str
    application_category_id: str


class CapabilityTagIn(BaseModel):
    group_code: str
    code: str
    name: str
    description: Optional[str] = None
    sort_order: Optional[int] = 0
    is_active: Optional[bool] = True


class CapabilityTagPatch(BaseModel):
    group_code: Optional[str] = None
    code: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None
    sort_order: Optional[int] = None
    is_active: Optional[bool] = None


class EquipmentTypeIn(BaseModel):
    category: str
    code: str
    name: str
    description: Optional[str] = None
    sort_order: Optional[int] = 0
    is_active: Optional[bool] = True
    attribute_schema: Optional[dict] = None


class EquipmentTypePatch(BaseModel):
    category: Optional[str] = None
    code: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None
    sort_order: Optional[int] = None
    is_active: Optional[bool] = None
    attribute_schema: Optional[dict] = None


def _audit(user: CurrentUser, action: str, entity_type: str, entity_id: str, detail: str = ""):
    insert_audit(
        actor_id=user.id,
        company_id=None,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        metadata={"detail": detail or f"{action} {entity_type}"},
    )


# ═══════════════════════════════════════════════════════════════════════════
# 1. MOLD PROCESSES
# ═══════════════════════════════════════════════════════════════════════════

@router.get("/mold-processes")
async def list_mold_processes(user: CurrentUser = Depends(require_staff)):
    """List all mold processes, ordered by sort_order."""
    resp = (
        table("mold_processes")
        .select("*")
        .order("sort_order")
        .execute()
    )
    return {"data": resp.data}


@router.post("/mold-processes")
async def create_mold_process(body: MoldProcessIn, user: CurrentUser = Depends(require_admin)):
    """Create a new mold process."""
    resp = table("mold_processes").insert(body.model_dump(exclude_unset=True)).execute()
    if not resp.data:
        raise HTTPException(500, detail="Failed to create mold process")
    _audit(user, "create", "mold_process", resp.data[0]["id"], body.name)
    return {"data": resp.data[0]}


@router.patch("/mold-processes/{item_id}")
async def patch_mold_process(item_id: str, body: MoldProcessPatch, user: CurrentUser = Depends(require_admin)):
    """Partial update of a mold process."""
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(400, detail="No fields to update")
    resp = table("mold_processes").update(updates).eq("id", item_id).execute()
    if not resp.data:
        raise HTTPException(404, detail="Mold process not found")
    _audit(user, "update", "mold_process", item_id)
    return {"data": resp.data[0]}


@router.delete("/mold-processes/{item_id}")
async def delete_mold_process(item_id: str, user: CurrentUser = Depends(require_admin)):
    """Delete a mold process."""
    resp = table("mold_processes").delete().eq("id", item_id).execute()
    if not resp.data:
        raise HTTPException(404, detail="Mold process not found")
    _audit(user, "delete", "mold_process", item_id)
    return {"status": "deleted", "id": item_id}


# ═══════════════════════════════════════════════════════════════════════════
# 2. APPLICATION CATEGORIES (hierarchical)
# ═══════════════════════════════════════════════════════════════════════════

@router.get("/categories")
async def list_categories(
    parent_only: bool = Query(False, description="If true, return only top-level categories"),
    include_process: bool = Query(True, description="Join mold_process name"),
    user: CurrentUser = Depends(require_staff),
):
    """List application categories, optionally as tree. Returns flat list with parent_id for tree building on client."""
    select_cols = "id, parent_id, name, slug, description, sort_order, is_active, created_at, updated_at"
    if include_process:
        select_cols += ", mold_processes(name)"
    resp = (
        table("application_categories")
        .select(select_cols)
        .order("sort_order")
        .execute()
    )
    return {"data": resp.data}


@router.post("/categories")
async def create_category(body: CategoryIn, user: CurrentUser = Depends(require_admin)):
    """Create an application category (top-level or sub-category)."""
    payload = body.model_dump(exclude_unset=True)
    resp = table("application_categories").insert(payload).execute()
    if not resp.data:
        raise HTTPException(500, detail="Failed to create category")
    _audit(user, "create", "application_category", resp.data[0]["id"], body.name)
    return {"data": resp.data[0]}


@router.patch("/categories/{item_id}")
async def patch_category(item_id: str, body: CategoryPatch, user: CurrentUser = Depends(require_admin)):
    """Partial update of an application category."""
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(400, detail="No fields to update")
    resp = table("application_categories").update(updates).eq("id", item_id).execute()
    if not resp.data:
        raise HTTPException(404, detail="Category not found")
    _audit(user, "update", "application_category", item_id)
    return {"data": resp.data[0]}


@router.delete("/categories/{item_id}")
async def delete_category(item_id: str, user: CurrentUser = Depends(require_admin)):
    """Delete an application category. Cascade will handle children and links."""
    resp = table("application_categories").delete().eq("id", item_id).execute()
    if not resp.data:
        raise HTTPException(404, detail="Category not found")
    _audit(user, "delete", "application_category", item_id)
    return {"status": "deleted", "id": item_id}


# ═══════════════════════════════════════════════════════════════════════════
# 3. PRODUCT FAMILIES
# ═══════════════════════════════════════════════════════════════════════════

@router.get("/product-families")
async def list_product_families(user: CurrentUser = Depends(require_staff)):
    """List all product families with their category links."""
    resp = (
        table("product_families")
        .select("*, product_family_categories(application_category_id, application_categories(name, slug))")
        .order("sort_order")
        .execute()
    )
    return {"data": resp.data}


@router.post("/product-families")
async def create_product_family(body: ProductFamilyIn, user: CurrentUser = Depends(require_admin)):
    """Create a product family."""
    resp = table("product_families").insert(body.model_dump(exclude_unset=True)).execute()
    if not resp.data:
        raise HTTPException(500, detail="Failed to create product family")
    _audit(user, "create", "product_family", resp.data[0]["id"], body.name)
    return {"data": resp.data[0]}


@router.patch("/product-families/{item_id}")
async def patch_product_family(item_id: str, body: ProductFamilyPatch, user: CurrentUser = Depends(require_admin)):
    """Partial update of a product family."""
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(400, detail="No fields to update")
    resp = table("product_families").update(updates).eq("id", item_id).execute()
    if not resp.data:
        raise HTTPException(404, detail="Product family not found")
    _audit(user, "update", "product_family", item_id)
    return {"data": resp.data[0]}


@router.delete("/product-families/{item_id}")
async def delete_product_family(item_id: str, user: CurrentUser = Depends(require_admin)):
    """Delete a product family."""
    resp = table("product_families").delete().eq("id", item_id).execute()
    if not resp.data:
        raise HTTPException(404, detail="Product family not found")
    _audit(user, "delete", "product_family", item_id)
    return {"status": "deleted", "id": item_id}


# ═══════════════════════════════════════════════════════════════════════════
# 4. PRODUCT FAMILY – CATEGORY LINKS (M:N)
# ═══════════════════════════════════════════════════════════════════════════

@router.get("/product-family-categories")
async def list_product_family_categories(user: CurrentUser = Depends(require_staff)):
    """List all product-family ↔ category links."""
    resp = (
        table("product_family_categories")
        .select("id, product_family_id, application_category_id, created_at, product_families(name), application_categories(name)")
        .execute()
    )
    return {"data": resp.data}


@router.post("/product-family-categories")
async def create_product_family_category(body: ProductFamilyCategoryLink, user: CurrentUser = Depends(require_admin)):
    """Link a product family to an application category."""
    resp = table("product_family_categories").insert(body.model_dump()).execute()
    if not resp.data:
        raise HTTPException(500, detail="Failed to create link (may already exist)")
    _audit(user, "create", "product_family_category", resp.data[0]["id"])
    return {"data": resp.data[0]}


@router.delete("/product-family-categories/{item_id}")
async def delete_product_family_category(item_id: str, user: CurrentUser = Depends(require_admin)):
    """Remove a product-family ↔ category link."""
    resp = table("product_family_categories").delete().eq("id", item_id).execute()
    if not resp.data:
        raise HTTPException(404, detail="Link not found")
    _audit(user, "delete", "product_family_category", item_id)
    return {"status": "deleted", "id": item_id}


# ═══════════════════════════════════════════════════════════════════════════
# 5. TECHNICAL CAPABILITY TAGS
# ═══════════════════════════════════════════════════════════════════════════

@router.get("/capability-tags")
async def list_capability_tags(user: CurrentUser = Depends(require_staff)):
    """List all technical capability tags, ordered by group and sort_order."""
    resp = (
        table("technical_capability_tags")
        .select("*")
        .order("group_code", "sort_order")
        .execute()
    )
    return {"data": resp.data}


@router.post("/capability-tags")
async def create_capability_tag(body: CapabilityTagIn, user: CurrentUser = Depends(require_admin)):
    """Create a technical capability tag."""
    resp = table("technical_capability_tags").insert(body.model_dump(exclude_unset=True)).execute()
    if not resp.data:
        raise HTTPException(500, detail="Failed to create capability tag")
    _audit(user, "create", "capability_tag", resp.data[0]["id"], f"{body.group_code}/{body.code}")
    return {"data": resp.data[0]}


@router.patch("/capability-tags/{item_id}")
async def patch_capability_tag(item_id: str, body: CapabilityTagPatch, user: CurrentUser = Depends(require_admin)):
    """Partial update of a capability tag."""
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(400, detail="No fields to update")
    resp = table("technical_capability_tags").update(updates).eq("id", item_id).execute()
    if not resp.data:
        raise HTTPException(404, detail="Capability tag not found")
    _audit(user, "update", "capability_tag", item_id)
    return {"data": resp.data[0]}


@router.delete("/capability-tags/{item_id}")
async def delete_capability_tag(item_id: str, user: CurrentUser = Depends(require_admin)):
    """Delete a capability tag."""
    resp = table("technical_capability_tags").delete().eq("id", item_id).execute()
    if not resp.data:
        raise HTTPException(404, detail="Capability tag not found")
    _audit(user, "delete", "capability_tag", item_id)
    return {"status": "deleted", "id": item_id}


# ═══════════════════════════════════════════════════════════════════════════
# 6. EQUIPMENT TYPES
# ═══════════════════════════════════════════════════════════════════════════

@router.get("/equipment-types")
async def list_equipment_types(user: CurrentUser = Depends(require_staff)):
    """List all equipment types, ordered by category and sort_order."""
    resp = (
        table("equipment_types")
        .select("*")
        .order("category", "sort_order")
        .execute()
    )
    return {"data": resp.data}


@router.post("/equipment-types")
async def create_equipment_type(body: EquipmentTypeIn, user: CurrentUser = Depends(require_admin)):
    """Create an equipment type."""
    resp = table("equipment_types").insert(body.model_dump(exclude_unset=True)).execute()
    if not resp.data:
        raise HTTPException(500, detail="Failed to create equipment type")
    _audit(user, "create", "equipment_type", resp.data[0]["id"], body.code)
    return {"data": resp.data[0]}


@router.patch("/equipment-types/{item_id}")
async def patch_equipment_type(item_id: str, body: EquipmentTypePatch, user: CurrentUser = Depends(require_admin)):
    """Partial update of an equipment type."""
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(400, detail="No fields to update")
    resp = table("equipment_types").update(updates).eq("id", item_id).execute()
    if not resp.data:
        raise HTTPException(404, detail="Equipment type not found")
    _audit(user, "update", "equipment_type", item_id)
    return {"data": resp.data[0]}


@router.delete("/equipment-types/{item_id}")
async def delete_equipment_type(item_id: str, user: CurrentUser = Depends(require_admin)):
    """Delete an equipment type."""
    resp = table("equipment_types").delete().eq("id", item_id).execute()
    if not resp.data:
        raise HTTPException(404, detail="Equipment type not found")
    _audit(user, "delete", "equipment_type", item_id)
    return {"status": "deleted", "id": item_id}
