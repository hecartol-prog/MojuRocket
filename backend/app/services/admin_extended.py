from __future__ import annotations

"""Extended admin operations: training model, file management, staff, settings, data export/import."""

import csv
import io
import json
import logging
from datetime import datetime, timezone
from typing import Any

from app.core.auth import STAFF_ROLES
from app.db.client import insert_audit, table

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════
# TRAINING PAIRS MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════

def list_training_pairs(
    *,
    is_valid: bool | None = None,
    has_geometry: bool | None = None,
    limit: int = 50,
    offset: int = 0,
    sort_by: str = "created_at",
    sort_desc: bool = True,
) -> dict[str, Any]:
    """List training pairs with filtering and stats."""
    query = table("training_pairs").select(
        "id, project_id, step_file_id, geometry_features, specification, "
        "predicted_target, predicted_low, predicted_high, predicted_confidence, "
        "actual_mold_price, actual_part_price, actual_currency, supplier_name, quote_date, "
        "error_ratio, abs_error_ratio, is_valid, validation_notes, reviewed_by, reviewed_at, created_at"
    )

    if is_valid is not None:
        query = query.eq("is_valid", is_valid)
    if has_geometry is True:
        query = query.not_.eq("geometry_features", "{}")

    order_dir = "desc" if sort_desc else "asc"
    query = query.order(sort_by, desc=sort_desc).range(offset, offset + limit - 1)

    result = query.execute()

    # Stats
    try:
        stats_result = table("training_pair_stats").select("*").limit(1).execute()
        stats = stats_result.data[0] if stats_result.data else {}
    except Exception:
        stats = {}

    return {
        "pairs": result.data,
        "stats": stats,
        "count": len(result.data),
    }


def create_training_pair_manually(
    *,
    project_id: str | None = None,
    step_file_id: str | None = None,
    geometry_features: dict[str, Any] | None = None,
    specification: dict[str, Any] | None = None,
    predicted_target: float,
    predicted_low: float | None = None,
    predicted_high: float | None = None,
    predicted_confidence: float | None = None,
    actual_mold_price: float,
    actual_part_price: float | None = None,
    actual_currency: str = "USD",
    supplier_name: str | None = None,
    notes: list[str] | None = None,
    actor_id: str | None = None,
) -> dict[str, Any]:
    """Manually create a training pair."""
    entry = {
        "project_id": project_id,
        "step_file_id": step_file_id,
        "geometry_features": geometry_features or {},
        "specification": specification or {},
        "predicted_target": predicted_target,
        "predicted_low": predicted_low,
        "predicted_high": predicted_high,
        "predicted_confidence": predicted_confidence,
        "actual_mold_price": actual_mold_price,
        "actual_part_price": actual_part_price,
        "actual_currency": actual_currency,
        "supplier_name": supplier_name,
        "validation_notes": notes or [],
        "calc_factors": {},
    }
    result = table("training_pairs").insert(entry).execute()
    pair = result.data[0] if result.data else {}

    if actor_id:
        insert_audit(
            actor_id=actor_id, company_id=None,
            action="training_pair_created", entity_type="training_pair",
            entity_id=pair.get("id"), metadata=entry,
        )
    return pair


