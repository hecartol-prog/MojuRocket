export type TriState = "yes" | "no" | "unsure" | "";

export type RfqFormState = {
  title: string;
  part_name: string;
  part_number: string;
  industry: string;
  annual_volume: string;
  production_period: string;
  tool_completion_date: string;
  destination_country: string;
  target_delivery_date: string;
  project_notes: string;
  mold_life_band: string;
  mold_life_shots: string;
  mold_life_priority: string;
  cavity_count: string;
  cavity_requirement: string;
  family_mold: TriState;
  family_part_count: string;
  family_part_references: string;
  mold_construction: string;
  runner_system: string;
  hot_runner_brand: string;
  hot_runner_drop_count: string;
  hot_runner_gate_type: string;
  cold_runner_type: string;
  steel_preference: string;
  steel_other: string;
  plastic_material: string;
  material_grade: string;
  resin_brand: string;
  filled: TriState;
  glass_fiber_pct: string;
  flame_retardant: TriState;
  corrosive_material: TriState;
  abrasive_material: TriState;
  length_mm: string;
  width_mm: string;
  height_mm: string;
  estimated_part_weight_g: string;
  surface_finish: string;
  texture: string;
  cosmetic_part: TriState;
  visible_surface: TriState;
  class_a_surface: TriState;
  optical_requirements: TriState;
  tight_tolerances: TriState;
  undercuts: TriState;
  inserts: TriState;
  threads: TriState;
  sliders: TriState;
  slider_count: string;
  lifter_count: string;
  unscrewing: TriState;
  side_actions: TriState;
  gate_type: string;
  gate_location: string;
  ejection_type: string;
  appearance_level: string;
  weld_line_restriction: string;
  sink_mark_restriction: string;
  flash_tolerance: string;
  polish_requirement: string;
  has_supplier_quote: TriState;
  quote_notes: string;
  customer_priorities: string[];
  buyer_confirmed_review: boolean;
};

export const EMPTY_RFQ_FORM: RfqFormState = {
  title: "",
  part_name: "",
  part_number: "",
  industry: "",
  annual_volume: "",
  production_period: "",
  tool_completion_date: "",
  destination_country: "",
  target_delivery_date: "",
  project_notes: "",
  mold_life_band: "",
  mold_life_shots: "",
  mold_life_priority: "",
  cavity_count: "",
  cavity_requirement: "",
  family_mold: "",
  family_part_count: "",
  family_part_references: "",
  mold_construction: "",
  runner_system: "",
  hot_runner_brand: "",
  hot_runner_drop_count: "",
  hot_runner_gate_type: "",
  cold_runner_type: "",
  steel_preference: "",
  steel_other: "",
  plastic_material: "",
  material_grade: "",
  resin_brand: "",
  filled: "",
  glass_fiber_pct: "",
  flame_retardant: "",
  corrosive_material: "",
  abrasive_material: "",
  length_mm: "",
  width_mm: "",
  height_mm: "",
  estimated_part_weight_g: "",
  surface_finish: "",
  texture: "",
  cosmetic_part: "",
  visible_surface: "",
  class_a_surface: "",
  optical_requirements: "",
  tight_tolerances: "",
  undercuts: "",
  inserts: "",
  threads: "",
  sliders: "",
  slider_count: "",
  lifter_count: "",
  unscrewing: "",
  side_actions: "",
  gate_type: "",
  gate_location: "",
  ejection_type: "",
  appearance_level: "",
  weld_line_restriction: "",
  sink_mark_restriction: "",
  flash_tolerance: "",
  polish_requirement: "",
  has_supplier_quote: "",
  quote_notes: "",
  customer_priorities: [],
  buyer_confirmed_review: false,
};

const STEEL_GRADE: Record<string, string> = {
  p20: "P20",
  "718": "718",
  "718h": "718H",
  s136: "S136",
  h13: "H13",
  nak80: "NAK80",
  "2344": "1.2344",
  "12738": "1.2738",
  "12316": "1.2316",
};

const LIFE_LABEL: Record<string, string> = {
  prototype: "prototype",
  "50k": "50000",
  "100k": "100000",
  "250k": "250000",
  "500k": "500000",
  "1m": "1000000",
  "1m_plus": "1000000+",
};

function blankToNull(value: string): string | null {
  const trimmed = value.trim();
  return trimmed ? trimmed : null;
}

function parseNumber(value: string): number | null {
  const trimmed = value.trim().replace(/,/g, "");
  if (!trimmed) return null;
  const parsed = Number(trimmed);
  return Number.isFinite(parsed) ? parsed : null;
}

function triBool(value: TriState): boolean | null {
  if (value === "yes") return true;
  if (value === "no") return false;
  return null;
}

function countFromTri(flag: TriState, explicit: string, fallback = 1): number | null {
  const parsed = parseNumber(explicit);
  if (parsed != null) return parsed;
  if (flag === "yes") return fallback;
  if (flag === "no") return 0;
  return null;
}

