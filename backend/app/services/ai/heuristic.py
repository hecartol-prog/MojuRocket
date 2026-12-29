from __future__ import annotations

import json
import re
from typing import Any


MATERIALS = ["pc/abs", "pa66", "abs", "pc", "pp", "pe", "ps", "pom", "pbt", "tpe", "pmma", "nylon", "pa6"]
STEELS = ["nak80", "s136", "718h", "h13", "1.2738", "1.2316", "1.2344", "2344", "p20", "718"]


def heuristic_spec_from_text(text: str) -> dict[str, Any]:
    """Deterministic, conservative extraction used by mock mode and as a sanity check.

    Only fills a field when the source text actually contains it. Never invents cavities, steel, or dimensions.
    """
    raw = text or ""
    lower = raw.lower()
    spec: dict[str, Any] = {
        "part_name": None,
        "part_number": None,
        "plastic_material": None,
        "color": None,
        "annual_volume": None,
        "order_quantity": None,
        "cavity_count": None,
        "mold_steel": None,
        "mold_class": None,
        "mold_life": None,
        "part_dimensions": None,
        "estimated_part_weight_g": None,
        "surface_finish": None,
        "texture": None,
        "hot_runner": None,
        "hot_runner_brand": None,
        "slides": None,
        "lifters": None,
        "inserts": None,
        "undercuts": None,
        "tolerance": None,
        "gd_and_t": None,
        "wall_thickness_mm": None,
        "secondary_operations": [],
        "certifications": [],
        "delivery_requirements": None,
        "special_requirements": None,
    }

    for material in MATERIALS:
        if re.search(rf"\b{re.escape(material)}\b", lower):
            spec["plastic_material"] = material.upper() if material != "pc/abs" else "PC/ABS"
            break

    for steel in STEELS:
        if steel in lower.replace(" ", ""):
            spec["mold_steel"] = steel.upper() if steel != "718h" else "718H"
            break

    cav = re.search(r"(\d+)\s*[-\s]?(?:cav(?:ity|ities)?|cavity)\b", lower)
    if cav:
        spec["cavity_count"] = int(cav.group(1))

    if re.search(r"hot[\s-]?runner", lower):
        spec["hot_runner"] = True
        for brand in ("husky", "mold-masters", "moldmasters", "mold master", "yudo", "synventive", "mastip"):
            if brand in lower:
                spec["hot_runner_brand"] = brand
                break
    elif re.search(r"cold[\s-]?runner", lower):
        spec["hot_runner"] = False

    slides = re.search(r"(\d+)\s*slides?\b", lower)
    if slides:
        spec["slides"] = int(slides.group(1))
    lifters = re.search(r"(\d+)\s*lifters?\b", lower)
    if lifters:
        spec["lifters"] = int(lifters.group(1))

    mold_class = re.search(r"(?:spi\s*)?(10[1-5])\b", lower)
    if mold_class:
        spec["mold_class"] = mold_class.group(1)

    volume = re.search(r"(\d[\d,]*)\s*(?:pcs|pieces|parts)?\s*(?:per\s*year|/year|annual|a year)", lower)
    if volume:
        spec["annual_volume"] = int(volume.group(1).replace(",", ""))

    dims = re.search(
        r"(\d+(?:\.\d+)?)\s*(?:mm)?\s*[x×]\s*(\d+(?:\.\d+)?)\s*(?:mm)?\s*[x×]\s*(\d+(?:\.\d+)?)\s*(?:mm)?",
        lower,
    )
    if dims:
        spec["part_dimensions"] = {
            "length_mm": float(dims.group(1)),
            "width_mm": float(dims.group(2)),
            "height_mm": float(dims.group(3)),
        }

    weight = re.search(r"(\d+(?:\.\d+)?)\s*g(?:ram)?s?\b", lower)
    if weight:
        spec["estimated_part_weight_g"] = float(weight.group(1))

    finish = re.search(r"spi\s*([a-c]\s*-?\s*\d)", lower)
    if finish:
        spec["surface_finish"] = "SPI " + finish.group(1).upper().replace(" ", "")

    if "undercut" in lower:
        spec["undercuts"] = True

    if re.search(r"\bgd&t\b|\bgdt\b", lower):
        spec["gd_and_t"] = True

    name = re.search(r"(?:part(?:\s*name)?|component)\s*[:\-]\s*([A-Za-z0-9][A-Za-z0-9 \-/]{2,60})", raw)
    if name:
        spec["part_name"] = name.group(1).strip()

    certs = []
    if "iatf" in lower:
        certs.append("IATF 16949")
    if "iso 13485" in lower:
        certs.append("ISO 13485")
    if "iso 9001" in lower:
        certs.append("ISO 9001")
    spec["certifications"] = certs
    return spec


def provenance_for_spec(spec: dict[str, Any], source_text: str, drawing: dict[str, Any] | None = None) -> dict[str, Any]:
    """Mark critical fields as explicit / visual / unknown. Strip unverifiable inventions."""
    text = (source_text or "").lower()
    drawing = drawing or {}
    drawing_blob = json.dumps(drawing).lower()
    critical = [
        "cavity_count",
        "mold_steel",
        "hot_runner",
        "slides",
        "plastic_material",
        "mold_class",
        "part_dimensions",
        "hot_runner_brand",
    ]
    provenance: dict[str, Any] = {}
    for field in critical:
        value = spec.get(field)
        if value in (None, [], {}):
            provenance[field] = {
                "value": None,
                "source": None,
                "confidence": 0.0,
                "extraction_method": "unknown",
            }
            continue
        needles = _needles(field, value)
        if any(n and n in text for n in needles):
            provenance[field] = {
                "value": value,
                "source": "document_text",
                "confidence": 0.9,
                "extraction_method": "text",
            }
        elif any(n and n in drawing_blob for n in needles):
            provenance[field] = {
                "value": value,
                "source": "drawing",
                "confidence": 0.85,
                "extraction_method": "visual",
            }
        else:
            spec[field] = None if field != "part_dimensions" else None
            provenance[field] = {
                "value": None,
                "source": None,
                "confidence": 0.0,
                "extraction_method": "rejected_unverified",
            }
    return provenance


def _needles(field: str, value: Any) -> list[str]:
    if field == "cavity_count":
        n = str(value)
        return [f"{n} cav", f"{n}-cav", f"{n} cavity", f"{n} cavities", f"{n}cavity"]
    if field == "hot_runner":
        return ["hot runner", "hot-runner", "hot_runner", "cold runner"] if value is not None else []
    if field == "part_dimensions" and isinstance(value, dict):
        nums = [str(int(v)) if isinstance(v, float) and v.is_integer() else str(v) for v in value.values() if v is not None]
        return nums
    if field == "slides":
        return [f"{value} slide", f"{value} slides"]
    text = str(value).lower().replace("_", " ")
    return [text, text.replace(" ", "")]
