from __future__ import annotations

"""Extended admin API routes: training model, files, staff, settings, export."""

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Form, status
from pydantic import BaseModel, Field
from typing import Any

from app.core.auth import CurrentUser, require_admin, require_staff
from app.core.logging import logger
from app.db.client import onboarding_migration_applied, insert_audit, table
from app.services import admin_extended

router = APIRouter(prefix="/admin")


# ═══════════════════════════════════════════════════════════════════════════
# Training Pairs
# ═══════════════════════════════════════════════════════════════════════════

@router.get("/training/pairs")
def get_training_pairs(
    is_valid: bool | None = Query(None),
    has_geometry: bool | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(require_staff),
):
    return admin_extended.list_training_pairs(
        is_valid=is_valid,
        has_geometry=has_geometry,
        limit=limit,
        offset=offset,
    )


class TrainingPairCreateIn(BaseModel):
    predicted_target: float
    actual_mold_price: float
    predicted_low: float | None = None
    predicted_high: float | None = None
    predicted_confidence: float | None = None
    actual_part_price: float | None = None
    actual_currency: str = "USD"
    project_id: str | None = None
    step_file_id: str | None = None
    geometry_features: dict[str, Any] | None = None
    specification: dict[str, Any] | None = None
    supplier_name: str | None = None
    notes: list[str] | None = None


@router.post("/training/pairs")
def create_training_pair(body: TrainingPairCreateIn, user: CurrentUser = Depends(require_staff)):
    return admin_extended.create_training_pair_manually(
        predicted_target=body.predicted_target,
        actual_mold_price=body.actual_mold_price,
        predicted_low=body.predicted_low,
        predicted_high=body.predicted_high,
        predicted_confidence=body.predicted_confidence,
        actual_part_price=body.actual_part_price,
        actual_currency=body.actual_currency,
        project_id=body.project_id,
        step_file_id=body.step_file_id,
        geometry_features=body.geometry_features,
        specification=body.specification,
        supplier_name=body.supplier_name,
        notes=body.notes,
        actor_id=user.id,
    )


class TrainingPairPatchIn(BaseModel):
    is_valid: bool | None = None
    actual_mold_price: float | None = None
    actual_part_price: float | None = None
    geometry_features: dict[str, Any] | None = None
    notes: list[str] | None = None


@router.patch("/training/pairs/{pair_id}")
def patch_training_pair(pair_id: str, body: TrainingPairPatchIn, user: CurrentUser = Depends(require_staff)):
    return admin_extended.patch_training_pair(
        pair_id=pair_id,
        is_valid=body.is_valid,
        actual_mold_price=body.actual_mold_price,
        actual_part_price=body.actual_part_price,
        geometry_features=body.geometry_features,
        notes=body.notes,
        reviewed_by=user.id,
        actor_id=user.id,
    )


@router.delete("/training/pairs/{pair_id}")
def delete_training_pair(pair_id: str, user: CurrentUser = Depends(require_staff)):
    admin_extended.delete_training_pair(pair_id=pair_id, actor_id=user.id)
    return {"status": "deleted"}


@router.post("/training/auto-pair/{project_id}/{quote_id}")
def auto_create_pair(project_id: str, quote_id: str, user: CurrentUser = Depends(require_staff)):
    return admin_extended.auto_create_training_pair_from_quote(
        project_id=project_id,
        normalized_quote_id=quote_id,
        actor_id=user.id,
    )


# ═══════════════════════════════════════════════════════════════════════════
# ML Model
# ═══════════════════════════════════════════════════════════════════════════

@router.get("/training/model-status")
def model_status(user: CurrentUser = Depends(require_staff)):
    return admin_extended.get_model_status()


@router.post("/training/retrain")
def retrain_model(user: CurrentUser = Depends(require_staff)):
    logger.info("Admin %s triggered ML retrain", user.email)
    return admin_extended.trigger_retrain(actor_id=user.id)


class MLSettingsIn(BaseModel):
    ml_model_active: bool | None = None
    ml_blend_alpha: float | None = Field(None, ge=0.0, le=1.0)
    auto_retrain_threshold: int | None = Field(None, ge=1)


