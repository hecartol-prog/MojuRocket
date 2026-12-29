import type { RfqFormState } from "@/lib/rfq-form";
import { formToSpecification } from "@/lib/rfq-form";

export const COMPLETENESS_WEIGHTS = {
  mold_life: 18,
  cavities: 14,
  material: 14,
  size_weight: 12,
  runner: 10,
  steel: 8,
  volume: 10,
  quality: 8,
  complexity: 6,
} as const;

export type CompletenessAspect = keyof typeof COMPLETENESS_WEIGHTS;

export const HIGH_IMPACT_ORDER: CompletenessAspect[] = [
  "mold_life",
  "cavities",
  "material",
  "size_weight",
  "runner",
  "steel",
  "volume",
  "quality",
  "complexity",
];

const UNSURE = new Set(["unsure", "not_sure", "unknown", "no_preference", "", null, undefined]);

function provided(value: unknown): boolean {
  if (value == null || value === "") return false;
  if (Array.isArray(value) && value.length === 0) return false;
  return true;
}

export type CompletenessResult = {
  score: number;
  level: "basic" | "preliminary" | "sourcing" | "detailed";
  missingHighImpact: CompletenessAspect[];
  coverage: Record<CompletenessAspect, boolean>;
  recommendBeforeCost: boolean;
};

function coverageFromSpec(spec: Record<string, unknown>): Record<CompletenessAspect, boolean> {
  const dims = spec.part_dimensions as { length_mm?: number | null; width_mm?: number | null; height_mm?: number | null } | null;
  const sizeOk = Boolean(
    spec.estimated_part_weight_g != null ||
      (dims && (dims.length_mm != null || dims.width_mm != null || dims.height_mm != null)),
  );
  const qualityOk = Boolean(
    provided(spec.surface_finish) ||
      provided(spec.texture) ||
      provided(spec.tolerance) ||
      spec.cosmetic_part != null ||
      spec.visible_surface != null ||
      spec.class_a_surface != null ||
      spec.tight_tolerances != null ||
      (provided(spec.appearance_level) && !UNSURE.has(String(spec.appearance_level))),
  );
  const complexityOk = Boolean(
    spec.slides != null ||
      spec.lifters != null ||
      spec.inserts != null ||
      spec.undercuts != null ||
      spec.side_actions != null ||
      spec.threads != null ||
      spec.unscrewing != null ||
      spec.family_mold != null ||
      (provided(spec.mold_construction) && !UNSURE.has(String(spec.mold_construction))),
  );
  return {
    mold_life: Boolean(
      spec.mold_life_shots ||
        (provided(spec.mold_life_band) && !UNSURE.has(String(spec.mold_life_band))) ||
        provided(spec.mold_life),
    ),
    cavities: Boolean(
      spec.cavity_count != null || (provided(spec.cavity_requirement) && !UNSURE.has(String(spec.cavity_requirement))),
    ),
    material: provided(spec.plastic_material),
    size_weight: sizeOk,
    runner: Boolean(spec.hot_runner != null || (provided(spec.runner_system) && !UNSURE.has(String(spec.runner_system)))),
    steel: Boolean(provided(spec.mold_steel) || (provided(spec.steel_preference) && !UNSURE.has(String(spec.steel_preference)))),
    volume: spec.annual_volume != null || spec.order_quantity != null,
    quality: qualityOk,
    complexity: complexityOk,
  };
}

function levelFor(score: number, coverage: Record<CompletenessAspect, boolean>): CompletenessResult["level"] {
  if (!coverage.mold_life || !coverage.cavities) {
    return score < 40 ? "basic" : "preliminary";
  }
  if (score >= 85) return "detailed";
  if (score >= 65) return "sourcing";
  if (score >= 40) return "preliminary";
  return "basic";
}

export function computeRfqCompleteness(form: RfqFormState): CompletenessResult {
  const spec = formToSpecification(form);
  const coverage = coverageFromSpec(spec);
  const score = (Object.keys(COMPLETENESS_WEIGHTS) as CompletenessAspect[]).reduce(
    (sum, aspect) => sum + (coverage[aspect] ? COMPLETENESS_WEIGHTS[aspect] : 0),
    0,
  );
  return {
    score,
    level: levelFor(score, coverage),
    missingHighImpact: HIGH_IMPACT_ORDER.filter((aspect) => !coverage[aspect]),
    coverage,
    recommendBeforeCost: !coverage.mold_life || !coverage.cavities,
  };
}

export type AssumptionKey = "assumeSteel" | "assumeRunner" | "assumeLife" | "assumeCavities" | "assumeMaterial";

export function reviewAssumptions(form: RfqFormState): AssumptionKey[] {
  const keys: AssumptionKey[] = [];
  if (form.steel_preference === "" || form.steel_preference === "unsure" || form.steel_preference === "no_preference") {
    keys.push("assumeSteel");
  }
  if (!form.runner_system || form.runner_system === "unsure") keys.push("assumeRunner");
  if (form.mold_life_band && form.mold_life_band !== "unsure") keys.push("assumeLife");
  if (!form.cavity_count && (!form.cavity_requirement || form.cavity_requirement === "unsure")) keys.push("assumeCavities");
  if (!form.plastic_material.trim()) keys.push("assumeMaterial");
  return keys;
}
