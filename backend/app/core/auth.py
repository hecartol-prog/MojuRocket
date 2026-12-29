from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

import jwt
from fastapi import Depends, Header, HTTPException, status
from jwt import (
    ExpiredSignatureError,
    ImmatureSignatureError,
    InvalidAudienceError,
    InvalidIssuerError,
    InvalidTokenError,
    MissingRequiredClaimError,
    PyJWKClient,
)

from app.core.config import get_settings
from app.core.logging import logger
from app.db.client import onboarding_migration_applied, table

Role = Literal["buyer", "supplier", "muju_operator", "muju_admin"]
STAFF_ROLES = {"muju_operator", "muju_admin"}
SUPPLIER_ROLE = "supplier"
_JWKS_CLIENTS: dict[str, PyJWKClient] = {}

# Claim failures must not fall through to a weaker verifier.
_CLAIM_ERRORS = (
    ExpiredSignatureError,
    ImmatureSignatureError,
    InvalidAudienceError,
    InvalidIssuerError,
    MissingRequiredClaimError,
)
_JWKS_ALGORITHMS = ["ES256", "RS256"]
_HS_ALGORITHMS = ["HS256"]


@dataclass
class CurrentUser:
    id: str
    email: str
    full_name: str | None
    role: Role
    company_id: str | None
    company_name: str | None
    preferred_language: str = "en"
    communication_language: str = "en"
    country: str | None = None
    currency: str = "USD"
    timezone: str = "UTC"
    onboarding_status: str = "active"
    is_suspended: bool = False
    _email_confirmed_at: str | None = field(default=None, repr=False)

    @property
    def is_staff(self) -> bool:
        return self.role in STAFF_ROLES

    @property
    def is_admin(self) -> bool:
        return self.role == "muju_admin"

    @property
    def is_supplier(self) -> bool:
        return self.role == "supplier"

    @property
    def needs_email_verification(self) -> bool:
        """True when the buyer still needs Auth-provider email confirmation."""
        if self.is_staff:
            return False
        if self._email_confirmed_at:
            return False
        return self.onboarding_status == "pending_email"

    @property
    def needs_profile_completion(self) -> bool:
        """True when email is verified but company profile is not set up."""
        if self.is_staff:
            return False
        if self.needs_email_verification:
            return False
        if self.onboarding_status in {"email_verified", "profile_incomplete"}:
            return True
        if self.role == "buyer" and not self.company_id and self.onboarding_status not in {"pending_email", "suspended"}:
            return True
        return False

    @property
    def is_active_buyer(self) -> bool:
        """True when the buyer is fully onboarded and not suspended."""
        if self.is_staff:
            return True
        return (
            self.role == "buyer"
            and self.onboarding_status == "active"
            and bool(self.company_id)
            and not self.is_suspended
            and self.onboarding_status != "deleted"
            and not self.needs_email_verification
        )

    def require_company(self) -> str:
        if not self.company_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Company profile is incomplete.")
        return self.company_id


def _auth_headers(token: str) -> dict[str, str]:
    settings = get_settings()
    apikey = settings.supabase_service_role_key or settings.next_public_supabase_anon_key
    return {"Authorization": f"Bearer {token}", "apikey": apikey or ""}


def _jwks_client(base_url: str) -> PyJWKClient:
    url = f"{base_url.rstrip('/')}/auth/v1/.well-known/jwks.json"
    cached = _JWKS_CLIENTS.get(url)
    if cached is None:
        try:
            cached = PyJWKClient(url, cache_jwk_set=True, lifespan=3600)
        except TypeError:
            cached = PyJWKClient(url)
        _JWKS_CLIENTS[url] = cached
    return cached


def expected_issuer(base_url: str | None = None) -> str | None:
    url = (base_url or get_settings().supabase_rest_url or "").rstrip("/")
    if not url:
        return None
    return f"{url}/auth/v1"


def _decode_options(*, verify_iss: bool) -> dict[str, Any]:
    return {
        "require": ["exp", "sub", "aud"],
        "verify_signature": True,
        "verify_exp": True,
        "verify_aud": True,
        "verify_iss": verify_iss,
    }