@router.patch("/training/settings")
def update_ml_settings(body: MLSettingsIn, user: CurrentUser = Depends(require_staff)):
    return admin_extended.update_ml_settings(
        ml_model_active=body.ml_model_active,
        ml_blend_alpha=body.ml_blend_alpha,
        auto_retrain_threshold=body.auto_retrain_threshold,
        actor_id=user.id,
    )


@router.post("/training/activate/{version}")
def activate_model(version: str, user: CurrentUser = Depends(require_staff)):
    return admin_extended.activate_model_version(version=version, actor_id=user.id)


@router.post("/training/deactivate")
def deactivate_ml_model(user: CurrentUser = Depends(require_staff)):
    return admin_extended.deactivate_model(actor_id=user.id)


# ═══════════════════════════════════════════════════════════════════════════
# File Management
# ═══════════════════════════════════════════════════════════════════════════

@router.get("/files")
def list_files(
    project_id: str | None = Query(None),
    file_kind: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(require_staff),
):
    return admin_extended.list_all_files(
        project_id=project_id,
        file_kind=file_kind,
        limit=limit,
        offset=offset,
    )


@router.get("/files/{file_id}")
def file_detail(file_id: str, user: CurrentUser = Depends(require_staff)):
    result = admin_extended.get_file_detail(file_id)
    if "error" in result:
        raise HTTPException(status.HTTP_404_NOT_FOUND, result["error"])
    return result


@router.post("/files/{file_id}/reextract")
def reextract_file(file_id: str, user: CurrentUser = Depends(require_staff)):
    result = admin_extended.reextract_file(file_id, actor_id=user.id)
    if "error" in result:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, result["error"])
    return result


# ═══════════════════════════════════════════════════════════════════════════
# Staff Management
# ═══════════════════════════════════════════════════════════════════════════

@router.get("/staff")
def get_staff(user: CurrentUser = Depends(require_staff)):
    return admin_extended.list_staff()


class StaffRoleIn(BaseModel):
    user_id: str
    new_role: str


@router.patch("/staff/role")
def change_staff_role(body: StaffRoleIn, user: CurrentUser = Depends(require_admin)):
    result = admin_extended.update_staff_role(
        user_id=body.user_id,
        new_role=body.new_role,
        actor_id=user.id,
        actor_is_admin=user.is_admin,
    )
    if "error" in result:
        detail = result["error"]
        if "admin role" in str(detail).lower():
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail)
        code = status.HTTP_409_CONFLICT if "last administrator" in str(detail).lower() else status.HTTP_400_BAD_REQUEST
        raise HTTPException(code, detail)
    return result


# ═══════════════════════════════════════════════════════════════════════════
# Admin Settings
# ═══════════════════════════════════════════════════════════════════════════

# P1 FIX: Allowlist of known setting keys. Prevents staff from injecting
# arbitrary settings that could change application behavior.
ALLOWED_SETTING_KEYS = frozenset({
    "ml_model_active",
    "ml_blend_alpha",
    "auto_retrain_threshold",
    "cost_engine_version",
    "default_currency",
    "max_file_size_mb",
    "maintenance_mode",
    "feature_supplier_portal",
    "feature_ai_analysis",
})

@router.get("/settings")
def get_settings(user: CurrentUser = Depends(require_staff)):
    return admin_extended.get_all_settings()


class SettingUpdateIn(BaseModel):
    key: str
    value: Any


@router.patch("/settings")
def update_setting(body: SettingUpdateIn, user: CurrentUser = Depends(require_admin)):
    # P1 FIX: Validate setting key against allowlist
    if body.key not in ALLOWED_SETTING_KEYS:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Unknown setting key: {body.key}. Allowed keys: {', '.join(sorted(ALLOWED_SETTING_KEYS))}",
        )
    return admin_extended.update_setting(
        key=body.key,
        value=body.value,
        actor_id=user.id,
    )


# ═══════════════════════════════════════════════════════════════════════════
# Data Export
# ═══════════════════════════════════════════════════════════════════════════

@router.get("/export/{entity_type}")
def export_entity(
    entity_type: str,
    format: str = Query("json", pattern="^(json|csv)$"),
    user: CurrentUser = Depends(require_staff),
):
    result = admin_extended.export_data(
        entity_type=entity_type,
        fmt=format,
        actor_id=user.id,
    )
    if "error" in result:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, result["error"])
    return result


# ═══════════════════════════════════════════════════════════════
# Customer Management
# ═══════════════════════════════════════════════════════════════

