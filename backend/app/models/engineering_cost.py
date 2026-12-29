from __future__ import annotations

import re
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.services.engineering_cost_engine import COST_CATEGORIES


class EngineeringComponentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    component_id: str = Field(min_length=1, max_length=120)
    category: Literal[
        "mold_steel",
        "mold_base",
        "cnc_machining",
        "edm",
        "wire_cutting",
        "heat_treatment",
        "standard_components",
        "hot_runner",
        "mechanisms",
        "cooling_ejection",
        "finishing",
        "assembly",
        "trials_validation",
        "inspection_qc",
        "packaging",
    ]
    item_code: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=500)
    manufacturing_operation: str | None = Field(default=None, max_length=200)
    applicability: Literal["applicable", "not_applicable"]
    quantity: Decimal | None = Field(default=None, ge=0)
    unit: str = Field(min_length=1, max_length=40)
    input_status: Literal["CONFIRMED", "INFERRED", "UNKNOWN"]
    source_type: Literal[
        "rfq_field",
        "customer_drawing",
        "supplier_verified",
        "operator_verified",
        "engineering_assumption",
        "ai_extracted",
        "ai_inferred",
        "calculated",
    ] | None = None
    source_reference: str | None = Field(default=None, max_length=500)
    source_page: str | None = Field(default=None, max_length=80)
    explanation: str | None = Field(default=None, max_length=1000)
    not_applicable_reason: str | None = Field(default=None, max_length=500)
    scope_keys: list[str] = Field(default_factory=list)

    @field_validator("scope_keys")
    @classmethod
    def normalize_scope_keys(cls, value: list[str]) -> list[str]:
        normalized = [key.strip().lower() for key in value]
        if any(not re.fullmatch(r"[a-z0-9][a-z0-9._:-]*", key) for key in normalized):
            raise ValueError("scope_keys must use canonical lowercase ASCII identifiers.")
        if len(normalized) != len(set(normalized)):
            raise ValueError("scope_keys must be unique after normalization.")
        return normalized

    @model_validator(mode="after")
    def validate_evidence(self) -> "EngineeringComponentInput":
        if self.category in {"mold_steel", "mold_base", "cnc_machining"} and self.applicability != "applicable":
            raise ValueError(f"{self.category} cannot be marked not applicable.")
        if self.applicability == "applicable" and self.quantity is None and self.input_status != "UNKNOWN":
            raise ValueError("Applicable components require a quantity unless input status is UNKNOWN.")
        if self.applicability == "not_applicable" and not self.not_applicable_reason:
            raise ValueError("Not-applicable components require a reason.")
        if self.applicability == "not_applicable" and self.quantity is not None:
            raise ValueError("Not-applicable components cannot have a quantity.")
        if self.applicability == "applicable" and not self.scope_keys:
            raise ValueError("Applicable components require explicit scope keys for double-counting controls.")
        if len(self.scope_keys) != len(set(self.scope_keys)):
            raise ValueError("scope_keys must be unique within a component.")
        if self.input_status == "CONFIRMED" and (
            self.source_type not in {"rfq_field", "customer_drawing", "supplier_verified", "operator_verified"}
            or not self.source_reference
        ):
            raise ValueError("Confirmed inputs require source type and source reference.")
        if self.source_type in {"ai_extracted", "ai_inferred", "engineering_assumption", "calculated"} and self.input_status == "CONFIRMED":
            raise ValueError("AI-derived, assumed, or calculated inputs cannot be marked confirmed.")
        if self.quantity == 0 and not self.explanation:
            raise ValueError("Zero quantities require an explicit explanation.")
        if self.category in {"mold_steel", "mold_base", "cnc_machining"} and self.quantity == 0:
            raise ValueError(f"{self.category} quantity must be greater than zero.")
        return self


class EngineeringCostRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    region_code: str = Field(min_length=2, max_length=16)
    components: list[EngineeringComponentInput] = Field(default_factory=list)
    required_categories: list[str] = Field(default_factory=lambda: list(COST_CATEGORIES))

    @model_validator(mode="after")
    def validate_categories(self) -> "EngineeringCostRequest":
        unknown = set(self.required_categories) - set(COST_CATEGORIES)
        if unknown:
            raise ValueError(f"Unknown required categories: {', '.join(sorted(unknown))}")
        if set(self.required_categories) != set(COST_CATEGORIES):
            raise ValueError("Every cost category must be priced or explicitly marked not applicable.")
        ids = [component.component_id for component in self.components]
        if len(ids) != len(set(ids)):
            raise ValueError("component_id values must be unique.")
        return self


class EngineeringRateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: Literal[
        "mold_steel",
        "mold_base",
        "cnc_machining",
        "edm",
        "wire_cutting",
        "heat_treatment",
        "standard_components",
        "hot_runner",
        "mechanisms",
        "cooling_ejection",
        "finishing",
        "assembly",
        "trials_validation",
        "inspection_qc",
        "packaging",
    ]
    item_code: str = Field(min_length=1, max_length=120)
    unit: str = Field(min_length=1, max_length=40)
    unit_rate: Decimal = Field(gt=0)
    currency: str = Field(min_length=3, max_length=3)
    region_code: str = Field(min_length=1, max_length=16)
    evidence_type: Literal[
        "manufacturer_rate_sheet",
        "material_invoice",
        "machine_rate_card",
        "component_supplier_quote",
        "internal_verified_rate",
        "other",
    ]
    source: str = Field(min_length=1, max_length=200)
    source_reference: str = Field(min_length=1, max_length=500)
    source_date: date
    effective_from: date
    effective_to: date | None = None
    version: str = Field(min_length=1, max_length=80)
    assumptions: str | None = Field(default=None, max_length=2000)


class EngineeringRateApprovalIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=5, max_length=1000)

    @model_validator(mode="after")
    def validate_reason(self) -> "EngineeringRateApprovalIn":
        if len(self.reason.strip()) < 5:
            raise ValueError("Approval reason must contain at least five non-whitespace characters.")
        return self


class EngineeringFxObservationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_currency: str = Field(min_length=3, max_length=3)
    quote_currency: str = Field(min_length=3, max_length=3)
    exchange_rate: Decimal = Field(gt=0)
    rate_direction: Literal["quote_per_base"] = "quote_per_base"
    observed_at: datetime
    effective_date: date
    effective_to: date | None = None
    source: str = Field(min_length=1, max_length=200)
    source_reference: str = Field(min_length=1, max_length=500)
    retrieved_at: datetime
    rate_type: Literal["reference", "market", "user_confirmed", "other"]
    source_version: str = Field(min_length=1, max_length=80)

    @model_validator(mode="after")
    def validate_pair(self) -> "EngineeringFxObservationIn":
        if self.base_currency.upper() == self.quote_currency.upper():
            raise ValueError("FX base and quote currencies must differ.")
        if self.effective_to and self.effective_to < self.effective_date:
            raise ValueError("FX effective_to must not be earlier than effective_date.")
        if self.observed_at.utcoffset() is None or self.retrieved_at.utcoffset() is None:
            raise ValueError("FX observed_at and retrieved_at must include a timezone.")
        if self.retrieved_at < self.observed_at:
            raise ValueError("FX retrieved_at cannot precede observed_at.")
        if self.retrieved_at > datetime.now(timezone.utc):
            raise ValueError("FX retrieved_at cannot be in the future.")
        return self
