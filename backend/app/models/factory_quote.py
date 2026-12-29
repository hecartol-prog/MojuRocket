from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional
from pydantic import BaseModel, Field


class FactoryQuoteDocumentCreate(BaseModel):
    storage_path: str
    original_filename: str
    mime_type: str
    byte_size: int
    sha256_checksum: str


class FactoryQuoteLineItemCreate(BaseModel):
    line_index: int = 0
    item_type: str = "mold"
    description: str
    quantity: float = 1.0
    unit: str = "pcs"
    unit_price: float = 0.0
    total_amount: float = 0.0
    currency: str = Field(..., min_length=3, max_length=3)
    notes: Optional[str] = None


class FactoryQuoteRevisionCreate(BaseModel):
    document_id: Optional[str] = None
    quote_date: Optional[date] = None
    received_date: Optional[date] = None
    currency: str = Field(..., min_length=3, max_length=3)
    total_quote_amount: Optional[float] = None
    mold_price: Optional[float] = None
    part_price: Optional[float] = None
    lead_time_days: Optional[int] = None
    payment_terms: Optional[str] = None
    delivery_terms: Optional[str] = None
    warranty_terms: Optional[str] = None
    validity_days: Optional[int] = None
    line_items: list[FactoryQuoteLineItemCreate] = Field(default_factory=list)


class FactoryQuotationCreate(BaseModel):
    rfq_project_id: str
    company_id: Optional[str] = None
    supplier_id: Optional[str] = None
    supplier_name_raw: str
    external_quote_reference: Optional[str] = None
    currency: str = Field(..., min_length=3, max_length=3)
    initial_revision: Optional[FactoryQuoteRevisionCreate] = None


class FactoryQuoteReviewCreate(BaseModel):
    decision: str = Field(..., pattern="^(accepted|corrected|rejected)$")
    verified_fields: dict[str, Any] = Field(default_factory=dict)
    review_notes: Optional[str] = None


class FactoryQuoteSupplierAliasCreate(BaseModel):
    supplier_id: str
    alias_name: str
    notes: Optional[str] = None


class FactoryQuoteExtractionRequest(BaseModel):
    document_id: str
    parser_type: str = Field(default="heuristic", pattern="^(heuristic|llm|ocr_llm|manual_import)$")
    raw_text_override: Optional[str] = None
