"""Explicit localization policy for customer-visible strings.

This is the contract the presentation layer must follow. Canonical manufacturing
and commercial records stay language-neutral. Only MUJU-generated presentation
is localized.

Classes
-------
CANONICAL
    Technical identifiers and stored business values. Never translate.
    Examples: H13, P20, SKUs, part numbers, mold IDs, Incoterms, ISO/ASTM,
    currency codes, cavity counts.

CUSTOMER_ORIGINAL
    Buyer-uploaded or buyer-entered text. Store and display unchanged.
    If a translation is produced for communication, keep original + translation
    + target language + timestamp. Never overwrite the original.

SUPPLIER_ORIGINAL
    Supplier legal names, addresses, original quotations, original documents.
    Never translate the legal identity. Never replace the original quotation.

MUJU_INTERNAL
    Scores, provenance codes, decision codes, match totals. Do not localize
    unless a customer-facing label is derived from them.

MUJU_PRESENTATION
    UI labels, status labels, MUJU-generated explanations, recommendations,
    report headings, risk labels, next actions, errors.

DEMO_FACTORY_LABEL
    Exact stored names "Factory A" / "Factory B" / "Factory C" only.
    These are MUJU demo labels and MAY be localized.

GENERIC_FACTORY_LABEL
    "Factory" / "Candidate factory" UI masks. Localize.

REAL_SUPPLIER_NAME
    Any other company_name. Never translate.
"""

from __future__ import annotations

CANONICAL = "canonical"
CUSTOMER_ORIGINAL = "customer_original"
SUPPLIER_ORIGINAL = "supplier_original"
MUJU_INTERNAL = "muju_internal"
MUJU_PRESENTATION = "muju_presentation"
DEMO_FACTORY_LABEL = "demo_factory_label"
GENERIC_FACTORY_LABEL = "generic_factory_label"
REAL_SUPPLIER_NAME = "real_supplier_name"

DEMO_FACTORY_NAMES = frozenset({"Factory A", "Factory B", "Factory C"})
GENERIC_FACTORY_NAMES = frozenset({"Factory", "Candidate factory"})

LOCALIZE = frozenset({MUJU_PRESENTATION, DEMO_FACTORY_LABEL, GENERIC_FACTORY_LABEL})
DO_NOT_LOCALIZE = frozenset({CANONICAL, CUSTOMER_ORIGINAL, SUPPLIER_ORIGINAL, MUJU_INTERNAL, REAL_SUPPLIER_NAME})


def classify_display_name(name: str | None, *, identity_revealed: bool = True) -> str:
    if not identity_revealed or not name:
        return GENERIC_FACTORY_LABEL
    if name in DEMO_FACTORY_NAMES:
        return DEMO_FACTORY_LABEL
    if name in GENERIC_FACTORY_NAMES:
        return GENERIC_FACTORY_LABEL
    return REAL_SUPPLIER_NAME


def should_localize_display_name(name: str | None, *, identity_revealed: bool = True) -> bool:
    return classify_display_name(name, identity_revealed=identity_revealed) in LOCALIZE
