from __future__ import annotations

import base64
import json
import time
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.logging import logger
from app.services.ai.errors import AITaskError, kind_from_http_status
from app.services.ai.heuristic import heuristic_spec_from_text

# OpenRouter GET /models can return 200 while chat/completions to OpenAI models
# returns 403 "violation of provider Terms Of Service" when the account's
# privacy / provider-routing settings block that provider. Keep a public-model
# chain so RFQ analysis still uses OpenRouter (used_mock=false).
PROVIDER_TOS_FALLBACKS = (
    "meta-llama/llama-3.3-70b-instruct",
    "qwen/qwen-2.5-72b-instruct",
    "google/gemini-2.0-flash-001",
    "mistralai/mistral-small-24b-instruct-2501",
)


def completion_models(requested: str, fallback: str = "") -> list[str]:
    ordered: list[str] = []
    for name in (requested, fallback, *PROVIDER_TOS_FALLBACKS):
        candidate = (name or "").strip()
        if candidate and candidate not in ordered:
            ordered.append(candidate)
    return ordered


def is_provider_tos_block(status_code: int | None, body: str) -> bool:
    if status_code != 403:
        return False
    lowered = (body or "").lower()
    return "terms of service" in lowered or "violation of provider" in lowered


class AIClient:
    """OpenRouter chat-completions client. No other provider SDKs are used."""

    def __init__(self) -> None:
        self.settings = get_settings()

    @property
    def enabled(self) -> bool:
        return self.settings.openrouter_configured

    def complete_json(
        self,
        *,
        model: str,
        system: str,
        user: str,
        images: list[tuple[str, bytes]] | None = None,
        timeout: float = 45.0,
    ) -> tuple[str, dict[str, Any]]:
        """Return (content_json_string, usage_metadata) from Open(Router).

        usage_metadata has keys: prompt_tokens, completion_tokens, total_tokens.
        """
        if not self.enabled:
            raise AITaskError("not_configured", model=model, internal="OPENROUTER_API_KEY is not configured.")
        last_error: AITaskError | None = None
        tried: list[str] = []
        with httpx.Client(timeout=timeout) as client:
            for candidate in completion_models(model, self.settings.ai_model_fallback):
                tried.append(candidate)
                try:
                    content, usage = self._complete_once(
                        client,
                        model=candidate,
                        system=system,
                        user=user,
                        images=images,
                    )
                    if candidate != (model or "").strip():
                        logger.info(
                            "openrouter_tos_fallback requested=%s used=%s tried=%s used_mock=false",
                            model,
                            candidate,
                            ",".join(tried),
                        )
                    return content, usage
                except AITaskError as exc:
                    last_error = exc
                    if is_provider_tos_block(exc.http_status, exc.internal) or exc.http_status in {400, 404}:
                        logger.warning(
                            "openrouter_model_skip model=%s http_status=%s trying_next=true",
                            candidate,
                            exc.http_status,
                        )
                        continue
                    raise
        if last_error is None:
            raise AITaskError("not_configured", model=model, internal="No OpenRouter model to try.")
        raise last_error

    def _complete_once(
        self,
        client: httpx.Client,
        *,
        model: str,
        system: str,
        user: str,
        images: list[tuple[str, bytes]] | None,
    ) -> tuple[str, dict[str, Any]]:
        headers = {
            "Authorization": f"Bearer {self.settings.openrouter_api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://mojurocket.com" if not self.settings.is_dev else self.settings.app_url,
            "X-Title": "MUJU ROCKET",
        }
        user_content: Any
        if images:
            parts: list[dict[str, Any]] = [{"type": "text", "text": user}]
            for label, png in images[:4]:
                b64 = base64.b64encode(png).decode("ascii")
                parts.append({"type": "text", "text": f"[image: {label}]"})
                parts.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/png;base64,{b64}"},
                    }
                )
            user_content = parts
        else:
            user_content = user
        body = {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user_content},
            ],
            "temperature": 0.1,
            "max_tokens": 4096,
            "response_format": {"type": "json_object"},
        }

        started = time.monotonic()
        try:
            response = client.post(
                f"{self.settings.openrouter_base_url}/chat/completions",
                headers=headers,
                json=body,
            )
        except httpx.TimeoutException as exc:
            raise AITaskError("timeout", model=model, internal=str(exc)) from exc
        except httpx.HTTPError as exc:
            raise AITaskError("provider_unavailable", model=model, internal=str(exc)) from exc
        latency_ms = int((time.monotonic() - started) * 1000)
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            status_code = exc.response.status_code if exc.response is not None else None
            raw = ""
            if exc.response is not None:
                raw = (exc.response.text or "")[:240]
                key = (self.settings.openrouter_api_key or "").strip()
                if key:
                    raw = raw.replace(key, "[redacted]")
            logger.warning(
                "openrouter_completion provider=openrouter model=%s http_status=%s latency_ms=%s vision=%s success=false body=%s",
                model,
                status_code,
                latency_ms,
                bool(images),
                raw,
            )
            raise AITaskError(
                kind_from_http_status(status_code),
                model=model,
                http_status=status_code,
                internal=f"OpenRouter HTTP {status_code} {raw}".strip(),
            ) from exc
        data: dict[str, Any] = response.json()
        content = ((data.get("choices") or [{}])[0].get("message") or {}).get("content")
        if not content or not str(content).strip():
            raise AITaskError("empty_response", model=model, internal="OpenRouter returned an empty message.")
        usage = data.get("usage") or {}
        request_id = data.get("id") or response.headers.get("x-request-id") or ""
        logger.info(
            "openrouter_completion provider=openrouter model=%s http_status=%s latency_ms=%s "
            "prompt_tokens=%s completion_tokens=%s request_id=%s vision=%s success=true",
            model,
            response.status_code,
            latency_ms,
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
            request_id,
            bool(images),
        )
        # Return both content and usage metadata for telemetry
        return content, usage


