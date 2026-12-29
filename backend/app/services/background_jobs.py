# ═══════════════════════════════════════════════════════════════════════════
# Background Job Model — Section 35
# Minimal Postgres-backed durable job queue for RFQ analysis.
# Ensures failed/restarted processes don't lose RFQ jobs.
#
# ⚠️  NON-PRODUCTION SCAFFOLDING (P1-4 fix: documented)
#
# This module defines queue infrastructure (table, enqueue, claim, etc.)
# but NO WORKER PROCESS EXISTS. The actual RFQ analysis path uses
# FastAPI BackgroundTasks (in-process, lost on crash). No production
# code calls enqueue_job() or claim_and_mark_job_running().
#
# To make this operational, a worker process would need to:
# 1. Poll get_pending_jobs() or use LISTEN/NOTIFY
# 2. Call claim_and_mark_job_running()
# 3. Execute the job
# 4. Call mark_job_completed() or mark_job_failed()
#
# Until then, this module is scaffolding only.
# ═══════════════════════════════════════════════════════════════════════════
#
# States: queued → running → completed | failed
# retry_count tracks attempts. Max retries = 3.
# last_error captures the most recent failure reason.
# ═══════════════════════════════════════════════════════════════════════════

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.core.logging import logger
from app.db.client import table


MAX_RETRIES = 3
JOB_TABLE = "background_jobs"


# ---------------------------------------------------------------------------
# Job lifecycle
# ---------------------------------------------------------------------------


def enqueue_job(
    *,
    job_type: str,
    entity_id: str,
    entity_type: str = "rfq_project",
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Enqueue a new background job. Returns the job record."""
    now = datetime.now(timezone.utc)
    try:
        job = (
            table(JOB_TABLE)
            .insert({
                "job_type": job_type,
                "entity_id": entity_id,
                "entity_type": entity_type,
                "status": "queued",
                "payload": payload or {},
                "retry_count": 0,
                "max_retries": MAX_RETRIES,
                "queued_at": now.isoformat(),
            })
            .execute()
            .data[0]
        )
        logger.info("job_enqueued type=%s entity=%s id=%s", job_type, entity_id, job["id"])
        return job
    except Exception as exc:
        # Table might not exist yet — log but don't crash the main flow
        logger.warning("job_enqueue_failed type=%s entity=%s: %s", job_type, entity_id, exc)
        return {"id": "no-table", "status": "queued", "error": str(exc)}


def claim_and_mark_job_running(job_id: str) -> dict[str, Any] | None:
    """Mark a job as running. Returns the job or None if not found/already running."""
    resp = table(JOB_TABLE).select("*").eq("id", job_id).limit(1).execute()
    if not resp.data:
        return None
    job = resp.data[0]
    if job["status"] not in ("queued", "failed"):
        return None  # already running or completed
    now = datetime.now(timezone.utc)
    return (
        table(JOB_TABLE)
        .update({"status": "running", "started_at": now.isoformat()})
        .eq("id", job_id)
        .execute()
        .data[0]
    )


# Backward-compatible alias for the typo'd name
claim8mark_job_running = claim_and_mark_job_running


def mark_job_completed(job_id: str, result: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Mark a job as successfully completed."""
    now = datetime.now(timezone.utc)
    resp = (
        table(JOB_TABLE)
        .update({
            "status": "completed",
            "completed_at": now.isoformat(),
            "result": result or {},
        })
        .eq("id", job_id)
        .execute()
        .data
    )
    if resp:
        logger.info("job_completed id=%s", job_id)
    return resp[0] if resp else None


def mark_job_failed(job_id: str, error: str) -> dict[str, Any] | None:
    """Mark a job as failed. If retries remain, status goes back to queued."""
    resp = table(JOB_TABLE).select("*").eq("id", job_id).limit(1).execute()
    if not resp.data:
        return None
    job = resp.data[0]
    now = datetime.now(timezone.utc)
    new_retry_count = job.get("retry_count", 0) + 1

    if new_retry_count < job.get("max_retries", MAX_RETRIES):
        # Retry: put back in queue
        update = (
            table(JOB_TABLE)
            .update({
                "status": "queued",
                "retry_count": new_retry_count,
                "last_error": error[:2000],
                "last_failed_at": now.isoformat(),
            })
            .eq("id", job_id)
            .execute()
            .data[0]
        )
        logger.info("job_retry_queued id=%s retry=%d error=%s", job_id, new_retry_count, error[:200])
        return update
    else:
        # Max retries exceeded — terminal failure
        update = (
            table(JOB_TABLE)
            .update({
                "status": "failed",
                "retry_count": new_retry_count,
                "last_error": error[:2000],  # P0 fix: was 2006 (typo)
                "last_failed_at": now.isoformat(),
            })
            .eq("id", job_id)
            .execute()
            .data[0]
        )
        logger.error("job_failed id=%s retries_exceeded error=%s", job_id, error[:200])  # P0 fix: was %sG (typo)
        return update


# ---------------------------------------------------------------------------
# Job queries
# ---------------------------------------------------------------------------


def get_pending_jobs(job_type: str | None = None) -> list[dict[str, Any]]:
    """Get all queued jobs (for a worker to pick up)."""
    query = table(JOB_TABLE).select("*").eq("status", "queued").order("queued_at")
    if job_type:
        query = query.eq("job_type", job_type)
    return query.execute().data


def get_stale_running_jobs(max_age_seconds: int = 600) -> list[dict[str, Any]]:
    """Get running jobs that have exceeded max_age (likely crashed)."""
    now = datetime.now(timezone.utc)
    cutoff = datetime.fromtimestamp(now.timestamp() - max_age_seconds, tz=timezone.utc)
    resp = (
        table(JOB_TABLE)
        .select("*")
        .eq("status", "running")
        .lt("started_at", cutoff.isoformat())
        .execute()
    )
    return resp.data


def recover_stale_jobs(max_age_seconds: int = 600) -> int:
    """Re-queue stale running jobs (likely from crashed processes)."""
    stale = get_stale_running_jobs(max_age_seconds)
    recovered = 0
    for job in stale:
        mark_job_failed(job["id"], "Process likely crashed — auto-recovery")
        recovered += 1
    if recovered:
        logger.info("stale_jobs_recovered count=%d", recovered)
    return recovered
