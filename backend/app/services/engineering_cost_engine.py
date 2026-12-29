from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, time, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from functools import wraps
from typing import Any, Callable, TypeVar, cast


ENGINE_NAME = "moju_injection_mold_engine"
ENGINE_VERSION = "injection_mold_engine_v1"
RULES_VERSION = "ledger_rules_v1"
CALCULATION_CONFIG_VERSION = "ledger_config_v1"
BASE_CURRENCY = "USD"
MONEY_QUANTUM = Decimal("0.01")
DECIMAL_PRECISION = 28
ROUNDING_POLICY = {
    "decimal_precision": DECIMAL_PRECISION,
    "mode": "ROUND_HALF_UP",
    "line_quantum": "0.01",
    "line_rounding": "each extended line is rounded before summation",
    "total_rounding": "sum rounded line amounts, then round to 0.01",
}
_CalculationFunction = TypeVar("_CalculationFunction", bound=Callable[..., Any])


def _fixed_decimal_context(function: _CalculationFunction) -> _CalculationFunction:
    @wraps(function)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        with localcontext() as context:
            context.prec = DECIMAL_PRECISION
            context.rounding = ROUND_HALF_UP
            return function(*args, **kwargs)

    return cast(_CalculationFunction, wrapped)

COST_CATEGORIES = (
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
)


def _decimal(value: Any, label: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be a finite decimal value.") from exc
    if not result.is_finite():
        raise ValueError(f"{label} must be a finite decimal value.")
    return result


def _money(value: Decimal) -> Decimal:
    return value.quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)


def _money_text(value: Decimal | None) -> str | None:
    return str(_money(value)) if value is not None else None


def _decimal_text(value: Decimal) -> str:
    return format(value.normalize(), "f")


def _iso(value: Any) -> str | None:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return str(value) if value is not None else None


def _aware_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _fx_conversion(
    currency: str,
    as_of: date,
    observations: list[dict[str, Any]],
) -> tuple[Decimal | None, dict[str, Any] | None, str | None]:
    currency = currency.upper()
    if currency == BASE_CURRENCY:
        return Decimal("1"), None, None

    candidates: list[tuple[date, datetime, dict[str, Any], bool]] = []
    calculation_cutoff = datetime.combine(as_of, time.max, tzinfo=timezone.utc)
    for row in observations:
        base = str(row.get("base_currency") or "").upper()
        quote = str(row.get("quote_currency") or "").upper()
        try:
            effective = date.fromisoformat(str(row["effective_date"])[:10])
        except (KeyError, TypeError, ValueError):
            continue
        retrieved_at = _aware_datetime(row.get("retrieved_at"))
        if retrieved_at is None or retrieved_at > calculation_cutoff:
            continue
        end_raw = row.get("effective_to")
        try:
            effective_to = date.fromisoformat(str(end_raw)[:10]) if end_raw else None
        except ValueError:
            continue
        if effective > as_of or (effective_to is not None and effective_to < as_of):
            continue
        if not (base == BASE_CURRENCY and quote == currency or base == currency and quote == BASE_CURRENCY):
            continue
        try:
            rate = _decimal(row.get("exchange_rate"), "exchange_rate")
        except ValueError:
            continue
        if rate <= 0 or row.get("rate_direction") != "quote_per_base":
            continue
        candidates.append((effective, retrieved_at, row, base == BASE_CURRENCY))

    if not candidates:
        return None, None, f"No dated, valid FX observation converts {currency} to {BASE_CURRENCY} as of {as_of.isoformat()}."

    best_rank = max((item[0], item[1]) for item in candidates)
    best_candidates = [
        item for item in candidates
        if (item[0], item[1]) == best_rank
    ]
    if len(best_candidates) != 1:
        raise ValueError(f"Ambiguous FX observations convert {currency} to {BASE_CURRENCY} as of {as_of.isoformat()}.")
    _effective, _retrieved, chosen, usd_is_base = best_candidates[0]
    rate = _decimal(chosen["exchange_rate"], "exchange_rate")
    factor = Decimal("1") / rate if usd_is_base else rate
    snapshot = {
        "id": chosen.get("id"),
        "base_currency": str(chosen["base_currency"]).upper(),
        "quote_currency": str(chosen["quote_currency"]).upper(),
        "exchange_rate": str(rate),
        "rate_direction": chosen["rate_direction"],
        "observed_at": _iso(chosen.get("observed_at")),
        "effective_date": _iso(chosen.get("effective_date")),
        "effective_to": _iso(chosen.get("effective_to")),
        "source": chosen.get("source"),
        "source_reference": chosen.get("source_reference"),
        "source_version": chosen.get("source_version"),
        "retrieved_at": _iso(chosen.get("retrieved_at")),
        "rate_type": chosen.get("rate_type"),
        "usd_per_currency_unit": str(factor),
    }
    return factor, snapshot, None


