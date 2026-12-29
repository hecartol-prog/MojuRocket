from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from fastapi import HTTPException, status

from app.core.config import get_settings
from app.db.client import rpc_call, table
from app.services.engineering_cost_engine import calculate_engineering_estimate


def create_rate(payload: dict[str, Any], actor_id: str) -> dict[str, Any]:
    row = {
        **payload,
        "approval_status": "unapproved",
        "active": True,
        "created_by": actor_id,
    }
    return table("engineering_rate_registry").insert(row).execute().data[0]


def list_rates(*, include_inactive: bool = False) -> list[dict[str, Any]]:
    query = table("engineering_rate_registry").select("*").order("category").order("item_code")
    if not include_inactive:
        query = query.eq("active", True)
    return query.execute().data or []


def rate_history(rate_id: str) -> list[dict[str, Any]]:
    return (
        table("engineering_rate_change_audit")
        .select("*")
        .eq("rate_id", rate_id)
        .order("changed_at", desc=True)
        .execute()
        .data
        or []
    )


def approve_rate(rate_id: str, actor_id: str, reason: str) -> dict[str, Any]:
    existing = (
        table("engineering_rate_registry")
        .select("*")
        .eq("id", rate_id)
        .single()
        .execute()
        .data
    )
    if not existing:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Engineering rate not found.")
    if existing.get("approval_status") == "rejected":
        raise HTTPException(status.HTTP_409_CONFLICT, "Rejected rates cannot be approved.")
    if existing.get("approval_status") == "approved":
        raise HTTPException(status.HTTP_409_CONFLICT, "Engineering rate is already approved.")
    return (
        table("engineering_rate_registry")
        .update({
            "approval_status": "approved",
            "approved_by": actor_id,
            "approved_at": datetime.now(timezone.utc).isoformat(),
            "approval_reason": reason,
            "updated_by": actor_id,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
        .eq("id", rate_id)
        .execute()
        .data[0]
    )


def create_fx_observation(payload: dict[str, Any], actor_id: str) -> dict[str, Any]:
    return table("engineering_fx_observations").insert({
        **payload,
        "created_by": actor_id,
    }).execute().data[0]


def _rates_for_calculation(region_code: str, as_of: date, *, approved_only: bool = True) -> list[dict[str, Any]]:
    query = table("engineering_rate_registry").select("*").eq("active", True)
    if approved_only:
        query = query.eq("approval_status", "approved")
    rates = query.execute().data or []
    return [
        rate for rate in rates
        if str(rate.get("region_code") or "").upper() in {region_code.upper(), "*"}
        and str(rate.get("effective_from") or "")[:10] <= as_of.isoformat()
        and (
            not rate.get("effective_to")
            or str(rate["effective_to"])[:10] >= as_of.isoformat()
        )
    ]


def _fx_observations_for_calculation(as_of: date) -> list[dict[str, Any]]:
    rows = table("engineering_fx_observations").select("*").execute().data or []
    return [
        row for row in rows
        if str(row.get("effective_date") or "")[:10] <= as_of.isoformat()
        and (
            not row.get("effective_to")
            or str(row["effective_to"])[:10] >= as_of.isoformat()
        )
    ]


def calculate_for_project(
    *,
    project: dict[str, Any],
    specification_row: dict[str, Any],
    components: list[dict[str, Any]],
    required_categories: list[str],
    region_code: str,
    actor_id: str,
) -> dict[str, Any]:
    calculation_date = datetime.now(timezone.utc).date()
    settings = get_settings()
    rates = _rates_for_calculation(region_code, calculation_date)
    fx_observations = _fx_observations_for_calculation(calculation_date)
    snapshot = calculate_engineering_estimate(
        specification=specification_row.get("spec") or {},
        specification_provenance=specification_row.get("field_provenance") or {},
        components=components,
        required_categories=required_categories,
        rates=rates,
        fx_observations=fx_observations,
        region_code=region_code,
        calculation_date=calculation_date,
        git_sha=settings.git_sha,
        build_time=settings.build_time or None,
    )

    previous = (
        table("engineering_cost_estimates")
        .select("id,rfq_project_id,company_id,specification_id,revision,engine_name,engine_version,rules_version,calculation_config_version,content_hash,eligibility,eligibility_reasons,total_amount,currency,created_at,calculation_snapshot,created_by")
        .eq("rfq_project_id", project["id"])
        .eq("content_hash", snapshot["content_hash"])
        .limit(1)
        .execute()
        .data
        or []
    )
    if previous:
        return previous[0]

    estimate = {
        "rfq_project_id": project["id"],
        "company_id": project["company_id"],
        "specification_id": specification_row.get("id"),
        "engine_name": snapshot["engine_name"],
        "engine_version": snapshot["engine_version"],
        "rules_version": snapshot["rules_version"],
        "calculation_config_version": snapshot["calculation_config_version"],
        "eligibility": snapshot["eligibility"],
        "eligibility_reasons": snapshot["eligibility_reasons"],
        "currency": snapshot["currency"],
        "total_amount": snapshot["total_amount"],
        "content_hash": snapshot["content_hash"],
        "calculation_snapshot": snapshot,
        "created_by": actor_id,
    }
    result = rpc_call("persist_engineering_cost_estimate_atomic", {"p_estimate": estimate})
    rows = result.data
    if isinstance(rows, dict):
        return rows
    if isinstance(rows, list) and rows:
        return rows[0]
    raise RuntimeError("The engineering estimate revision RPC returned no estimate.")


def latest_for_project(project_id: str, company_id: str, *, is_staff: bool) -> dict[str, Any] | None:
    query = (
        table("engineering_cost_estimates")
        .select("id,rfq_project_id,company_id,specification_id,revision,engine_name,engine_version,rules_version,calculation_config_version,eligibility,eligibility_reasons,currency,total_amount,content_hash,calculation_snapshot,created_at")
        .eq("rfq_project_id", project_id)
        .order("revision", desc=True)
        .limit(1)
    )
    if not is_staff:
        query = query.eq("company_id", company_id)
    rows = query.execute().data or []
    return rows[0] if rows else None
