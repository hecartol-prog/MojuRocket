from __future__ import annotations

"""Safe customer deletion — Option B: Anonymize + Revoke.

This module implements the ONLY approved deletion path for MUJU Rocket.
It MUST NOT physically delete any row from: public.users, auth.users,
companies, rfq_projects, rfq_files, audit_logs, supplier_quotes,
normalized_quotes, recommendations, payments, or any other business
table.

Deletion model:
    A. Disable authentication (anonymize auth email, backend rejects deleted_at)
    B. Release the original email for re-registration
    C. Preserve all historical business data
    D. Clearly mark the account as deleted
    E. Revoke/invalidate existing sessions
    F. Atomic from the application perspective
"""

from datetime import datetime, timezone
from typing import Any

import httpx

from app.core.logging import logger
from app.db.client import get_supabase, table, insert_audit, onboarding_migration_applied


# ── Configuration ─────────────────────────────────────────────────────────

# Anonymized email domain — must not be a real mail domain.
ANONYMIZED_EMAIL_DOMAIN = "removed.com"

# HTTP timeout for GoTrue admin API calls (seconds).
_GOTRUE_TIMEOUT = 15


# ── Errors ─────────────────────────────────────────────────────────────────

class DeletionError(Exception):
    """Raised when a deletion step fails in a way that should abort."""


class UserNotFoundError(DeletionError):
    """Target user does not exist in public.users."""


class ProtectedAccountError(DeletionError):
    """Cannot delete a staff/admin account."""


class AlreadyDeletedError(DeletionError):
    """User is already marked as deleted."""


class SelfDeleteError(DeletionError):
    """Admin cannot delete their own account."""


# ── Internal helpers ─────────────────────────────────────────────────────

def _anonymized_email(user_id: str) -> str:
    """Deterministic anonymized email for a deleted user.

    Uses the full user ID (not truncated) to guarantee uniqueness and
    idempotency: calling this twice for the same user produces the same
    email, which prevents race conditions on repeated deletion attempts.
    """
    return f"deleted_{user_id}@{ANONYMIZED_EMAIL_DOMAIN}"


def _lookup_target(user_id: str) -> dict[str, Any]:
    """Fetch and validate the target user from public.users.

    Returns the user row dict on success, raises DeletionError on failure.
    """
    if not onboarding_migration_applied():
        raise DeletionError(
            "Soft-delete requires the onboarding migration. "
            "Apply 20260828000000_onboarding_and_customer_management.sql first."
        )

    cols = "id,email,full_name,role,company_id,onboarding_status,deleted_at,suspended_at"
    result = table("users").select(cols).eq("id", user_id).execute()
    if not result.data:
        raise UserNotFoundError(f"User {user_id} not found.")

    target = result.data[0]
    if target.get("role") in ("muju_operator", "muju_admin", "supplier"):
        raise ProtectedAccountError("Cannot delete staff, admin, or supplier accounts.")
    if target.get("deleted_at"):
        raise AlreadyDeletedError(f"User {user_id} is already deleted.")

    return target


def _count_company_active_users(company_id: str, exclude_user_id: str) -> int:
    """Count non-deleted, non-staff users in the given company, excluding one user."""
    result = (
        table("users")
        .select("id")
        .eq("company_id", company_id)
        .neq("role", "muju_operator")
        .neq("role", "muju_admin")
        .is_("deleted_at", "null")
        .neq("id", exclude_user_id)
        .execute()
    )
    return len(result.data)


def _anonymize_auth_email(user_id: str) -> bool:
    """Anonymize the user's email in auth.users via GoTrue Admin API.

    This frees the original email for re-registration while keeping
    the auth.users row intact (preserving the CASCADE FK from
    public.users to auth.users).

    Returns True if successful, False if it failed.
    """
    anonymized = _anonymized_email(user_id)
    try:
        admin = get_supabase().auth.admin
        admin.update_user_by_id(
            uid=user_id,
            attributes={
                "email": anonymized,
                "email_confirm": True,
            },
        )
        logger.info("auth_email_anonymized user_id=%s new_email=%s", user_id, anonymized)
        return True
    except Exception as exc:
        logger.warning("auth_email_anonymize_failed user_id=%s: %s", user_id, exc)
        return False


