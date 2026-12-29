"""Internal admin operations console — extends existing RFQ/supplier tables."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException, status

from app.core.auth import CurrentUser
from app.core.logging import logger
from app.db.client import insert_audit, table
from app.i18n.status import customer_status_for
from app.services.service_cases import enrich_queue_projects, ensure_service_case
from app.services.workflow import get_project, set_status


def _first(row: dict[str, Any], key: str, field: str) -> Any:
    """Safely extract a field from a PostgREST join (which returns an array).

    Example: row["companies"] is [{"name": "Acme"}], so
    _first(row, "companies", "name") returns "Acme".
    """
    vals = row.get(key)
    if isinstance(vals, list) and vals:
        return vals[0].get(field)
    if isinstance(vals, dict):
        return vals.get(field)
    return None


RFQ_STATUSES = frozenset(
    {
        "draft",
        "uploaded",
        "extracting",
        "pending_review",
        "analysis_failed",
        "specs_approved",
        "cost_ready",
        "matching",
        "discovery_unlocked",
        "rfq_dispatched",
        "quotes_received",
        "normalized",
        "recommended",
        "completed",
        "cancelled",
    }
)

ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"uploaded", "extracting", "pending_review", "cancelled"}),
    "uploaded": frozenset({"extracting", "pending_review", "cancelled"}),
    "extracting": frozenset({"pending_review", "analysis_failed", "specs_approved", "cancelled"}),
    "pending_review": frozenset({"specs_approved", "extracting", "analysis_failed", "cancelled"}),
    "analysis_failed": frozenset({"extracting", "pending_review", "cancelled"}),
    "specs_approved": frozenset({"cost_ready", "matching", "pending_review", "cancelled"}),
    "cost_ready": frozenset({"matching", "discovery_unlocked", "specs_approved", "cancelled"}),
    "matching": frozenset({"discovery_unlocked", "rfq_dispatched", "cost_ready", "cancelled"}),
    "discovery_unlocked": frozenset({"matching", "rfq_dispatched", "cancelled"}),
    "rfq_dispatched": frozenset({"quotes_received", "matching", "cancelled"}),
    "quotes_received": frozenset({"normalized", "rfq_dispatched", "cancelled"}),
    "normalized": frozenset({"recommended", "quotes_received", "cancelled"}),
    "recommended": frozenset({"completed", "normalized", "cancelled"}),
    "completed": frozenset({"recommended"}),
    "cancelled": frozenset({"draft", "pending_review"}),
}

SUPPLIER_REQUEST_STATUSES = frozenset(
    {
        "pending",
        "sent",
        "responded",
        "declined",
        "expired",
        "invited",
        "contacted",
        "acknowledged",
        "clarification_requested",
        "quote_pending",
        "quote_received",
        "quote_rejected",
        "quote_normalized",
        "selected",
        "not_selected",
    }
)

DASHBOARD_BUCKETS: list[tuple[str, frozenset[str] | None]] = [
    ("new_rfqs", frozenset({"draft", "uploaded"})),
    ("awaiting_human_review", frozenset({"pending_review"})),
    ("in_analysis", frozenset({"extracting", "analysis_failed"})),
    ("awaiting_supplier_outreach", frozenset({"specs_approved", "cost_ready", "matching", "discovery_unlocked"})),
    ("awaiting_supplier_quotes", frozenset({"rfq_dispatched"})),
    ("quotes_received", frozenset({"quotes_received"})),
    ("awaiting_recommendation", frozenset({"normalized"})),
    ("awaiting_customer_decision", frozenset({"recommended"})),
    ("completed", frozenset({"completed"})),
]


def _require_staff(user: CurrentUser) -> None:
    if not user.is_staff:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Staff access required.")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _audit(
    user: CurrentUser,
    *,
    action: str,
    entity_type: str,
    entity_id: str | None,
    company_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    try:
        insert_audit(
            actor_id=user.id,
            company_id=company_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            metadata=metadata or {},
        )
    except Exception:  # noqa: BLE001
        logger.warning("audit_log_failed action=%s entity_id=%s", action, entity_id, exc_info=True)


def _next_action(project: dict[str, Any]) -> str:
    st = project.get("status") or "draft"
    if project.get("blocked_reason"):
        return "Unblock case / resolve blocker"
    if project.get("qa_required"):
        return "Complete QA review"
    if project.get("sla_status") == "overdue":
        return "Address overdue SLA"
    if project.get("needs_human_review") or st == "pending_review":
        return "Human review of extracted specification"
    mapping = {
        "draft": "Complete RFQ intake",
        "uploaded": "Run extraction / analysis",
        "extracting": "Wait for analysis or retry",
        "analysis_failed": "Diagnose and retry analysis",
        "specs_approved": "Compute reference cost",
        "cost_ready": "Run supplier matching",
        "matching": "Select factories / unlock discovery",
        "discovery_unlocked": "Select factories and dispatch RFQ",
        "rfq_dispatched": "Follow up for supplier quotes",
        "quotes_received": "Normalize quotations",
        "normalized": "Generate and approve recommendation",
        "recommended": "Await customer decision / proceed",
        "completed": "Archive / managed follow-up",
        "cancelled": "Reopen if needed",
    }
    return mapping.get(st, "Review project")


def dashboard(user: CurrentUser) -> dict[str, Any]:
    _require_staff(user)
    projects = table("rfq_projects").select("*").order("created_at", desc=True).limit(500).execute().data or []
    projects = enrich_queue_projects(projects)
    for p in projects:
        p["next_action"] = _next_action(p)
        p["customer_facing_status"] = p.get("customer_status") or customer_status_for(p.get("status"))

    buckets: dict[str, list[dict[str, Any]]] = {key: [] for key, _ in DASHBOARD_BUCKETS}
    buckets["blocked"] = []
    buckets["overdue"] = []
    buckets["active_managed"] = []

    for p in projects:
        st = p.get("status")
        for key, statuses in DASHBOARD_BUCKETS:
            if statuses is not None and st in statuses:
                buckets[key].append(p)
        if p.get("blocked_reason"):
            buckets["blocked"].append(p)
        if p.get("sla_status") == "overdue":
            buckets["overdue"].append(p)

    managed = table("projects").select("rfq_project_id,status").eq("status", "active").execute().data or []
    managed_ids = {m["rfq_project_id"] for m in managed}
    buckets["active_managed"] = [p for p in projects if p["id"] in managed_ids]

    payments = (
        table("payments")
        .select("*,companies(name),pricing_plans(code,name,product_type),rfq_projects(id,title)")
        .order("created_at", desc=True)
        .limit(40)
        .execute()
        .data
        or []
    )
    paid = [pay for pay in payments if pay.get("status") == "paid"]
    revenue_cents = sum(int(pay.get("amount_cents") or 0) for pay in paid)

    attention: list[dict[str, Any]] = []
    seen: set[str] = set()
    for group in (
        "overdue",
        "blocked",
        "awaiting_human_review",
        "in_analysis",
        "quotes_received",
        "awaiting_recommendation",
    ):
        for p in buckets[group]:
            if p["id"] in seen:
                continue
            seen.add(p["id"])
            attention.append({**p, "attention_reason": group})
            if len(attention) >= 25:
                break
        if len(attention) >= 25:
            break

    return {
        "counts": {k: len(v) for k, v in buckets.items()},
        "buckets": {k: v[:20] for k, v in buckets.items()},
        "attention": attention,
        "recent_payments": payments[:15],
        "revenue": {
            "paid_count": len(paid),
            "paid_amount_cents": revenue_cents,
            "currency": (paid[0].get("currency") if paid else "USD") or "USD",
        },
    }


def list_rfqs(
    user: CurrentUser,
    *,
    q: str | None = None,
    status_filter: str | None = None,
    company_id: str | None = None,
    owner_id: str | None = None,
    payment_status: str | None = None,
    priority: str | None = None,
    sla: str | None = None,
    created_from: str | None = None,
    created_to: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    _require_staff(user)
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    try:
        query = table("rfq_projects").select("*,companies(id,name)").order("created_at", desc=True)
        if status_filter and status_filter in RFQ_STATUSES:
            query = query.eq("status", status_filter)
        if company_id:
            query = query.eq("company_id", company_id)
        if priority:
            query = query.eq("priority", priority)
        if created_from:
            query = query.gte("created_at", created_from)
        if created_to:
            query = query.lte("created_at", created_to)
        rows = query.range(offset, offset + limit - 1).execute().data or []
    except Exception as exc:
        logger.exception("admin list_rfqs: failed to query rfq_projects")
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, f"Database query failed: {exc}") from exc

    try:
        rows = enrich_queue_projects(rows)
    except Exception as exc:
        logger.exception("admin list_rfqs: enrich_queue_projects failed")
        # Non-fatal: continue without enrichment
        pass

    if q:
        needle = q.strip().lower()
        rows = [
            r
            for r in rows
            if needle in (r.get("title") or "").lower()
            or needle in (r.get("id") or "").lower()
            or needle in str(_first(r, "companies", "name") or "").lower()
        ]
    if owner_id:
        if owner_id == "unassigned":
            rows = [r for r in rows if not r.get("owner_id")]
        else:
            rows = [r for r in rows if r.get("owner_id") == owner_id]
    if sla == "overdue":
        rows = [r for r in rows if r.get("sla_status") == "overdue"]
    elif sla == "blocked":
        rows = [r for r in rows if r.get("blocked_reason")]

    try:
        payments = (
            table("payments")
            .select("id,rfq_project_id,status,amount_cents,currency")
            .in_("rfq_project_id", [r["id"] for r in rows] or ["00000000-0000-0000-0000-000000000000"])
            .execute()
            .data
            or []
        )
    except Exception as exc:
        logger.exception("admin list_rfqs: failed to query payments")
        payments = []

    pay_by_project: dict[str, list[dict[str, Any]]] = {}
    for pay in payments:
        pay_by_project.setdefault(pay["rfq_project_id"], []).append(pay)

    if payment_status:
        rows = [
            r
            for r in rows
            if any(p.get("status") == payment_status for p in pay_by_project.get(r["id"], []))
            or (payment_status == "none" and not pay_by_project.get(r["id"]))
        ]

    result = []
    for r in rows:
        pays = pay_by_project.get(r["id"], [])
        paid = next((p for p in pays if p.get("status") == "paid"), None)
        result.append(
            {
                **r,
                "customer_name": _first(r, "companies", "name"),
                "customer_facing_status": r.get("customer_status") or customer_status_for(r.get("status")),
                "payment_status": (paid or (pays[0] if pays else {})).get("status") or "none",
                "payment_amount_cents": (paid or {}).get("amount_cents"),
                "next_action": _next_action(r),
            }
        )
    return {"items": result, "limit": limit, "offset": offset, "count": len(result)}


def create_rfq_for_customer(
    user: CurrentUser,
    *,
    company_id: str,
    title: str,
    process_code: str = "injection_mold",
    customer_user_id: str | None = None,
    priority: str = "normal",
    admin_notes: str | None = None,
) -> dict[str, Any]:
    _require_staff(user)
    company = table("companies").select("*").eq("id", company_id).execute().data
    if not company:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found.")
    if process_code != "injection_mold":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "V1 supports injection_mold only.")
    created_by = customer_user_id or user.id
    if customer_user_id:
        cust = table("users").select("id,company_id").eq("id", customer_user_id).execute().data
        if not cust or cust[0].get("company_id") != company_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Customer does not belong to company.")
    row = (
        table("rfq_projects")
        .insert(
            {
                "company_id": company_id,
                "created_by": created_by,
                "title": title.strip(),
                "process_code": process_code,
                "status": "draft",
                "priority": priority if priority in {"low", "normal", "high", "urgent"} else "normal",
                "admin_notes": admin_notes,
            }
        )
        .execute()
        .data[0]
    )
    try:
        actor = CurrentUser(
            id=created_by,
            email="",
            full_name=None,
            role="buyer",
            company_id=company_id,
            company_name=company[0]["name"],
        )
        ensure_service_case(actor, row, "cost_intelligence")
        if user.id != created_by:
            table("service_cases").update({"owner_id": user.id}).eq("rfq_project_id", row["id"]).execute()
    except Exception:  # noqa: BLE001
        pass
    _audit(
        user,
        action="admin_create_rfq",
        entity_type="rfq_project",
        entity_id=row["id"],
        company_id=company_id,
        metadata={"title": title, "created_by": created_by},
    )
    return row


def patch_rfq(user: CurrentUser, project_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    _require_staff(user)
    project = get_project(project_id, user)
    allowed = {"title", "process_code", "priority", "admin_notes", "needs_human_review"}
    update = {k: v for k, v in patch.items() if k in allowed and v is not None}
    if "process_code" in update and update["process_code"] != "injection_mold":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "V1 supports injection_mold only.")
    if "priority" in update and update["priority"] not in {"low", "normal", "high", "urgent"}:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid priority.")
    if update:
        table("rfq_projects").update(update).eq("id", project_id).execute()
        _audit(
            user,
            action="admin_patch_rfq",
            entity_type="rfq_project",
            entity_id=project_id,
            company_id=project["company_id"],
            metadata={"fields": list(update.keys())},
        )
    case_fields = {
        k: patch[k]
        for k in ("owner_id", "blocked_reason", "qa_required", "target_date", "customer_update_status", "service_type")
        if k in patch
    }
    if case_fields:
        if "blocked_reason" in case_fields and case_fields["blocked_reason"] == "":
            case_fields["blocked_reason"] = None
        if "owner_id" in case_fields and case_fields["owner_id"] == "":
            case_fields["owner_id"] = None
        table("service_cases").update(case_fields).eq("rfq_project_id", project_id).execute()
        _audit(
            user,
            action="admin_patch_service_case",
            entity_type="service_case",
            entity_id=project_id,
            company_id=project["company_id"],
            metadata={"fields": list(case_fields.keys())},
        )
    return rfq_detail(user, project_id)


def transition_status(user: CurrentUser, project_id: str, new_status: str, note: str | None = None) -> dict[str, Any]:
    _require_staff(user)
    if new_status not in RFQ_STATUSES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unknown status: {new_status}")
    project = get_project(project_id, user)
    current = project.get("status") or "draft"
    allowed = ALLOWED_TRANSITIONS.get(current, frozenset())
    if new_status != current and new_status not in allowed:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Invalid transition {current} → {new_status}. Allowed: {sorted(allowed)}",
        )
    set_status(project_id, new_status)
    _audit(
        user,
        action="status_changed",
        entity_type="rfq_project",
        entity_id=project_id,
        company_id=project["company_id"],
        metadata={"from": current, "to": new_status, "note": note},
    )
    if note:
        try:
            from app.services.translation import translation_service

            translation_service.draft(
                user=user,
                rfq_project_id=project_id,
                original_text=note,
                source_language="en",
                target_language="en",
                direction="internal",
                context=f"status {current} → {new_status}",
            )
        except Exception:  # noqa: BLE001
            pass
    return {"id": project_id, "status": new_status, "from": current}


def rfq_detail(user: CurrentUser, project_id: str) -> dict[str, Any]:
    _require_staff(user)
    from app.services.workflow import project_bundle

    bundle = project_bundle(user, project_id)
    project = bundle["project"]
    enriched = enrich_queue_projects([project])[0]
    company = table("companies").select("*").eq("id", project["company_id"]).single().execute().data
    creator = table("users").select("id,email,full_name,role").eq("id", project["created_by"]).execute().data
    case = table("service_cases").select("*").eq("rfq_project_id", project_id).execute().data
    case_row = case[0] if case else None
    requests = (
        table("supplier_rfq_requests")
        .select("*,suppliers(id,company_name,contact_email,verification_status,data_provenance,preferred)")
        .eq("rfq_project_id", project_id)
        .order("created_at", desc=True)
        .execute()
        .data
        or []
    )
    payments = (
        table("payments")
        .select("*,pricing_plans(code,name,product_type)")
        .eq("rfq_project_id", project_id)
        .order("created_at", desc=True)
        .execute()
        .data
        or []
    )
    communications = (
        table("communications")
        .select("*")
        .eq("rfq_project_id", project_id)
        .order("created_at", desc=True)
        .limit(50)
        .execute()
        .data
        or []
    )
    corrections = (
        table("human_corrections")
        .select("*")
        .eq("rfq_project_id", project_id)
        .order("created_at", desc=True)
        .execute()
        .data
        or []
    )
    activity = (
        table("audit_logs")
        .select("*,users(email,full_name)")
        .eq("entity_id", project_id)
        .order("created_at", desc=True)
        .limit(100)
        .execute()
        .data
        or []
    )
    managed = table("projects").select("*").eq("rfq_project_id", project_id).execute().data
    return {
        **bundle,
        "project": {
            **enriched,
            "next_action": _next_action(enriched),
            "customer_facing_status": enriched.get("customer_status") or customer_status_for(enriched.get("status")),
            "customer_name": company.get("name") if company else None,
        },
        "company": company,
        "customer": creator[0] if creator else None,
        "service_case": case_row,
        "supplier_requests": requests,
        "payments": payments,
        "communications": communications,
        "human_corrections": corrections,
        "activity": activity,
        "managed_project": managed[0] if managed else None,
        "allowed_transitions": sorted(ALLOWED_TRANSITIONS.get(enriched.get("status") or "draft", frozenset())),
    }


def list_suppliers_admin(
    user: CurrentUser,
    *,
    q: str | None = None,
    process: str | None = None,
    location: str | None = None,
    verification: str | None = None,
    provenance: str | None = None,
    preferred: bool | None = None,
    active: bool | None = True,
) -> list[dict[str, Any]]:
    _require_staff(user)
    query = table("suppliers").select("*").order("company_name")
    if active is True:
        query = query.eq("is_active", True)
    elif active is False:
        query = query.eq("is_active", False)
    if preferred is True:
        query = query.eq("preferred", True)
    if verification:
        query = query.eq("verification_status", verification)
    if provenance:
        query = query.eq("data_provenance", provenance)
    rows = query.execute().data or []
    if process:
        rows = [r for r in rows if process in (r.get("manufacturing_processes") or [])]
    if location:
        needle = location.lower()
        rows = [
            r
            for r in rows
            if needle in (r.get("location_city") or "").lower()
            or needle in (r.get("location_province") or "").lower()
            or needle in (r.get("location_country") or "").lower()
        ]
    if q:
        needle = q.lower()
        rows = [
            r
            for r in rows
            if needle in (r.get("company_name") or "").lower()
            or needle in (r.get("contact_email") or "").lower()
            or needle in (r.get("legal_name") or "").lower()
        ]
    return rows


def create_supplier(user: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
    _require_staff(user)
    name = (body.get("company_name") or "").strip()
    if not name:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "company_name is required.")
    provenance = body.get("data_provenance") or "MUJU_RESEARCHED"
    if provenance not in {"MOCK", "USER_PROVIDED", "MUJU_RESEARCHED", "SUPPLIER_VERIFIED", "TRANSACTION_VERIFIED"}:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid data_provenance.")
    verification = body.get("verification_status") or "unverified"
    if verification not in {"unverified", "desktop_verified", "audited"}:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid verification_status.")
    row: dict[str, Any] = {
        "company_name": name,
        "legal_name": body.get("legal_name"),
        "location_city": body.get("location_city"),
        "location_province": body.get("location_province"),
        "location_country": body.get("location_country") or "China",
        "website": body.get("website"),
        "manufacturing_processes": body.get("manufacturing_processes") or ["injection_mold"],
        "materials": body.get("materials") or [],
        "certifications": body.get("certifications") or [],
        "tooling_specialties": body.get("tooling_specialties") or [],
        "estimated_price_positioning": body.get("estimated_price_positioning"),
        "lead_time_capability": body.get("lead_time_capability"),
        "machine_capacity": body.get("machine_capacity"),
        "capacity_notes": body.get("capacity_notes"),
        "contact_name": body.get("contact_name"),
        "contact_email": body.get("contact_email"),
        "contact_phone": body.get("contact_phone"),
        "internal_notes": body.get("internal_notes"),
        "source": body.get("source"),
        "evidence": body.get("evidence"),
        "data_provenance": provenance,
        "verification_status": verification,
        "preferred": bool(body.get("preferred") or False),
        "is_active": True if body.get("is_active") is None else bool(body.get("is_active")),
        "last_verified_date": body.get("last_verified_date"),
        "mold_capabilities": body.get("mold_capabilities") or {},
    }
    if verification != "unverified":
        row["verified_by"] = user.id
        if not row.get("last_verified_date"):
            row["last_verified_date"] = datetime.now(timezone.utc).date().isoformat()
    saved = table("suppliers").insert(row).execute().data[0]
    for cap in body.get("capabilities") or []:
        process_code = cap.get("process_code")
        if not process_code:
            continue
        table("supplier_capabilities").insert(
            {"supplier_id": saved["id"], "process_code": process_code, "details": cap.get("details") or {}}
        ).execute()
    _audit(user, action="admin_create_supplier", entity_type="supplier", entity_id=saved["id"], metadata={"name": name})
    return saved


def patch_supplier(user: CurrentUser, supplier_id: str, body: dict[str, Any]) -> dict[str, Any]:
    _require_staff(user)
    existing = table("suppliers").select("*").eq("id", supplier_id).execute().data
    if not existing:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Supplier not found.")
    current = existing[0]
    allowed = {
        "company_name",
        "legal_name",
        "location_city",
        "location_province",
        "location_country",
        "website",
        "manufacturing_processes",
        "materials",
        "certifications",
        "tooling_specialties",
        "estimated_price_positioning",
        "lead_time_capability",
        "machine_capacity",
        "capacity_notes",
        "contact_name",
        "contact_email",
        "contact_phone",
        "internal_notes",
        "source",
        "evidence",
        "data_provenance",
        "verification_status",
        "preferred",
        "is_active",
        "last_verified_date",
        "mold_capabilities",
        "export_experience",
        "industries",
        "typical_project_size",
    }
    update = {k: body[k] for k in allowed if k in body}
    if "data_provenance" in update and update["data_provenance"] not in {
        "MOCK",
        "USER_PROVIDED",
        "MUJU_RESEARCHED",
        "SUPPLIER_VERIFIED",
        "TRANSACTION_VERIFIED",
    }:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid data_provenance.")
    if "verification_status" in update:
        if update["verification_status"] not in {"unverified", "desktop_verified", "audited"}:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid verification_status.")
        rank = {"unverified": 0, "desktop_verified": 1, "audited": 2}
        if rank.get(update["verification_status"], 0) < rank.get(current.get("verification_status"), 0):
            if not body.get("force_verification_downgrade"):
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST,
                    "Refusing to downgrade verification_status without force_verification_downgrade=true.",
                )
        if update["verification_status"] != "unverified":
            update["verified_by"] = user.id
            update.setdefault("last_verified_date", datetime.now(timezone.utc).date().isoformat())
    if update:
        table("suppliers").update(update).eq("id", supplier_id).execute()
        _audit(
            user,
            action="admin_patch_supplier",
            entity_type="supplier",
            entity_id=supplier_id,
            metadata={"fields": list(update.keys())},
        )
    return supplier_detail(user, supplier_id)["supplier"]


def supplier_detail(user: CurrentUser, supplier_id: str) -> dict[str, Any]:
    _require_staff(user)
    rows = table("suppliers").select("*").eq("id", supplier_id).execute().data
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Supplier not found.")
    supplier = rows[0]
    capabilities = table("supplier_capabilities").select("*").eq("supplier_id", supplier_id).execute().data or []
    requests = (
        table("supplier_rfq_requests")
        .select("id,status,rfq_project_id,created_at")
        .eq("supplier_id", supplier_id)
        .execute()
        .data
        or []
    )
    quotes = table("supplier_quotes").select("id,rfq_project_id,created_at").eq("supplier_id", supplier_id).execute().data or []
    normalized = (
        table("normalized_quotes")
        .select("id,rfq_project_id,mold_price,currency")
        .eq("supplier_id", supplier_id)
        .execute()
        .data
        or []
    )
    outcomes = table("quote_outcomes").select("*").eq("selected_supplier_id", supplier_id).execute().data or []
    matches = (
        table("supplier_matches")
        .select("id,rfq_project_id,selected_for_rfq,total_score")
        .eq("supplier_id", supplier_id)
        .execute()
        .data
        or []
    )

    invited = len(requests)
    submitted = len(quotes)
    won = len(outcomes)
    completed_outcomes = [o for o in outcomes if o.get("delivery_result") or o.get("quality_result")]
    performance: dict[str, Any] = {
        "rfqs_invited": invited,
        "quotes_submitted": submitted,
        "projects_won": won,
        "projects_completed": len(completed_outcomes),
        "matches": len(matches),
        "selected_for_rfq": sum(1 for m in matches if m.get("selected_for_rfq")),
        "quote_competitiveness": None,
        "delivery_performance": None,
        "quality_issues": None,
        "communication_reliability": None,
        "has_verified_metrics": bool(invited or submitted or won),
        "message": None if (invited or submitted or won) else "No verified data yet.",
    }
    if outcomes:
        quality = [o.get("quality_result") for o in outcomes if o.get("quality_result")]
        delivery = [o.get("delivery_result") for o in outcomes if o.get("delivery_result")]
        if quality:
            performance["quality_issues"] = quality
            performance["has_verified_metrics"] = True
        if delivery:
            performance["delivery_performance"] = delivery
            performance["has_verified_metrics"] = True
    if supplier.get("communication_rating") is not None:
        performance["communication_reliability"] = supplier.get("communication_rating")
        performance["has_verified_metrics"] = True

    verifier = None
    if supplier.get("verified_by"):
        v = table("users").select("id,email,full_name").eq("id", supplier["verified_by"]).execute().data
        verifier = v[0] if v else None

    return {
        "supplier": supplier,
        "capabilities": capabilities,
        "performance": performance,
        "recent_requests": requests[:20],
        "recent_quotes": quotes[:20],
        "normalized_quotes": normalized[:20],
        "verifier": verifier,
    }


def assign_supplier_to_rfq(
    user: CurrentUser,
    project_id: str,
    supplier_id: str,
    *,
    notes: str | None = None,
    status_value: str = "invited",
) -> dict[str, Any]:
    _require_staff(user)
    project = get_project(project_id, user)
    supplier = table("suppliers").select("id,is_active").eq("id", supplier_id).execute().data
    if not supplier:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Supplier not found.")
    if supplier[0].get("is_active") is False:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Supplier is archived/inactive.")
    if status_value not in SUPPLIER_REQUEST_STATUSES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid request status.")

    existing_match = (
        table("supplier_matches")
        .select("id")
        .eq("rfq_project_id", project_id)
        .eq("supplier_id", supplier_id)
        .execute()
        .data
    )
    if existing_match:
        table("supplier_matches").update({"selected_for_rfq": True}).eq("id", existing_match[0]["id"]).execute()
    else:
        table("supplier_matches").insert(
            {
                "rfq_project_id": project_id,
                "company_id": project["company_id"],
                "supplier_id": supplier_id,
                "scores": {"manual_assign": 1},
                "total_score": 0,
                "selected_for_rfq": True,
                "identity_revealed": True,
                "revealed_at": _now_iso(),
                "match_reasons": ["Manually assigned by operator"],
                "unknowns": [],
                "matching_version": "admin_manual_v1",
                "evidence_tier": "operator_selected",
                "data_provenance_assessment": "admin_manual",
            }
        ).execute()

    existing_req = (
        table("supplier_rfq_requests")
        .select("id")
        .eq("rfq_project_id", project_id)
        .eq("supplier_id", supplier_id)
        .execute()
        .data
    )
    payload = {
        "status": status_value,
        "package_notes": notes,
        "internal_notes": notes,
        "outreach_at": _now_iso() if status_value in {"invited", "contacted", "sent"} else None,
    }
    if existing_req:
        update = {k: v for k, v in payload.items() if v is not None}
        table("supplier_rfq_requests").update(update).eq("id", existing_req[0]["id"]).execute()
        row = table("supplier_rfq_requests").select("*").eq("id", existing_req[0]["id"]).single().execute().data
    else:
        row = (
            table("supplier_rfq_requests")
            .insert(
                {
                    "rfq_project_id": project_id,
                    "company_id": project["company_id"],
                    "supplier_id": supplier_id,
                    **{k: v for k, v in payload.items() if v is not None},
                }
            )
            .execute()
            .data[0]
        )
    _audit(
        user,
        action="supplier_assigned",
        entity_type="rfq_project",
        entity_id=project_id,
        company_id=project["company_id"],
        metadata={"supplier_id": supplier_id, "status": status_value},
    )
    return row


def update_supplier_request(
    user: CurrentUser,
    project_id: str,
    request_id: str,
    body: dict[str, Any],
) -> dict[str, Any]:
    _require_staff(user)
    project = get_project(project_id, user)
    rows = (
        table("supplier_rfq_requests")
        .select("*")
        .eq("id", request_id)
        .eq("rfq_project_id", project_id)
        .execute()
        .data
    )
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Supplier request not found.")
    allowed = {
        "status",
        "reason",
        "internal_notes",
        "supplier_assumptions",
        "supplier_risks",
        "package_notes",
        "outreach_at",
        "response_at",
        "quote_at",
    }
    update = {k: body[k] for k in allowed if k in body}
    if "status" in update and update["status"] not in SUPPLIER_REQUEST_STATUSES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid request status.")
    if "status" in update:
        st = update["status"]
        if st in {"contacted", "sent", "invited"} and not rows[0].get("outreach_at"):
            update.setdefault("outreach_at", _now_iso())
        if st in {"acknowledged", "clarification_requested", "responded"} and not rows[0].get("response_at"):
            update.setdefault("response_at", _now_iso())
        if st in {"quote_received", "quote_normalized", "quote_rejected"} and not rows[0].get("quote_at"):
            update.setdefault("quote_at", _now_iso())
    table("supplier_rfq_requests").update(update).eq("id", request_id).execute()
    _audit(
        user,
        action="supplier_request_updated",
        entity_type="supplier_rfq_request",
        entity_id=request_id,
        company_id=project["company_id"],
        metadata=update,
    )
    return table("supplier_rfq_requests").select("*").eq("id", request_id).single().execute().data


def remove_supplier_from_rfq(user: CurrentUser, project_id: str, supplier_id: str) -> dict[str, Any]:
    _require_staff(user)
    project = get_project(project_id, user)
    table("supplier_matches").update({"selected_for_rfq": False}).eq("rfq_project_id", project_id).eq(
        "supplier_id", supplier_id
    ).execute()
    reqs = (
        table("supplier_rfq_requests")
        .select("id")
        .eq("rfq_project_id", project_id)
        .eq("supplier_id", supplier_id)
        .execute()
        .data
        or []
    )
    for req in reqs:
        table("supplier_rfq_requests").update({"status": "not_selected", "reason": "Removed by operator"}).eq(
            "id", req["id"]
        ).execute()
    _audit(
        user,
        action="supplier_removed",
        entity_type="rfq_project",
        entity_id=project_id,
        company_id=project["company_id"],
        metadata={"supplier_id": supplier_id},
    )
    return {"removed": supplier_id}


def patch_normalized_quote(user: CurrentUser, project_id: str, quote_id: str, body: dict[str, Any]) -> dict[str, Any]:
    """Update normalized commercial fields only — never touches supplier_quotes raw data.

    Human verification is explicit: the caller must pass ``"verified": true`` in the
    request body to set ``reviewed = True``.  A plain field-correction PATCH does *not*
    automatically mark the record as human-reviewed; that would conflate AI extraction
    with independent human audit confirmation.
    """
    _require_staff(user)
    project = get_project(project_id, user)
    rows = (
        table("normalized_quotes")
        .select("*")
        .eq("id", quote_id)
        .eq("rfq_project_id", project_id)
        .execute()
        .data
    )
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Normalized quote not found.")
    # Field corrections: only data fields, never the review-status flags.
    allowed = {
        "currency",
        "mold_price",
        "part_price",
        "material",
        "steel",
        "cavities",
        "hot_runner",
        "included_operations",
        "excluded_operations",
        "surface_treatment",
        "texture",
        "inspection",
        "packaging",
        "lead_time_days",
        "payment_terms",
        "warranty",
        "tooling_life",
        "certifications",
        "assumptions",
        "exceptions",
        "anomalies",
        # NOTE: "reviewed" is intentionally excluded — it is set programmatically below
        # only when the caller explicitly confirms human verification.
    }
    update = {k: body[k] for k in allowed if k in body}

    # Explicit human-verification gate: ``"verified": true`` must be present in the body.
    # Without it, the record stays unreviewed so AI-normalized data is never silently
    # promoted to human-approved status.
    human_verified = bool(body.get("verified"))
    if human_verified:
        update["reviewed"] = True
        update["reviewed_by"] = user.id
        audit_action = "quote.human_verified"
    else:
        audit_action = "quote_modified"

    table("normalized_quotes").update(update).eq("id", quote_id).execute()
    _audit(
        user,
        action=audit_action,
        entity_type="normalized_quote",
        entity_id=quote_id,
        company_id=project["company_id"],
        metadata={"fields": list(update.keys()), "human_verified": human_verified},
    )
    return table("normalized_quotes").select("*").eq("id", quote_id).single().execute().data


def save_recommendation_draft(user: CurrentUser, project_id: str, body: dict[str, Any]) -> dict[str, Any]:
    _require_staff(user)
    project = get_project(project_id, user)
    payload = body.get("payload") or {}
    row = {
        "rfq_project_id": project_id,
        "company_id": project["company_id"],
        "recommended_supplier_id": body.get("recommended_supplier_id"),
        "alternative_supplier_id": body.get("alternative_supplier_id"),
        "lowest_price_supplier_id": body.get("lowest_price_supplier_id"),
        "payload": payload,
        "scoring_factors": body.get("scoring_factors") or payload.get("scoring_factors") or {},
        "comparison": body.get("comparison") or {},
        "status": "draft",
        "approved_by": None,
        "approved_at": None,
    }
    existing = table("recommendations").select("id").eq("rfq_project_id", project_id).execute().data
    if existing:
        table("recommendations").update(row).eq("rfq_project_id", project_id).execute()
        saved = table("recommendations").select("*").eq("rfq_project_id", project_id).single().execute().data
    else:
        saved = table("recommendations").insert(row).execute().data[0]
    _audit(
        user,
        action="recommendation_created",
        entity_type="recommendation",
        entity_id=saved["id"],
        company_id=project["company_id"],
        metadata={"status": "draft"},
    )
    return saved


def approve_recommendation(user: CurrentUser, project_id: str) -> dict[str, Any]:
    _require_staff(user)
    project = get_project(project_id, user)
    existing = table("recommendations").select("*").eq("rfq_project_id", project_id).execute().data
    if not existing:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No recommendation to approve.")
    table("recommendations").update(
        {"status": "approved", "approved_by": user.id, "approved_at": _now_iso()}
    ).eq("rfq_project_id", project_id).execute()
    set_status(project_id, "recommended")
    saved = table("recommendations").select("*").eq("rfq_project_id", project_id).single().execute().data
    _audit(
        user,
        action="recommendation_approved",
        entity_type="recommendation",
        entity_id=saved["id"],
        company_id=project["company_id"],
    )

    # Notify buyer that recommendation is ready
    try:
        from app.services.email import send_email, render_email

        buyer = table("users").select("email,full_name").eq("id", project["created_by"]).limit(1).execute().data
        if buyer:
            buyer = buyer[0]
            subject, body = render_email(
                "buyer_recommendation_ready",
                "en",
                buyer_name=buyer.get("full_name", "Customer"),
                title=project.get("title", "Your project"),
                project_id=project_id,
            )
            send_email(to=buyer["email"], subject=subject, body=body)
            logger.info("buyer_recommendation_notification_sent project=%s to=%s", project_id, buyer["email"])
    except Exception:  # noqa: BLE001
        logger.warning("buyer_recommendation_notification_failed project=%s", project_id, exc_info=True)

    return saved


def add_internal_note(user: CurrentUser, project_id: str, text: str) -> dict[str, Any]:
    _require_staff(user)
    project = get_project(project_id, user)
    if not (text or "").strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Note text required.")
    from app.services.translation import translation_service

    row = translation_service.draft(
        user=user,
        rfq_project_id=project_id,
        original_text=text.strip(),
        source_language="en",
        target_language="en",
        direction="internal",
        context="admin_note",
        translator_type="human",
    )
    _audit(
        user,
        action="admin_note_added",
        entity_type="rfq_project",
        entity_id=project_id,
        company_id=project["company_id"],
        metadata={"communication_id": row.get("id")},
    )
    return row


def list_activity(user: CurrentUser, *, entity_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    _require_staff(user)
    query = table("audit_logs").select("*,users(email,full_name)").order("created_at", desc=True).limit(min(limit, 200))
    if entity_id:
        query = query.eq("entity_id", entity_id)
    return query.execute().data or []


def list_payments_admin(user: CurrentUser, *, status_filter: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    _require_staff(user)
    query = (
        table("payments")
        .select("*,companies(name),pricing_plans(code,name,product_type),rfq_projects(id,title)")
        .order("created_at", desc=True)
        .limit(min(limit, 200))
    )
    if status_filter:
        query = query.eq("status", status_filter)
    return query.execute().data or []


def list_customers(user: CurrentUser) -> list[dict[str, Any]]:
    _require_staff(user)
    try:
        companies = table("companies").select("*").order("name").execute().data or []
    except Exception as exc:
        logger.exception("admin list_customers: failed to query companies")
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Could not load companies. Please retry.") from exc
    try:
        users = table("users").select("id,email,full_name,company_id,role,created_at").eq("role", "buyer").execute().data or []
    except Exception as exc:
        logger.exception("admin list_customers: failed to query users")
        users = []
    by_company: dict[str, list] = {}
    for u in users:
        if u.get("company_id"):
            by_company.setdefault(u["company_id"], []).append(u)
    try:
        project_counts = table("rfq_projects").select("id,company_id").execute().data or []
    except Exception as exc:
        logger.exception("admin list_customers: failed to query project counts")
        project_counts = []
    counts: dict[str, int] = {}
    for p in project_counts:
        counts[p["company_id"]] = counts.get(p["company_id"], 0) + 1
    return [
        {
            **c,
            "users": by_company.get(c["id"], []),
            "rfq_count": counts.get(c["id"], 0),
        }
        for c in companies
    ]


def list_staff(user: CurrentUser) -> list[dict[str, Any]]:
    _require_staff(user)
    try:
        return (
            table("users")
            .select("id,email,full_name,role")
            .in_("role", ["muju_operator", "muju_admin"])
            .order("email")
            .execute()
            .data
            or []
        )
    except Exception as exc:
        logger.exception("admin list_staff: failed to query staff")
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Could not load staff. Please retry.") from exc


def comparison_workspace(user: CurrentUser, project_id: str) -> dict[str, Any]:
    _require_staff(user)
    detail = rfq_detail(user, project_id)
    quotes = detail.get("quotes") or []
    raw = detail.get("raw_quotes") or []
    prices = [float(q["mold_price"]) for q in quotes if q.get("mold_price") is not None]
    lowest = min(prices) if prices else None
    highest = max(prices) if prices else None
    highlights = []
    for q in quotes:
        flags = []
        price = q.get("mold_price")
        if price is not None and lowest is not None and float(price) == lowest:
            flags.append("lowest_price")
        if price is not None and highest is not None and float(price) == highest and highest != lowest:
            flags.append("highest_price")
        if not q.get("lead_time_days"):
            flags.append("missing_lead_time")
        if not q.get("payment_terms"):
            flags.append("missing_payment_terms")
        if not q.get("warranty"):
            flags.append("missing_warranty")
        if q.get("anomalies"):
            flags.append("anomalies")
        if q.get("assumptions"):
            flags.append("assumptions")
        highlights.append({"quote_id": q["id"], "supplier_id": q.get("supplier_id"), "flags": flags})
    return {
        "project": detail["project"],
        "quotes": quotes,
        "raw_quotes": raw,
        "comparison": detail.get("comparison"),
        "highlights": highlights,
        "note": "Lowest price is highlighted for attention only — it is not an automatic winner.",
    }