def _select_rate(
    item: dict[str, Any],
    rates: list[dict[str, Any]],
    region_code: str,
    as_of: date,
) -> dict[str, Any] | None:
    matches: list[tuple[tuple[bool, date, date], dict[str, Any]]] = []
    for rate in rates:
        try:
            source_date = date.fromisoformat(str(rate["source_date"])[:10])
            starts = date.fromisoformat(str(rate["effective_from"])[:10])
            ends = date.fromisoformat(str(rate["effective_to"])[:10]) if rate.get("effective_to") else None
        except (KeyError, TypeError, ValueError):
            continue
        if (
            rate.get("category") == item["category"]
            and rate.get("item_code") == item["item_code"]
            and starts <= as_of
            and source_date <= as_of
            and (ends is None or ends >= as_of)
            and rate.get("active") is True
            and str(rate.get("region_code") or "").upper() in {region_code.upper(), "*"}
        ):
            matches.append((
                (
                    str(rate.get("region_code") or "").upper() == region_code.upper(),
                    starts,
                    source_date,
                ),
                rate,
            ))
    if not matches:
        return None
    best_rank = max(rank for rank, _rate in matches)
    best_matches = [rate for rank, rate in matches if rank == best_rank]
    if len(best_matches) != 1:
        raise ValueError(
            f"Ambiguous active rates match {item['category']}/{item['item_code']} "
            f"in {region_code} for {as_of.isoformat()}; deactivate or supersede competing rate versions."
        )
    return best_matches[0]


def _quantity_in_rate_unit(quantity: Decimal, source_unit: str, rate_unit: str) -> Decimal:
    normalized_source = source_unit.strip().lower()
    normalized_rate = rate_unit.strip().lower()
    if normalized_source == normalized_rate:
        return quantity
    conversions: dict[str, tuple[str, Decimal]] = {
        "g": ("mass", Decimal("0.001")),
        "kg": ("mass", Decimal("1")),
        "mm": ("length", Decimal("0.001")),
        "m": ("length", Decimal("1")),
        "minute": ("time", Decimal("1") / Decimal("60")),
        "minutes": ("time", Decimal("1") / Decimal("60")),
        "hour": ("time", Decimal("1")),
        "hours": ("time", Decimal("1")),
        "each": ("count", Decimal("1")),
        "piece": ("count", Decimal("1")),
        "pieces": ("count", Decimal("1")),
        "unit": ("count", Decimal("1")),
    }
    source = conversions.get(normalized_source)
    target = conversions.get(normalized_rate)
    if source and target and source[0] == target[0]:
        return quantity * source[1] / target[1]
    raise ValueError(f"Unsupported unit conversion from {source_unit} to {rate_unit}.")