def _revoke_user_sessions(user_id: str) -> bool:
    """Revoke all sessions for a user via GoTrue Admin API.

    Uses the direct HTTP endpoint: DELETE /auth/v1/admin/users/{id}/sessions
    This endpoint revokes all refresh tokens, preventing new access tokens
    from being issued. Existing access tokens will still be valid until
    they expire (typically within 1 hour), but the backend's deleted_at
    check will reject them.

    Returns True if successful, False if it failed.
    """
    settings = _get_settings()
    url = f"{settings.supabase_rest_url}/auth/v1/admin/users/{user_id}/sessions"
    headers = {
        "apikey": settings.supabase_service_role_key,
        "Authorization": f"Bearer {settings.supabase_service_role_key}",
    }
    try:
        resp = httpx.delete(url, headers=headers, timeout=_GOTRUE_TIMEOUT)
        if resp.status_code in (200, 204, 404):
            # 404 means no sessions exist — that's fine.
            logger.info("sessions_revoked user_id=%s status=%d", user_id, resp.status_code)
            return True
        logger.warning(
            "sessions_revoke_unexpected user_id=%s status=%d body=%s",
            user_id, resp.status_code, resp.text[:200],
        )
        return False
    except Exception as exc:
        logger.warning("sessions_revoke_failed user_id=%s: %s", user_id, exc)
        return False


def _get_settings():
    """Lazy import to avoid circular dependency."""
    from app.core.config import get_settings
    return get_settings()


# ── Public API ──────────────────────────────────────────────────────────────

def delete_customer(
    *,
    target_user_id: str,
    admin_user_id: str,
    confirm_email: str,
) -> dict[str, Any]:
    """Execute a safe customer deletion (Option B: Anonymize + Revoke).

    This is the ONLY approved path for customer deletion. It:
      1. Validates the target exists, is not staff, is not already deleted
      2. Validates the confirmation email matches
      3. Anonymizes auth.users email (frees the original for re-registration)
      4. Revokes all user sessions via GoTrue Admin API
      5. Soft-deletes public.users (sets deleted_at, deleted_by, anonymized email)
      6. Deactivates company ONLY if no active users remain (shared company safe)
      7. Writes an audit log (original email preserved in metadata)

    The operation is atomic from the application perspective: if any
    step fails, the backend's deleted_at check still blocks the user.

    Returns a dict with:
      - ok: True
      - auth_email_anonymized: bool
      - sessions_revoked: bool
      - company_deactivated: bool

    Raises DeletionError (or subclass) for validation failures.
    """
    # ── Step 0: Lookup and validate ──────────────────────────────────────
    target = _lookup_target(target_user_id)

    # Prevent self-deletion.
    if target["id"] == admin_user_id:
        raise SelfDeleteError("Admin cannot delete their own account.")

    # Validate confirmation email.
    original_email = target["email"]
    if confirm_email.strip().lower() != original_email.strip().lower():
        raise DeletionError("Confirmation email does not match the user's current email.")

    company_id = target.get("company_id")
    anonymized = _anonymized_email(target_user_id)

    # ── Step 1: Anonymize auth.users email ─────────────────────────────────
    #    This MUST happen before changing public.users.email because
    #    we need the original email for the admin API lookup.
    auth_email_anonymized = _anonymize_auth_email(target_user_id)

    # ── Step 2: Revoke sessions ───────────────────────────────────────────
    sessions_revoked = _revoke_user_sessions(target_user_id)

    # ── Step 3: Soft-delete public.users ────────────────────────────────────
    table("users").update({
        "deleted_at": datetime.now(timezone.utc).isoformat(),
        "deleted_by": admin_user_id,
        "email": anonymized,
        "onboarding_status": "deleted",
    }).eq("id", target_user_id).execute()

    # ── Step 4: Shared company protection ──────────────────────────────────
    company_deactivated = False
    if company_id:
        active_count = _count_company_active_users(company_id, target_user_id)
        if active_count == 0:
            try:
                table("companies").update({"is_active": False}).eq("id", company_id).execute()
                company_deactivated = True
                logger.info(
                    "company_deactivated company_id=%s (no active users remaining)",
                    company_id,
                )
            except Exception as exc:
                logger.warning("company_deactivate_failed company_id=%s: %s", company_id, exc)
        else:
            logger.info(
                "company_kept_active company_id=%s (%d active users remaining)",
                company_id, active_count,
            )

    # ── Step 5: Audit log ──────────────────────────────────────────────────
    # P1 FIX: required=True for destructive operations — if the audit write
    # fails, the whole operation should fail rather than silently losing
    # the audit trail for a customer deletion.
    insert_audit(
        actor_id=admin_user_id,
        company_id=company_id,
        action="customer_deleted",
        entity_type="user",
        entity_id=target_user_id,
        metadata={
            "original_email": original_email,
            "anonymized_email": anonymized,
            "auth_email_anonymized": auth_email_anonymized,
            "sessions_revoked": sessions_revoked,
            "company_deactivated": company_deactivated,
        },
        required=True,
    )

    logger.info(
        "customer_deleted user_id=%s original_email=%s auth_email=%s sessions=%s company=%s",
        target_user_id,
        original_email,
        "anonymized" if auth_email_anonymized else "FAILED",
        "revoked" if sessions_revoked else "FAILED",
        "deactivated" if company_deactivated else "kept_active",
    )

    return {
        "ok": True,
        "auth_email_anonymized": auth_email_anonymized,
        "sessions_revoked": sessions_revoked,
        "company_deactivated": company_deactivated,
    }