@router.get("/customers")
def list_customers(
    q: str | None = Query(None, description="Search by name, email, or company"),
    status: str | None = Query(None, pattern="^(active|suspended|pending_email|email_verified|profile_incomplete|deleted)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(require_staff),
):
    from app.db.client import table

    migration_ok = onboarding_migration_applied()
    user_cols = (
        "id,email,full_name,role,company_id,onboarding_status,suspended_at,suspended_by,suspension_reason,deleted_at,created_at"
        if migration_ok
        else "id,email,full_name,role,company_id,created_at"
    )
    company_cols = (
        "id,name,industry,website,country,is_active"
        if migration_ok
        else "id,name"
    )
    select = f"{user_cols},companies({company_cols})"

    query = (
        table("users")
        .select(select)
        .neq("role", "muju_operator")
        .neq("role", "muju_admin")
        .order("created_at", desc=True)
    )
    if migration_ok:
        if status == "deleted":
            query = query.not_.is_("deleted_at", "null")
        else:
            query = query.is_("deleted_at", "null")
            if status:
                query = query.eq("onboarding_status", status)
    elif status and status not in ("active", "deleted"):
        # Migration not applied — no onboarding statuses exist yet, return empty
        return {"customers": [], "status_counts": {}, "count": 0}
    if q:
        # Escape PostgREST special characters in search query to prevent filter injection
        safe_q = q.replace("%", r"\%").replace("_", r"\_").replace(",", r"\,").replace(".", r"\.").replace("(", r"\(").replace(")", r"\)")
        query = query.or_(f"full_name.ilike.%{safe_q}%,email.ilike.%{safe_q}%")
    result = query.range(offset, offset + limit - 1).execute()

    # Status counts
    status_counts: dict[str, int] = {}
    if migration_ok:
        # Count live users by onboarding_status
        counts_result = (
            table("users")
            .select("onboarding_status")
            .is_("deleted_at", "null")
            .neq("role", "muju_operator")
            .neq("role", "muju_admin")
            .execute()
        )
        for row in counts_result.data:
            s = row.get("onboarding_status") or "active"
            status_counts[s] = status_counts.get(s, 0) + 1
        # Count deleted users separately
        deleted_result = (
            table("users")
            .select("id")
            .not_.is_("deleted_at", "null")
            .neq("role", "muju_operator")
            .neq("role", "muju_admin")
            .execute()
        )
        if deleted_result.data:
            status_counts["deleted"] = len(deleted_result.data)
    else:
        counts_result = (
            table("users")
            .select("id")
            .neq("role", "muju_operator")
            .neq("role", "muju_admin")
            .execute()
        )
        status_counts["active"] = len(counts_result.data)

    return {"customers": result.data, "status_counts": status_counts, "count": len(result.data)}


@router.get("/customers/{user_id}")
def get_customer(user_id: str, user: CurrentUser = Depends(require_staff)):
    from app.db.client import table

    migration_ok = onboarding_migration_applied()
    user_cols = (
        "id,email,full_name,role,company_id,onboarding_status,suspended_at,suspended_by,suspension_reason,deleted_at,created_at,preferred_language,communication_language,country,currency,timezone"
        if migration_ok
        else "id,email,full_name,role,company_id,created_at,preferred_language,communication_language,country,currency,timezone"
    )
    result = (
        table("users")
        .select(f"{user_cols},companies(*)")
        .eq("id", user_id)
        .execute()
    )
    if not result.data:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Customer not found.")
    customer = result.data[0]
    if customer.get("role") in ("muju_operator", "muju_admin"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Cannot manage staff accounts here.")
    rfq_result = table("rfq_projects").select("id").eq("created_by", user_id).execute()
    customer["rfq_count"] = len(rfq_result.data)
    return customer


class CustomerPatchIn(BaseModel):
    """P1 FIX: All string fields have max_length validators.
    P1 FIX: Missing DB fields added (contact_phone, whatsapp, city, employee_count, job_title).
    """
    full_name: str | None = Field(None, max_length=200)
    company_name: str | None = Field(None, max_length=200)
    industry: str | None = Field(None, max_length=100)
    website: str | None = Field(None, max_length=500)
    country: str | None = Field(None, max_length=8)
    sourcing_categories: list[str] | None = None
    suspend: bool | None = None
    suspension_reason: str | None = Field(None, max_length=500)
    # P1: Previously missing fields from DB
    contact_phone: str | None = Field(None, max_length=50)
    whatsapp: str | None = Field(None, max_length=50)
    city: str | None = Field(None, max_length=100)
    employee_count: int | None = Field(None, ge=0, le=1000000)
    job_title: str | None = Field(None, max_length=100)


@router.patch("/customers/{user_id}")
def patch_customer(user_id: str, body: CustomerPatchIn, user: CurrentUser = Depends(require_staff)):
    from app.db.client import table, insert_audit

    migration_ok = onboarding_migration_applied()
    user_select = (
        "id,email,full_name,role,company_id,onboarding_status,suspended_at"
        if migration_ok
        else "id,email,full_name,role,company_id"
    )
    result = table("users").select(user_select).eq("id", user_id).execute()
    if not result.data:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Customer not found.")
    target = result.data[0]
    if target.get("role") in ("muju_operator", "muju_admin"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Cannot modify staff accounts.")

    user_patch: dict[str, Any] = {}
    company_patch: dict[str, Any] = {}

    if body.full_name is not None:
        user_patch["full_name"] = body.full_name.strip()
    # P1: New user-level fields
    if body.contact_phone is not None:
        user_patch["contact_phone"] = body.contact_phone.strip()
    if body.whatsapp is not None:
        user_patch["whatsapp"] = body.whatsapp.strip()
    if body.job_title is not None:
        user_patch["job_title"] = body.job_title.strip()
    if body.suspend is not None and migration_ok:
        if body.suspend and not target.get("suspended_at"):
            from datetime import datetime, timezone
            user_patch["suspended_at"] = datetime.now(timezone.utc).isoformat()
            user_patch["suspended_by"] = user.id
            user_patch["suspension_reason"] = body.suspension_reason or "Suspended by admin"
            user_patch["onboarding_status"] = "suspended"
            insert_audit(actor_id=user.id, company_id=target.get("company_id"), action="customer_suspended", entity_type="user", entity_id=user_id, metadata={"reason": body.suspension_reason})
        elif not body.suspend and target.get("suspended_at"):
            user_patch["suspended_at"] = None
            user_patch["suspended_by"] = None
            user_patch["suspension_reason"] = None
            user_patch["onboarding_status"] = "active"
            insert_audit(actor_id=user.id, company_id=target.get("company_id"), action="customer_reactivated", entity_type="user", entity_id=user_id)

    if body.industry is not None:
        company_patch["industry"] = body.industry.strip()
    if body.website is not None:
        company_patch["website"] = body.website.strip()
    if body.country is not None:
        company_patch["country"] = body.country.strip()[:8]
    if body.sourcing_categories is not None:
        company_patch["sourcing_categories"] = body.sourcing_categories
    if body.company_name is not None and target.get("company_id"):
        company_patch["name"] = body.company_name.strip()
    # P1: New company-level fields
    if body.city is not None:
        company_patch["city"] = body.city.strip()
    if body.employee_count is not None:
        company_patch["employee_count"] = body.employee_count

    if user_patch:
        table("users").update(user_patch).eq("id", user_id).execute()
    if company_patch and target.get("company_id"):
        table("companies").update(company_patch).eq("id", target["company_id"]).execute()

    insert_audit(actor_id=user.id, company_id=target.get("company_id"), action="customer_updated", entity_type="user", entity_id=user_id, metadata={"fields_changed": list(user_patch.keys()) + list(company_patch.keys())})
    return {"ok": True}


class CustomerDeleteIn(BaseModel):
    confirm_email: str


@router.delete("/customers/{user_id}")
def delete_customer(user_id: str, body: CustomerDeleteIn, user: CurrentUser = Depends(require_admin)):
    from app.services.customer_deletion import delete_customer as safe_delete, DeletionError

    try:
        return safe_delete(
            target_user_id=user_id,
            admin_user_id=user.id,
            confirm_email=body.confirm_email,
        )
    except DeletionError as exc:
        code = status.HTTP_400_BAD_REQUEST
        if isinstance(exc, ProtectedAccountError):
            code = status.HTTP_403_FORBIDDEN
        elif isinstance(exc, AlreadyDeletedError):
            code = status.HTTP_409_CONFLICT
        elif isinstance(exc, UserNotFoundError):
            code = status.HTTP_404_NOT_FOUND
        raise HTTPException(code, str(exc)) from None


# ═══════════════════════════════════════════════════════════════════════════
# RFQ Archive / Restore / Delete
# ═══════════════════════════════════════════════════════════════════════════

@router.post("/rfqs/{project_id}/archive")
def archive_rfq(project_id: str, user: CurrentUser = Depends(require_staff)):
    from app.db.client import table, insert_audit
    from datetime import datetime, timezone

    if not onboarding_migration_applied():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "RFQ archival requires the onboarding migration. Please run the migration SQL first.")

    result = table("rfq_projects").select("id,company_id,archived_at").eq("id", project_id).execute()
    if not result.data:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "RFQ not found.")
    if result.data[0].get("archived_at"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "RFQ is already archived.")

    table("rfq_projects").update({
        "archived_at": datetime.now(timezone.utc).isoformat(),
        "archived_by": user.id,
    }).eq("id", project_id).execute()
    insert_audit(actor_id=user.id, company_id=result.data[0].get("company_id"), action="rfq_archived", entity_type="rfq_project", entity_id=project_id)
    return {"ok": True}


@router.post("/rfqs/{project_id}/restore")
def restore_rfq(project_id: str, user: CurrentUser = Depends(require_staff)):
    from app.db.client import table, insert_audit

    if not onboarding_migration_applied():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "RFQ restore requires the onboarding migration. Please run the migration SQL first.")

    result = table("rfq_projects").select("id,company_id,archived_at").eq("id", project_id).execute()
    if not result.data:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "RFQ not found.")
    if not result.data[0].get("archived_at"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "RFQ is not archived.")

    table("rfq_projects").update({"archived_at": None, "archived_by": None}).eq("id", project_id).execute()
    insert_audit(actor_id=user.id, company_id=result.data[0].get("company_id"), action="rfq_restored", entity_type="rfq_project", entity_id=project_id)
    return {"ok": True}


