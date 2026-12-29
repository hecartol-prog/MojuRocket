from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

SupportedLocale = Literal["en", "es", "pt", "fr", "it", "de", "ru", "zh-CN"]

DEFAULT_LOCALE: SupportedLocale = "en"
SUPPORTED_LOCALE_CODES: tuple[SupportedLocale, ...] = ("en", "es", "pt", "fr", "it", "de", "ru", "zh-CN")
CALCULATION_CURRENCY = "USD"

_LOCALE_ALIASES: dict[str, SupportedLocale] = {
    "zh": "zh-CN",
    "zh-cn": "zh-CN",
    "zh-hans": "zh-CN",
    "zh-hans-cn": "zh-CN",
}


@dataclass(frozen=True)
class LocaleDefinition:
    code: SupportedLocale
    display_name: str
    native_name: str
    locale: str
    direction: str
    currency_default: str


SUPPORTED_LOCALES: tuple[LocaleDefinition, ...] = (
    LocaleDefinition("en", "English", "English", "en-US", "ltr", "USD"),
    LocaleDefinition("es", "Spanish", "Español", "es-419", "ltr", "USD"),
    LocaleDefinition("pt", "Portuguese", "Português", "pt-BR", "ltr", "USD"),
    LocaleDefinition("fr", "French", "Français", "fr-FR", "ltr", "USD"),
    LocaleDefinition("it", "Italian", "Italiano", "it-IT", "ltr", "USD"),
    LocaleDefinition("de", "German", "Deutsch", "de-DE", "ltr", "USD"),
    LocaleDefinition("ru", "Russian", "Русский", "ru-RU", "ltr", "USD"),
    LocaleDefinition("zh-CN", "Chinese", "中文", "zh-CN", "ltr", "USD"),
)


def match_supported_locale(value: str | None) -> SupportedLocale | None:
    if not value:
        return None
    lowered = value.strip().lower().replace("_", "-")
    if not lowered:
        return None
    aliased = _LOCALE_ALIASES.get(lowered)
    if aliased:
        return aliased
    for code in SUPPORTED_LOCALE_CODES:
        if code.lower() == lowered:
            return code
    prefix = lowered.split("-", 1)[0]
    prefix_alias = _LOCALE_ALIASES.get(prefix)
    if prefix_alias:
        return prefix_alias
    if prefix in SUPPORTED_LOCALE_CODES:
        return prefix  # type: ignore[return-value]
    return None


def is_supported_locale(value: str | None) -> bool:
    return match_supported_locale(value) is not None


def normalize_locale(value: str | None) -> SupportedLocale:
    return match_supported_locale(value) or DEFAULT_LOCALE


def locale_definition(code: str | None) -> LocaleDefinition:
    normalized = normalize_locale(code)
    return next(item for item in SUPPORTED_LOCALES if item.code == normalized)


def parse_accept_language(header: str | None) -> SupportedLocale:
    if not header:
        return DEFAULT_LOCALE
    parts: list[tuple[str, float]] = []
    for item in header.split(","):
        raw, *params = item.strip().split(";")
        quality = 1.0
        for param in params:
            if param.strip().startswith("q="):
                try:
                    quality = float(param.strip()[2:])
                except ValueError:
                    quality = 1.0
        parts.append((raw.strip().lower(), quality))
    parts.sort(key=lambda pair: pair[1], reverse=True)
    for tag, _ in parts:
        matched = match_supported_locale(tag)
        if matched:
            return matched
    return DEFAULT_LOCALE
