from __future__ import annotations

import json
import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.i18n.locales import DEFAULT_LOCALE, normalize_locale

logger = logging.getLogger("muju.i18n")

MESSAGES_DIR = Path(__file__).with_name("messages")


def _flatten(prefix: str, value: Any, acc: dict[str, str]) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            _flatten(path, child, acc)
        return
    if value is None:
        return
    acc[prefix] = str(value)


@lru_cache(maxsize=16)
def load_catalog(locale: str) -> dict[str, Any]:
    code = normalize_locale(locale)
    path = MESSAGES_DIR / f"{code}.json"
    if not path.exists():
        path = MESSAGES_DIR / f"{DEFAULT_LOCALE}.json"
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=8)
def flatten_catalog(locale: str) -> dict[str, str]:
    flat: dict[str, str] = {}
    _flatten("", load_catalog(locale), flat)
    return flat


def _missing_placeholder(key: str) -> str:
    """Do not silently substitute English. Missing keys must be observable."""
    strict = (os.getenv("MUJU_I18N_STRICT") or "").strip().lower() in {"1", "true", "yes"}
    env = (os.getenv("APP_ENV") or os.getenv("ENVIRONMENT") or os.getenv("NODE_ENV") or "").strip().lower()
    if env in {"production", "prod"} and not strict:
        logger.warning("missing customer-facing translation key: %s", key)
        return key
    return f"⟦{key}⟧"


def translate(key: str, locale: str | None = None, **kwargs: Any) -> str:
    code = normalize_locale(locale)
    catalog = flatten_catalog(code)
    value = catalog.get(key)
    if value is None or not str(value).strip():
        value = _missing_placeholder(key)
    try:
        return value.format(**kwargs) if kwargs else value
    except (KeyError, IndexError, ValueError):
        return value


def missing_keys(locale: str) -> list[str]:
    english = flatten_catalog(DEFAULT_LOCALE)
    other = flatten_catalog(locale)
    return sorted(key for key in english if key not in other)


def empty_keys(locale: str) -> list[str]:
    return sorted(key for key, value in flatten_catalog(locale).items() if not str(value).strip())
