"""Helpers for hosted Supabase schema that can lag behind repo migrations."""

from __future__ import annotations

from typing import Iterable


def exception_blob(exc: BaseException) -> str:
    parts = [str(exc)]
    for attr in ("code", "message", "details", "hint", "status", "args"):
        value = getattr(exc, attr, None)
        if value:
            parts.append(str(value))
    return " ".join(parts).lower()


def is_unknown_column(exc: BaseException, columns: str | Iterable[str]) -> bool:
    names = (columns,) if isinstance(columns, str) else tuple(columns)
    blob = exception_blob(exc)
    if "pgrst204" not in blob and "schema cache" not in blob:
        return False
    return any(name.lower() in blob for name in names)


def is_missing_relation(exc: BaseException, table_name: str) -> bool:
    blob = exception_blob(exc)
    if table_name.lower() not in blob:
        return False
    return "pgrst205" in blob or "schema cache" in blob or "could not find the table" in blob


def postgrest_error_code(exc: BaseException) -> str:
    value = getattr(exc, "code", None)
    if value:
        return str(value)
    blob = exception_blob(exc)
    for code in ("PGRST204", "PGRST205", "42501", "23514"):
        if code.lower() in blob:
            return code
    return ""
