"""Safe API error envelope. Internal exceptions stay in logs/audit, not in customer JSON."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException


class APIError(HTTPException):
    def __init__(
        self,
        status_code: int,
        error_code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.error_code = error_code
        self.safe_message = message
        self.details = details or {}
        super().__init__(
            status_code=status_code,
            detail={
                "error_code": error_code,
                "message": message,
                "details": self.details,
            },
        )


def error_payload(exc: HTTPException) -> dict[str, Any]:
    detail = exc.detail
    if isinstance(detail, dict) and detail.get("error_code"):
        return {
            "error_code": str(detail.get("error_code") or "http_error"),
            "message": str(detail.get("message") or "Request failed."),
            "details": detail.get("details") if isinstance(detail.get("details"), dict) else {},
        }
    if isinstance(detail, str) and detail.strip():
        return {"error_code": "http_error", "message": detail, "details": {}}
    return {"error_code": "http_error", "message": "Request failed.", "details": {}}