def auto_create_training_pair_from_quote(
    *,
    project_id: str,
    normalized_quote_id: str,
    actor_id: str | None = None,
) -> dict[str, Any]:
    """Auto-create a training pair when a normalized quote is finalized."""
    # Fetch project data
    proj = table("rfq_projects").select("id, title, specification_id").eq("id", project_id).execute()
    if not proj.data:
        return {"status": "error", "message": "Project not found"}

    # Fetch specification
    spec_data = {}
    spec_id = proj.data[0].get("specification_id")
    if spec_id:
        spec_result = table("rfq_specifications").select("spec").eq("id", spec_id).execute()
        if spec_result.data:
            spec_data = spec_result.data[0].get("spec", {})

    # Fetch cost benchmark
    cost_result = (
        table("cost_benchmarks")
        .select("*")
        .eq("rfq_project_id", project_id)
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )
    cost_data = cost_result.data[0] if cost_result.data else {}

    # Fetch normalized quote
    quote_result = table("normalized_quotes").select("*").eq("id", normalized_quote_id).execute()
    if not quote_result.data:
        return {"status": "error", "message": "Normalized quote not found"}
    quote = quote_result.data[0]

    # Find STEP file
    files_result = (
        table("rfq_files")
        .select("id, filename, geometry_features")
        .eq("rfq_project_id", project_id)
        .execute()
    )
    step_file_id = None
    geom_features = {}
    for f in files_result.data:
        if any(f.get("filename", "").lower().endswith(s) for s in (".step", ".stp")):
            step_file_id = f["id"]
            geom_features = f.get("geometry_features") or {}
            break

    mold_price = quote.get("mold_price")
    if not mold_price:
        return {"status": "error", "message": "Quote has no mold price"}

    predicted = cost_data.get("target_amount", 0)
    if not predicted:
        return {"status": "error", "message": "No cost benchmark found"}

    entry = {
        "project_id": project_id,
        "step_file_id": step_file_id,
        "geometry_features": geom_features,
        "specification": spec_data,
        "predicted_target": predicted,
        "predicted_low": cost_data.get("low_amount"),
        "predicted_high": cost_data.get("high_amount"),
        "predicted_confidence": cost_data.get("confidence"),
        "calc_factors": cost_data.get("calc_factors", {}),
        "actual_mold_price": mold_price,
        "actual_part_price": quote.get("part_price"),
        "actual_currency": quote.get("currency", "USD"),
        "normalized_quote": quote,
        "supplier_id": quote.get("supplier_id"),
    }

    result = table("training_pairs").insert(entry).execute()
    pair = result.data[0] if result.data else {}

    if actor_id:
        insert_audit(
            actor_id=actor_id, company_id=None,
            action="training_pair_auto_created", entity_type="training_pair",
            entity_id=pair.get("id"), metadata={"project_id": project_id, "quote_id": normalized_quote_id},
        )

    return {"status": "created", "pair": pair}


def patch_training_pair(
    pair_id: str,
    *,
    is_valid: bool | None = None,
    actual_mold_price: float | None = None,
    actual_part_price: float | None = None,
    geometry_features: dict[str, Any] | None = None,
    notes: list[str] | None = None,
    reviewed_by: str | None = None,
    actor_id: str | None = None,
) -> dict[str, Any]:
    """Update a training pair."""
    updates: dict[str, Any] = {}
    if is_valid is not None:
        updates["is_valid"] = is_valid
    if actual_mold_price is not None:
        updates["actual_mold_price"] = actual_mold_price
    if actual_part_price is not None:
        updates["actual_part_price"] = actual_part_price
    if geometry_features is not None:
        updates["geometry_features"] = geometry_features
    if notes is not None:
        updates["validation_notes"] = notes
    if reviewed_by is not None:
        updates["reviewed_by"] = reviewed_by
        updates["reviewed_at"] = datetime.now(timezone.utc).isoformat()

    if not updates:
        return {"status": "no_changes"}

    result = table("training_pairs").update(updates).eq("id", pair_id).execute()
    pair = result.data[0] if result.data else {}

    if actor_id:
        insert_audit(
            actor_id=actor_id, company_id=None,
            action="training_pair_updated", entity_type="training_pair",
            entity_id=pair_id, metadata=updates,
        )
    return pair


def delete_training_pair(pair_id: str, *, actor_id: str | None = None) -> None:
    """Delete a training pair."""
    table("training_pairs").delete().eq("id", pair_id).execute()
    if actor_id:
        insert_audit(
            actor_id=actor_id, company_id=None,
            action="training_pair_deleted", entity_type="training_pair",
            entity_id=pair_id,
        )