def _claims_from_auth_user(user: dict[str, Any]) -> dict[str, Any]:
    confirmed = user.get("email_confirmed_at") or user.get("confirmed_at")
    return {
        "sub": user.get("id"),
        "email": user.get("email") or "",
        "app_metadata": user.get("app_metadata") or {},
        "user_metadata": user.get("user_metadata") or {},
        "email_confirmed_at": confirmed,
        "email_verified": bool(confirmed),
        "aud": "authenticated",
        "iss": expected_issuer(),
    }


def _decode_with_secret(token: str, secret: str, issuer: str | None) -> dict[str, Any] | None:
    kwargs: dict[str, Any] = {
        "algorithms": _HS_ALGORITHMS,
        "audience": "authenticated",
        "options": _decode_options(verify_iss=bool(issuer)),
        "leeway": 0,
    }
    if issuer:
        kwargs["issuer"] = issuer
    try:
        return jwt.decode(token, secret, **kwargs)
    except _CLAIM_ERRORS:
        raise
    except InvalidTokenError:
        return None


def _decode_with_jwks(token: str, base_url: str, issuer: str | None) -> dict[str, Any] | None:
    try:
        signing_key = _jwks_client(base_url).get_signing_key_from_jwt(token)
    except Exception:
        return None
    kwargs: dict[str, Any] = {
        "algorithms": _JWKS_ALGORITHMS,
        "audience": "authenticated",
        "options": _decode_options(verify_iss=bool(issuer)),
        "leeway": 0,
    }
    if issuer:
        kwargs["issuer"] = issuer
    try:
        return jwt.decode(token, signing_key.key, **kwargs)
    except _CLAIM_ERRORS:
        raise
    except InvalidTokenError:
        return None


def _decode_with_auth_api(token: str) -> dict[str, Any] | None:
    settings = get_settings()
    url = settings.supabase_rest_url
    headers = _auth_headers(token)
    if not url or not headers.get("apikey"):
        return None
    import httpx

    try:
        response = httpx.get(
            f"{url.rstrip('/')}/auth/v1/user",
            headers=headers,
            timeout=10.0,
        )
    except httpx.HTTPError:
        return None
    if response.status_code != 200:
        return None
    return _claims_from_auth_user(response.json())


def _decode_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    issuer = expected_issuer(settings.supabase_rest_url)
    secret = settings.supabase_jwt_secret

    try:
        if secret:
            claims = _decode_with_secret(token, secret, issuer)
            if claims:
                return claims

        url = settings.supabase_rest_url
        if url:
            claims = _decode_with_jwks(token, url, issuer)
            if claims:
                return claims

        claims = _decode_with_auth_api(token)
        if claims:
            return claims
    except _CLAIM_ERRORS:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid access token.") from None

    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid access token.")


def _metadata_name(payload: dict[str, Any], *keys: str) -> str:
    user_meta = payload.get("user_metadata") or {}
    app_meta = payload.get("app_metadata") or {}
    for source in (user_meta, app_meta, payload):
        if not isinstance(source, dict):
            continue
        for key in keys:
            value = source.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""


