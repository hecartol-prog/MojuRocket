/**
 * MUJU terminology policy
 * A. DO_NOT_TRANSLATE — steel grades, standards, brand names, Incoterms, RFQ as acronym after first use
 * B. TRANSLATE — buyer-facing labels (factory, mold life, lead time, quotation, recommendation)
 * C. TRANSLATE_ON_FIRST_USE — expand once (RFQ), then use the approved short form
 */
export const TERM_POLICY = {
  rfq: "C",
  referenceCost: "B",
  moldLife: "B",
  cavity: "B",
  hotRunner: "B",
  leadTime: "B",
  quoteExclusions: "B",
  steelGrade: "B",
  coldRunner: "B",
  gateType: "B",
  ejection: "B",
  overmolding: "B",
  slider: "B",
  lifter: "B",
} as const;

export const DO_NOT_TRANSLATE = [
  "H13",
  "P20",
  "S136",
  "NAK80",
  "718H",
  "1.2344",
  "1.2738",
  "1.2316",
  "2K",
  "DME",
  "HASCO",
  "LKM",
  "MoldMaster",
  "Husky",
  "Yudo",
  "Incoterms",
  "FOB",
  "EXW",
  "CIF",
  "DDP",
  "RFQ",
  "MOJU Rocket",
  "EDM",
  "SPI",
  "VDI",
  "GD&T",
  "ISO",
  "IATF",
  "ASTM",
  "DIN",
  "EN",
  "CNC",
  "CAD",
  "USD",
] as const;

export const GLOSSARY_KEYS = [
  "rfq",
  "supplier_quote",
  "quotation",
  "reference_cost",
  "reference_estimate",
  "factory",
  "manufacturer",
  "injection_mold",
  "mold",
  "mold_life",
  "shots",
  "cavity",
  "cavity_count",
  "steel",
  "steel_grade",
  "hot_runner",
  "hot_runner_system",
  "slide",
  "lifter",
  "surface_finish",
  "texture",
  "tolerance",
  "lead_time",
  "engineering",
  "exclusions",
  "assumptions",
  "confidence",
  "verification",
  "supplier_discovery",
  "managed_sourcing",
  "recommendation",
  "risk",
  "core",
  "mold_base",
  "cold_runner",
  "cycle_time",
  "tooling",
  "sampling",
  "trial",
  "supplier",
  "quote",
] as const;

export type GlossaryTermId =
  | "rfq"
  | "referenceCost"
  | "moldLife"
  | "cavity"
  | "hotRunner"
  | "leadTime"
  | "quoteExclusions"
  | "steelGrade"
  | "coldRunner"
  | "gateType"
  | "ejection"
  | "overmolding"
  | "slider"
  | "lifter";

export const TOOLTIP_TERMS: readonly GlossaryTermId[] = [
  "rfq",
  "referenceCost",
  "moldLife",
  "cavity",
  "hotRunner",
  "leadTime",
  "quoteExclusions",
  "steelGrade",
  "coldRunner",
  "gateType",
  "ejection",
  "overmolding",
  "slider",
  "lifter",
] as const;
