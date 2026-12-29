"""Typed AI failures so operators can distinguish timeout vs HTTP vs JSON vs schema."""

from __future__ import annotations

from typing import Any

import httpx

AI_KINDS = (
    "not_configured",
    "auth_failed",
    "rate_limited",
    "provider_unavailable",
    "timeout",
    "http_error",
    "invalid_json",
    "schema_validation",
    "empty_response",
    "both_models_failed",
)

PUBLIC_AI_CODES = {
    "not_configured": "AI_PROVIDER_NOT_CONFIGURED",
    "auth_failed": "AI_PROVIDER_AUTH_FAILED",
    "rate_limited": "AI_PROVIDER_RATE_LIMITED",
    "timeout": "AI_PROVIDER_TIMEOUT",
    "invalid_json": "AI_PROVIDER_INVALID_RESPONSE",
    "schema_validation": "AI_PROVIDER_INVALID_RESPONSE",
    "empty_response": "AI_PROVIDER_INVALID_RESPONSE",
    "both_models_failed": "AI_PROVIDER_INVALID_RESPONSE",
    "http_error": "AI_PROVIDER_UNAVAILABLE",
    "provider_unavailable": "AI_PROVIDER_UNAVAILABLE",
}

NON_RETRYABLE_KINDS = frozenset({"not_configured", "auth_failed", "timeout"})


class AITaskError(Exception):
    def __init__(
        self,
        kind: str,
        *,
        task: str | None = None,
        model: str | None = None,
        http_status: int | None = None,
        internal: str = "",
    ) -> None:
        self.kind = kind if kind in AI_KINDS else "provider_unavailable"
        self.task = task
        self.model = model
        self.http_status = http_status
        self.internal = (internal or "")[:2000]
        super().__init__(self.internal or self.kind)

    @property
    def public_code(self) -> str:
        return PUBLIC_AI_CODES.get(self.kind, "AI_PROVIDER_UNAVAILABLE")

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "code": self.public_code,
            "task": self.task,
            "model": self.model,
            "http_status": self.http_status,
            "internal": self.internal,
        }


def kind_from_http_status(status_code: int | None) -> str:
    if status_code in {401, 403}:
        return "auth_failed"
    if status_code == 429:
        return "rate_limited"
    if status_code is not None:
        return "http_error"
    return "provider_unavailable"


def classify_ai_exception(exc: BaseException, *, task: str | None = None, model: str | None = None) -> AITaskError:
    if isinstance(exc, AITaskError):
        if task and not exc.task:
            exc.task = task
        if model and not exc.model:
            exc.model = model
        return exc
    message = str(exc)
    lowered = message.lower()
    if isinstance(exc, (TimeoutError, httpx.TimeoutException)):
        return AITaskError("timeout", task=task, model=model, internal=message)
    if isinstance(exc, httpx.HTTPStatusError):
        status_code = exc.response.status_code if exc.response is not None else None
        return AITaskError(
            kind_from_http_status(status_code),
            task=task,
            model=model,
            http_status=status_code,
            internal=message,
        )
    if isinstance(exc, httpx.HTTPError):
        return AITaskError("provider_unavailable", task=task, model=model, internal=message)
    if "empty model response" in lowered:
        return AITaskError("empty_response", task=task, model=model, internal=message)
    if "malformed json" in lowered:
        return AITaskError("invalid_json", task=task, model=model, internal=message)
    if "structured output failed validation" in lowered:
        return AITaskError("schema_validation", task=task, model=model, internal=message)
    if "openrouter_api_key is not configured" in lowered:
        return AITaskError("not_configured", task=task, model=model, internal=message)
    if "429" in lowered or "rate limit" in lowered:
        return AITaskError("rate_limited", task=task, model=model, http_status=429, internal=message)
    if "401" in lowered or "403" in lowered or "unauthorized" in lowered or "forbidden" in lowered:
        status_code = 401 if "401" in lowered or "unauthorized" in lowered else 403
        return AITaskError("auth_failed", task=task, model=model, http_status=status_code, internal=message)
    return AITaskError("provider_unavailable", task=task, model=model, internal=message)