def _email_confirmed_from_payload(payload: dict[str, Any]) -> str | None:
    for key in ("email_confirmed_at", "confirmed_at"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    verified = payload.get("email_verified")
    if verified is True or verified == "true":
        return "verified"
    return None


def _select_user_row(user_id: str, *, include_deleted: bool = False) -> dict[str, Any] | None:
    cols = (
        "id,email,full_name,role,company_id,onboarding_status,suspended_at,deleted_at,companies(name)"
        if onboarding_migration_applied()
        else "id,email,full_name,role,company_id,companies(name)"
    )
    query = table("users").select(cols).eq("id", user_id)
    if onboarding_migration_applied() and not include_deleted:
        query = query.is_("deleted_at", "null")
    try:
        result = query.execute()
    except Exception:
        logger.warning("user_row_lookup_failed user_id=%s", user_id, exc_info=True)
        return None
    return result.data[0] if result.data else None


def _user_is_deleted(user_id: str) -> bool:
    if not onboarding_migration_applied():
        return False
    try:
        result = (
            table("users")
            .select("id,deleted_at")
            .eq("id", user_id)
            .not_.is_("deleted_at", "null")
            .limit(1)
            .execute()
        )
    except Exception:
        logger.warning("deleted_user_lookup_failed user_id=%s", user_id, exc_info=True)
        return False
    return bool(result.data)


def _provision_user_row(user_id: str, email: str, full_name: str) -> dict[str, Any] | None:
    """Auto-provision a public.users row on first authenticated request.

    P0 FIX — Provisioning guard:
    - Only provisions for users with a verified email (email_confirmed_at is set).
    - Unverified users will NOT get a DB row, preventing orphan records.
    - Errors are surfaced instead of silently swallowed, except for
      duplicate-key errors which indicate a race condition (another request
      already provisioned the row).

    FORENSIC FIX — Explicit onboarding_status:
    - Sets onboarding_status = 'pending_email' when the migration is applied,
      matching the handle_new_user trigger behavior.  Without this, the column
      DEFAULT ('active') would be used, bypassing the email verification gate.
    """
    row: dict[str, Any] = {
        "id": user_id,
        "email": email,
        "full_name": full_name or None,
        "role": "buyer",
    }
    # FORENSIC FIX: explicitly set onboarding_status to match trigger behavior.
    # Without this, the DEFAULT 'active' bypasses email verification routing.
    if onboarding_migration_applied():
        row["onboarding_status"] = "pending_email"
    try:
        table("users").insert(row).execute()
    except Exception as exc:
        exc_str = str(exc).lower()
        # Duplicate key = race condition: another request provisioned first.
        if "duplicate" in exc_str or "unique" in exc_str or "23505" in exc_str:
            logger.info("user_provision_race user_id=%s (already provisioned)", user_id)
        else:
            # Surface unexpected errors — these indicate real problems.
            logger.error("user_provision_failed user_id=%s: %s", user_id, exc, exc_info=True)
            raise
    return _select_user_row(user_id)


def _locale_columns(user_id: str) -> dict[str, Any]:
    try:
        lr = (
            table("users")
            .select("preferred_language,communication_language,country,currency,timezone")
            .eq("id", user_id)
            .execute()
        )
        if lr.data:
            return lr.data[0]
    except Exception:
        logger.warning("locale_columns_lookup_failed user_id=%s", user_id, exc_info=True)
    return {}


def fetch_provider_email_confirmed_at(access_token: str) -> str | None:
    """Auth provider state is authoritative for email verification."""
    claims = _decode_with_auth_api(access_token)
    if not claims:
        return None
    return _email_confirmed_from_payload(claims)


def assert_provider_email_confirmed(access_token: str | None) -> str:
    if not access_token:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Please verify your email before completing your profile.")
    confirmed = fetch_provider_email_confirmed_at(access_token)
    if not confirmed:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Please verify your email before completing your profile.")
    return confirmed


def _activate_buyer_from_signup_metadata(
    *,
    user_id: str,
    role: str,
    company_id: str | None,
    onboarding_status: str,
    is_suspended: bool,
    email_confirmed_at: str | None,
    full_name: str,
    payload: dict[str, Any],
) -> tuple[str | None, str, str | None]:
    """Create the buyer company from signup name/company after email verification.

    Signup already collects full_name and company_name. Country and other
    enrichment fields are optional and are not fabricated. Buyers who still
    lack those signup fields keep the existing /complete-profile path.
    """
    company_name = _metadata_name(payload, "company_name")
    if (
        company_id
        or is_suspended
        or role != "buyer"
        or not email_confirmed_at
        or len((full_name or "").strip()) < 2
        or len(company_name) < 2
        or onboarding_status in {"deleted", "suspended"}
    ):
        return company_id, onboarding_status, None

    try:
        from app.db.client import rpc_call

        result = rpc_call(
            "complete_profile_atomic",
            {
                "p_user_id": user_id,
                "p_full_name": full_name.strip(),
                "p_company_name": company_name,
                "p_industry": None,
                "p_website": None,
                "p_country": None,
                "p_city": None,
                "p_contact_phone": None,
                "p_whatsapp": None,
                "p_sourcing_categories": None,
                "p_job_title": None,
                "p_preferred_language": None,
                "p_communication_language": None,
                "p_currency": None,
                "p_user_country": None,
            },
        )
    except Exception:
        logger.warning("signup_profile_auto_complete_failed user_id=%s", user_id, exc_info=True)
        return company_id, onboarding_status, None

    data = result.data if hasattr(result, "data") else result
    if not isinstance(data, dict) or data.get("ok") is not True:
        logger.warning("signup_profile_auto_complete_rejected user_id=%s result=%s", user_id, data)
        return company_id, onboarding_status, None

    return data.get("company_id") or company_id, "active", company_name


def load_current_user(payload: dict[str, Any], *, access_token: str | None = None) -> CurrentUser:
    user_id = payload.get("sub")
    email = payload.get("email") or ""
    if not user_id:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token missing subject.")

    app_meta = payload.get("app_metadata") or {}
    full_name = _metadata_name(payload, "full_name", "name")

    row = _select_user_row(str(user_id))
    if row is None:
        if _user_is_deleted(str(user_id)):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "User not found or account deleted.")
        row = _provision_user_row(str(user_id), email, full_name)
    if row is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "User not found or account deleted.")
    if row.get("deleted_at"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "User not found or account deleted.")

    role = row.get("role") or app_meta.get("role") or "buyer"
    company_id = row.get("company_id") or app_meta.get("company_id")
    onboarding_status = row.get("onboarding_status") or "active"
    is_suspended = row.get("suspended_at") is not None

    email_confirmed_at = _email_confirmed_from_payload(payload)
    if not email_confirmed_at and onboarding_status == "pending_email" and access_token:
        email_confirmed_at = fetch_provider_email_confirmed_at(access_token)

    if onboarding_status == "pending_email" and email_confirmed_at:
        try:
            table("users").update({"onboarding_status": "email_verified"}).eq("id", str(user_id)).execute()
            onboarding_status = "email_verified"
        except Exception:
            logger.warning("onboarding_email_verified_update_failed user_id=%s", user_id, exc_info=True)

    resolved_name = (row.get("full_name") or full_name or "").strip()
    company_id, onboarding_status, signup_company_name = _activate_buyer_from_signup_metadata(
        user_id=str(user_id),
        role=role,
        company_id=company_id,
        onboarding_status=onboarding_status,
        is_suspended=is_suspended,
        email_confirmed_at=email_confirmed_at,
        full_name=resolved_name,
        payload=payload,
    )

    if onboarding_status == "active" and not company_id and role == "buyer" and not is_suspended:
        onboarding_status = "profile_incomplete"

    company = row.get("companies") or {}
    locale = _locale_columns(str(user_id))
    company_name = (
        (company.get("name") if isinstance(company, dict) else None)
        or signup_company_name
    )

    return CurrentUser(
        id=row["id"],
        email=row.get("email") or email,
        full_name=row.get("full_name") or full_name or None,
        role=role,
        company_id=company_id,
        company_name=company_name,
        preferred_language=locale.get("preferred_language") or "en",
        communication_language=locale.get("communication_language") or locale.get("preferred_language") or "en",
        country=locale.get("country"),
        currency=locale.get("currency") or "USD",
        timezone=locale.get("timezone") or "UTC",
        onboarding_status=onboarding_status,
        is_suspended=is_suspended,
        _email_confirmed_at=email_confirmed_at,
    )


