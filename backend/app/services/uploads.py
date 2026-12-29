"""RFQ attachment validation, storage keys, and upload error mapping.

Product-allowed types (wizard copy): PDF, Excel, images, email/text, STEP/STP.
Classification is extension-first and case-insensitive. Browser MIME is not trusted.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from app.core.errors import APIError
from app.core.logging import logger
from app.i18n.catalog import translate
from app.services.documents.extract import CAD_SUFFIXES, IMAGE_SUFFIXES, TEXT_SUFFIXES, looks_like_step

# Align with supabase/config.toml file_size_limit and nginx client_max_body_size (64m).
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_UPLOAD_MB = MAX_UPLOAD_BYTES // (1024 * 1024)

EXCEL_SUFFIXES = (".xlsx", ".xls")
PDF_SUFFIXES = (".pdf",)

# Wizard/product allowlist. Do not silently accept every CAD format.
ALLOWED_SUFFIXES = frozenset(PDF_SUFFIXES + EXCEL_SUFFIXES + IMAGE_SUFFIXES + TEXT_SUFFIXES + (".step", ".stp", ".p21"))

_CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".csv": "text/csv",
    ".eml": "message/rfc822",
    ".step": "application/octet-stream",
    ".stp": "application/octet-stream",
    ".p21": "application/octet-stream",
}


class UploadValidationError(APIError):
    """Typed upload failure already safe to return to the browser."""


def original_filename(filename: str | None) -> str:
    name = Path(filename or "file").name.strip() or "file"
    return name.replace("\x00", "")


def file_suffix(filename: str | None) -> str:
    return Path(original_filename(filename)).suffix.lower()


def is_allowed_rfq_file(filename: str | None) -> bool:
    return file_suffix(filename) in ALLOWED_SUFFIXES


def coerce_step_filename(filename: str, data: bytes) -> str:
    original = original_filename(filename)
    if file_suffix(original) in {".step", ".stp", ".p21"}:
        return original
    if looks_like_step(data):
        stem = Path(original).stem.strip() or "model"
        return f"{stem}.step"
    return original


def is_cad_filename(filename: str | None) -> bool:
    return file_suffix(filename) in {".step", ".stp", ".p21"} or file_suffix(filename) in CAD_SUFFIXES


def storage_content_type(filename: str | None, browser_mime: str | None = None) -> str:
    suffix = file_suffix(filename)
    mapped = _CONTENT_TYPES.get(suffix)
    if mapped:
        return mapped
    mime = (browser_mime or "").split(";")[0].strip().lower()
    if mime and mime not in {"", "application/octet-stream", "binary/octet-stream"}:
        if "/" in mime and all(ord(ch) >= 32 for ch in mime) and "\n" not in mime:
            return mime
    return "application/octet-stream"


def storage_object_key(company_id: str, project_id: str, filename: str | None) -> tuple[str, str]:
    """Return (object_key, original_filename). Never put the raw filename in the key."""
    original = original_filename(filename)
    suffix = file_suffix(original)
    if suffix not in ALLOWED_SUFFIXES:
        suffix = "".join(ch for ch in suffix if ch.isalnum() or ch == ".")
        if not suffix.startswith("."):
            suffix = ""
    object_id = uuid.uuid4().hex
    key = f"{company_id}/{project_id}/{object_id}{suffix}"
    return key, original


def drawing_object_key(company_id: str, project_id: str, index: int) -> str:
    return f"{company_id}/{project_id}/drawings/{uuid.uuid4().hex}.page-{index}.png"


def new_upload_reference() -> str:
    return uuid.uuid4().hex[:12]


def postgres_safe_text(value: str | None) -> str | None:
    if value is None:
        return None
    return value.replace("\x00", "")


def postgres_safe_json(value: Any) -> Any:
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, dict):
        return {str(k).replace("\x00", ""): postgres_safe_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [postgres_safe_json(item) for item in value]
    return value


def validate_upload(filename: str | None, data: bytes, locale: str) -> str:
    """Return the original filename or raise UploadValidationError."""
    original = coerce_step_filename(filename or "file", data)
    if not is_allowed_rfq_file(original):
        raise UploadValidationError(
            415,
            "FILE_TYPE_NOT_ALLOWED",
            translate("errors.upload.typeNotAllowed", locale, filename=original),
            {"filename": original, "suffix": file_suffix(original)},
        )
    if len(data) > MAX_UPLOAD_BYTES:
        raise UploadValidationError(
            413,
            "FILE_TOO_LARGE",
            translate("errors.upload.tooLarge", locale, limit_mb=MAX_UPLOAD_MB),
            {"filename": original, "file_size": len(data), "limit_bytes": MAX_UPLOAD_BYTES},
        )
    return original


def classify_storage_error(exc: BaseException) -> tuple[str, int]:
    text = str(exc).lower()
    code = str(getattr(exc, "code", "") or getattr(exc, "status", "") or "").lower()
    blob = f"{code} {text}"
    if any(token in blob for token in ("42501", "row-level security", "accessdenied", "unauthorized", "permission")):
        return "STORAGE_PERMISSION_DENIED", 403
    if any(token in blob for token in ("payload too large", "maximum allowed size", "entity too large", "413")):
        return "FILE_TOO_LARGE", 413
    if "mime" in blob and any(token in blob for token in ("not supported", "not allowed", "invalid")):
        return "FILE_TYPE_NOT_ALLOWED", 415
    return "STORAGE_UNAVAILABLE", 502


def storage_api_error(exc: BaseException, locale: str, filename: str, reference_id: str) -> UploadValidationError:
    code, status_code = classify_storage_error(exc)
    if code == "FILE_TOO_LARGE":
        message = translate("errors.upload.tooLarge", locale, limit_mb=MAX_UPLOAD_MB)
    elif code == "FILE_TYPE_NOT_ALLOWED":
        message = translate("errors.upload.typeNotAllowed", locale, filename=filename)
    elif code == "STORAGE_PERMISSION_DENIED":
        message = translate("errors.upload.storageDenied", locale, filename=filename)
    else:
        message = translate("errors.upload.storageUnavailable", locale)
    logger.exception(
        "rfq_storage_upload_failed reference_id=%s filename=%s error_code=%s",
        reference_id,
        filename,
        code,
    )
    return UploadValidationError(
        status_code,
        code,
        message,
        {"filename": filename, "reference_id": reference_id},
    )


def unknown_upload_error(exc: BaseException, locale: str, filename: str, reference_id: str) -> APIError:
    logger.exception(
        "rfq_upload_failed reference_id=%s filename=%s error=%s",
        reference_id,
        filename,
        type(exc).__name__,
    )
    message = translate("errors.upload.unknown", locale)
    return APIError(
        502,
        "upload_failed",
        message,
        {"filename": filename, "reference_id": reference_id},
    )


def raise_if_multipart_too_large(exc: BaseException, locale: str) -> None:
    text = str(exc).lower()
    if "maximum size" in text or "part exceeded" in text or "entity too large" in text:
        raise UploadValidationError(
            413,
            "FILE_TOO_LARGE",
            translate("errors.upload.tooLarge", locale, limit_mb=MAX_UPLOAD_MB),
            {},
        )
