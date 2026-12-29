"""Public buyer and manufacturer registration via the Supabase Admin API.

Creates users with email_confirm=False so the Auth provider remains the
source of truth for confirmation. Verification mail is submitted through
GoTrue's resend API — never by generating a link and pretending it was sent.
"""

from __future__ import annotations

from typing import Any

from app.core.config import get_settings
from app.core.errors import APIError
from app.core.logging import logger
from app.db.client import get_supabase
from app.i18n.catalog import translate
from app.i18n.locales import normalize_locale

_ALREADY_REGISTERED_MARKERS = (
    "already registered",
    "already been registered",
    "email_exists",
    "user_already_exists",
)


def _is_already_registered(exc: BaseException) -> bool:
    message = str(exc).lower()
    code = str(getattr(exc, "code", "") or "").lower()
    haystack = f"{message} {code}"
    return any(marker in haystack for marker in _ALREADY_REGISTERED_MARKERS)


def _user_email(user: Any) -> str:
    if user is None:
        return ""
    if isinstance(user, dict):
        return (user.get("email") or "").strip().lower()
    return (getattr(user, "email", None) or "").strip().lower()


def _user_id(user: Any) -> str:
    if isinstance(user, dict):
        return str(user.get("id") or "")
    return str(getattr(user, "id", "") or "")


def _is_confirmed(user: Any) -> bool:
    if isinstance(user, dict):
        return bool(user.get("email_confirmed_at") or user.get("confirmed_at"))
    return bool(getattr(user, "email_confirmed_at", None) or getattr(user, "confirmed_at", None))


def _users_page(listed: Any) -> list[Any]:
    if listed is None:
        return []
    users = getattr(listed, "users", None)
    if users is None and isinstance(listed, dict):
        users = listed.get("users") or listed.get("data")
    if users is None:
        users = listed
    if isinstance(users, list):
        return users
    return []


def find_auth_user_by_email(admin: Any, email: str) -> Any | None:
    target = email.strip().lower()
    for page in range(1, 21):
        batch = _users_page(admin.list_users(page=page, per_page=200))
        for user in batch:
            if _user_email(user) == target:
                return user
        if len(batch) < 200:
            return None
    return None


def _verification_redirect() -> str:
    app_url = (get_settings().app_url or "").rstrip("/")
    if app_url:
        return f"{app_url}/verify-email"
    return ""


def _account_attributes(
    email: str,
    password: str,
    full_name: str,
    company_name: str,
    role: str,
) -> dict[str, Any]:
    return {
        "email": email,
        "password": password,
        "email_confirm": False,
        "user_metadata": {"full_name": full_name, "company_name": company_name},
        # Only this server-controlled, allowlisted value reaches app_metadata.
        # The database trigger reads app_metadata (never user_metadata) for roles.
        "app_metadata": {"role": role},
    }


def _submit_verification_email(email: str) -> None:
    """Ask GoTrue to send the signup confirmation email.

    A successful return means the request was accepted by the Auth mailer.
    """
    client = get_supabase()
    payload: dict[str, Any] = {"type": "signup", "email": email}
    redirect = _verification_redirect()
    if redirect and "localhost" not in redirect:
        payload["options"] = {"email_redirect_to": redirect}
    elif redirect:
        settings = get_settings()
        if settings.is_dev:
            payload["options"] = {"email_redirect_to": redirect}
    try:
        client.auth.resend(payload)
    except TypeError:
        client.auth.resend(**payload)


def register_account(
    *,
    email: str,
    password: str,
    full_name: str,
    company_name: str,
    role: str = "buyer",
    locale: str = "en",
) -> dict[str, bool]:
    if role not in {"buyer", "supplier"}:
        raise APIError(400, "invalid_role", "Choose buyer or supplier.")
    loc = normalize_locale(locale)
    try:
        admin = get_supabase().auth.admin
    except RuntimeError as exc:
        logger.warning("Account registration unavailable: %s", exc)
        raise APIError(503, "auth_unavailable", translate("errors.auth.unavailable", loc)) from exc

    attributes = _account_attributes(email, password, full_name, company_name, role)
    try:
        admin.create_user(attributes)
    except Exception as exc:
        if not _is_already_registered(exc):
            logger.exception("Account registration failed")
            raise APIError(502, "signup_failed", translate("errors.auth.signupFailed", loc)) from exc

        existing = find_auth_user_by_email(admin, email)
        if existing is None:
            logger.error("Account registration reported a duplicate but the auth user was not found")
            raise APIError(502, "signup_failed", translate("errors.auth.signupFailed", loc))
        if _is_confirmed(existing):
            raise APIError(409, "already_registered", translate("errors.auth.alreadyRegistered", loc))

        user_id = _user_id(existing)
        if not user_id:
            raise APIError(502, "signup_failed", translate("errors.auth.signupFailed", loc))
        try:
            admin.update_user_by_id(
                user_id,
                {
                    "password": password,
                    "user_metadata": {"full_name": full_name, "company_name": company_name},
                    "app_metadata": {"role": role},
                },
            )
        except Exception as update_exc:
            logger.exception("Failed to update existing unconfirmed account")
            raise APIError(502, "signup_failed", translate("errors.auth.signupFailed", loc)) from update_exc
    _send_verification_reminder(email, full_name, company_name, loc)

    try:
        _submit_verification_email(email)
    except Exception as exc:
        logger.exception("Failed to submit verification email for %s", email)
        raise APIError(502, "signup_failed", translate("errors.auth.signupFailed", loc)) from exc

    return {"ok": True, "needs_verification": True}


def register_buyer(
    *,
    email: str,
    password: str,
    full_name: str,
    company_name: str,
    locale: str = "en",
) -> dict[str, bool]:
    """Backward-compatible buyer-only entry point."""
    return register_account(
        email=email,
        password=password,
        full_name=full_name,
        company_name=company_name,
        role="buyer",
        locale=locale,
    )


def resend_verification_email(email: str, locale: str = "en") -> dict[str, str]:
    """Resend the Supabase verification email for an unconfirmed user."""
    loc = normalize_locale(locale)
    try:
        admin = get_supabase().auth.admin
    except RuntimeError as exc:
        logger.warning("Resend verification unavailable: %s", exc)
        raise APIError(503, "auth_unavailable", translate("errors.auth.unavailable", loc)) from exc

    user = find_auth_user_by_email(admin, email)
    if user is None:
        raise APIError(404, "user_not_found", "User not found.")
    if _is_confirmed(user):
        raise APIError(409, "already_confirmed", "Email is already verified.")

    try:
        _submit_verification_email(email)
    except Exception as exc:
        logger.exception("Failed to resend verification email for %s", email)
        raise APIError(502, "resend_failed", "Could not resend verification email.") from exc

    return {"status": "sent"}


def _send_verification_reminder(email: str, full_name: str, company_name: str, locale: str) -> None:
    """Fire-and-forget welcome reminder. This is NOT the Auth verification email."""
    try:
        from app.services.email import send_email, render_email

        subject, body = render_email("welcome", locale, full_name=full_name, company_name=company_name)
        send_email(to=email, subject=subject, body=body)
    except Exception:
        logger.warning("welcome_email_failed email=%s", email, exc_info=True)