# ═══════════════════════════════════════════════════════════════════════════
# ML MODEL MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════

def trigger_retrain(actor_id: str | None = None) -> dict[str, Any]:
    """Trigger model retraining."""
    from app.services.ml.trainer import train_residual_corrector
    return train_residual_corrector(trained_by=actor_id)


def get_model_status() -> dict[str, Any]:
    """Get current ML model and training data status."""
    from app.services.ml.inference import get_model_stats
    return get_model_stats()


def update_ml_settings(
    *,
    ml_model_active: bool | None = None,
    ml_blend_alpha: float | None = None,
    auto_retrain_threshold: int | None = None,
    actor_id: str | None = None,
) -> dict[str, Any]:
    """Update ML admin settings."""
    upserts = []
    if ml_model_active is not None:
        upserts.append({"key": "ml_model_active", "value": ml_model_active})
    if ml_blend_alpha is not None:
        upserts.append({"key": "ml_blend_alpha", "value": ml_blend_alpha})
    if auto_retrain_threshold is not None:
        upserts.append({"key": "auto_retrain_threshold", "value": auto_retrain_threshold})

    for up in upserts:
        table("admin_settings").upsert(up, on_conflict="key").execute()

    if actor_id:
        insert_audit(
            actor_id=actor_id, company_id=None,
            action="ml_settings_updated", entity_type="admin_settings",
            metadata={u["key"]: u["value"] for u in upserts},
        )
    return {"status": "updated", "changes": upserts}


def activate_model_version(version: str, *, actor_id: str | None = None) -> dict[str, Any]:
    """Activate a specific model version."""
    # Deactivate all
    table("ml_models").update({"is_active": False}).eq("is_active", True).execute()
    # Activate specified
    result = table("ml_models").update({"is_active": True, "deployed_at": datetime.now(timezone.utc).isoformat()}).eq("version", version).execute()

    # Update setting
    table("admin_settings").upsert({"key": "ml_model_active", "value": True}, on_conflict="key").execute()

    if actor_id:
        insert_audit(
            actor_id=actor_id, company_id=None,
            action="ml_model_activated", entity_type="ml_model",
            metadata={"version": version},
        )
    return {"status": "activated", "version": version}


def deactivate_model(*, actor_id: str | None = None) -> dict[str, Any]:
    """Deactivate ML model entirely."""
    table("ml_models").update({"is_active": False}).eq("is_active", True).execute()
    table("admin_settings").upsert({"key": "ml_model_active", "value": False}, on_conflict="key").execute()

    if actor_id:
        insert_audit(
            actor_id=actor_id, company_id=None,
            action="ml_model_deactivated", entity_type="ml_model",
        )
    return {"status": "deactivated"}


# ═══════════════════════════════════════════════════════════════════════════
# FILE MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════