@_fixed_decimal_context
def calculate_engineering_estimate(
    *,
    specification: dict[str, Any],
    specification_provenance: dict[str, Any] | None,
    components: list[dict[str, Any]],
    required_categories: list[str],
    rates: list[dict[str, Any]],
    fx_observations: list[dict[str, Any]],
    region_code: str,
    calculation_date: date | None = None,
    application_version: str = "0.1.0",
    git_sha: str = "unknown",
    build_time: str | None = None,
) -> dict[str, Any]:
    """Calculate an immutable, evidence-aware manufacturing cost ledger.

    The engine never derives manufacturing quantities from incomplete RFQ
    data. Quantities must arrive as traceable engineering inputs.
    """
    as_of = calculation_date or date.today()
    if not region_code.strip():
        raise ValueError("A manufacturing region is required.")
    unknown_categories = sorted(set(required_categories) - set(COST_CATEGORIES))
    if unknown_categories:
        raise ValueError(f"Unknown required cost categories: {', '.join(unknown_categories)}")

    seen_scope_keys: dict[str, str] = {}
    for item in components:
        scope_keys = item.get("scope_keys") or []
        if item.get("applicability") == "applicable" and not scope_keys:
            raise ValueError(f"Explicit scope keys are required for {item['component_id']}.")
        for scope_key in scope_keys:
            owner = seen_scope_keys.get(scope_key)
            if owner:
                raise ValueError(
                    f"Duplicate cost scope '{scope_key}' is claimed by {owner} and {item['component_id']}."
                )
            seen_scope_keys[scope_key] = item["component_id"]

    input_categories = {item.get("category") for item in components}
    missing_categories = sorted(set(required_categories) - input_categories)
    missing_data = [f"Engineering applicability or quantity is not established for {category}." for category in missing_categories]
    ledger: list[dict[str, Any]] = []
    rate_snapshots: list[dict[str, Any]] = []
    rate_snapshot_ids: set[str] = set()
    fx_snapshots: dict[str, dict[str, Any]] = {}
    provisional_reasons: list[str] = []
    all_amounts_available = not missing_categories
    if not git_sha or git_sha.strip().lower() in {"unknown", "none", "null"}:
        provisional_reasons.append("The application build identifier is unavailable; this estimate is not fully reproducible.")

    for item in components:
        category = item.get("category")
        if category not in COST_CATEGORIES:
            raise ValueError(f"Unknown cost category: {category}")
        applicability = item.get("applicability")
        if applicability == "not_applicable":
            ledger.append({
                "component_id": item["component_id"],
                "category": category,
                "description": item["description"],
                "applicability": applicability,
                "not_applicable_reason": item["not_applicable_reason"],
                "input_status": item["input_status"],
                "input_source_type": item.get("source_type"),
                "input_source_reference": item.get("source_reference"),
                "amount_status": (
                    "confirmed_not_applicable"
                    if str(item["input_status"]).lower() == "confirmed"
                    else "provisional"
                ),
                "amount": None,
                "currency": BASE_CURRENCY,
                "status": "not_applicable",
            })
            if str(item["input_status"]).lower() != "confirmed":
                provisional_reasons.append(f"{item['component_id']} non-applicability is not confirmed.")
            continue

        quantity_raw = item.get("quantity")
        if quantity_raw is None:
            missing_data.append(f"Quantity for {item['component_id']} is unknown.")
            all_amounts_available = False
            ledger.append({
                "component_id": item["component_id"],
                "category": category,
                "description": item["description"],
                "applicability": applicability,
                "quantity": None,
                "unit": item["unit"],
                "input_status": item["input_status"],
                "input_source_type": item.get("source_type"),
                "input_source_reference": item.get("source_reference"),
                "explanation": item.get("explanation"),
                "amount": None,
                "currency": BASE_CURRENCY,
                "amount_status": "insufficient",
                "status": "missing_quantity",
            })
            continue

        quantity = _decimal(quantity_raw, f"{item['component_id']}.quantity")
        if quantity < 0:
            raise ValueError(f"Quantity for {item['component_id']} cannot be negative.")
        rate = _select_rate(item, rates, region_code, as_of)
        if rate is None:
            missing_data.append(f"No active, effective rate matches {item['category']}/{item['item_code']} in {region_code} for {as_of.isoformat()}.")
            all_amounts_available = False
            ledger.append({
                "component_id": item["component_id"],
                "category": category,
                "description": item["description"],
                "applicability": applicability,
                "quantity": str(quantity),
                "unit": item["unit"],
                "unit_rate": None,
                "extended_amount": None,
                "currency": None,
                "input_status": item["input_status"],
                "amount_status": "insufficient",
                "input_source_type": item.get("source_type"),
                "input_source_reference": item.get("source_reference"),
                "explanation": item.get("explanation"),
                "status": "missing_rate",
            })
            continue
        rate_snapshot = {
            "id": rate.get("id"),
            "category": rate.get("category"),
            "item_code": rate.get("item_code"),
            "unit": rate.get("unit"),
            "unit_rate": str(rate.get("unit_rate")),
            "currency": str(rate.get("currency") or "").upper(),
            "region_code": rate.get("region_code"),
            "evidence_type": rate.get("evidence_type"),
            "source": rate.get("source"),
            "source_reference": rate.get("source_reference"),
            "source_date": _iso(rate.get("source_date")),
            "effective_from": _iso(rate.get("effective_from")),
            "effective_to": _iso(rate.get("effective_to")),
            "approval_status": rate.get("approval_status"),
            "approved_by": rate.get("approved_by"),
            "approved_at": _iso(rate.get("approved_at")),
            "approval_reason": rate.get("approval_reason"),
            "version": rate.get("version"),
            "active": rate.get("active"),
            "assumptions": rate.get("assumptions"),
        }
        rate_snapshot_id = str(rate.get("id") or "")
        if rate_snapshot_id not in rate_snapshot_ids:
            rate_snapshots.append(rate_snapshot)
            rate_snapshot_ids.add(rate_snapshot_id)
        if rate.get("approval_status") == "rejected":
            missing_data.append(f"Rate for {item['component_id']} is rejected and cannot be used.")
            all_amounts_available = False
            ledger.append({
                "component_id": item["component_id"],
                "category": category,
                "description": item["description"],
                "quantity": str(quantity),
                "unit": item["unit"],
                "unit_rate": None,
                "extended_amount": None,
                "currency": None,
                "input_status": item["input_status"],
                "amount_status": "insufficient",
                "status": "rejected_rate",
            })
            continue

        rate_currency = str(rate.get("currency") or "").upper()
        if not rate_currency:
            missing_data.append(f"Rate for {item['component_id']} has no currency.")
            all_amounts_available = False
            continue
        conversion, fx_snapshot, fx_error = _fx_conversion(rate_currency, as_of, fx_observations)
        if fx_error or conversion is None:
            missing_data.append(fx_error or f"FX conversion unavailable for {rate_currency}.")
            all_amounts_available = False
            ledger.append({
                "component_id": item["component_id"],
                "category": category,
                "description": item["description"],
                "quantity": str(quantity),
                "unit": item["unit"],
                "unit_rate": str(rate.get("unit_rate")),
                "currency": rate_currency,
                "amount": None,
                "input_status": item["input_status"],
                "amount_status": "insufficient",
                "status": "missing_fx",
            })
            continue

        raw_unit_rate = _decimal(rate.get("unit_rate"), f"{item['component_id']}.unit_rate")
        if raw_unit_rate < 0:
            raise ValueError(f"Rate for {item['component_id']} cannot be negative.")
        converted_quantity = _quantity_in_rate_unit(quantity, item["unit"], str(rate["unit"]))
        converted_unit_rate = raw_unit_rate * conversion
        extended = _money(converted_quantity * converted_unit_rate)
        if fx_snapshot:
            fx_snapshots[str(fx_snapshot["id"])] = fx_snapshot
        if rate.get("approval_status") != "approved":
            provisional_reasons.append(f"Rate {rate['item_code']} is {rate.get('approval_status') or 'unapproved'}.")
        if str(item.get("input_status") or "").lower() != "confirmed":
            provisional_reasons.append(f"Input for {item['component_id']} is {item.get('input_status')}.")
        if item.get("source_type") in {"ai_extracted", "ai_inferred", "engineering_assumption", "calculated"} and str(item.get("input_status") or "").lower() == "confirmed":
            raise ValueError(f"Non-authoritative input {item['component_id']} cannot be marked confirmed.")

        ledger.append({
            "component_id": item["component_id"],
            "category": category,
            "description": item["description"],
            "manufacturing_operation": item.get("manufacturing_operation"),
            "applicability": applicability,
            "quantity": str(quantity),
            "unit": item["unit"],
            "rate_quantity": str(converted_quantity),
            "rate_unit": rate["unit"],
            "unit_rate": _decimal_text(converted_unit_rate),
            "source_unit_rate": str(raw_unit_rate),
            "source_currency": rate_currency,
            "extended_amount": _money_text(extended),
            "currency": BASE_CURRENCY,
            "rate_source": rate.get("source"),
            "rate_source_reference": rate.get("source_reference"),
            "rate_effective_from": _iso(rate.get("effective_from")),
            "rate_version": rate.get("version"),
            "rate_approval_status": rate.get("approval_status"),
            "rate_id": rate.get("id"),
            "fx_observation_id": fx_snapshot.get("id") if fx_snapshot else None,
            "input_status": item["input_status"],
            "input_source_type": item.get("source_type"),
            "input_source_reference": item.get("source_reference"),
            "input_source_page": item.get("source_page"),
            "explanation": item.get("explanation"),
            "scope_keys": item.get("scope_keys") or [],
            "rate_evidence_type": rate.get("evidence_type"),
            "amount_status": (
                "confirmed"
                if str(item.get("input_status") or "").lower() == "confirmed"
                and rate.get("approval_status") == "approved"
                else "configured"
                if str(item.get("input_status") or "").lower() == "confirmed"
                and rate.get("approval_status") in {"unverified", "unapproved"}
                else "provisional"
            ),
            "status": "priced",
        })

    total = None
    if all_amounts_available:
        total = _money(sum(
            (_decimal(row["extended_amount"], "extended_amount") for row in ledger if row.get("extended_amount") is not None),
            Decimal("0"),
        ))

    if total is None:
        eligibility = "INSUFFICIENT DATA"
        reasons = list(dict.fromkeys(missing_data))
    elif provisional_reasons:
        eligibility = "PROVISIONAL"
        reasons = list(dict.fromkeys(provisional_reasons))
    else:
        eligibility = "CALCULABLE"
        reasons = []

    snapshot = {
        "engine_name": ENGINE_NAME,
        "engine_version": ENGINE_VERSION,
        "rules_version": RULES_VERSION,
        "calculation_config_version": CALCULATION_CONFIG_VERSION,
        "calculation_policy": {
            "formula": "extended_amount = round_half_up(convert(quantity, rate_unit) * unit_rate * fx_to_usd, 0.01); total = sum(rounded priced lines)",
            "base_currency": BASE_CURRENCY,
            "rounding": ROUNDING_POLICY,
            "rate_selection": "exact item/category and applicable effective/source dates; exact region before global; latest effective_from then latest source_date; equal-priority matches are rejected as ambiguous",
            "fx_selection": "latest effective_date then latest retrieved_at among valid USD pairs; equal-priority matches are rejected as ambiguous",
            "unit_conversion_version": "explicit_supported_units_v1",
        },
        "application_version": application_version,
        "git_sha": git_sha,
        "build_time": build_time,
        "calculation_date": as_of.isoformat(),
        "region_code": region_code.upper(),
        "currency": BASE_CURRENCY,
        "specification": specification,
        "specification_provenance": specification_provenance or {},
        "engineering_inputs": components,
        "required_categories": required_categories,
        "rate_snapshots": rate_snapshots,
        "fx_snapshots": list(fx_snapshots.values()),
        "ledger": ledger,
        "total_amount": _money_text(total),
        "eligibility": eligibility,
        "eligibility_reasons": reasons,
        "missing_data": list(dict.fromkeys(missing_data)),
        "assumptions_and_exclusions": [
            "Factory engineering cost only.",
            "Freight, insurance, import duties, taxes, destination charges, and commercial margins are excluded.",
        ],
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    fingerprint_source = {key: value for key, value in snapshot.items() if key != "created_at"}
    snapshot["content_hash"] = hashlib.sha256(
        json.dumps(fingerprint_source, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    ).hexdigest()
    return snapshot


def validate_rate_payload(payload: dict[str, Any]) -> dict[str, Any]:
    required = ("category", "item_code", "unit", "unit_rate", "currency", "region_code", "source", "source_reference", "source_date", "effective_from", "version")
    missing = [key for key in required if payload.get(key) in (None, "")]
    if missing:
        raise ValueError(f"Missing rate fields: {', '.join(missing)}")
    if payload["category"] not in COST_CATEGORIES:
        raise ValueError(f"Unknown rate category: {payload['category']}")
    try:
        starts = date.fromisoformat(str(payload["effective_from"])[:10])
        date.fromisoformat(str(payload["source_date"])[:10])
        ends = date.fromisoformat(str(payload["effective_to"])[:10]) if payload.get("effective_to") else None
    except ValueError as exc:
        raise ValueError("Rate source and effective dates must be valid ISO dates.") from exc
    if ends is not None and ends < starts:
        raise ValueError("effective_to must not be earlier than effective_from.")
    if payload.get("evidence_type") not in {
        "manufacturer_rate_sheet",
        "material_invoice",
        "machine_rate_card",
        "component_supplier_quote",
        "internal_verified_rate",
        "other",
    }:
        raise ValueError("A valid rate evidence_type is required.")
    unit_rate = _decimal(payload["unit_rate"], "unit_rate")
    if unit_rate <= 0:
        raise ValueError("unit_rate must be greater than zero; use explicit not-applicable status for excluded work.")
    if payload.get("approval_status", "unapproved") not in {"unverified", "unapproved", "approved", "rejected"}:
        raise ValueError("Invalid rate approval status.")
    return {
        **payload,
        "unit_rate": str(unit_rate),
        "currency": str(payload["currency"]).upper(),
        "region_code": str(payload["region_code"]).upper(),
        "approval_status": payload.get("approval_status", "unapproved"),
        "active": payload.get("active", True),
    }
