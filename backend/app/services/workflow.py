from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, TypeVar

from fastapi import HTTPException, status

from app.core.auth import CurrentUser
from app.core.logging import logger
from app.db.client import insert_audit, table
from app.db.schema_compat import is_missing_relation, is_unknown_column
from app.engines.comparison import compare_quotes_by_scenario, compare_quotes_to_reference
# LEGACY: Kept as fallback only; production path uses intelligence_pipeline.match_suppliers_by_capability()
from app.engines.matching import score_supplier
from app.engines.normalization import merge_normalization, normalize_manual_payload, parse_quote_text
from app.engines.recommendation import build_multi_scenario_recommendation, build_recommendation
from app.engines.report import build_customer_report_pdf
from app.i18n.present import (
    locale_of,
    localize_analysis,
    localize_comparison,
    localize_cost,
    localize_matches,
    localize_quotes,
    localize_recommendation,
    presentation_language_instruction,
)
from app.models.quotation_scenarios import (
    ScenarioValidationError,
    TooManyScenariosError,
    common_requirements_lines,
    effective_specification,
    matching_specification,
    supplier_rfq_options_block,
    validate_scenario_drafts,
)
from app.services.ai.errors import AITaskError
from app.services.ai.heuristic import provenance_for_spec
from app.services.uploads import postgres_safe_json, postgres_safe_text
from app.services.analysis_diagnostics import (
    STAGE_ANALYSIS_PERSISTENCE,
    STAGE_COMPLEXITY_ANALYSIS,
    STAGE_COST_DRIVER_ANALYSIS,
    STAGE_DOCUMENT_LOAD,
    STAGE_DRAWING_ANALYSIS,
    STAGE_MISSING_INFORMATION,
    STAGE_PROJECT_LOAD,
    STAGE_RFQ_CLASSIFICATION,
    STAGE_SCENARIO_PERSISTENCE,
    STAGE_SPEC_EXTRACTION,
    STAGE_SPEC_PERSISTENCE,
    AnalysisStageError,
    build_failure_record,
    has_usable_analysis_input,
    log_stage,
    public_analysis_error,
    scenario_api_error,
)
from app.models.rfq_intake import (
    apply_buyer_provenance,
    compute_rfq_completeness,
    merge_buyer_over_extracted,
)
from app.models.specs import InjectionMoldSpecification, specification_from_payload
from app.processes import calculate_reference_cost
from app.services.ai.structured_output import DrawingInterpretation
from app.services.ai.task_router import PROMPT_VERSION, TaskResult, get_ai_provider, run_task
from app.services.documents.extract import ExtractedDocument, extract_text_from_bytes, ingest_file
from app.services.email import send_email
from app.services.payments.stripe_service import create_checkout_session

T = TypeVar("T")


def claim_analysis_attempt(project_id: str, expected_attempt: int) -> int:
    """CAS-claim an analysis attempt so concurrent POSTs cannot both enqueue."""
    from app.db.client import get_supabase
    try:
        result = get_supabase().rpc(
            "claim_analysis_attempt",
            {"p_project_id": project_id, "p_expected_attempt": expected_attempt},
        ).execute()
        if not result.data:
            raise HTTPException(status.HTTP_409_CONFLICT, "Analysis is already running.")
        row = result.data[0] if isinstance(result.data, list) else result.data
        if isinstance(row, str):
            row = json.loads(row)
        if not row.get("claimed"):
            raise HTTPException(status.HTTP_409_CONFLICT, "Analysis is already running.")
        return int(row["attempt"])
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"Cannot atomically start analysis: {str(exc)[:100]}",
        ) from exc


def _parallel(*fns: Callable[[], T]) -> tuple[T, ...]:
    if len(fns) == 1:
        return (fns[0](),)
    with ThreadPoolExecutor(max_workers=len(fns)) as pool:
        futures = [pool.submit(fn) for fn in fns]
        return tuple(future.result() for future in futures)


def get_project(project_id: str, user: CurrentUser) -> dict[str, Any]:
    result = table("rfq_projects").select("*").eq("id", project_id).single().execute()
    project = result.data
    if not project:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found.")
    if not user.is_staff:
        if not user.company_id or project["company_id"] != user.company_id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Cross-company access denied.")
    return project


def assert_legal_status_transition(current: str, new_status: str) -> None:
    if current == new_status:
        return
    from app.services.admin_ops import ALLOWED_TRANSITIONS

    allowed = ALLOWED_TRANSITIONS.get(current, frozenset())
    if new_status not in allowed:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Invalid transition {current} → {new_status}. Allowed: {sorted(allowed)}",
        )


def set_status(project_id: str, status_value: str, *, current: str | None = None) -> None:
    if current is None:
        row = table("rfq_projects").select("status").eq("id", project_id).limit(1).execute()
        current = ((row.data or [{}])[0].get("status") if row.data else None) or "draft"
    assert_legal_status_transition(current, status_value)
    table("rfq_projects").update({"status": status_value}).eq("id", project_id).execute()
    try:
        from app.services.service_cases import sync_case_status

        sync_case_status(project_id, status_value)
    except Exception:  # noqa: BLE001
        logger.warning("service_case_sync_skipped project=%s", project_id)


