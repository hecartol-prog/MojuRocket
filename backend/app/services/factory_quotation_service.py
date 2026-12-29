from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4
from fastapi import HTTPException, status

from app.core.auth import CurrentUser
from app.db.client import get_supabase, table
from app.engines.normalization import parse_quote_text
from app.models.factory_quote import (
    FactoryQuotationCreate,
    FactoryQuoteExtractionRequest,
    FactoryQuoteRevisionCreate,
    FactoryQuoteReviewCreate,
    FactoryQuoteSupplierAliasCreate,
)
from app.services.documents.extract import extract_text_from_bytes
from app.services.uploads import original_filename, storage_content_type

MAX_QUOTE_FILE_SIZE = 25 * 1024 * 1024  # 25 MB
ALLOWED_QUOTE_EXTENSIONS = frozenset({".pdf", ".xlsx", ".xls", ".csv", ".png", ".jpg", ".jpeg"})


def normalize_supplier_alias_key(name: str) -> str:
    """Normalize supplier name into a canonical unique key."""
    cleaned = re.sub(r"[^\w\s]", "", name.lower()).strip()
    return re.sub(r"\s+", "_", cleaned)


def create_factory_quotation(user: CurrentUser, payload: FactoryQuotationCreate) -> dict[str, Any]:
    """Create a new factory quotation linked strictly to an RFQ project."""
    # Ensure RFQ project exists and fetch company_id
    proj_rows = table("rfq_projects").select("id, company_id").eq("id", payload.rfq_project_id).execute().data
    if not proj_rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"RFQ project {payload.rfq_project_id} not found.")

    project_company_id = proj_rows[0]["company_id"]
    if payload.company_id and payload.company_id != project_company_id:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "company_id does not match the RFQ project's company.",
        )
    company_id = project_company_id

    # If supplier_id not explicitly given, try matching known supplier aliases
    matched_supplier_id = payload.supplier_id
    if not matched_supplier_id:
        alias_key = normalize_supplier_alias_key(payload.supplier_name_raw)
        alias_rows = (
            table("factory_quote_supplier_aliases")
            .select("supplier_id")
            .eq("alias_normalized_key", alias_key)
            .eq("status", "confirmed")
            .execute()
            .data
        )
        if alias_rows:
            matched_supplier_id = alias_rows[0]["supplier_id"]

    quote_row = {
        "rfq_project_id": payload.rfq_project_id,
        "company_id": company_id,
        "supplier_id": matched_supplier_id,
        "supplier_name_raw": payload.supplier_name_raw.strip(),
        "external_quote_reference": payload.external_quote_reference,
        "currency": payload.currency.upper(),
        "status": "received",
        "created_by": user.id,
    }

    res = table("factory_quotations").insert(quote_row).execute().data
    if not res:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Failed to insert factory quotation.")

    quotation = res[0]

    # Insert initial revision if provided
    if payload.initial_revision:
        rev = add_quotation_revision(user, quotation["id"], payload.initial_revision)
        quotation["latest_revision"] = rev

    return quotation


def upload_quote_document(
    user: CurrentUser,
    quotation_id: str,
    filename: str,
    mime_type: str | None,
    file_bytes: bytes,
) -> dict[str, Any]:
    """Store raw quotation document in private storage bucket with sha256 checksum and fail-closed persistence."""
    if not file_bytes:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Quotation document cannot be empty.")
    if len(file_bytes) > MAX_QUOTE_FILE_SIZE:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File exceeds maximum 25MB limit.")

    clean_filename = original_filename(filename)
    suffix = Path(clean_filename).suffix.lower()
    if suffix not in ALLOWED_QUOTE_EXTENSIONS:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Unsupported quotation file format '{suffix}'. Allowed extensions: {', '.join(sorted(ALLOWED_QUOTE_EXTENSIONS))}",
        )
    resolved_mime = storage_content_type(clean_filename, mime_type)

    q_rows = table("factory_quotations").select("id, rfq_project_id, company_id").eq("id", quotation_id).execute().data
    if not q_rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Factory quotation not found.")

    company_id = q_rows[0]["company_id"]
    project_id = q_rows[0]["rfq_project_id"]

    sha256 = hashlib.sha256(file_bytes).hexdigest()
    # Use opaque UUID object key so untrusted original filenames never enter storage paths
    storage_path = f"{company_id}/{project_id}/factory_quotes/{uuid4().hex}{suffix}"

    sb = get_supabase()
    try:
        sb.storage.from_("quote-files").upload(storage_path, file_bytes, {"content-type": resolved_mime})
    except Exception as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            f"Failed to persist factory quotation document in private storage: {exc}",
        )

    doc_row = {
        "quotation_id": quotation_id,
        "storage_path": storage_path,
        "original_filename": clean_filename,
        "mime_type": resolved_mime,
        "byte_size": len(file_bytes),
        "sha256_checksum": sha256,
        "uploaded_by": user.id,
    }

    res = table("factory_quote_documents").insert(doc_row).execute().data
    if not res:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Failed to record quotation document.")
    return res[0]