export function formToSpecification(form: RfqFormState): Record<string, unknown> {
  const shots = parseNumber(form.mold_life_shots);
  const steel =
    form.steel_preference === "other"
      ? blankToNull(form.steel_other)
      : STEEL_GRADE[form.steel_preference] || null;
  const length = parseNumber(form.length_mm);
  const width = parseNumber(form.width_mm);
  const height = parseNumber(form.height_mm);
  const hasDims = length != null || width != null || height != null;
  const cavityReq = blankToNull(form.cavity_requirement);
  const cavityKnown = parseNumber(form.cavity_count);
  const cavityFromBand =
    cavityReq && cavityReq !== "unsure" && cavityReq !== "32_plus" ? Number(cavityReq) : cavityReq === "32_plus" ? 32 : null;

  const spec: Record<string, unknown> = {
    part_name: blankToNull(form.part_name),
    part_number: blankToNull(form.part_number),
    industry: blankToNull(form.industry),
    annual_volume: parseNumber(form.annual_volume),
    production_period: blankToNull(form.production_period),
    tool_completion_date: blankToNull(form.tool_completion_date),
    destination_country: blankToNull(form.destination_country),
    target_delivery_date: blankToNull(form.target_delivery_date),
    project_notes: blankToNull(form.project_notes),
    special_requirements: blankToNull(form.project_notes),
    mold_life_band: blankToNull(form.mold_life_band),
    mold_life_shots: shots,
    mold_life: shots
      ? String(shots)
      : form.mold_life_band && LIFE_LABEL[form.mold_life_band]
        ? LIFE_LABEL[form.mold_life_band]
        : null,
    mold_life_priority: blankToNull(form.mold_life_priority),
    cavity_count: cavityKnown ?? cavityFromBand,
    cavity_requirement: cavityReq,
    family_mold: triBool(form.family_mold),
    family_part_count: parseNumber(form.family_part_count),
    family_part_references: blankToNull(form.family_part_references),
    mold_construction: blankToNull(form.mold_construction),
    runner_system: blankToNull(form.runner_system),
    hot_runner: form.runner_system === "hot" ? true : form.runner_system === "cold" ? false : null,
    hot_runner_brand: blankToNull(form.hot_runner_brand),
    hot_runner_drop_count: parseNumber(form.hot_runner_drop_count),
    hot_runner_gate_type: blankToNull(form.hot_runner_gate_type),
    cold_runner_type: blankToNull(form.cold_runner_type),
    steel_preference: blankToNull(form.steel_preference),
    steel_other: blankToNull(form.steel_other),
    mold_steel: steel,
    plastic_material: blankToNull(form.plastic_material),
    material_grade: blankToNull(form.material_grade),
    resin_brand: blankToNull(form.resin_brand),
    filled: triBool(form.filled),
    glass_fiber_pct: parseNumber(form.glass_fiber_pct),
    flame_retardant: triBool(form.flame_retardant),
    corrosive_material: triBool(form.corrosive_material),
    abrasive_material: triBool(form.abrasive_material),
    part_dimensions: hasDims ? { length_mm: length, width_mm: width, height_mm: height } : null,
    estimated_part_weight_g: parseNumber(form.estimated_part_weight_g),
    surface_finish: blankToNull(form.surface_finish),
    texture: blankToNull(form.texture),
    cosmetic_part: triBool(form.cosmetic_part),
    visible_surface: triBool(form.visible_surface),
    class_a_surface: triBool(form.class_a_surface),
    optical_requirements: triBool(form.optical_requirements),
    tight_tolerances: triBool(form.tight_tolerances),
    undercuts: triBool(form.undercuts),
    inserts: countFromTri(form.inserts, ""),
    threads: triBool(form.threads),
    slides: countFromTri(form.sliders, form.slider_count),
    lifters: parseNumber(form.lifter_count),
    unscrewing: triBool(form.unscrewing),
    side_actions: triBool(form.side_actions),
    gate_type: blankToNull(form.gate_type),
    gate_location: blankToNull(form.gate_location),
    ejection_type: blankToNull(form.ejection_type),
    appearance_level: blankToNull(form.appearance_level),
    weld_line_restriction: blankToNull(form.weld_line_restriction),
    sink_mark_restriction: blankToNull(form.sink_mark_restriction),
    flash_tolerance: blankToNull(form.flash_tolerance),
    polish_requirement: blankToNull(form.polish_requirement),
    has_supplier_quote: triBool(form.has_supplier_quote),
    quote_notes: blankToNull(form.quote_notes),
    customer_priorities: form.customer_priorities,
    buyer_confirmed_review: form.buyer_confirmed_review || null,
  };

  return spec;
}

export const LIFE_BANDS = ["prototype", "50k", "100k", "250k", "500k", "1m", "1m_plus", "unsure"] as const;
export const CAVITY_BANDS = ["1", "2", "4", "8", "16", "32_plus", "unsure"] as const;
export const STEEL_OPTIONS = ["p20", "718h", "s136", "h13", "12738", "nak80", "other", "no_preference", "unsure"] as const;
export const PRIORITY_OPTIONS = [
  "lowest_price",
  "balance",
  "highest_life",
  "fastest_delivery",
  "highest_quality",
  "reliable_supplier",
  "long_term",
  "unsure",
] as const;
