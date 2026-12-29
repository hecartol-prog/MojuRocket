from __future__ import annotations

from app.i18n.catalog import translate
from app.i18n.locales import DEFAULT_LOCALE, normalize_locale


def render_email(template: str, locale: str | None, **kwargs: object) -> tuple[str, str]:
    code = normalize_locale(locale) if locale else DEFAULT_LOCALE
    subject = translate(f"email.{template}.subject", code, **kwargs)
    body = translate(f"email.{template}.body", code, **kwargs)
    if subject == f"email.{template}.subject":
        subject = translate(f"email.{template}.subject", DEFAULT_LOCALE, **kwargs)
        body = translate(f"email.{template}.body", DEFAULT_LOCALE, **kwargs)
    return subject, body