def add_quotation_revision(
    user: CurrentUser,
    quotation_id: str,
    payload: FactoryQuoteRevisionCreate,
) -> dict[str, Any]:
    """Append a new supplier-issued quotation revision (immutable)."""
    q_rows = table("factory_quotations").select("id").eq("id", quotation_id).execute().data
    if not q_rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Factory quotation not found.")

    if payload.document_id:
        doc_rows = (
            table("factory_quote_documents")
            .select("id")
            .eq("id", payload.document_id)
            .eq("quotation_id", quotation_id)
            .execute()
            .data
        )
        if not doc_rows:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "document_id does not belong to this factory quotation.",
            )

    # Determine revision number
    existing_revs = (
        table("factory_quotation_revisions")
        .select("id, revision_number")
        .eq("quotation_id", quotation_id)
        .order("revision_number", desc=True)
        .limit(1)
        .execute()
        .data
    )
    next_rev_num = 1
    prior_rev_id = None
    if existing_revs:
        next_rev_num = existing_revs[0]["revision_number"] + 1
        prior_rev_id = existing_revs[0]["id"]

    rev_row: dict[str, Any] = {
        "quotation_id": quotation_id,
        "document_id": payload.document_id,
        "revision_number": next_rev_num,
        "quote_date": payload.quote_date.isoformat() if payload.quote_date else None,
        "currency": payload.currency.upper(),
        "total_quote_amount": payload.total_quote_amount,
        "mold_price": payload.mold_price,
        "part_price": payload.part_price,
        "lead_time_days": payload.lead_time_days,
        "payment_terms": payload.payment_terms,
        "delivery_terms": payload.delivery_terms,
        "warranty_terms": payload.warranty_terms,
        "validity_days": payload.validity_days,
        "supersedes_revision_id": prior_rev_id,
        "created_by": user.id,
    }
    if payload.received_date is not None:
        rev_row["received_date"] = payload.received_date.isoformat()

    res = table("factory_quotation_revisions").insert(rev_row).execute().data
    if not res:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Failed to insert quotation revision.")
    saved_rev = res[0]

    # Insert line items if present
    line_item_rows = []
    for idx, item in enumerate(payload.line_items):
        line_item_rows.append({
            "revision_id": saved_rev["id"],
            "line_index": idx,
            "item_type": item.item_type,
            "description": item.description,
            "quantity": item.quantity,
            "unit": item.unit,
            "unit_price": item.unit_price,
            "total_amount": item.total_amount or (item.quantity * item.unit_price),
            "currency": item.currency.upper(),
            "notes": item.notes,
        })

    if line_item_rows:
        table("factory_quotation_line_items").insert(line_item_rows).execute()

    return saved_rev


def record_review_event(
    user: CurrentUser,
    revision_id: str,
    payload: FactoryQuoteReviewCreate,
) -> dict[str, Any]:
    """Record an immutable human review event by staff."""
    rev_rows = table("factory_quotation_revisions").select("id, quotation_id").eq("id", revision_id).execute().data
    if not rev_rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Quotation revision not found.")

    review_row = {
        "revision_id": revision_id,
        "reviewer_id": user.id,
        "decision": payload.decision,
        "verified_fields": payload.verified_fields,
        "review_notes": payload.review_notes,
    }

    res = table("factory_quote_review_events").insert(review_row).execute().data
    if not res:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Failed to record review event.")

    # Update quotation lifecycle status accordingly
    new_status = "reviewed" if payload.decision == "accepted" else ("rejected" if payload.decision == "rejected" else "parsed")
    table("factory_quotations").update({"status": new_status}).eq("id", rev_rows[0]["quotation_id"]).execute()

    return res[0]


