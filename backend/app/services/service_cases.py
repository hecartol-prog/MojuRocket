from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from app.core.auth import CurrentUser
from app.db.client import table
from app.i18n.status import customer_status_for

SLA_DEFAULTS = (
    ("intake_review", "muju_controlled", 1),
    ("rfq_ready_confirmation", "muju_controlled", 2),
    ("first_supplier_outreach", "muju_controlled", 4),
    ("comparison_turnaround", "muju_controlled", 7),
    ("customer_update", "muju_controlled", 3),
)


def ensure_service_case(user: CurrentUser, project: dict[str, Any], service_type: str = "cost_intelligence") -> dict[str, Any]:
    existing = table("service_cases").select("*").eq("rfq_project_id", project["id"]).execute().data
    if existing:
        return existing[0]
    now = datetime.now(timezone.utc)
    row = (
        table("service_cases")
        .insert(
            {
                "rfq_project_id": project["id"],
                "company_id": project["company_id"],
                "customer_id": user.id,
                "service_type": service_type,
                "status": "open",
                "customer_status": customer_status_for(project.get("status")),
                "current_milestone": "intake_review",
                "sla_status": "on_track",
            }
        )
        .execute()
        .data[0]
    )
    for event_type, control, days in SLA_DEFAULTS:
        table("service_sla_events").insert(
            {
                "service_case_id": row["id"],
                "event_type": event_type,
                "control": control,
                "due_at": (now + timedelta(days=days)).isoformat(),
                "status": "pending",
            }
        ).execute()
    return row


def sync_case_status(project_id: str, internal_status: str, service_type: str | None = None) -> None:
    patch: dict[str, Any] = {"customer_status": customer_status_for(internal_status)}
    if service_type:
        patch["service_type"] = service_type
    if internal_status == "completed":
        patch["status"] = "completed"
        patch["current_milestone"] = "completed"
    elif internal_status == "cancelled":
        patch["status"] = "cancelled"
        patch["customer_status"] = "cancelled"
    table("service_cases").update(patch).eq("rfq_project_id", project_id).execute()


def enrich_queue_projects(projects: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not projects:
        return []
    ids = [p["id"] for p in projects]
    cases = table("service_cases").select("*").in_("rfq_project_id", ids).execute().data or []
    events = []
    if cases:
        case_ids = [c["id"] for c in cases]
        events = table("service_sla_events").select("*").in_("service_case_id", case_ids).execute().data or []
    case_by_project = {c["rfq_project_id"]: c for c in cases}
    events_by_case: dict[str, list[dict[str, Any]]] = {}
    for event in events:
        events_by_case.setdefault(event["service_case_id"], []).append(event)
    now = datetime.now(timezone.utc)
    enriched = []
    for project in projects:
        case = case_by_project.get(project["id"])
        sla_events = events_by_case.get((case or {}).get("id") or "", [])
        overdue = False
        next_due = None
        for event in sla_events:
            due = event.get("due_at")
            if due and not event.get("completed_at"):
                due_dt = datetime.fromisoformat(str(due).replace("Z", "+00:00"))
                if next_due is None or due_dt < next_due:
                    next_due = due_dt
                if due_dt < now and event.get("control") == "muju_controlled":
                    overdue = True
        created = datetime.fromisoformat(str(project["created_at"]).replace("Z", "+00:00"))
        aging_hours = int((now - created).total_seconds() // 3600)
        enriched.append(
            {
                **project,
                "customer_status": (case or {}).get("customer_status") or customer_status_for(project.get("status")),
                "service_case": case,
                "owner_id": (case or {}).get("owner_id"),
                "blocked_reason": (case or {}).get("blocked_reason"),
                "qa_required": (case or {}).get("qa_required") or False,
                "customer_update_status": (case or {}).get("customer_update_status") or "none",
                "sla_status": "overdue" if overdue else (case or {}).get("sla_status") or "on_track",
                "target_date": next_due.isoformat() if next_due else (case or {}).get("target_date"),
                "aging_hours": aging_hours,
            }
        )
    return enriched
