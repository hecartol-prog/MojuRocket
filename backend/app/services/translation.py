from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException, status

from app.core.auth import CurrentUser
from app.db.client import table
from app.i18n.glossary import glossary_prompt_block
from app.i18n.locales import is_supported_locale, normalize_locale
from app.services.ai.ai_client import AIClient
from app.services.ai.model_registry import model_for

REVIEW_FLOW = ("drafted", "reviewed", "approved", "sent")


class TranslationService:
    """Controlled technical translation. Never overwrites original_text. Never auto-sends."""

    def __init__(self, client: AIClient | None = None):
        self.client = client or AIClient()

    def draft(
        self,
        *,
        user: CurrentUser,
        rfq_project_id: str,
        original_text: str,
        source_language: str,
        target_language: str,
        direction: str,
        context: str = "",
        service_case_id: str | None = None,
        supplier_id: str | None = None,
        translator_type: str = "model",
    ) -> dict[str, Any]:
        project = table("rfq_projects").select("id,company_id").eq("id", rfq_project_id).single().execute().data
        if not project:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found.")
        source = normalize_locale(source_language) if is_supported_locale(source_language) else source_language
        target = normalize_locale(target_language)
        translated = original_text
        model_name = None
        if source != target and original_text.strip():
            translated, model_name = self._translate(original_text, str(source), str(target), context)
        row = {
            "rfq_project_id": rfq_project_id,
            "service_case_id": service_case_id,
            "company_id": project["company_id"],
            "supplier_id": supplier_id,
            "direction": direction,
            "original_text": original_text,
            "translated_text": translated,
            "source_language": source,
            "target_language": target,
            "translator_type": translator_type if model_name != "passthrough" else "passthrough",
            "translator_model": model_name,
            "translation_version": 1,
            "review_status": "drafted",
            "metadata": {"context": context, "auto_send": False},
        }
        return table("communications").insert(row).execute().data[0]

    def advance_review(self, user: CurrentUser, communication_id: str, next_status: str) -> dict[str, Any]:
        if next_status not in REVIEW_FLOW:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid review status.")
        row = table("communications").select("*").eq("id", communication_id).single().execute().data
        if not row:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Communication not found.")
        if next_status == "sent":
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "Sending is an explicit operator action after approval.",
            )
        patch: dict[str, Any] = {"review_status": next_status}
        if next_status == "approved":
            patch["approved_by"] = user.id
            patch["approved_at"] = datetime.now(timezone.utc).isoformat()
        return table("communications").update(patch).eq("id", communication_id).execute().data[0]

    def mark_sent(self, user: CurrentUser, communication_id: str) -> dict[str, Any]:
        row = table("communications").select("*").eq("id", communication_id).single().execute().data
        if not row:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Communication not found.")
        if row.get("review_status") != "approved":
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Only approved communications may be sent.")
        return (
            table("communications")
            .update({"review_status": "sent", "sent_at": datetime.now(timezone.utc).isoformat()})
            .eq("id", communication_id)
            .execute()
            .data[0]
        )

    def _translate(self, text: str, source: str, target: str, context: str) -> tuple[str, str]:
        if not self.client.enabled:
            return text, "passthrough"
        choice = model_for("recommendation_generation")
        system = (
            "You translate technical manufacturing communication for MUJU Rocket. "
            "Return JSON {\"translated_text\": \"...\"} only. "
            "Do not change numbers, steel grades, tolerances, dimensions, Incoterms, currencies, "
            "company names, or part numbers. Never decide a supplier."
        )
        user_prompt = (
            f"{glossary_prompt_block(target)}\n"
            f"Source language: {source}\nTarget language: {target}\n"
            f"Context: {context or 'technical buyer-supplier communication'}\n\n"
            f"Original:\n{text}"
        )
        try:
            raw, _usage = self.client.complete_json(model=choice.primary, system=system, user=user_prompt)
            parsed = json.loads(raw)
            translated = parsed.get("translated_text") if isinstance(parsed, dict) else None
            if isinstance(translated, str) and translated.strip():
                return translated.strip(), choice.primary
        except Exception:  # noqa: BLE001
            return text, "passthrough"
        return text, "passthrough"


translation_service = TranslationService()