@router.delete("/rfqs/{project_id}")
def delete_rfq(project_id: str, user: CurrentUser = Depends(require_admin)):
    """Permanently delete an RFQ. Use POST .../archive for soft-delete instead.

    Deletion is atomic via the delete_rfq_cascade Postgres function. There is
    no row-by-row fallback: a partial delete is worse than a failed request.
    """
    from app.db.client import get_supabase, table

    result = table("rfq_projects").select("id,company_id,title,status").eq("id", project_id).execute()
    if not result.data:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "RFQ not found.")

    rfq = result.data[0]
    try:
        get_supabase().rpc(
            "delete_rfq_cascade",
            {
                "p_project_id": project_id,
                "p_actor_id": user.id,
                "p_title": rfq.get("title") or "",
            },
        ).execute()
    except Exception as exc:
        logger.exception("rfq_permanent_delete_failed project_id=%s", project_id)
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Permanent RFQ delete failed; no rows were changed. Apply the security_integrity migration and retry.",
        ) from exc
    return {"ok": True, "permanently_deleted": True}


# ═══════════════════════════════════════════════════════════════════════════
# RFQ Classification (Phase 5)
# ═══════════════════════════════════════════════════════════════════════════

@router.post("/rfqs/{rfq_id}/classify")
def classify_rfq(
    rfq_id: str,
    use_ai: bool = Query(True),
    user: CurrentUser = Depends(require_staff),
):
    """Classify an RFQ into taxonomy (process, category, product family)."""
    from app.services.rfq_classifier import classify_and_update_rfq
    from app.services.workflow import get_project

    project = get_project(rfq_id)
    if not project:
        raise HTTPException(404, detail="RFQ not found")

    spec = project.get("specifications") or {}
    extracted = ""
    if project.get("extracted_text"):
        extracted = project["extracted_text"]
    elif project.get("extraction_text"):
        extracted = project["extraction_text"]

    result = classify_and_update_rfq(rfq_id, spec, extracted, use_ai=use_ai)
    insert_audit(
        actor_id=user.id,
        company_id=None,
        action="classify_rfq",
        entity_type="rfq_projects",
        entity_id=rfq_id,
        detail=f"method={result['method']} confidence={result['confidence']}",
    )
    return {"data": result}


