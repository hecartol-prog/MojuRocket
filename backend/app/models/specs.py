from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Dimensions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    length_mm: float | None = None
    width_mm: float | None = None
    height_mm: float | None = None


_TRUE_TOKENS = {"yes", "true", "1", "si", "sí", "oui", "sim", "ja", "да"}
_FALSE_TOKENS = {"no", "false", "0", "non", "não", "nein", "нет"}
_EMPTY_TOKENS = {"", "unsure", "unknown", "not_sure", "not sure"}


def _coerce_optional_int(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("integer field cannot be boolean")
    if isinstance(value, str):
        trimmed = value.strip()
        if trimmed.lower() in _EMPTY_TOKENS:
            return None
        if trimmed.isdigit() or (trimmed.startswith("-") and trimmed[1:].isdigit()):
            return int(trimmed)
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _coerce_optional_bool(value: Any) -> Any:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in {0, 1}:
        return bool(value)
    if isinstance(value, str):
        trimmed = value.strip().lower()
        if trimmed in _EMPTY_TOKENS:
            return None
        if trimmed in _TRUE_TOKENS:
            return True
        if trimmed in _FALSE_TOKENS:
            return False
    return value


class InjectionMoldSpecification(BaseModel):
    """Process-specific RFQ specification. Missing values must be null, never invented."""

    model_config = ConfigDict(extra="forbid")

    part_name: str | None = None
    part_number: str | None = None
    plastic_material: str | None = None
    color: str | None = None
    annual_volume: int | None = None
    order_quantity: int | None = None
    cavity_count: int | None = None
    mold_steel: str | None = None
    mold_class: str | None = None
    mold_life: str | None = None
    part_dimensions: Dimensions | None = None
    estimated_part_weight_g: float | None = None
    surface_finish: str | None = None
    texture: str | None = None
    hot_runner: bool | None = None
    hot_runner_brand: str | None = None
    slides: int | None = None
    lifters: int | None = None
    inserts: int | None = None
    undercuts: bool | None = None
    tolerance: str | None = None
    gd_and_t: bool | None = None
    wall_thickness_mm: float | None = None
    secondary_operations: list[str] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    delivery_requirements: str | None = None
    special_requirements: str | None = None

    # Structured RFQ intake — optional commercial / technical fields.
    # Enum keys are English and language-neutral; UI labels are localized.
    # None means unknown / not sure, never a fabricated value.
    industry: str | None = None
    production_period: str | None = None
    tool_completion_date: str | None = None
    destination_country: str | None = None
    target_delivery_date: str | None = None
    project_notes: str | None = None
    mold_life_shots: int | None = None
    mold_life_band: str | None = None
    mold_life_priority: str | None = None
    cavity_requirement: str | None = None
    family_mold: bool | None = None
    family_part_count: int | None = None
    family_part_references: str | None = None
    mold_construction: str | None = None
    runner_system: str | None = None
    hot_runner_gate_type: str | None = None
    hot_runner_drop_count: int | None = None
    cold_runner_type: str | None = None
    steel_preference: str | None = None
    steel_other: str | None = None
    material_grade: str | None = None
    resin_brand: str | None = None
    filled: bool | None = None
    glass_fiber_pct: float | None = None
    flame_retardant: bool | None = None
    corrosive_material: bool | None = None
    abrasive_material: bool | None = None
    cosmetic_part: bool | None = None
    visible_surface: bool | None = None
    class_a_surface: bool | None = None
    optical_requirements: bool | None = None
    tight_tolerances: bool | None = None
    threads: bool | None = None
    unscrewing: bool | None = None
    side_actions: bool | None = None
    gate_type: str | None = None
    gate_location: str | None = None
    ejection_type: str | None = None
    appearance_level: str | None = None
    weld_line_restriction: str | None = None
    sink_mark_restriction: str | None = None
    flash_tolerance: str | None = None
    polish_requirement: str | None = None
    has_supplier_quote: bool | None = None
    quote_notes: str | None = None
    customer_priorities: list[str] = Field(default_factory=list)
    buyer_confirmed_review: bool | None = None

    @field_validator(
        "annual_volume",
        "order_quantity",
        "cavity_count",
        "mold_life_shots",
        "family_part_count",
        "hot_runner_drop_count",
        "slides",
        "lifters",
        "inserts",
        mode="before",
    )
    @classmethod
    def _int_fields(cls, value: Any) -> Any:
        return _coerce_optional_int(value)

    @field_validator(
        "hot_runner",
        "family_mold",
        "filled",
        "flame_retardant",
        "corrosive_material",
        "abrasive_material",
        "cosmetic_part",
        "visible_surface",
        "class_a_surface",
        "optical_requirements",
        "tight_tolerances",
        "undercuts",
        "threads",
        "unscrewing",
        "side_actions",
        "gd_and_t",
        "has_supplier_quote",
        "buyer_confirmed_review",
        mode="before",
    )
    @classmethod
    def _bool_fields(cls, value: Any) -> Any:
        return _coerce_optional_bool(value)

    def missing_critical_fields(self) -> list[str]:
        critical = [
            ("part_name", self.part_name),
            ("plastic_material", self.plastic_material),
            ("annual_volume", self.annual_volume),
            ("cavity_count", self.cavity_count),
            ("mold_steel", self.mold_steel),
            ("part_dimensions", self.part_dimensions),
            ("estimated_part_weight_g", self.estimated_part_weight_g),
        ]
        missing: list[str] = []
        for name, value in critical:
            if value is None:
                missing.append(name)
            elif name == "part_dimensions" and isinstance(value, Dimensions):
                if value.length_mm is None and value.width_mm is None and value.height_mm is None:
                    missing.append(name)
        return missing


def specification_from_payload(data: dict[str, Any] | None) -> InjectionMoldSpecification:
    """Validate a buyer or extraction payload, ignoring unknown keys instead of 400-ing."""
    if not data:
        return InjectionMoldSpecification()
    allowed = InjectionMoldSpecification.model_fields
    cleaned: dict[str, Any] = {}
    for key, value in data.items():
        if key not in allowed:
            continue
        if key == "part_dimensions" and isinstance(value, dict):
            dim_allowed = Dimensions.model_fields
            cleaned[key] = {inner: value[inner] for inner in value if inner in dim_allowed}
        else:
            cleaned[key] = value
    return InjectionMoldSpecification.model_validate(cleaned)


class CostBenchmark(BaseModel):
    estimate_type: str = "REFERENCE_SHOULD_COST"
    currency: str = "USD"
    low_amount: float
    target_amount: float
    high_amount: float
    confidence: float
    complexity: str
    cost_drivers: list[str]
    assumptions: list[str]
    missing_information: list[str]
    red_flags: list[str]
    engine_version: str = "injection_mold_v1"
    disclaimer: str = (
        "This is a MUJU Rocket reference estimate based on the available RFQ information. "
        "It is not a supplier quotation."
    )
    input_parameters: dict[str, Any] = Field(default_factory=dict)
    calculation_factors: dict[str, Any] = Field(default_factory=dict)


class QuoteLineItem(BaseModel):
    category: str
    amount: float | None = None
    inclusion: str = "unknown"
    original_text: str | None = None
    confidence: float | None = None


class NormalizedQuote(BaseModel):
    currency: str = "USD"
    mold_price: float | None = None
    part_price: float | None = None
    material: str | None = None
    steel: str | None = None
    cavities: int | None = None
    hot_runner: str | None = None
    included_operations: list[str] = Field(default_factory=list)
    excluded_operations: list[str] = Field(default_factory=list)
    surface_treatment: str | None = None
    texture: str | None = None
    inspection: str | None = None
    packaging: str | None = None
    lead_time_days: int | None = None
    payment_terms: str | None = None
    warranty: str | None = None
    tooling_life: str | None = None
    certifications: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    exceptions: list[str] = Field(default_factory=list)
    anomalies: list[dict[str, Any]] = Field(default_factory=list)
    line_items: list[QuoteLineItem] = Field(default_factory=list)
    original_currency: str | None = None
    original_text_excerpt: str | None = None
    field_confidence: dict[str, Any] = Field(default_factory=dict)
    normalization_model: str | None = None