def latest(table_name: str, project_id: str) -> dict[str, Any] | None:
    result = (
        table(table_name)
        .select("*")
        .eq("rfq_project_id", project_id)
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


def list_active_scenarios(project_id: str) -> list[dict[str, Any]]:
    try:
        rows = (
            table("quotation_scenarios")
            .select("*")
            .eq("rfq_project_id", project_id)
            .eq("status", "active")
            .order("sort_order")
            .execute()
            .data
            or []
        )
    except Exception as exc:  # noqa: BLE001
        if is_missing_relation(exc, "quotation_scenarios"):
            logger.warning("quotation_scenarios table missing; skipping scenario load")
            return []
        raise
    return rows


def latest_costs_by_scenario(project_id: str) -> dict[str | None, dict[str, Any]]:
    rows = (
        table("cost_benchmarks")
        .select("*")
        .eq("rfq_project_id", project_id)
        .order("created_at", desc=True)
        .execute()
        .data
        or []
    )
    latest_map: dict[str | None, dict[str, Any]] = {}
    for row in rows:
        key = row.get("quotation_scenario_id")
        if key not in latest_map:
            latest_map[key] = row
    return latest_map


def replace_quotation_scenarios(
    project_id: str,
    company_id: str,
    drafts: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    if drafts is None:
        return list_active_scenarios(project_id)
    try:
        prepared = validate_scenario_drafts(drafts) if drafts else []
    except (TooManyScenariosError, ScenarioValidationError):
        raise
    try:
        table("quotation_scenarios").update({"status": "withdrawn"}).eq("rfq_project_id", project_id).eq(
            "status", "active"
        ).execute()
    except Exception as exc:  # noqa: BLE001
        if is_missing_relation(exc, "quotation_scenarios"):
            logger.warning("quotation_scenarios table missing; continuing without scenario rows")
            return []
        raise
    saved: list[dict[str, Any]] = []
    for row in prepared:
        inserted = (
            table("quotation_scenarios")
            .insert(
                {
                    "rfq_project_id": project_id,
                    "company_id": company_id,
                    "scenario_code": row["scenario_code"],
                    "name": row["name"],
                    "description": row.get("description"),
                    "overrides": row["overrides"],
                    "overrides_hash": row["overrides_hash"],
                    "status": "active",
                    "sort_order": row["sort_order"],
                }
            )
            .execute()
            .data[0]
        )
        saved.append(inserted)
    return saved


def save_project_scenarios(user: CurrentUser, project_id: str, drafts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    project = get_project(project_id, user)
    if project.get("status") in {
        "specs_approved",
        "cost_ready",
        "matching",
        "discovery_unlocked",
        "rfq_dispatched",
        "quotes_received",
        "normalized",
        "recommended",
        "completed",
        "cancelled",
    }:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Quotation options can be edited before specification approval.")
    try:
        return replace_quotation_scenarios(project_id, project["company_id"], drafts)
    except (TooManyScenariosError, ScenarioValidationError) as exc:
        raise scenario_api_error(exc, user.preferred_language) from exc


def bootstrap_user(user_id: str, email: str, full_name: str, company_name: str) -> dict[str, Any]:
    existing = table("users").select("*").eq("id", user_id).execute()
    profile = existing.data[0] if existing.data else None
    if profile and profile.get("company_id"):
        company = table("companies").select("*").eq("id", profile["company_id"]).single().execute().data
        return {"user": profile, "company": company}

    company = table("companies").insert({"name": company_name}).execute().data[0]
    if profile:
        table("users").update(
            {"company_id": company["id"], "full_name": full_name, "email": email}
        ).eq("id", user_id).execute()
    else:
        table("users").insert(
            {
                "id": user_id,
                "email": email,
                "full_name": full_name,
                "role": "buyer",
                "company_id": company["id"],
            }
        ).execute()
    profile = table("users").select("*").eq("id", user_id).single().execute().data
    try:
        from app.core.config import get_settings
        from app.db.client import get_supabase

        if get_settings().supabase_service_role_key:
            get_supabase().auth.admin.update_user_by_id(
                user_id,
                {
                    "app_metadata": {
                        "role": profile["role"],
                        "company_id": company["id"],
                    }
                },
            )
    except Exception:  # noqa: BLE001
        pass
    insert_audit(
        actor_id=user_id,
        company_id=company["id"],
        action="bootstrap",
        entity_type="company",
        entity_id=company["id"],
    )
    return {"user": profile, "company": company}


def create_project(user: CurrentUser, title: str, process_code: str = "injection_mold") -> dict[str, Any]:
    company_id = user.require_company()
    if process_code != "injection_mold":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "V1 supports injection_mold only.")
    row = (
        table("rfq_projects")
        .insert(
            {
                "company_id": company_id,
                "created_by": user.id,
                "title": title,
                "process_code": process_code,
                "status": "draft",
            }
        )
        .execute()
        .data[0]
    )
    insert_audit(actor_id=user.id, company_id=company_id, action="create_project", entity_type="rfq_project", entity_id=row["id"])
    try:
        from app.services.service_cases import ensure_service_case

        ensure_service_case(user, row, "cost_intelligence")
    except Exception:  # noqa: BLE001
        logger.warning("service_case_create_skipped project=%s", row["id"])
    return row


EDITABLE_PROJECT_STATUSES = frozenset({"draft", "uploaded", "analysis_failed"})


def update_project(user: CurrentUser, project_id: str, title: str | None = None) -> dict[str, Any]:
    project = get_project(project_id, user)
    if project.get("status") not in EDITABLE_PROJECT_STATUSES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Project can no longer be edited.")
    patch: dict[str, Any] = {}
    if title is not None:
        cleaned = title.strip()
        if len(cleaned) < 3:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Project title is required.")
        patch["title"] = cleaned
    if not patch:
        return project
    table("rfq_projects").update(patch).eq("id", project_id).execute()
    insert_audit(
        actor_id=user.id,
        company_id=project["company_id"],
        action="update_project",
        entity_type="rfq_project",
        entity_id=project_id,
        metadata={"fields": sorted(patch)},
    )
    return {**project, **patch}


def add_file(
    user: CurrentUser,
    project_id: str,
    filename: str,
    data: bytes,
    mime_type: str | None,
    storage_path: str,
    extracted: ExtractedDocument | None = None,
) -> dict[str, Any]:
    project = get_project(project_id, user)
    extracted = extracted or ingest_file(filename, data, mime_type)
    metadata = postgres_safe_json(dict(extracted.metadata or {}))
    if not isinstance(metadata, dict):
        metadata = {}
    metadata.setdefault("original_file_name", filename)
    payload = {
        "rfq_project_id": project_id,
        "company_id": project["company_id"],
        "storage_path": storage_path,
        "file_name": filename,
        "original_file_name": filename,
        "original_language": postgres_safe_text((extracted.metadata or {}).get("detected_language")),
        "source_preserved": True,
        "mime_type": mime_type,
        "file_size": len(data),
        "uploaded_by": user.id,
        "extracted_text": postgres_safe_text(extracted.text),
        "extraction_metadata": metadata,
        "extraction_status": extracted.status,
        "cad_status": extracted.cad_status,
    }
    row = _insert_rfq_file(payload)
    set_status(project_id, "uploaded")
    logger.info(
        "analysis_stage_ok project_id=%s stage=document_extraction file=%s extraction_status=%s cad_status=%s success=%s",
        project_id,
        filename,
        extracted.status,
        extracted.cad_status,
        extracted.status in {"ok", "cad_pending", "unsupported"},
    )
    return row


_RFQ_FILE_OPTIONAL_COLUMNS = ("original_file_name", "original_language", "source_preserved")


def _insert_rfq_file(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return table("rfq_files").insert(payload).execute().data[0]
    except Exception as exc:  # noqa: BLE001
        if not is_unknown_column(exc, _RFQ_FILE_OPTIONAL_COLUMNS):
            raise
        logger.warning(
            "rfq_files localization columns missing (%s); inserting core attachment columns only",
            _RFQ_FILE_OPTIONAL_COLUMNS,
        )
        core = {key: value for key, value in payload.items() if key not in _RFQ_FILE_OPTIONAL_COLUMNS}
        return table("rfq_files").insert(core).execute().data[0]


def persist_analysis_intake(
    project_id: str,
    *,
    notes: str,
    buyer_spec: dict[str, Any] | None,
    buyer_confirmed: bool,
    locale: str | None,
    attempt: int,
) -> None:
    table("rfq_projects").update(
        {
            "analysis_intake": {
                "notes": notes,
                "buyer_spec": buyer_spec,
                "buyer_confirmed": buyer_confirmed,
                "locale": locale,
            },
            "analysis_attempt": attempt,
        }
    ).eq("id", project_id).execute()


def record_analysis_failure(
    user: CurrentUser,
    project_id: str,
    exc: BaseException,
    locale: str | None,
) -> None:
    project = None
    try:
        project = get_project(project_id, user)
    except Exception:  # noqa: BLE001
        logger.exception("analyze_failed_project_lookup project=%s", project_id)
    attempt = int((project or {}).get("analysis_attempt") or 1)
    record = build_failure_record(
        exc,
        locale=locale,
        attempt=attempt,
        model=getattr(getattr(exc, "cause", None), "model", None) or getattr(exc, "model", None),
    )
    logger.exception(
        "analyze_failed project_id=%s company_id=%s user_id=%s stage=%s code=%s attempt=%s error=%s",
        project_id,
        (project or {}).get("company_id"),
        user.id,
        record.get("stage"),
        record.get("code"),
        attempt,
        record.get("message_internal"),
    )
    try:
        table("rfq_projects").update(
            {
                "status": "analysis_failed",
                "needs_human_review": True,
                "analysis_error": record,
            }
        ).eq("id", project_id).execute()
        try:
            from app.services.service_cases import sync_case_status

            sync_case_status(project_id, "analysis_failed")
        except Exception:  # noqa: BLE001
            logger.warning("service_case_sync_skipped project=%s", project_id)
        insert_audit(
            actor_id=user.id,
            company_id=(project or {}).get("company_id"),
            action="analyze_failed",
            entity_type="rfq_project",
            entity_id=project_id,
            metadata={
                "code": record.get("code"),
                "stage": record.get("stage"),
                "attempt": attempt,
                "model": record.get("model"),
                "file_name": record.get("file_name"),
                "message_internal": record.get("message_internal"),
            },
        )
    except Exception:  # noqa: BLE001
        logger.exception("failed to persist analysis_failed status project=%s", project_id)


def _skipped_drawing_result() -> TaskResult:
    data = DrawingInterpretation(
        observations=["No drawing images were provided; text notes only."],
        extracted_dimensions={},
        unreadable_areas=[],
        confidence=0.2,
        explicitly_found=[],
        inferred=[],
        unknown=[],
    )
    return TaskResult("drawing_interpretation", data, "skipped", False, False, PROMPT_VERSION)


def _run_ai_task(stage: str, task: str, payload: str, *, project_id: str, company_id: str, user_id: str, images=None):
    with log_stage(project_id, stage, company_id=company_id, user_id=user_id):
        started = time.monotonic()
        result = run_task(task, payload, images=images)
        logger.info(
            "analysis_ai_task project_id=%s stage=%s task=%s provider=%s model=%s used_mock=%s latency_ms=%s success=true",
            project_id,
            stage,
            task,
            "mock" if result.used_mock else "openrouter",
            result.model,
            result.used_mock,
            int((time.monotonic() - started) * 1000),
        )
        return result


def analyze_project(
    user: CurrentUser,
    project_id: str,
    extra_text: str = "",
    locale: str | None = None,
    buyer_spec: dict[str, Any] | None = None,
    buyer_confirmed: bool = False,
    scenarios: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    locale_code = locale_of(locale, user.preferred_language)
    presentation = presentation_language_instruction(locale_code)
    with log_stage(project_id, STAGE_PROJECT_LOAD, user_id=user.id):
        project = get_project(project_id, user)
    company_id = project["company_id"]
    set_status(project_id, "extracting")
    with log_stage(project_id, STAGE_DOCUMENT_LOAD, company_id=company_id, user_id=user.id):
        files = table("rfq_files").select("*").eq("rfq_project_id", project_id).execute().data or []
    chunks: list[str] = []
    if extra_text.strip():
        chunks.append("## BUYER NOTES\n" + extra_text.strip())
    validated_buyer: InjectionMoldSpecification | None = None
    if buyer_spec:
        validated_buyer = InjectionMoldSpecification.model_validate(buyer_spec)
        buyer_payload = validated_buyer.model_dump(exclude_none=True)
        if buyer_payload:
            chunks.append(
                "## BUYER-ENTERED STRUCTURED RFQ (authoritative; do not overwrite with guesses)\n"
                + json.dumps(buyer_payload, default=str)
            )
            existing_spec = table("rfq_specifications").select("id,status").eq("rfq_project_id", project_id).execute().data
            if not existing_spec:
                table("rfq_specifications").insert(
                    {
                        "rfq_project_id": project_id,
                        "company_id": company_id,
                        "process_code": project["process_code"],
                        "spec": validated_buyer.model_dump(),
                        "status": "draft",
                    }
                ).execute()
    vision_images: list[tuple[str, bytes]] = []
    document_ids: list[str] = []
    for file_row in files:
        document_ids.append(file_row["id"])
        text = (file_row.get("extracted_text") or "").strip()
        meta = file_row.get("extraction_metadata") or {}
        kind = meta.get("file_kind") or "file"
        name = file_row.get("file_name") or "file"
        cad = file_row.get("cad_status")
        status = file_row.get("extraction_status") or "ok"
        if not text:
            with log_stage(
                project_id,
                STAGE_DOCUMENT_LOAD,
                company_id=company_id,
                user_id=user.id,
            ):
                text = _reextract_from_storage(file_row)
        header = f"## FILE {name} ({kind})"
        if cad:
            header += f"\nCAD analysis: {cad} — geometry was not invented."
        if status in {"failed", "unsupported"}:
            header += f"\nExtraction status: {status}."
        body = text if text else "(no extractable text in this file)"
        chunks.append(f"{header}\n{body}")
        vision_images.extend(_load_drawing_images(file_row))

    if not has_usable_analysis_input(files, extra_text, buyer_spec):
        raise AnalysisStageError(
            STAGE_DOCUMENT_LOAD,
            RuntimeError("insufficient_input"),
        )

    rfq_text = "\n\n".join(chunks) or f"Project title: {project['title']}\nNo document content was extracted."
    provider = get_ai_provider()
    drawing_prompt = (
        "Extracted page text and buyer notes follow. Interpret drawings without inventing dimensions.\n\n"
        + rfq_text[:12000]
    )

    def _classify():
        return _run_ai_task(
            STAGE_RFQ_CLASSIFICATION,
            "rfq_classification",
            rfq_text,
            project_id=project_id,
            company_id=company_id,
            user_id=user.id,
        )

    def _drawing():
        try:
            return _run_ai_task(
                STAGE_DRAWING_ANALYSIS,
                "drawing_interpretation",
                drawing_prompt,
                project_id=project_id,
                company_id=company_id,
                user_id=user.id,
                images=vision_images or None,
            )
        except AITaskError:
            if vision_images:
                raise
            logger.info(
                "analysis_stage_ok project_id=%s stage=%s success=true skipped=no_images",
                project_id,
                STAGE_DRAWING_ANALYSIS,
            )
            return _skipped_drawing_result()

    classification, drawing = _parallel(_classify, _drawing)
    extraction_input = (
        rfq_text
        + "\n\n## DRAWING INTERPRETATION\n"
        + drawing.data.model_dump_json()
        + "\nUse EXPLICITLY FOUND facts only. UNKNOWN fields must stay null."
    )
    extraction = _run_ai_task(
        STAGE_SPEC_EXTRACTION,
        "spec_extraction",
        extraction_input,
        project_id=project_id,
        company_id=company_id,
        user_id=user.id,
    )
    spec_dict = extraction.data.model_dump()
    field_provenance = provenance_for_spec(spec_dict, rfq_text, drawing.data.model_dump())
    field_conflicts: list[dict[str, Any]] = []
    if validated_buyer is not None:
        spec_dict, field_conflicts = merge_buyer_over_extracted(spec_dict, validated_buyer)
        field_provenance = apply_buyer_provenance(field_provenance, validated_buyer)
        if buyer_confirmed:
            spec_dict["buyer_confirmed_review"] = True
    spec = specification_from_payload(spec_dict)
    completeness = compute_rfq_completeness(spec)
    spec_json = spec.model_dump_json()
    missing, complexity, drivers = _parallel(
        lambda: _run_ai_task(
            STAGE_MISSING_INFORMATION,
            "missing_information",
            rfq_text + "\n" + spec_json + "\n" + presentation,
            project_id=project_id,
            company_id=company_id,
            user_id=user.id,
        ),
        lambda: _run_ai_task(
            STAGE_COMPLEXITY_ANALYSIS,
            "complexity_analysis",
            spec_json + "\n" + presentation,
            project_id=project_id,
            company_id=company_id,
            user_id=user.id,
        ),
        lambda: _run_ai_task(
            STAGE_COST_DRIVER_ANALYSIS,
            "cost_driver_identification",
            spec_json + "\n" + presentation,
            project_id=project_id,
            company_id=company_id,
            user_id=user.id,
        ),
    )

    spec_row = {
        "rfq_project_id": project_id,
        "company_id": project["company_id"],
        "process_code": project["process_code"],
        "spec": spec.model_dump(),
        "extraction_confidence": getattr(extraction.data, "confidence", None) or (0.55 if extraction.used_mock else 0.8),
        "status": "pending_review",
        "field_provenance": field_provenance,
        "ai_model": extraction.model,
        "prompt_version": extraction.prompt_version,
        "input_document_ids": document_ids,
    }
    with log_stage(project_id, STAGE_SPEC_PERSISTENCE, company_id=company_id, user_id=user.id, model=extraction.model):
        existing = table("rfq_specifications").select("id,spec_version").eq("rfq_project_id", project_id).execute().data
        if existing:
            table("rfq_specifications").update(
                {
                    "spec": spec.model_dump(),
                    "status": "pending_review",
                    "extraction_confidence": spec_row["extraction_confidence"],
                    "field_provenance": field_provenance,
                    "ai_model": extraction.model,
                    "prompt_version": extraction.prompt_version,
                    "input_document_ids": document_ids,
                    "spec_version": int(existing[0].get("spec_version") or 1) + 1,
                }
            ).eq("rfq_project_id", project_id).execute()
        else:
            table("rfq_specifications").insert(spec_row).execute()

    review = any(
        [
            classification.needs_human_review,
            extraction.needs_human_review,
            missing.needs_human_review,
            extraction.used_mock,
            bool(spec.missing_critical_fields()),
        ]
    )
    with log_stage(project_id, STAGE_ANALYSIS_PERSISTENCE, company_id=company_id, user_id=user.id, model=extraction.model):
        analysis = (
            table("rfq_analysis")
            .insert(
                {
                    "rfq_project_id": project_id,
                    "company_id": project["company_id"],
                    "classification": classification.data.model_dump(),
                    "missing_information": missing.data.model_dump(),
                    "complexity": complexity.data.model_dump(),
                    "cost_drivers": drivers.data.model_dump(),
                    "red_flags": [],
                    "procurement_guidance": {
                        "drawing": drawing.data.model_dump(),
                        "field_conflicts": field_conflicts,
                        "completeness": completeness,
                        "buyer_confirmed_review": buyer_confirmed,
                    },
                    "confidence": spec_row["extraction_confidence"],
                    "needs_human_review": review,
                    "ai_model": extraction.model,
                    "prompt_version": PROMPT_VERSION,
                    "input_document_ids": document_ids,
                    "used_mock": extraction.used_mock,
                }
            )
            .execute()
            .data[0]
        )
    table("rfq_projects").update(
        {
            "status": "pending_review",
            "needs_human_review": review,
            "analysis_error": None,
        }
    ).eq("id", project_id).execute()
    try:
        from app.services.service_cases import sync_case_status

        sync_case_status(project_id, "pending_review")
    except Exception:  # noqa: BLE001
        logger.warning("service_case_sync_skipped project=%s", project_id)
    insert_audit(
        actor_id=user.id,
        company_id=project["company_id"],
        action="analyze",
        entity_type="rfq_project",
        entity_id=project_id,
        metadata={
            "model": extraction.model,
            "provider": "mock" if extraction.used_mock else "openrouter",
            "mock": extraction.used_mock,
            "documents": document_ids,
            "vision_pages": len(vision_images),
            "prompt_version": PROMPT_VERSION,
            "attempt": project.get("analysis_attempt"),
        },
    )
    with log_stage(project_id, STAGE_SCENARIO_PERSISTENCE, company_id=company_id, user_id=user.id):
        saved_scenarios = replace_quotation_scenarios(project_id, project["company_id"], scenarios)

    # ── Intelligence Pipeline: Classify RFQ into taxonomy ─────────────
    classification_result = None
    try:
        from app.services.intelligence_pipeline import classify_rfq
        classification_result = classify_rfq(
            rfq_project_id=project_id,
            spec=spec.model_dump(),
            extracted_text=rfq_text[:2000],
        )
        logger.info(
            "intelligence_classification project=%s category=%s family=%s confidence=%s method=%s",
            project_id,
            classification_result.get("application_category_id"),
            classification_result.get("product_family_id"),
            classification_result.get("confidence"),
            classification_result.get("method"),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("intelligence_classification_failed project=%s error=%s", project_id, exc)

    return {
        "specification": spec.model_dump(),
        "analysis": analysis,
        "needs_human_review": review,
        "used_mock": extraction.used_mock,
        "field_provenance": field_provenance,
        "field_conflicts": field_conflicts,
        "completeness": completeness,
        "quotation_scenarios": saved_scenarios,
        "classification": classification_result,
    }


def analyze_project_safe(
    user: CurrentUser,
    project_id: str,
    extra_text: str = "",
    locale: str | None = None,
    buyer_spec: dict[str, Any] | None = None,
    buyer_confirmed: bool = False,
    scenarios: list[dict[str, Any]] | None = None,
) -> None:
    try:
        analyze_project(
            user,
            project_id,
            extra_text,
            locale=locale,
            buyer_spec=buyer_spec,
            buyer_confirmed=buyer_confirmed,
            scenarios=scenarios,
        )
    except Exception as exc:  # noqa: BLE001
        record_analysis_failure(user, project_id, exc, locale)


def _reextract_from_storage(file_row: dict[str, Any]) -> str:
    path = file_row.get("storage_path") or ""
    if not path or path.startswith("local/"):
        return ""
    try:
        from app.db.client import get_supabase

        data = get_supabase().storage.from_("rfq-files").download(path)
        extracted = ingest_file(file_row.get("file_name") or "file", data, file_row.get("mime_type"))
        table("rfq_files").update(
            {
                "extracted_text": extracted.text,
                "extraction_metadata": extracted.metadata,
                "extraction_status": extracted.status,
                "cad_status": extracted.cad_status,
            }
        ).eq("id", file_row["id"]).execute()
        return extracted.text
    except Exception:  # noqa: BLE001
        return ""


def _load_drawing_images(file_row: dict[str, Any]) -> list[tuple[str, bytes]]:
    meta = file_row.get("extraction_metadata") or {}
    paths = meta.get("drawing_storage_paths") or []
    images: list[tuple[str, bytes]] = []
    if not paths:
        return images
    try:
        from app.db.client import get_supabase

        storage = get_supabase().storage.from_("rfq-files")
        for path in paths[:4]:
            try:
                images.append((path.split("/")[-1], storage.download(path)))
            except Exception:  # noqa: BLE001
                continue
    except Exception:  # noqa: BLE001
        return images
    return images


def correct_specification(user: CurrentUser, project_id: str, spec_patch: dict[str, Any]) -> dict[str, Any]:
    from pydantic import ValidationError

    from app.core.errors import APIError

    project = get_project(project_id, user)
    current = table("rfq_specifications").select("*").eq("rfq_project_id", project_id).single().execute().data
    old_spec = current["spec"] if isinstance(current.get("spec"), dict) else {}
    merged = {**old_spec, **(spec_patch or {})}
    try:
        validated = specification_from_payload(merged)
    except ValidationError as exc:
        raise APIError(
            400,
            "validation_error",
            "The specification could not be saved. Check the fields and try again.",
            {"errors": exc.errors()[:8]},
        ) from exc
    for key, new_val in spec_patch.items():
        if old_spec.get(key) != new_val:
            table("human_corrections").insert(
                {
                    "rfq_project_id": project_id,
                    "company_id": project["company_id"],
                    "field_path": key,
                    "ai_value": old_spec.get(key),
                    "human_value": new_val,
                    "corrected_by": user.id,
                }
            ).execute()
    table("rfq_specifications").update({"spec": validated.model_dump()}).eq("rfq_project_id", project_id).execute()
    return validated.model_dump()


def approve_specification(user: CurrentUser, project_id: str) -> dict[str, Any]:
    project = get_project(project_id, user)
    current = table("rfq_specifications").select("spec").eq("rfq_project_id", project_id).single().execute().data
    confirmed_spec = dict((current or {}).get("spec") or {})
    confirmed_spec["buyer_confirmed_review"] = True
    table("rfq_specifications").update({
        "status": "approved",
        "approved_by": user.id,
        "spec": confirmed_spec,
    }).eq(
        "rfq_project_id", project_id
    ).execute()
    set_status(project_id, "specs_approved")
    insert_audit(
        actor_id=user.id,
        company_id=project["company_id"],
        action="approve_spec",
        entity_type="rfq_specification",
        entity_id=project_id,
    )
    return {"status": "approved"}


def _insert_cost_benchmark(
    *,
    project: dict[str, Any],
    spec_row: dict[str, Any],
    benchmark: Any,
    analysis: dict[str, Any] | None,
    scenario_id: str | None,
) -> dict[str, Any]:
    return (
        table("cost_benchmarks")
        .insert(
            {
                "rfq_project_id": project["id"],
                "company_id": project["company_id"],
                "estimate_type": benchmark.estimate_type,
                "currency": benchmark.currency,
                "low_amount": benchmark.low_amount,
                "target_amount": benchmark.target_amount,
                "high_amount": benchmark.high_amount,
                "confidence": benchmark.confidence,
                "complexity": benchmark.complexity,
                "cost_drivers": benchmark.cost_drivers,
                "assumptions": benchmark.assumptions,
                "missing_information": benchmark.missing_information,
                "red_flags": benchmark.red_flags,
                "engine_version": benchmark.engine_version,
                "specification_id": spec_row.get("id"),
                "quotation_scenario_id": scenario_id,
                "input_parameters": benchmark.input_parameters,
                "calculation_factors": benchmark.calculation_factors,
                "interpretation_model": (analysis or {}).get("ai_model"),
            }
        )
        .execute()
        .data[0]
    )


def compute_cost(user: CurrentUser, project_id: str, locale: str | None = None) -> dict[str, Any]:
    project = get_project(project_id, user)
    spec_row = table("rfq_specifications").select("*").eq("rfq_project_id", project_id).single().execute().data
    analysis = latest("rfq_analysis", project_id)
    spec = specification_from_payload(spec_row["spec"])
    # Free-form AI complexity may explain the estimate, but it may only alter
    # the payable cost basis after the buyer confirms the reviewed spec.
    costing_analysis = analysis
    if analysis and not spec.buyer_confirmed_review:
        costing_analysis = {**analysis, "complexity": None}
    completeness = compute_rfq_completeness(spec)
    if completeness["recommend_before_cost"]:
        existing_missing = (analysis or {}).get("missing_information") or {}
        if isinstance(existing_missing, dict):
            analysis_missing = existing_missing.get("missing_fields") or []
        elif isinstance(existing_missing, list):
            analysis_missing = existing_missing
        else:
            analysis_missing = []
        missing = list(dict.fromkeys([
            *completeness["missing_high_impact"],
            *[str(item) for item in analysis_missing],
        ]))
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "code": "cost_input_incomplete",
                "message": "Reference cost requires additional RFQ information; no price was generated.",
                "missing_information": missing,
            },
        )
    locale_code = locale_of(locale, user.preferred_language)
    scenarios = list_active_scenarios(project_id)

    # ── Intelligence Pipeline: augment cost with historical benchmarks ──
    def _augment_with_intelligence(benchmark_obj, cost_row: dict) -> dict:
        """Augment cost result with historical intelligence (non-destructive)."""
        try:
            from app.services.intelligence_pipeline import augment_reference_cost
            intel = augment_reference_cost(
                benchmark=benchmark_obj,
                rfq_project_id=project_id,
                spec=spec_row["spec"],
                analysis=analysis,
            )
            if intel.get("historical_intelligence"):
                cost_row["historical_intelligence"] = intel["historical_intelligence"]
                cost_row["benchmark_available"] = intel.get("benchmark_available", False)
                cost_row["cost_intelligence_version"] = intel.get("cost_intelligence_version")
            logger.info(
                "cost_intelligence project=%s benchmark_available=%s",
                project_id, intel.get("benchmark_available"),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("cost_intelligence_failed project=%s error=%s", project_id, exc)
        return cost_row

    if not scenarios:
        benchmark = calculate_reference_cost(project["process_code"], spec, costing_analysis)
        row = _insert_cost_benchmark(
            project=project, spec_row=spec_row, benchmark=benchmark, analysis=costing_analysis, scenario_id=None
        )
        row = _augment_with_intelligence(benchmark, row)
        set_status(project_id, "cost_ready")
        localized = localize_cost(row, locale_code) or row
        # Preserve historical intelligence in localized output
        if "historical_intelligence" in row:
            localized["historical_intelligence"] = row["historical_intelligence"]
        if "benchmark_available" in row:
            localized["benchmark_available"] = row["benchmark_available"]
        return {"cost": localized, "costs": [localized], "quotation_scenarios": []}

    rows = []
    for scenario in scenarios:
        effective = effective_specification(spec, scenario.get("overrides") or {})
        benchmark = calculate_reference_cost(project["process_code"], effective, costing_analysis)
        row = _insert_cost_benchmark(
            project=project,
            spec_row=spec_row,
            benchmark=benchmark,
            analysis=costing_analysis,
            scenario_id=scenario["id"],
        )
        row = _augment_with_intelligence(benchmark, row)
        row["scenario_code"] = scenario.get("scenario_code")
        row["scenario_name"] = scenario.get("name")
        rows.append(row)
    set_status(project_id, "cost_ready")
    localized_rows = []
    for row in rows:
        item = localize_cost(row, locale_code) or row
        item["scenario_code"] = row.get("scenario_code")
        item["scenario_name"] = row.get("scenario_name")
        item["quotation_scenario_id"] = row.get("quotation_scenario_id")
        # Preserve historical intelligence in localized output
        if "historical_intelligence" in row:
            item["historical_intelligence"] = row["historical_intelligence"]
        if "benchmark_available" in row:
            item["benchmark_available"] = row["benchmark_available"]
        localized_rows.append(item)
    return {"cost": None, "costs": localized_rows, "quotation_scenarios": scenarios}


def _send_admin_rfq_notification(
    user: CurrentUser,
    project: dict[str, Any],
    spec_row: dict[str, Any],
    matches: list[dict[str, Any]],
) -> None:
    """Send an email to the admin when a buyer submits an RFQ for market checking."""
    from app.core.config import get_settings
    from app.services.email import send_email, render_email

    settings = get_settings()
    admin_email = settings.admin_notification_email
    if not admin_email:
        return

    # Fetch latest cost benchmark for this project
    cost_row = (
        table("cost_benchmarks")
        .select("*")
        .eq("rfq_project_id", project["id"])
        .is_("quotation_scenario_id", "null")
        .order("created_at", desc=True)
        .limit(1)
        .execute()
        .data
    )
    cost = cost_row[0] if cost_row else {}

    # Fetch buyer info
    buyer_row = table("users").select("email,full_name").eq("id", project["created_by"]).limit(1).execute().data
    buyer = buyer_row[0] if buyer_row else {}

    # Fetch company info
    company_row = table("companies").select("name").eq("id", project["company_id"]).limit(1).execute().data
    company = company_row[0] if company_row else {}

    # Format created_at
    created = project.get("created_at", "")
    if created and created.endswith("+00:00"):
        created = created[:-6]
    elif created and "+" in created:
        created = created[: created.rindex("+")]

    subject, body = render_email(
        "admin_rfq_notification",
        "en",
        title=project.get("title", "Untitled"),
        project_id=project["id"],
        buyer_name=buyer.get("full_name", user.email),
        buyer_email=buyer.get("email", user.email),
        company_name=company.get("name", "N/A"),
        process=project.get("process_code", "injection_mold"),
        currency=cost.get("currency", "USD"),
        target_amount=f"{cost.get('target_amount', 0):,.0f}" if cost.get("target_amount") else "N/A",
        low_amount=f"{cost.get('low_amount', 0):,.0f}" if cost.get("low_amount") else "N/A",
        high_amount=f"{cost.get('high_amount', 0):,.0f}" if cost.get("high_amount") else "N/A",
        confidence=f"{cost.get('confidence', 0):.1f}" if cost.get("confidence") else "N/A",
        status=project.get("status", "unknown"),
        created_at=created,
        match_count=len(matches),
    )

    send_email(to=admin_email, subject=subject, body=body)
    logger.info(
        "admin_rfq_notification_sent project=%s to=%s matches=%d",
        project["id"],
        admin_email,
        len(matches),
    )


def match_suppliers(user: CurrentUser, project_id: str, locale: str | None = None) -> list[dict[str, Any]]:
    project = get_project(project_id, user)
    spec_row = table("rfq_specifications").select("*").eq("rfq_project_id", project_id).single().execute().data

    # ── Intelligence Pipeline: Capability-based matching (primary) ────
    # Try capability_matching first; fall back to legacy if no structured data
    intel_result = None
    used_capability_engine = False
    try:
        from app.services.intelligence_pipeline import run_supplier_matching
        intel_result = run_supplier_matching(
            rfq_project_id=project_id,
            spec=spec_row["spec"],
            user_company_id=project["company_id"],
        )
        used_capability_engine = intel_result.get("used_capability_engine", False)
        logger.info(
            "intelligence_matching project=%s capability=%s matches=%d version=%s",
            project_id, used_capability_engine,
            len(intel_result.get("matches", [])),
            intel_result.get("matching_version", "unknown"),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("intelligence_matching_failed project=%s error=%s", project_id, exc)

    if intel_result is None:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Supplier matching did not return a result.")
    payloads: list[dict[str, Any]] = []
    for match in intel_result.get("matches", []):
        payloads.append(
            {
                "rfq_project_id": project_id,
                "company_id": project["company_id"],
                "supplier_id": match["supplier_id"],
                "scores": match.get("scores", {}),
                "total_score": match.get("total_score", 0),
                "match_reasons": match.get("match_reasons") or [],
                "unknowns": match.get("unknowns") or [],
                "matching_version": match.get("matching_version") or intel_result.get("matching_version"),
                "evidence_tier": match.get("evidence_tier") or "claimed_only",
                "capability_evidence": match.get("capability_evidence") or {},
                "data_provenance_assessment": match.get("data_provenance"),
            }
        )
    _replace_supplier_matches(project_id, payloads)
    rows = []
    stored = table("supplier_matches").select("*").eq("rfq_project_id", project_id).execute().data or []
    # Load all supplier records for match serialization (needed regardless of matching engine)
    all_suppliers = table("suppliers").select("*").execute().data or []
    suppliers_by_id = {s["id"]: s for s in all_suppliers}
    for row in stored:
        supplier = suppliers_by_id.get(row["supplier_id"], {})
        rows.append(_serialize_match(row, supplier, revealed=row.get("identity_revealed")))
    rows.sort(key=lambda r: r["total_score"], reverse=True)
    set_status(project_id, "matching")

    # --- Send admin notification email ---
    try:
        _send_admin_rfq_notification(user, project, spec_row, rows)
    except Exception:  # noqa: BLE001
        logger.warning("admin_rfq_notification_failed project=%s", project_id, exc_info=True)

    return localize_matches(rows, locale_of(locale, user.preferred_language))


def _replace_supplier_matches(project_id: str, payloads: list[dict[str, Any]]) -> None:
    """Replace matches without delete-first. Fail closed if nothing can be written."""
    from app.db.client import get_supabase

    try:
        get_supabase().rpc(
            "replace_supplier_matches",
            {"p_project_id": project_id, "p_rows": payloads},
        ).execute()
        return
    except Exception:
        logger.warning("replace_supplier_matches_rpc_unavailable project=%s", project_id, exc_info=True)

    if not payloads:
        return

    written = 0
    errors: list[Exception] = []
    for row in payloads:
        try:
            table("supplier_matches").upsert(row, on_conflict="rfq_project_id,supplier_id").execute()
            written += 1
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)
    if written == 0:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Supplier matching failed; existing matches were left unchanged.",
        ) from (errors[0] if errors else None)
    keep = {row["supplier_id"] for row in payloads}
    existing = table("supplier_matches").select("id,supplier_id").eq("rfq_project_id", project_id).execute().data or []
    for old in existing:
        if old.get("supplier_id") not in keep:
            table("supplier_matches").delete().eq("id", old["id"]).execute()


def list_matches(user: CurrentUser, project_id: str, locale: str | None = None) -> list[dict[str, Any]]:
    get_project(project_id, user)
    matches = table("supplier_matches").select("*").eq("rfq_project_id", project_id).execute().data or []
    suppliers = {s["id"]: s for s in (table("suppliers").select("*").execute().data or [])}
    out = []
    for match in matches:
        supplier = suppliers.get(match["supplier_id"], {})
        out.append(_serialize_match(match, supplier, revealed=bool(match.get("identity_revealed")) or user.is_staff))
    out.sort(key=lambda r: r["total_score"], reverse=True)
    return localize_matches(out, locale_of(locale, user.preferred_language))


def _serialize_match(match: dict[str, Any], supplier: dict[str, Any], revealed: bool) -> dict[str, Any]:
    provenance = (supplier.get("data_provenance") or "MUJU_RESEARCHED").upper()
    assessment_label = (
        "Demo / seed record — not live factory intelligence"
        if provenance == "MOCK"
        else "MUJU Rocket preliminary assessment"
        if provenance in {"MUJU_RESEARCHED", "USER_PROVIDED"}
        else provenance.replace("_", " ").title()
    )
    public = {
        "id": match["id"],
        "total_score": match["total_score"],
        "scores": match.get("scores") if revealed else None,
        "match_reasons": match.get("match_reasons") or [],
        "unknowns": match.get("unknowns") or [],
        "identity_revealed": revealed,
        "selected_for_rfq": match.get("selected_for_rfq"),
        "location_country": supplier.get("location_country"),
        "location_province": supplier.get("location_province") if revealed else None,
        "verification_status": supplier.get("verification_status"),
        "data_provenance": provenance,
        "assessment_label": assessment_label,
        "price_positioning": supplier.get("estimated_price_positioning"),
        "lead_time_capability": supplier.get("lead_time_capability") if revealed else None,
        "certifications": supplier.get("certifications") if revealed else None,
        "mask_label": "Candidate factory",
        "candidate_only": True,
    }
    if revealed:
        public.update(
            {
                "supplier_id": match["supplier_id"],
                "company_name": supplier.get("company_name"),
                "legal_name": supplier.get("legal_name"),
                "location_city": supplier.get("location_city"),
                "contact_name": supplier.get("contact_name"),
                "contact_email": supplier.get("contact_email"),
                "contact_phone": supplier.get("contact_phone"),
                "materials": supplier.get("materials"),
                "mold_capabilities": supplier.get("mold_capabilities"),
            }
        )
    # Internal notes and numeric reliability ratings are never included.
    return public


def redact_match_identity(match: dict[str, Any]) -> dict[str, Any]:
    """Remove every direct supplier identity field from an existing payload."""
    redacted = dict(match)
    for key in (
        "supplier_id",
        "supplier_name",
        "company_name",
        "legal_name",
        "location_city",
        "location_province",
        "contact_name",
        "contact_email",
        "contact_phone",
        "materials",
        "mold_capabilities",
        "lead_time_capability",
        "certifications",
    ):
        redacted.pop(key, None)
    redacted["identity_revealed"] = False
    redacted["mask_label"] = "Candidate factory"
    return redacted


def staff_supplier(supplier: dict[str, Any]) -> dict[str, Any]:
    return supplier


def unlock_matches(user: CurrentUser, project_id: str, payment_id: str | None = None) -> dict[str, Any]:
    project = get_project(project_id, user)
    table("supplier_matches").update({"identity_revealed": True}).eq("rfq_project_id", project_id).execute()
    set_status(project_id, "discovery_unlocked")
    insert_audit(
        actor_id=user.id,
        company_id=project["company_id"],
        action="unlock_suppliers",
        entity_type="rfq_project",
        entity_id=project_id,
        metadata={"payment_id": payment_id},
    )
    return {"unlocked": True}


def complete_stripe_checkout(session: Any) -> dict[str, Any]:
    session_id = _stripe_get(session, "id")
    metadata = _stripe_get(session, "metadata") or {}
    if not isinstance(metadata, dict):
        metadata = dict(metadata) if metadata else {}
    if not session_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Stripe session missing id.")
    payments = table("payments").select("*").eq("stripe_checkout_session_id", session_id).limit(1).execute().data or []
    payment = payments[0] if payments else None
    if payment:
        table("payments").update({"status": "paid"}).eq("id", payment["id"]).execute()
    project_id = metadata.get("project_id") or (payment or {}).get("rfq_project_id")
    plan_code = metadata.get("plan_code")
    # ── RETIRED PLAN GUARD ──────────────────────────────────────────────
    # supplier_discovery, competitive_rfq, managed_procurement are RETIRED.
    # The active commercial model uses Part 8 disclosure_payments.
    # If a stale Stripe checkout somehow fires for a retired plan, we
    # record the payment but do NOT unlock any supplier information.
    from app.services.payments.pricing import RETIRED_PLAN_CODES
    if plan_code in RETIRED_PLAN_CODES:
        logger.warning(
            "retired_plan_checkout_ignored plan=%s project=%s — no unlock performed",
            plan_code, project_id,
        )
        return {"paid": True, "project_id": project_id, "plan_code": plan_code, "retired": True}
    return {"paid": True, "project_id": project_id, "plan_code": plan_code}


def _stripe_get(obj: Any, key: str) -> Any:
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(key)
    return getattr(obj, key, None)


def checkout(user: CurrentUser, project_id: str, plan_code: str, success_path: str) -> dict[str, Any]:
    project = get_project(project_id, user)
    plans = table("pricing_plans").select("*").eq("code", plan_code).eq("active", True).limit(1).execute().data or []
    if not plans:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Pricing plan is not available.")
    plan = plans[0]
    from app.core.config import get_settings

    settings = get_settings()
    success_url = f"{settings.app_url}{success_path}?session=ok"
    cancel_url = f"{settings.app_url}{success_path}?session=cancel"
    session = create_checkout_session(
        plan=plan,
        success_url=success_url,
        cancel_url=cancel_url,
        metadata={"project_id": project_id, "plan_code": plan_code, "company_id": project["company_id"]},
    )
    payment = (
        table("payments")
        .insert(
            {
                "company_id": project["company_id"],
                "rfq_project_id": project_id,
                "pricing_plan_id": plan["id"],
                "stripe_checkout_session_id": session["id"],
                "amount_cents": plan.get("amount_cents"),
                "currency": plan.get("currency") or "USD",
                "status": "paid" if session["mode"] == "dev" else "pending",
            }
        )
        .execute()
        .data[0]
    )
    # ── RETIRED PLAN GUARD ──────────────────────────────────────────────
    # Legacy plan codes (supplier_discovery, competitive_rfq, managed_procurement)
    # are RETIRED. They must NOT trigger any commercial action.
    # The active commercial model uses Part 8 disclosure + membership.
    from app.services.payments.pricing import RETIRED_PLAN_CODES
    if plan_code in RETIRED_PLAN_CODES:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Plan '{plan_code}' is retired. Use the current commercial model.",
        )
    return {"payment": payment, "checkout": session}


def select_factories(user: CurrentUser, project_id: str, supplier_ids: list[str]) -> dict[str, Any]:
    get_project(project_id, user)
    table("supplier_matches").update({"selected_for_rfq": False}).eq("rfq_project_id", project_id).execute()
    for sid in supplier_ids:
        table("supplier_matches").update({"selected_for_rfq": True}).eq("rfq_project_id", project_id).eq(
            "supplier_id", sid
        ).execute()
    return {"selected": supplier_ids}


def dispatch_rfq(user: CurrentUser, project_id: str) -> dict[str, Any]:
    if not user.is_staff:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Operators send RFQs to factories.")
    project = get_project(project_id, user)
    selected = (
        table("supplier_matches")
        .select("*")
        .eq("rfq_project_id", project_id)
        .eq("selected_for_rfq", True)
        .execute()
        .data
        or []
    )
    if len(selected) < 1:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Select at least one factory.")
    spec_row = table("rfq_specifications").select("*").eq("rfq_project_id", project_id).execute().data
    spec = (spec_row[0] if spec_row else {}).get("spec") or {}
    scenarios = list_active_scenarios(project_id)
    common = "\n".join(common_requirements_lines(spec)) or f"Project: {project['title']}"
    options_block = supplier_rfq_options_block(scenarios)
    if scenarios:
        options_instruction = ". Quote each requested configuration separately"
        options_section = f"\n\n{options_block}"
    else:
        options_instruction = " against the attached specification"
        options_section = ""
    from app.services.email.templates import render_email

    created = []
    email_errors = 0
    for match in selected:
        supplier = table("suppliers").select("*").eq("id", match["supplier_id"]).single().execute().data
        row = (
            table("supplier_rfq_requests")
            .insert(
                {
                    "rfq_project_id": project_id,
                    "company_id": project["company_id"],
                    "supplier_id": supplier["id"],
                    "status": "sent",
                    "package_notes": f"RFQ package for {project['title']}",
                }
            )
            .execute()
            .data[0]
        )
        if supplier.get("contact_email"):
            subject, body = render_email(
                "supplier_rfq",
                "en",
                title=project["title"],
                options_instruction=options_instruction,
                common_requirements=common,
                options_section=options_section,
            )
            if not send_email(to=supplier["contact_email"], subject=subject, body=body):
                email_errors += 1
            try:
                from app.services.translation import translation_service

                translation_service.draft(
                    user=user,
                    rfq_project_id=project_id,
                    original_text=body,
                    source_language="en",
                    target_language="en",
                    direction="muju_to_supplier",
                    context="supplier RFQ dispatch",
                    supplier_id=supplier["id"],
                    translator_type="template",
                )
            except Exception:  # noqa: BLE001
                logger.warning("communication_ledger_skipped project=%s", project_id)
        created.append(row)
    if email_errors:
        logger.warning(
            "dispatch_rfq_email_errors project=%s total=%d failed=%d",
            project_id,
            len(selected),
            email_errors,
        )
    set_status(project_id, "rfq_dispatched")
    return {"requests": created}


def ingest_quote(user: CurrentUser, project_id: str, supplier_id: str, payload: dict[str, Any], filename: str | None, data: bytes | None) -> dict[str, Any]:
    if not user.is_staff:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Operators ingest factory quotations.")
    project = get_project(project_id, user)
    raw_text = payload.get("raw_text") or ""
    storage_path = None
    if data and filename:
        import re
        from pathlib import Path
        from uuid import uuid4

        safe_name = re.sub(r"[^a-zA-Z0-9_.-]", "_", Path(filename).name)
        storage_path = f"{project['company_id']}/{project_id}/{uuid4().hex[:12]}_{safe_name}"
        extracted_text = extract_text_from_bytes(filename, data, payload.get("mime_type"))
        raw_text = (raw_text + "\n" + extracted_text).strip() if raw_text else extracted_text
        try:
            from app.db.client import get_supabase

            get_supabase().storage.from_("quote-files").upload(
                storage_path, data, {"content-type": payload.get("mime_type") or "application/octet-stream"}
            )
        except Exception as exc:
            logger.error("Failed to upload quote file to storage for project %s: %s", project_id, exc)
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY,
                f"Failed to persist quotation document in storage: {exc}",
            )
    quote = (
        table("supplier_quotes")
        .insert(
            {
                "rfq_project_id": project_id,
                "company_id": project["company_id"],
                "supplier_id": supplier_id,
                "source_type": payload.get("source_type") or "manual",
                "file_name": filename,
                "storage_path": storage_path,
                "raw_text": raw_text,
                "raw_payload": payload.get("raw_payload"),
                "uploaded_by": user.id,
            }
        )
        .execute()
        .data[0]
    )
    set_status(project_id, "quotes_received")
    return quote


def normalize_quote(
    user: CurrentUser,
    project_id: str,
    quote_id: str,
    manual: dict[str, Any] | None = None,
    scenario_quotes: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if not user.is_staff:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Operators normalize quotations.")
    project = get_project(project_id, user)
    quote = table("supplier_quotes").select("*").eq("id", quote_id).single().execute().data
    spec = table("rfq_specifications").select("*").eq("rfq_project_id", project_id).single().execute().data
    scenarios = list_active_scenarios(project_id)
    costs = latest_costs_by_scenario(project_id)
    raw_text = quote.get("raw_text") or ""
    seed = parse_quote_text(raw_text)

    def _persist(payload: dict[str, Any], spec_dict: dict[str, Any], reference: dict[str, Any] | None, scenario_id: str | None, model_name: str) -> dict[str, Any]:
        normalized = normalize_manual_payload(payload, spec_dict, reference)
        is_human_reviewed = (manual is not None) or (model_name == "operator_manual")
        row = {
            "supplier_quote_id": quote_id,
            "rfq_project_id": project_id,
            "company_id": project["company_id"],
            "supplier_id": quote["supplier_id"],
            "quotation_scenario_id": scenario_id,
            **normalized.model_dump(),
            "line_items": [item.model_dump() if hasattr(item, "model_dump") else item for item in normalized.line_items],
            "normalization_model": model_name,
            "reviewed": is_human_reviewed,
            "reviewed_by": user.id if is_human_reviewed else None,
        }
        query = table("normalized_quotes").select("id").eq("supplier_quote_id", quote_id)
        if scenario_id:
            existing = query.eq("quotation_scenario_id", scenario_id).execute().data
        else:
            existing = query.is_("quotation_scenario_id", "null").execute().data
        if existing:
            table("normalized_quotes").update(row).eq("id", existing[0]["id"]).execute()
            saved = table("normalized_quotes").select("*").eq("id", existing[0]["id"]).single().execute().data
        else:
            saved = table("normalized_quotes").insert(row).execute().data[0]

        if is_human_reviewed:
            insert_audit(
                actor_id=user.id,
                company_id=project["company_id"],
                action="quote.human_verified",
                entity_type="normalized_quotes",
                entity_id=saved["id"],
                metadata={"supplier_quote_id": quote_id, "rfq_project_id": project_id, "scenario_id": scenario_id},
            )
        return saved

    assigned = [entry for entry in (scenario_quotes or []) if entry.get("quotation_scenario_id") and entry.get("mold_price") not in (None, "", 0, 0.0)]
    if assigned and scenarios:
        saved_rows = []
        for entry in assigned:
            scenario = next((s for s in scenarios if s["id"] == entry.get("quotation_scenario_id")), None)
            if not scenario:
                continue
            price = entry.get("mold_price")
            if price is None or float(price) <= 0:
                continue
            spec_dict = effective_specification(spec["spec"], scenario.get("overrides") or {}).model_dump()
            reference = costs.get(scenario["id"])
            payload = {
                **seed,
                "mold_price": float(price),
                "lead_time_days": entry.get("lead_time_days") if entry.get("lead_time_days") is not None else seed.get("lead_time_days"),
                "currency": entry.get("currency") or seed.get("currency") or "USD",
                "hot_runner": entry.get("hot_runner") if entry.get("hot_runner") is not None else seed.get("hot_runner"),
                "cavities": entry.get("cavities") if entry.get("cavities") is not None else seed.get("cavities"),
                "steel": entry.get("steel") if entry.get("steel") is not None else seed.get("steel"),
                "excluded_operations": entry.get("excluded_operations") or seed.get("excluded_operations") or [],
                "included_operations": entry.get("included_operations") or seed.get("included_operations") or [],
            }
            saved_rows.append(_persist(payload, spec_dict, reference, scenario["id"], "manual_scenario"))
        set_status(project_id, "normalized")
        _maybe_notify_buyer_quotations(project_id)
        return saved_rows[0] if len(saved_rows) == 1 else {"entries": saved_rows, **(saved_rows[0] if saved_rows else {})}

    reference = costs.get(None) or next(iter(costs.values()), None)
    if manual:
        payload = merge_normalization(seed, manual, raw_text)
        normalized_model = "manual"
    else:
        result = get_ai_provider().normalize_quote(raw_text + "\n\nDETERMINISTIC_SEED:\n" + str(seed))
        payload = merge_normalization(seed, result.data.model_dump(), raw_text)
        normalized_model = result.model
    saved = _persist(payload, spec["spec"], reference, None, normalized_model)
    set_status(project_id, "normalized")
    _maybe_notify_buyer_quotations(project_id)
    return saved


def _maybe_notify_buyer_quotations(project_id: str) -> None:
    """Send buyer an email when 3+ normalized quotations have been compiled."""
    try:
        quotes = table("normalized_quotes").select("id").eq("rfq_project_id", project_id).execute().data or []
        if len(quotes) < 3:
            return
        # Check if we already notified for this threshold
        existing = (
            table("audit_logs")
            .select("id")
            .eq("entity_id", project_id)
            .eq("action", "buyer_quotations_notification_sent")
            .limit(1)
            .execute()
            .data
        )
        if existing:
            return
        # Fetch project and buyer info
        project = table("rfq_projects").select("id,title,created_by").eq("id", project_id).single().execute().data
        buyer = table("users").select("email,full_name").eq("id", project["created_by"]).limit(1).execute().data
        if not buyer:
            return
        buyer = buyer[0]
        from app.services.email import render_email

        subject, body = render_email(
            "buyer_quotations_ready",
            "en",
            buyer_name=buyer.get("full_name", "Customer"),
            title=project.get("title", "Your project"),
            project_id=project_id,
            quote_count=len(quotes),
        )
        send_email(to=buyer["email"], subject=subject, body=body)
        # Record that we sent this notification to avoid duplicates
        insert_audit(
            actor_id=project["created_by"],
            company_id=None,
            action="buyer_quotations_notification_sent",
            entity_type="rfq_project",
            entity_id=project_id,
            metadata={"quote_count": len(quotes)},
        )
        logger.info("buyer_quotations_notification_sent project=%s quotes=%d", project_id, len(quotes))
    except Exception:  # noqa: BLE001
        logger.warning("buyer_quotations_notification_failed project=%s", project_id, exc_info=True)


def generate_recommendation(user: CurrentUser, project_id: str, locale: str | None = None) -> dict[str, Any]:
    if not user.is_staff:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Operators generate recommendations.")
    project = get_project(project_id, user)
    matches = table("supplier_matches").select("*").eq("rfq_project_id", project_id).execute().data or []
    quotes = table("normalized_quotes").select("*").eq("rfq_project_id", project_id).execute().data or []
    suppliers = {s["id"]: s for s in (table("suppliers").select("*").execute().data or [])}
    spec = table("rfq_specifications").select("*").eq("rfq_project_id", project_id).single().execute().data
    scenarios = list_active_scenarios(project_id)
    costs_map = latest_costs_by_scenario(project_id)
    costs = list(costs_map.values())
    locale_code = locale_of(locale, user.preferred_language)
    ai = get_ai_provider().generate_recommendation(
        str({"quotes": quotes, "spec": spec["spec"], "scenarios": scenarios, "reference": costs})
        + "\n"
        + presentation_language_instruction(locale_code)
    )
    if scenarios:
        built = build_multi_scenario_recommendation(
            matches=matches,
            quotes=quotes,
            suppliers_by_id=suppliers,
            spec=spec["spec"],
            scenarios=scenarios,
            costs=costs,
            ai_draft=ai.data.model_dump(),
        )
    else:
        built = build_recommendation(
            matches=matches,
            quotes=quotes,
            suppliers_by_id=suppliers,
            reference=costs_map.get(None) or latest("cost_benchmarks", project_id),
            spec=spec["spec"],
            ai_draft=ai.data.model_dump(),
        )
    # AI output is a draft until an operator explicitly approves it for the customer.
    payload = {
        "rfq_project_id": project_id,
        "company_id": project["company_id"],
        "recommended_supplier_id": built["recommended_supplier_id"],
        "alternative_supplier_id": built["alternative_supplier_id"],
        "lowest_price_supplier_id": built["lowest_price_supplier_id"],
        "payload": built["payload"],
        "scoring_factors": built.get("scoring_factors") or {},
        "comparison": built.get("comparison") or {},
        "interpretation_model": ai.model,
        "status": "draft",
        "approved_by": None,
        "approved_at": None,
    }
    existing = table("recommendations").select("id").eq("rfq_project_id", project_id).execute().data
    if existing:
        table("recommendations").update(payload).eq("rfq_project_id", project_id).execute()
        saved = table("recommendations").select("*").eq("rfq_project_id", project_id).single().execute().data
    else:
        saved = table("recommendations").insert(payload).execute().data[0]
    insert_audit(
        actor_id=user.id,
        company_id=project["company_id"],
        action="recommendation_created",
        entity_type="recommendation",
        entity_id=saved["id"],
        metadata={"status": "draft", "source": "ai"},
    )
    return localize_recommendation(saved, locale_code) or saved


def project_bundle(user: CurrentUser, project_id: str, locale: str | None = None) -> dict[str, Any]:
    locale_code = locale_of(locale, user.preferred_language)
    project = get_project(project_id, user)
    spec = table("rfq_specifications").select("*").eq("rfq_project_id", project_id).execute().data
    analysis = latest("rfq_analysis", project_id)
    scenarios = list_active_scenarios(project_id)
    costs_map = latest_costs_by_scenario(project_id)
    if scenarios:
        cost_rows = []
        for scenario in scenarios:
            row = costs_map.get(scenario["id"])
            if not row:
                continue
            item = dict(row)
            item["scenario_code"] = scenario.get("scenario_code")
            item["scenario_name"] = scenario.get("name")
            cost_rows.append(item)
        cost = None
    else:
        cost = costs_map.get(None) or latest("cost_benchmarks", project_id)
        cost_rows = [cost] if cost else []
    files = table("rfq_files").select("*").eq("rfq_project_id", project_id).execute().data or []
    matches = list_matches(user, project_id, locale=locale_code)
    quotes = table("normalized_quotes").select("*").eq("rfq_project_id", project_id).execute().data or []
    raw_quotes = table("supplier_quotes").select("*").eq("rfq_project_id", project_id).execute().data or []
    rec = table("recommendations").select("*").eq("rfq_project_id", project_id).execute().data
    rec_row = rec[0] if rec else None
    identities_disclosed = user.is_staff
    if not user.is_staff and user.company_id:
        from app.services.disclosure_gating import can_disclose_rfq_to_buyer
        identities_disclosed = can_disclose_rfq_to_buyer(
            rfq_project_id=project_id,
            buyer_company_id=user.company_id,
            user_id=user.id,
        ).can_disclose
    if not identities_disclosed:
        matches = [redact_match_identity(match) for match in matches]
    # Buyers only see human-approved recommendations.
    if not user.is_staff and rec_row and (
        rec_row.get("status") != "approved" or not identities_disclosed
    ):
        rec_row = None
    supplier_names = {}
    if user.is_staff:
        supplier_names = {s["id"]: s for s in (table("suppliers").select("id,company_name").execute().data or [])}
    for q in quotes:
        sid = q["supplier_id"]
        match = next((m for m in matches if m.get("supplier_id") == sid), None)
        q["supplier_name"] = (match or {}).get("company_name") or supplier_names.get(sid, {}).get("company_name") or "Factory"
        if not identities_disclosed:
            q["supplier_name"] = "Candidate factory"
            q.pop("supplier_id", None)
            q.pop("supplier_quote_id", None)
            q.pop("supplier_quotation_id", None)
    if not identities_disclosed:
        comparison = None
    elif scenarios:
        comparison = (
            compare_quotes_by_scenario(
                quotes,
                {scenario["id"]: costs_map.get(scenario["id"]) or {} for scenario in scenarios},
                scenarios,
                supplier_names or {m["supplier_id"]: {"company_name": m.get("company_name")} for m in matches},
                supplier_ids=[m["supplier_id"] for m in matches] or list({q["supplier_id"] for q in quotes}),
            )
            if quotes
            else None
        )
    else:
        comparison = compare_quotes_to_reference(quotes, cost, supplier_names) if quotes else None
    public_files = []
    for f in files:
        public_files.append(
            {
                "id": f.get("id"),
                "file_name": f.get("file_name"),
                "original_file_name": f.get("original_file_name") or f.get("file_name"),
                "mime_type": f.get("mime_type"),
                "file_size": f.get("file_size"),
                "extraction_status": f.get("extraction_status"),
                "cad_status": f.get("cad_status"),
                "has_extracted_text": bool((f.get("extracted_text") or "").strip()),
            }
        )
    localized_costs = []
    for row in cost_rows:
        if not row:
            continue
        item = localize_cost(row, locale_code) or row
        item["scenario_code"] = row.get("scenario_code")
        item["scenario_name"] = row.get("scenario_name")
        item["quotation_scenario_id"] = row.get("quotation_scenario_id")
        localized_costs.append(item)
    safe_project = dict(project)
    safe_project["analysis_error"] = public_analysis_error(project.get("analysis_error"), staff=user.is_staff)
    if not user.is_staff:
        safe_project.pop("analysis_intake", None)
    return {
        "project": safe_project,
        "files": public_files,
        "specification": spec[0] if spec else None,
        "analysis": localize_analysis(analysis, locale_code),
        "cost": localize_cost(cost, locale_code),
        "costs": localized_costs,
        "quotation_scenarios": scenarios,
        "matches": matches,
        "raw_quotes": raw_quotes if user.is_staff else [],
        "quotes": localize_quotes(quotes, locale_code),
        "comparison": localize_comparison(comparison, locale_code),
        "recommendation": localize_recommendation(rec_row, locale_code),
        "analysis_error": safe_project.get("analysis_error"),
    }


def report_pdf(user: CurrentUser, project_id: str, locale: str | None = None) -> bytes:
    locale_code = locale_of(locale, user.preferred_language)
    bundle = project_bundle(user, project_id, locale=locale_code)
    spec = (bundle.get("specification") or {}).get("spec") or {}
    rec = bundle.get("recommendation") or {}
    quotes = bundle.get("quotes") or []
    return build_customer_report_pdf(
        {
            "specification": spec,
            "cost": bundle.get("cost") or {},
            "costs": bundle.get("costs") or [],
            "quotation_scenarios": bundle.get("quotation_scenarios") or [],
            "recommendation": rec,
            "quotes": quotes,
            "comparison": bundle.get("comparison") or {},
        },
        locale=locale_code,
    )


def admin_queue(user: CurrentUser) -> dict[str, Any]:
    """Backward-compatible queue payload; prefer /admin/dashboard for ops buckets."""
    if not user.is_staff:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Staff only.")
    try:
        from app.services import admin_ops

        dash = admin_ops.dashboard(user)
        return {
            "projects": dash.get("attention") or dash.get("buckets", {}).get("new_rfqs") or [],
            "payments": dash.get("recent_payments") or [],
            "dashboard": dash,
        }
    except Exception:  # noqa: BLE001
        logger.warning("admin_queue_dashboard_fallback")
    projects = table("rfq_projects").select("*").order("created_at", desc=True).limit(100).execute().data or []
    payments = table("payments").select("*").order("created_at", desc=True).limit(50).execute().data or []
    try:
        from app.services.service_cases import enrich_queue_projects

        projects = enrich_queue_projects(projects)
    except Exception:  # noqa: BLE001
        logger.warning("admin_queue_case_enrich_skipped")
    return {"projects": projects, "payments": payments}


def list_pricing() -> list[dict[str, Any]]:
    return table("pricing_plans").select("*").eq("active", True).execute().data or []


def proceed_with_supplier(user: CurrentUser, project_id: str) -> dict[str, Any]:
    project = get_project(project_id, user)
    current = project.get("status") or "draft"
    assert_legal_status_transition(current, "completed")
    set_status(project_id, "completed", current=current)
    rec = table("recommendations").select("*").eq("rfq_project_id", project_id).execute().data
    rec_row = rec[0] if rec else None
    quotes = table("normalized_quotes").select("*").eq("rfq_project_id", project_id).execute().data or []
    selected_id = (rec_row or {}).get("recommended_supplier_id")
    selected_quote = next((q for q in quotes if q.get("supplier_id") == selected_id), None)
    outcomes = table("quote_outcomes").select("id").eq("rfq_project_id", project_id).execute().data
    if not outcomes:
        table("quote_outcomes").insert(
            {
                "rfq_project_id": project_id,
                "company_id": project["company_id"],
                "selected_supplier_id": selected_id,
                "actual_supplier_selected": selected_id,
                "factory_quoted_amount": (selected_quote or {}).get("mold_price"),
                "buyer_decision": "proceed_recommended",
            }
        ).execute()
    existing = table("projects").select("id").eq("rfq_project_id", project_id).execute().data
    if not existing:
        # LEGACY: managed_procurement is RETIRED in Year-1.
        # The active commercial model is $299 membership + 0.07% disclosure.
        # This lookup is preserved for migration compatibility but should never
        # be reached in the active production workflow.
        pct = 0.0  # No managed procurement fee in Year-1
        table("projects").insert(
            {
                "rfq_project_id": project_id,
                "company_id": project["company_id"],
                "status": "active",
                "fee_percentage": pct * 100,
            }
        ).execute()
    insert_audit(
        actor_id=user.id,
        company_id=project["company_id"],
        action="proceed",
        entity_type="rfq_project",
        entity_id=project_id,
        metadata={"selected_supplier_id": selected_id},
    )
    return {"status": "completed", "selected_supplier_id": selected_id}
