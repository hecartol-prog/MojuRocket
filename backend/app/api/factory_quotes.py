from __future__ import annotations

from pathlib import Path
from typing import Any
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status

from app.core.auth import CurrentUser, require_admin, require_staff
from app.models.factory_quote import (
    FactoryQuotationCreate,
    FactoryQuoteExtractionRequest,
    FactoryQuoteRevisionCreate,
    FactoryQuoteReviewCreate,
    FactoryQuoteSupplierAliasCreate,
)
from app.services import factory_quotation_service
from app.services.factory_quotation_service import ALLOWED_QUOTE_EXTENSIONS, MAX_QUOTE_FILE_SIZE

router = APIRouter(prefix="/admin/factory-quotations", tags=["Factory Quotation Intelligence"])


@router.get("", response_model=dict[str, Any])
def list_factory_quotations_endpoint(
    rfq_project_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _user: CurrentUser = Depends(require_staff),
):
    """Staff-only: list factory quotations filtered optionally by RFQ project or status."""
    return factory_quotation_service.list_factory_quotations(
        rfq_project_id=rfq_project_id,
        status_filter=status_filter,
        limit=limit,
        offset=offset,
    )


@router.get("/supplier-aliases", response_model=list[dict[str, Any]])
def list_supplier_aliases_endpoint(
    supplier_id: str | None = Query(default=None),
    _user: CurrentUser = Depends(require_staff),
):
    """Staff-only: list supplier identity aliases."""
    return factory_quotation_service.list_supplier_aliases(supplier_id=supplier_id)


@router.get("/{quotation_id}", response_model=dict[str, Any])
def get_factory_quotation_detail_endpoint(
    quotation_id: str,
    _user: CurrentUser = Depends(require_staff),
):
    """Staff-only: retrieve full quotation detail bundle (documents, revisions, extraction, reviews)."""
    return factory_quotation_service.get_factory_quotation_detail(quotation_id)


@router.post("", response_model=dict[str, Any], status_code=status.HTTP_201_CREATED)
def create_factory_quotation_endpoint(
    payload: FactoryQuotationCreate,
    user: CurrentUser = Depends(require_staff),
):
    """Staff-only: register a factory quotation strictly tied to an existing RFQ project."""
    return factory_quotation_service.create_factory_quotation(user, payload)


@router.post("/{quotation_id}/documents", response_model=dict[str, Any], status_code=status.HTTP_201_CREATED)
async def upload_quote_document_endpoint(
    quotation_id: str,
    file: UploadFile = File(...),
    user: CurrentUser = Depends(require_staff),
):
    """Staff-only: upload and store original supplier quotation document with sha256 checksum."""
    if not file.filename:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Filename is required.")
    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_QUOTE_EXTENSIONS:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Unsupported quotation file format '{ext}'. Allowed extensions: {', '.join(sorted(ALLOWED_QUOTE_EXTENSIONS))}",
        )

    content = await file.read()
    if not content:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Quotation document cannot be empty.")
    if len(content) > MAX_QUOTE_FILE_SIZE:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File exceeds maximum 25MB limit")

    return factory_quotation_service.upload_quote_document(
        user=user,
        quotation_id=quotation_id,
        filename=file.filename,
        mime_type=file.content_type,
        file_bytes=content,
    )


@router.post("/{quotation_id}/revisions", response_model=dict[str, Any], status_code=status.HTTP_201_CREATED)
def add_quotation_revision_endpoint(
    quotation_id: str,
    payload: FactoryQuoteRevisionCreate,
    user: CurrentUser = Depends(require_staff),
):
    """Staff-only: append an immutable supplier revision with commercial and line item breakdown."""
    return factory_quotation_service.add_quotation_revision(user, quotation_id, payload)


@router.post("/revisions/{revision_id}/extraction-runs", response_model=dict[str, Any], status_code=status.HTTP_201_CREATED)
def run_revision_extraction_endpoint(
    revision_id: str,
    payload: FactoryQuoteExtractionRequest,
    user: CurrentUser = Depends(require_staff),
):
    """Staff-only: run quote extraction on an uploaded document and persist field evidence."""
    return factory_quotation_service.run_revision_extraction(user, revision_id, payload)


@router.post("/revisions/{revision_id}/reviews", response_model=dict[str, Any], status_code=status.HTTP_201_CREATED)
def record_review_event_endpoint(
    revision_id: str,
    payload: FactoryQuoteReviewCreate,
    user: CurrentUser = Depends(require_staff),
):
    """Staff-only: record an immutable human audit review of the quote extraction/terms."""
    return factory_quotation_service.record_review_event(user, revision_id, payload)


@router.post("/supplier-aliases", response_model=dict[str, Any], status_code=status.HTTP_201_CREATED)
def confirm_supplier_alias_endpoint(
    payload: FactoryQuoteSupplierAliasCreate,
    admin_user: CurrentUser = Depends(require_admin),
):
    """Admin-only: confirm a supplier alias mapping to deduplicate factory identities."""
    return factory_quotation_service.confirm_supplier_alias(admin_user, payload)