def mock_completion(task: str, user: str) -> str:
    """Deterministic structured mock used when no OpenRouter key is present."""
    if task == "rfq_classification":
        return json.dumps(
            {
                "process_code": "injection_mold",
                "category": "injection_mold",
                "confidence": 0.86,
                "rationale": "RFQ language and fields match injection mold tooling.",
            }
        )
    if task == "spec_extraction":
        return json.dumps(heuristic_spec_from_text(user))
    if task == "missing_information":
        return json.dumps(
            {
                "missing_fields": ["part_number", "color", "hot_runner_brand", "tolerance"],
                "questions_for_buyer": [
                    "Confirm hot runner brand requirement.",
                    "Provide critical tolerances and GD&T if any.",
                ],
                "blocks_quoting": False,
            }
        )
    if task == "complexity_analysis":
        label = "medium"
        score = 3
        lower = user.lower()
        if "slide" in lower or "hot runner" in lower or "undercut" in lower:
            score = 4
            label = "high"
        if "class 101" in lower or "iatf" in lower:
            score = 5
            label = "very_high"
        return json.dumps(
            {
                "score": score,
                "label": label,
                "rationale": "Complexity derived from extracted specification language only.",
            }
        )
    if task == "cost_driver_identification":
        drivers = []
        lower = user.lower()
        if "hot runner" in lower or "hot_runner" in lower:
            drivers.append("Hot runner")
        if "slide" in lower:
            drivers.append("Slide action")
        if "p20" in lower:
            drivers.append("P20 steel")
        if "cavity" in lower:
            drivers.append("Cavity layout")
        return json.dumps(
            {
                "drivers": drivers or ["Insufficient specification to name cost drivers"],
                "notes": "Do not output a price. Drivers listed only when present in the spec.",
            }
        )
    if task == "drawing_interpretation":
        has_vision = "VISION_PAGES" in user or "[image:" in user.lower()
        return json.dumps(
            {
                "observations": (
                    ["Drawing image(s) were provided for visual interpretation."]
                    if has_vision
                    else ["No drawing images were provided; text notes only."]
                ),
                "extracted_dimensions": {},
                "unreadable_areas": ["Mock vision cannot read numeric callouts from pixels."],
                "confidence": 0.4 if has_vision else 0.2,
                "explicitly_found": [],
                "inferred": [],
                "unknown": ["cavity_count", "gdt", "surface_finish"] if not has_vision else ["fine GD&T callouts"],
            }
        )
    if task == "quote_normalization":
        return json.dumps(_mock_quote(user))
    if task == "quote_anomaly_detection":
        return json.dumps({"anomalies": [], "severity": "info"})
    if task == "recommendation_generation":
        return json.dumps(
            {
                "recommended_reason": "Best technical fit within the reference cost range.",
                "alternative_reason": "Lower price but weaker technical coverage or incomplete quote.",
                "risks": ["Confirm texture and hot runner inclusions"],
                "negotiation_opportunities": ["Ask lowest-price shop to include excluded operations"],
                "questions_for_buyer": ["Is branded hot runner mandatory?"],
                "next_action": "Proceed with recommended factory after confirming exclusions.",
            }
        )
    if task == "supplier_match_assistance":
        return json.dumps(
            {
                "required_capabilities": ["injection_mold"],
                "disqualifiers": [],
                "notes": "Capability list only — not a factory ranking.",
            }
        )
    return json.dumps({"notes": user[:200]})


def _mock_quote(user: str) -> dict[str, Any]:
    """Parse obvious amounts from quote text; leave unknown rather than inventing."""
    import re

    text = user or ""
    lower = text.lower()
    price = None
    match = re.search(
        r"(?:mold|mould|tooling)\D{0,20}(?:usd|us\$|\$|rmb|cny|¥)?\s*([0-9][0-9,]*(?:\.[0-9]+)?)",
        lower,
    )
    if not match:
        match = re.search(r"(?:usd|us\$|\$)\s*([0-9][0-9,]*(?:\.[0-9]+)?)", lower)
    if match:
        try:
            price = float(match.group(1).replace(",", ""))
        except ValueError:
            price = None
    lead = None
    lead_match = re.search(r"(\d+)\s*(?:days?|day)\b", lower)
    if lead_match:
        lead = int(lead_match.group(1))
    hot = None
    if "hot runner" in lower or "hot-runner" in lower:
        hot = "excluded" if "exclud" in lower else "included"
    excluded = []
    for token in ("hot runner", "texture", "electrode", "shipping", "t1"):
        if f"exclud" in lower and token in lower:
            excluded.append(token)
    return {
        "mold_price": price,
        "part_price": None,
        "material": None,
        "steel": None,
        "cavities": None,
        "hot_runner": hot,
        "included_operations": [],
        "excluded_operations": excluded,
        "surface_treatment": None,
        "texture": "excluded" if "texture" in lower and "exclud" in lower else None,
        "inspection": None,
        "packaging": None,
        "lead_time_days": lead,
        "payment_terms": None,
        "warranty": None,
        "tooling_life": None,
        "certifications": [],
        "assumptions": [],
        "exceptions": [],
    }
