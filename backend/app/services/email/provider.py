from abc import ABC, abstractmethod
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.logging import logger


class EmailProvider(ABC):
    @abstractmethod
    def send(self, *, to: str, subject: str, body: str, html: str | None = None, reply_to: str | None = None) -> None:
        raise NotImplementedError


class ConsoleEmailProvider(EmailProvider):
    """Console/email log provider for local development and test environments.

    ⚠️ MUST NOT be used in production. Production must use ResendEmailProvider.
    The get_email_provider() function enforces this — if EMAIL_PROVIDER=resend
    but RESEND_API_KEY is missing, it raises RuntimeError in production rather
    than silently falling back to console.
    """

    def send(self, *, to: str, subject: str, body: str, html: str | None = None, reply_to: str | None = None) -> None:
        logger.info("email_console to=%s subject=%s reply_to=%s", to, subject, reply_to)
        logger.info("email_body %s", body[:2000])


class ResendEmailProvider(EmailProvider):
    def send(self, *, to: str, subject: str, body: str, html: str | None = None, reply_to: str | None = None) -> None:
        settings = get_settings()
        payload: dict[str, Any] = {
            "from": settings.email_from,
            "to": [to],
            "subject": subject,
            "text": body,
        }
        if html:
            payload["html"] = html
        if reply_to:
            payload["reply_to"] = reply_to
        response = httpx.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {settings.resend_api_key}"},
            json=payload,
            timeout=30.0,
        )
        response.raise_for_status()


def send_email(
    *,
    to: str,
    subject: str,
    body: str,
    html: str | None = None,
    reply_to: str | None = None,
    critical: bool = False,
) -> bool:
    """Send an email using the configured provider.

    Returns True on success, False on failure (errors are logged, not raised).

    P1-5 FIX: The 'critical' parameter allows callers to mark business-critical
    emails (welcome, verification, supplier notification) that MUST succeed.
    For critical emails in production, failure is logged at ERROR level
    (not WARNING) so it triggers alerting thresholds.

    Even with critical=True, the function still returns False rather than
    raising — the caller must check the return value and take appropriate
    action (e.g., aborting a workflow, queuing a retry).
    """
    try:
        provider = get_email_provider()
        provider.send(to=to, subject=subject, body=body, html=html, reply_to=reply_to)
        logger.info("email_sent to=%s subject=%s", to, subject)
        return True
    except Exception:
        if critical:
            logger.error(
                "email_critical_failed to=%s subject=%s — BUSINESS-CRITICAL email delivery failed",
                to, subject, exc_info=True,
            )
        else:
            logger.warning("email_failed to=%s subject=%s", to, subject, exc_info=True)
        return False


def get_email_provider() -> EmailProvider:
    """Return the configured email provider.

    Production safety:
    - If EMAIL_PROVIDER=resend and RESEND_API_KEY is set → ResendEmailProvider
    - If EMAIL_PROVIDER=console (or unset) in development/test → ConsoleEmailProvider
    - If EMAIL_PROVIDER=resend but RESEND_API_KEY is missing:
      - In production → RuntimeError (fail fast, must not silently skip emails)
      - In development → ConsoleEmailProvider with warning (convenient for local dev)
    """
    settings = get_settings()
    if settings.email_provider == "resend":
        if settings.resend_api_key:
            return ResendEmailProvider()
        # Resend configured but API key missing
        if settings.is_production:
            raise RuntimeError(
                "FATAL: EMAIL_PROVIDER=resend but RESEND_API_KEY is not set. "
                "Production cannot send emails without a valid Resend API key. "
                "Set RESEND_API_KEY or switch EMAIL_PROVIDER to 'console' for local dev only."
            )
        logger.warning(
            "email_resend_configured_but_no_api_key — falling back to console for development"
        )
        return ConsoleEmailProvider()
    if settings.email_provider == "console":
        if settings.is_production:
            raise RuntimeError(
                "FATAL: EMAIL_PROVIDER=console in production. "
                "Production must use EMAIL_PROVIDER=resend with a valid RESEND_API_KEY. "
                "Console provider does not send real emails."
            )
        return ConsoleEmailProvider()
    # Unknown provider value
    if settings.is_production:
        raise RuntimeError(
            f"FATAL: EMAIL_PROVIDER={settings.email_provider!r} is not supported in production. "
            f"Use 'resend' with RESEND_API_KEY set."
        )
    logger.warning("email_unknown_provider provider=%r — falling back to console", settings.email_provider)
    return ConsoleEmailProvider()