def confirm_supplier_alias(
    admin_user: CurrentUser,
    payload: FactoryQuoteSupplierAliasCreate,
) -> dict[str, Any]:
    """Admin-only confirmation of a supplier alias mapping."""
    if not getattr(admin_user, "is_admin", False):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only admins can confirm supplier alias mappings.")

    # Verify supplier exists
    s_rows = table("suppliers").select("id").eq("id", payload.supplier_id).execute().data
    if not s_rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Supplier not found.")

    normalized_key = normalize_supplier_alias_key(payload.alias_name)
    if not normalized_key:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Alias name must contain alphanumeric characters.")

    existing = (
        table("factory_quote_supplier_aliases")
        .select("id")
        .eq("alias_normalized_key", normalized_key)
        .execute()
        .data
    )
    if existing:
        raise HTTPException(status.HTTP_409_CONFLICT, "An alias with this normalized key already exists.")

    alias_row = {
        "supplier_id": payload.supplier_id,
        "alias_name": payload.alias_name.strip(),
        "alias_normalized_key": normalized_key,
        "status": "confirmed",
        "confirmed_by": admin_user.id,
        "notes": payload.notes,
    }

    res = table("factory_quote_supplier_aliases").insert(alias_row).execute().data
    if not res:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Failed to record supplier alias.")
    return res[0]