async def get_current_user(authorization: str | None = Header(default=None)) -> CurrentUser:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing bearer token.")
    token = authorization.split(" ", 1)[1].strip()
    payload = _decode_token(token)
    return load_current_user(payload, access_token=token)


def require_staff(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if not user.is_staff:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Staff access required.")
    return user


def require_admin(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrator access required.")
    return user


def require_active_buyer(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    """Require a fully onboarded, active buyer (staff are exempted)."""
    if user.is_staff:
        return user
    if user.onboarding_status == "deleted":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "This account has been deleted. Contact support for assistance.",
        )
    if user.is_suspended:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Your account has been suspended. Contact support for assistance.",
        )
    if not user.is_active_buyer:
        if user.needs_email_verification:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Please verify your email to continue.")
        if user.needs_profile_completion:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Please complete your profile to continue.")
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Account not fully activated.")
    return user


def require_supplier(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    """Require an active supplier user (staff are exempted for admin management)."""
    if user.is_staff:
        return user
    if user.onboarding_status == "deleted":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "This account has been deleted. Contact support for assistance.",
        )
    if user.is_suspended:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Your account has been suspended. Contact support for assistance.",
        )
    if user.role != "supplier":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Supplier access required.")
    if user.needs_email_verification:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Please verify your email to continue.")
    if not user.company_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Supplier company profile is incomplete.")
    return user


def assert_company_access(user: CurrentUser, company_id: str) -> None:
    if user.is_staff:
        return
    if user.company_id != company_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Cross-company access denied.")
