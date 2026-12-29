export const PROVENANCE_BUCKETS = ["known", "inferred", "verify"] as const;
export type ProvenanceBucket = (typeof PROVENANCE_BUCKETS)[number];

const KNOWN_METHODS = new Set([
  "text",
  "visual",
  "document_extracted",
  "buyer_entered",
  "operator_confirmed",
]);

const INFERRED_METHODS = new Set(["ai_inferred"]);

export function specHasValue(value: unknown): boolean {
  if (value == null || value === "") return false;
  if (Array.isArray(value) && value.length === 0) return false;
  if (typeof value === "object" && !Array.isArray(value) && Object.keys(value).length === 0) return false;
  return true;
}

/** Map stored extraction_method to buyer-facing buckets. Never invent a score. */
export function provenanceBucket(extractionMethod?: string | null, value?: unknown): ProvenanceBucket {
  if (!specHasValue(value)) return "verify";
  const method = (extractionMethod || "").trim();
  if (KNOWN_METHODS.has(method)) return "known";
  if (INFERRED_METHODS.has(method)) return "inferred";
  return "verify";
}

export function groupFieldsByProvenance<T extends string>(
  fields: readonly T[],
  spec: Record<string, unknown>,
  provenance: Record<string, { extraction_method?: string } | undefined> | null | undefined,
): Record<ProvenanceBucket, T[]> {
  const groups: Record<ProvenanceBucket, T[]> = { known: [], inferred: [], verify: [] };
  for (const field of fields) {
    groups[provenanceBucket(provenance?.[field]?.extraction_method, spec[field])].push(field);
  }
  return groups;
}

/** High-scan fields for the compact “what we found” summary. Never invent values. */
export const UNDERSTOOD_SUMMARY_FIELDS = [
  "part_name",
  "plastic_material",
  "cavity_count",
  "cavity_requirement",
  "mold_steel",
  "mold_life",
  "mold_life_band",
  "mold_life_shots",
  "runner_system",
  "hot_runner",
  "annual_volume",
  "surface_finish",
] as const;

const ATTENTION_VERIFY = new Set<string>([
  "plastic_material",
  "cavity_count",
  "cavity_requirement",
  "mold_steel",
  "mold_life",
  "mold_life_band",
  "mold_life_shots",
  "runner_system",
  "hot_runner",
  "annual_volume",
]);

export function summaryFoundFields(
  preferredOrder: readonly string[],
  spec: Record<string, unknown>,
  groups: Record<ProvenanceBucket, readonly string[]>,
): Array<{ field: string; bucket: "known" | "inferred" }> {
  const known = new Set(groups.known);
  const inferred = new Set(groups.inferred);
  const found: Array<{ field: string; bucket: "known" | "inferred" }> = [];
  for (const field of preferredOrder) {
    if (!specHasValue(spec[field])) continue;
    if (known.has(field)) found.push({ field, bucket: "known" });
    else if (inferred.has(field)) found.push({ field, bucket: "inferred" });
  }
  return found;
}

/** Verify fields the buyer should see immediately — unverified values or high-impact gaps. */
export function attentionVerifyFields(verifyFields: readonly string[], spec: Record<string, unknown>): string[] {
  return verifyFields.filter((field) => specHasValue(spec[field]) || ATTENTION_VERIFY.has(field));
}

export function hasLittleExtractedInformation(groups: Record<ProvenanceBucket, readonly string[]>): boolean {
  return groups.known.length === 0 && groups.inferred.length === 0;
}