def list_all_files(
    *,
    project_id: str | None = None,
    file_kind: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """List all files across all projects."""
    query = table("rfq_files").select(
        "id, filename, file_kind, byte_size, mime_type, extraction_status, "
        "extraction_metadata, geometry_features, rfq_project_id, created_at"
    )
    if project_id:
        query = query.eq("rfq_project_id", project_id)
    if file_kind:
        query = query.eq("file_kind", file_kind)
    query = query.order("created_at", desc=True).range(offset, offset + limit - 1)
    result = query.execute()
    return {"files": result.data, "count": len(result.data)}


def get_file_detail(file_id: str) -> dict[str, Any]:
    """Get detailed file info including extraction data."""
    result = (
        table("rfq_files")
        .select("*, rfq_projects(title)")
        .eq("id", file_id)
        .execute()
    )
    if not result.data:
        return {"error": "File not found"}
    return result.data[0]


def reextract_file(file_id: str, *, actor_id: str | None = None) -> dict[str, Any]:
    """Re-extract a file (useful after adding pythonOCC)."""
    file_result = (
        table("rfq_files")
        .select("id, filename, stored_at, rfq_project_id")
        .eq("id", file_id)
        .execute()
    )
    if not file_result.data:
        return {"error": "File not found"}

    file_row = file_result.data[0]
    filename = file_row["filename"]

    # Try to get file data from storage
    file_data = _get_file_data(file_row)
    if file_data is None:
        return {"error": "Could not retrieve file data from storage"}

    # Run extraction
    from app.services.documents.extract import ingest_file
    extracted = ingest_file(filename, file_data)

    # Run geometry extraction for CAD files
    geom_features = {}
    if any(filename.lower().endswith(s) for s in (".step", ".stp", ".iges", ".igs")):
        from app.services.geometry.extractor import extract_step_features
        geom = extract_step_features(filename, file_data)
        geom_features = geom.to_dict()

    # Update file record
    updates = {
        "extraction_status": "done" if extracted.status == "ok" else extracted.status,
        "extraction_text": extracted.text[:5000] if extracted.text else None,
        "extraction_metadata": {
            "file_kind": extracted.file_kind,
            "status": extracted.status,
            "cad_status": extracted.cad_status,
            "error": extracted.error,
            "metadata": extracted.metadata,
        },
        "geometry_features": geom_features,
    }
    table("rfq_files").update(updates).eq("id", file_id).execute()

    if actor_id:
        insert_audit(
            actor_id=actor_id, company_id=None,
            action="file_reextracted", entity_type="rfq_file",
            entity_id=file_id, metadata={"filename": filename, "status": extracted.status},
        )

    return {
        "status": "extracted",
        "filename": filename,
        "extraction_status": extracted.status,
        "cad_status": extracted.cad_status,
        "geometry_extracted": bool(geom_features.get("volume_mm3")),
        "geometry_features": geom_features,
    }


def _get_file_data(file_row: dict[str, Any]) -> bytes | None:
    """Retrieve file data from Supabase storage."""
    try:
        from app.core.config import get_settings
        settings = get_settings()
        if not settings.supabase_rest_url:
            return None

        stored_at = file_row.get("stored_at")
        if not stored_at:
            return None

        import httpx
        # Try downloading from storage
        url = f"{settings.supabase_rest_url}/storage/v1/object/{stored_at}"
        resp = httpx.get(url, timeout=30.0)
        if resp.status_code == 200:
            return resp.content
    except Exception as e:
        logger.warning("Failed to retrieve file data: %s", e)
    return None


# ═══════════════════════════════════════════════════════════════════════════
# STAFF MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════

def list_staff() -> list[dict[str, Any]]:
    """List all staff users with their details."""
    result = (
        table("users")
        .select("id, email, full_name, role, company_id, companies(name), created_at")
        .in_("role", list(STAFF_ROLES))
        .order("created_at")
        .execute()
    )
    return result.data


def _count_admins() -> int:
    query = table("users").select("id").eq("role", "muju_admin")
    from app.db.client import onboarding_migration_applied

    if onboarding_migration_applied():
        query = query.is_("deleted_at", "null")
    result = query.execute()
    return len(result.data or [])


def update_staff_role(user_id: str, new_role: str, *, actor_id: str | None = None, actor_is_admin: bool = False) -> dict[str, Any]:
    """Update a user's role. Refuses to demote or remove the last muju_admin.

    P0 FIX — Role escalation protection:
    - Only muju_admin can promote anyone TO muju_admin.
    - muju_operator can change roles to buyer or muju_operator, but NOT to muju_admin.
    - This prevents privilege escalation by operators.
    """
    if new_role not in ("buyer", "muju_operator", "muju_admin"):
        return {"error": f"Invalid role: {new_role}"}

    # P0: Only admins can assign the muju_admin role.
    if new_role == "muju_admin" and not actor_is_admin:
        return {"error": "Only administrators can assign the admin role."}

    current = table("users").select("id,role").eq("id", user_id).limit(1).execute()
    if not current.data:
        return {"error": "User not found."}
    current_role = current.data[0].get("role")
    if current_role == "muju_admin" and new_role != "muju_admin":
        if _count_admins() <= 1:
            return {"error": "Cannot demote or remove the last administrator."}

    table("users").update({"role": new_role}).eq("id", user_id).execute()

    if actor_id:
        insert_audit(
            actor_id=actor_id, company_id=None,
            action="staff_role_updated", entity_type="user",
            entity_id=user_id, metadata={"new_role": new_role, "previous_role": current_role},
        )
    return {"status": "updated", "user_id": user_id, "new_role": new_role}


# ═══════════════════════════════════════════════════════════════════════════
# ADMIN SETTINGS
# ═══════════════════════════════════════════════════════════════════════════

def get_all_settings() -> dict[str, Any]:
    """Get all admin settings."""
    result = table("admin_settings").select("key, value, updated_at").execute()
    return {s["key"]: {"value": s["value"], "updated_at": s["updated_at"]} for s in result.data}


def update_setting(key: str, value: Any, *, actor_id: str | None = None) -> dict[str, Any]:
    """Update a single admin setting."""
    table("admin_settings").upsert({"key": key, "value": value}, on_conflict="key").execute()
    if actor_id:
        insert_audit(
            actor_id=actor_id, company_id=None,
            action="setting_updated", entity_type="admin_settings",
            metadata={"key": key, "value": value},
        )
    return {"status": "updated", "key": key, "value": value}


# ═══════════════════════════════════════════════════════════════════════════
# DATA EXPORT
# ═══════════════════════════════════════════════════════════════════════════

EXPORTABLE_ENTITIES = {
    "rfq_projects": "id, title, status, process_code, priority, admin_notes, created_at",
    "suppliers": "id, name, city, country, process_capabilities, verification_status, is_active, preferred",
    "training_pairs": "id, predicted_target, actual_mold_price, error_ratio, is_valid, created_at",
    "cost_benchmarks": "id, rfq_project_id, target_amount, low_amount, high_amount, confidence, engine_version",
    "normalized_quotes": "id, rfq_project_id, supplier_id, mold_price, part_price, currency",
    "users": "id, email, full_name, role, company_id, created_at",
}


def export_data(
    entity_type: str,
    fmt: str = "json",
    filters: dict[str, Any] | None = None,
    *,
    actor_id: str | None = None,
) -> dict[str, Any]:
    """Export entity data as JSON or CSV."""
    if entity_type not in EXPORTABLE_ENTITIES:
        return {"error": f"Unknown entity type. Valid: {list(EXPORTABLE_ENTITIES.keys())}"}

    columns = EXPORTABLE_ENTITIES[entity_type]
    query = table(entity_type).select(columns)

    # Apply basic filters
    if filters:
        for key, val in filters.items():
            if isinstance(val, str) and key.endswith("_like"):
                query = query.ilike(key.replace("_like", ""), f"%{val}%")
            else:
                query = query.eq(key, val)

    result = query.execute()
    records = result.data

    if fmt == "csv":
        output = _to_csv(records)
    else:
        output = json.dumps(records, default=str, ensure_ascii=False)

    export_record = {
        "exported_by": actor_id,
        "entity_type": entity_type,
        "format": fmt,
        "record_count": len(records),
        "filters": filters or {},
    }
    table("data_exports").insert(export_record).execute()

    return {
        "status": "exported",
        "entity_type": entity_type,
        "format": fmt,
        "record_count": len(records),
        "data": output if fmt == "json" else None,
        "csv": output if fmt == "csv" else None,
    }


def _to_csv(records: list[dict[str, Any]]) -> str:
    """Convert list of dicts to CSV string."""
    if not records:
        return ""
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=records[0].keys())
    writer.writeheader()
    for record in records:
        row = {}
        for k, v in record.items():
            if isinstance(v, (dict, list)):
                row[k] = json.dumps(v, default=str)
            else:
                row[k] = v
        writer.writerow(row)
    return output.getvalue()