@router.post("/rfqs/classify-batch")
def classify_batch(
    limit: int = Query(50, ge=1, le=500),
    use_ai: bool = Query(False),
    user: CurrentUser = Depends(require_staff),
):
    """Batch-classify unclassified RFQs."""
    from app.services.rfq_classifier import classify_and_update_rfq
    from app.db.client import table

    # Find RFQs without classification
    resp = (
        table("rfq_projects")
        .select("id, specifications, extracted_text, extraction_text")
        .is_("application_category_id", "null")
        .limit(limit)
        .execute()
    )

    results = []
    for rfq in resp.data:
        spec = rfq.get("specifications") or {}
        extracted = rfq.get("extracted_text") or rfq.get("extraction_text") or ""
        result = classify_and_update_rfq(rfq["id"], spec, extracted, use_ai=use_ai)
        results.append({"rfq_id": rfq["id"], **result})

    insert_audit(
        actor_id=user.id,
        company_id=None,
        action="classify_rfq_batch",
        entity_type="rfq_projects",
        entity_id="batch",
        detail=f"classified {len(results)} RFQs, method={'ai' if use_ai else 'rules'}",
    )
    return {"data": results, "count": len(results)}


# ═══════════════════════════════════════════════════════════════════════════
# Capability-Based Matching (Phase 5)
# ═══════════════════════════════════════════════════════════════════════════

