from __future__ import annotations

import httpx
from typing import Any

from supabase import Client, create_client
from postgrest._sync.client import SyncPostgrestClient

from app.core.config import get_settings

_client: Client | None = None


def _create_httpx_client() -> httpx.Client:
    """Build an httpx client forced to HTTP/1.1 to avoid Supabase disconnects.

    Supabase's HTTP/2 connection pooling can produce intermittent
    ``RemoteProtocolError: Server disconnected`` when a reused connection has
    been closed server-side.  Forcing HTTP/1.1 with conservative keep-alive
    settings eliminates this class of transient failures.
    """
    return httpx.Client(
        http1=True,
        http2=False,
        limits=httpx.Limits(
            max_connections=10,
            max_keepalive_connections=5,
            keepalive_expiry=30,
        ),
        timeout=httpx.Timeout(connect=10.0, read=30.0, write=10.0, pool=10.0),
    )


def get_supabase() -> Client:
    global _client
    settings = get_settings()
    if not settings.supabase_rest_url or not settings.supabase_service_role_key:
        raise RuntimeError("Supabase is not configured. Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY.")
    if _client is None:
        _client = create_client(
            settings.supabase_rest_url,
            settings.supabase_service_role_key,
        )
        # Replace the internal postgrest client with one that uses our
        # HTTP/1.1-only httpx transport to prevent intermittent disconnects.
        custom_http = _create_httpx_client()
        _client._postgrest = SyncPostgrestClient(
            str(_client.rest_url),
            headers={**_client.options.headers},
            schema=_client.options.schema or "public",
            http_client=custom_http,
        )
    return _client


def table(name: str):
    return get_supabase().table(name)


def insert_audit(
    *,
    actor_id: str | None,
    company_id: str | None,
    action: str,
    entity_type: str,
    entity_id: str | None = None,
    metadata: dict[str, Any] | None = None,
    required: bool = False,
) -> None:
    """Write an audit row.

    Routine audit failures are logged and do not roll back the business
    operation unless ``required=True`` (destructive admin actions).
    """
    from app.core.logging import logger

    try:
        table("audit_logs").insert(
            {
                "actor_id": actor_id,
                "company_id": company_id,
                "action": action,
                "entity_type": entity_type,
                "entity_id": entity_id,
                "metadata": metadata or {},
            }
        ).execute()
    except Exception:
        logger.exception(
            "audit_log_failed action=%s entity_type=%s entity_id=%s",
            action,
            entity_type,
            entity_id,
        )
        if required:
            raise


# ── Migration-aware helpers ────────────────────────────────────────────────
# WHY THIS EXISTS: hosted Supabase can lag behind repo migrations. The
# onboarding migration (20260828000000) adds onboarding_status / suspension /
# soft-delete columns. These helpers keep the API bootable until that
# migration is applied.
#
# WHAT REMOVES THE NEED: apply 20260828000000_onboarding_and_customer_management.sql
# (and 20260828180000_security_integrity.sql) on the live database, then delete
# these branches. Do not spread new compatibility checks into additional modules.

_ONBOARDING_MIGRATION_APPLIED: bool | None = None
_MIGRATION_CACHE_TIME: float = 0.0
# P1 FIX: TTL for migration cache (seconds). Prevents stale state after
# rolling deployment where one process has the migration and another doesn't.
_MIGRATION_CACHE_TTL = 300.0  # 5 minutes for True
# FORENSIC FIX: cache False for only 30 seconds. A transient error should
# not poison all requests for 5 minutes — the migration IS applied in
# production and a stale-False cache causes onboarding loops.
_MIGRATION_CACHE_TTL_FALSE = 30.0


def onboarding_migration_applied() -> bool:
    """Check (cached with TTL) whether the onboarding migration columns exist.

    FORENSIC FIX: False results expire after 30s (not 5m) to prevent
    onboarding loops caused by transient DB/PostgREST errors. True results
    still cache for 5 minutes.
    """
    import time
    global _ONBOARDING_MIGRATION_APPLIED, _MIGRATION_CACHE_TIME

    now = time.monotonic()
    if _ONBOARDING_MIGRATION_APPLIED is not None:
        ttl = _MIGRATION_CACHE_TTL if _ONBOARDING_MIGRATION_APPLIED else _MIGRATION_CACHE_TTL_FALSE
        if (now - _MIGRATION_CACHE_TIME) < ttl:
            return _ONBOARDING_MIGRATION_APPLIED

    try:
        table("users").select("onboarding_status").limit(1).execute()
        _ONBOARDING_MIGRATION_APPLIED = True
    except Exception:
        _ONBOARDING_MIGRATION_APPLIED = False
    _MIGRATION_CACHE_TIME = now
    return _ONBOARDING_MIGRATION_APPLIED


def safe_users_select(*, include_onboarding: bool = False) -> str:
    """Return a safe column list for the users table.
    
    If the onboarding migration has been applied, includes the new columns.
    Otherwise, returns only the base columns.
    """
    base = "id,email,full_name,role,company_id,created_at,updated_at,preferred_language,communication_language,country,currency,timezone"
    if include_onboarding and onboarding_migration_applied():
        return f"{base},onboarding_status,suspended_at,suspended_by,suspension_reason,deleted_at"
    return base


def safe_companies_select(*, include_enrichment: bool = False) -> str:
    """Return a safe column list for the companies table."""
    base = "id,name"
    if include_enrichment and onboarding_migration_applied():
        return f"{base},industry,website,country,is_active"
    return base


# ── RPC helper ─────────────────────────────────────────────────────────────
def rpc_call(fn_name: str, params: dict[str, Any]) -> Any:
    """Call a PostgreSQL function via the Supabase PostgREST RPC endpoint.

    Uses the service-role client, which is granted EXECUTE on the
    ``public.complete_profile_atomic`` function.

    Returns the parsed JSON result (dict / list / scalar).
    Raises on HTTP-level or PostgREST-level errors.
    """
    sb = get_supabase()
    return sb.rpc(fn_name, params).execute()