def list_factory_quotations(
    rfq_project_id: str | None = None,
    status_filter: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Staff-only queue listing for factory quotations."""
    query = table("factory_quotations").select("*").order("created_at", desc=True)
    if rfq_project_id:
        query = query.eq("rfq_project_id", rfq_project_id)
    if status_filter:
        query = query.eq("status", status_filter)
    rows = query.range(offset, offset + limit - 1).execute().data or []
    return {"items": rows, "limit": limit, "offset": offset}


def get_factory_quotation_detail(quotation_id: str) -> dict[str, Any]:
    """Fetch complete staff evidence bundle for a factory quotation."""
    q_rows = table("factory_quotations").select("*").eq("id", quotation_id).execute().data
    if not q_rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Factory quotation not found.")
    quotation = q_rows[0]

    documents = (
        table("factory_quote_documents")
        .select("*")
        .eq("quotation_id", quotation_id)
        .order("uploaded_at", desc=True)
        .execute()
        .data
        or []
    )
    revisions = (
        table("factory_quotation_revisions")
        .select("*")
        .eq("quotation_id", quotation_id)
        .order("revision_number", desc=True)
        .execute()
        .data
        or []
    )
    rev_ids = [r["id"] for r in revisions]
    line_items: list[dict[str, Any]] = []
    extraction_runs: list[dict[str, Any]] = []
    extracted_fields: list[dict[str, Any]] = []
    review_events: list[dict[str, Any]] = []

    if rev_ids:
        line_items = (
            table("factory_quotation_line_items")
            .select("*")
            .in_("revision_id", rev_ids)
            .order("line_index")
            .execute()
            .data
            or []
        )
        extraction_runs = (
            table("factory_quote_extraction_runs")
            .select("*")
            .in_("revision_id", rev_ids)
            .order("created_at", desc=True)
            .execute()
            .data
            or []
        )
        run_ids = [run["id"] for run in extraction_runs]
        if run_ids:
            extracted_fields = (
                table("factory_quote_extracted_fields")
                .select("*")
                .in_("extraction_run_id", run_ids)
                .execute()
                .data
                or []
            )
        review_events = (
            table("factory_quote_review_events")
            .select("*")
            .in_("revision_id", rev_ids)
            .order("created_at", desc=True)
            .execute()
            .data
            or []
        )

    return {
        "quotation": quotation,
        "documents": documents,
        "revisions": revisions,
        "line_items": line_items,
        "extraction_runs": extraction_runs,
        "extracted_fields": extracted_fields,
        "review_events": review_events,
    }


def list_supplier_aliases(supplier_id: str | None = None) -> list[dict[str, Any]]:
    """List supplier identity aliases for staff/admin review."""
    query = table("factory_quote_supplier_aliases").select("*").order("created_at", desc=True)
    if supplier_id:
        query = query.eq("supplier_id", supplier_id)
    return query.execute().data or []


def _build_extracted_field_rows(
    extraction_run_id: str,
    parsed: dict[str, Any],
    excerpt: str,
) -> list[dict[str, Any]]:
    """Build field-level evidence records from parsed quote output."""
    candidate_fields = [
        ("currency", parsed.get("currency"), 0.85),
        ("mold_price", parsed.get("mold_price"), 0.75),
        ("part_price", parsed.get("part_price"), 0.75),
        ("lead_time_days", parsed.get("lead_time_days"), 0.75),
        ("cavities", parsed.get("cavities"), 0.75),
        ("steel", parsed.get("steel"), 0.70),
        ("hot_runner", parsed.get("hot_runner"), 0.70),
    ]
    rows: list[dict[str, Any]] = []
    for field_name, value, confidence in candidate_fields:
        if value is None:
            continue
        rows.append({
            "extraction_run_id": extraction_run_id,
            "field_name": field_name,
            "extracted_value": str(value),
            "normalized_value": value,
            "confidence": confidence,
            "source_excerpt": excerpt[:400],
        })
    return rows


def run_revision_extraction(
    user: CurrentUser,
    revision_id: str,
    payload: FactoryQuoteExtractionRequest,
) -> dict[str, Any]:
    """Execute deterministic quote extraction on a stored document without marking human-reviewed."""
    rev_rows = table("factory_quotation_revisions").select("id, quotation_id").eq("id", revision_id).execute().data
    if not rev_rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Quotation revision not found.")
    quotation_id = rev_rows[0]["quotation_id"]

    doc_rows = (
        table("factory_quote_documents")
        .select("*")
        .eq("id", payload.document_id)
        .eq("quotation_id", quotation_id)
        .execute()
        .data
    )
    if not doc_rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Quotation document not found for this quotation.")
    doc = doc_rows[0]

    raw_text = (payload.raw_text_override or "").strip()
    if not raw_text:
        try:
            file_bytes = get_supabase().storage.from_("quote-files").download(doc["storage_path"])
        except Exception as exc:
            table("factory_quote_extraction_runs").insert({
                "revision_id": revision_id,
                "document_id": doc["id"],
                "parser_type": payload.parser_type,
                "model_name": "deterministic_parse_quote_text",
                "prompt_version": "v1",
                "status": "failed",
                "raw_payload": {},
                "error_message": f"Storage download failed: {exc}",
                "created_by": user.id,
            }).execute().data
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY,
                f"Failed to download quotation document from storage: {exc}",
            )
        raw_text = extract_text_from_bytes(doc["original_filename"], file_bytes, doc.get("mime_type"))

    parsed = parse_quote_text(raw_text)
    run_payload = {
        "revision_id": revision_id,
        "document_id": doc["id"],
        "parser_type": payload.parser_type,
        "model_name": "deterministic_parse_quote_text",
        "prompt_version": "v1",
        "status": "completed",
        "raw_payload": parsed,
        "created_by": user.id,
    }
    run_rows = table("factory_quote_extraction_runs").insert(run_payload).execute().data
    if not run_rows:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Failed to record extraction run.")
    run = run_rows[0]

    excerpt = parsed.get("original_text_excerpt") or raw_text[:400]
    field_rows = _build_extracted_field_rows(run["id"], parsed, excerpt)
    inserted_fields: list[dict[str, Any]] = []
    if field_rows:
        inserted_fields = table("factory_quote_extracted_fields").insert(field_rows).execute().data or field_rows

    # Advance quotation status only if it has not yet been reviewed/rejected
    q_rows = table("factory_quotations").select("status").eq("id", quotation_id).execute().data
    if q_rows and q_rows[0].get("status") == "received":
        table("factory_quotations").update({"status": "parsed"}).eq("id", quotation_id).execute()

    return {"run": run, "fields": inserted_fields}