@router.get("/rfqs/{rfq_id}/capability-matches")
def get_capability_matches(
    rfq_id: str,
    user: CurrentUser = Depends(require_staff),
):
    """Run the same observable matcher used by production workflow."""
    from app.services.intelligence_pipeline import run_supplier_matching

    project = (
        table("rfq_projects")
        .select("id, company_id, rfq_specifications(spec)")
        .eq("id", rfq_id)
        .limit(1)
        .execute()
    )
    if not project.data:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "RFQ not found.")
    row = project.data[0]
    related = row.get("rfq_specifications") or []
    if isinstance(related, list):
        related = related[0] if related else {}
    spec = related.get("spec") if isinstance(related, dict) else {}
    return run_supplier_matching(
        rfq_project_id=rfq_id,
        spec=spec or {},
        user_company_id=row["company_id"],
    )


# ═══════════════════════════════════════════════════════════════
# Cost Intelligence (Phase 7)
# ═══════════════════════════════════════════════════════════════

@router.get("/cost-intelligence/benchmark")
def get_benchmark(
    application_category_id: str | None = Query(None),
    product_family_id: str | None = Query(None),
    cavities: int | None = Query(None),
    mold_steel: str | None = Query(None),
    hot_runner: bool | None = Query(None),
    user: CurrentUser = Depends(require_staff),
):
    from app.services.cost_intelligence import get_benchmark_price
    result = get_benchmark_price(application_category_id, product_family_id, cavities, mold_steel, hot_runner)
    return {"data": result}


@router.get("/cost-intelligence/compare")
def compare_price(
    quoted_price: float = Query(..., description="Price to compare"),
    application_category_id: str | None = Query(None),
    product_family_id: str | None = Query(None),
    cavities: int | None = Query(None),
    user: CurrentUser = Depends(require_staff),
):
    from app.services.cost_intelligence import get_benchmark_price, compare_to_benchmark
    benchmark = get_benchmark_price(application_category_id, product_family_id, cavities)
    result = compare_to_benchmark(quoted_price, benchmark)
    return {"data": result}


@router.get("/cost-intelligence/category-ranges")
def category_price_ranges(user: CurrentUser = Depends(require_staff)):
    from app.services.cost_intelligence import get_category_price_ranges
    return {"data": get_category_price_ranges()}


@router.post("/cost-intelligence/approve-benchmark")
def approve_benchmark(
    quotation_ids: list[str],
    user: CurrentUser = Depends(require_admin),
):
    """Approve quotations for inclusion in benchmark."""
    count = 0
    for qid in quotation_ids:
        resp = table("historical_quotations").update({"included_in_benchmark": True}).eq("id", qid).eq("included_in_benchmark", False).execute()
        if resp.data:
            count += 1
    insert_audit(
        actor_id=user.id,
        company_id=None,
        action="approve_benchmark",
        entity_type="historical_quotations",
        entity_id=f"batch-{len(quotation_ids)}",
        detail=f"Approved {count} quotations for benchmark inclusion",
    )
    return {"data": {"approved": count, "total": len(quotation_ids)}}

