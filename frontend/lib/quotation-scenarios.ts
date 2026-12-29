export const MAX_SCENARIOS = 12;

export const PRIMARY_DIMENSIONS = ["cavity_count", "runner_system", "steel_preference", "mold_life_band"] as const;
export const ADVANCED_DIMENSIONS = [
  "hot_runner_brand",
  "hot_runner_gate_type",
  "hot_runner_drop_count",
  "gate_type",
  "ejection_type",
  "appearance_level",
] as const;

export type DimensionKey = (typeof PRIMARY_DIMENSIONS)[number] | (typeof ADVANCED_DIMENSIONS)[number];

export type ScenarioOverrides = Record<string, string | number | boolean>;

export type QuotationScenarioDraft = {
  key: string;
  name: string;
  overrides: ScenarioOverrides;
  selected: boolean;
};

export const CAVITY_COMPARE_VALUES = ["2", "4", "8", "16"] as const;
export const RUNNER_COMPARE_VALUES = ["hot", "cold"] as const;
export const STEEL_COMPARE_VALUES = ["p20", "s136", "718h", "h13", "nak80"] as const;
export const LIFE_COMPARE_VALUES = ["500k", "1m"] as const;
export const HR_BRAND_VALUES = ["Yudo", "Husky", "MoldMaster", "DME"] as const;
export const HR_GATE_VALUES = ["valve", "open"] as const;
export const HR_DROP_VALUES = ["2", "4", "8"] as const;
export const APPEARANCE_VALUES = ["standard", "high", "class_a"] as const;

const LIFE_SHOTS: Record<string, number> = {
  prototype: 10_000,
  "50k": 50_000,
  "100k": 100_000,
  "250k": 250_000,
  "500k": 500_000,
  "1m": 1_000_000,
  "1m_plus": 1_500_000,
};

const STEEL_GRADE: Record<string, string> = {
  p20: "P20",
  "718h": "718H",
  s136: "S136",
  h13: "H13",
  nak80: "NAK80",
  "12738": "1.2738",
};

function cavityOverride(value: string): ScenarioOverrides {
  if (value.startsWith("custom:")) {
    const count = Number(value.slice(7));
    return { cavity_count: count };
  }
  const count = value === "32_plus" ? 32 : Number(value);
  const overrides: ScenarioOverrides = { cavity_count: count };
  if (value === "32_plus") overrides.cavity_requirement = "32_plus";
  else overrides.cavity_requirement = String(count);
  return overrides;
}

function steelOverride(value: string): ScenarioOverrides {
  if (value.startsWith("other:")) {
    const steel = value.slice(6).trim();
    return { steel_preference: "other", steel_other: steel, mold_steel: steel };
  }
  return { steel_preference: value, mold_steel: STEEL_GRADE[value] || value.toUpperCase() };
}

function lifeOverride(value: string): ScenarioOverrides {
  if (value.startsWith("shots:")) {
    const shots = Number(value.slice(6));
    return { mold_life_shots: shots, mold_life: String(shots) };
  }
  const shots = LIFE_SHOTS[value];
  const overrides: ScenarioOverrides = { mold_life_band: value };
  if (shots) {
    overrides.mold_life_shots = shots;
    overrides.mold_life = String(shots);
  }
  return overrides;
}

export function expandDimensionValue(dimension: DimensionKey, value: string): ScenarioOverrides {
  switch (dimension) {
    case "cavity_count":
      return cavityOverride(value);
    case "runner_system":
      return value === "hot"
        ? { runner_system: "hot", hot_runner: true }
        : { runner_system: "cold", hot_runner: false };
    case "steel_preference":
      return steelOverride(value);
    case "mold_life_band":
      return lifeOverride(value);
    case "hot_runner_brand":
      return { hot_runner_brand: value };
    case "hot_runner_gate_type":
      return { hot_runner_gate_type: value };
    case "hot_runner_drop_count":
      return { hot_runner_drop_count: Number(value) };
    case "gate_type":
      return { gate_type: value };
    case "ejection_type":
      return { ejection_type: value };
    case "appearance_level":
      return value === "class_a"
        ? { class_a_surface: true, appearance_level: "high" }
        : { appearance_level: value };
    default:
      return {};
  }
}

function stableKey(overrides: ScenarioOverrides): string {
  return JSON.stringify(
    Object.keys(overrides)
      .sort()
      .reduce<Record<string, unknown>>((acc, key) => {
        acc[key] = overrides[key];
        return acc;
      }, {}),
  );
}

export function cartesianScenarios(selections: Partial<Record<DimensionKey, string[]>>): ScenarioOverrides[] {
  const ordered: Array<{ dimension: DimensionKey; values: string[] }> = [
    ...PRIMARY_DIMENSIONS,
    ...ADVANCED_DIMENSIONS,
  ]
    .filter((dimension) => (selections[dimension] || []).length > 0)
    .map((dimension) => ({ dimension, values: selections[dimension] || [] }));
  if (!ordered.length) return [];

  let combos: ScenarioOverrides[] = [{}];
  for (const axis of ordered) {
    const next: ScenarioOverrides[] = [];
    for (const current of combos) {
      for (const value of axis.values) {
        next.push({ ...current, ...expandDimensionValue(axis.dimension, value) });
      }
    }
    combos = next;
  }

  const seen = new Set<string>();
  const unique: ScenarioOverrides[] = [];
  for (const combo of combos) {
    const cleaned = { ...combo };
    if (cleaned.runner_system === "cold" || cleaned.hot_runner === false) {
      delete cleaned.hot_runner_brand;
      delete cleaned.hot_runner_gate_type;
      delete cleaned.hot_runner_drop_count;
    }
    const key = stableKey(cleaned);
    if (seen.has(key)) continue;
    seen.add(key);
    unique.push(cleaned);
  }
  return unique;
}

export function englishScenarioName(overrides: ScenarioOverrides): string {
  const parts: string[] = [];
  if (overrides.cavity_count != null) parts.push(`${overrides.cavity_count} Cavities`);
  if (overrides.runner_system === "hot" || overrides.hot_runner === true) parts.push("Hot Runner");
  else if (overrides.runner_system === "cold" || overrides.hot_runner === false) parts.push("Cold Runner");
  const steel = String(overrides.mold_steel || "");
  if (steel) parts.push(steel);
  if (typeof overrides.mold_life_shots === "number") {
    parts.push(`${overrides.mold_life_shots.toLocaleString("en-US")} shots`);
  }
  if (overrides.hot_runner_brand) parts.push(String(overrides.hot_runner_brand));
  if (overrides.hot_runner_gate_type) parts.push(String(overrides.hot_runner_gate_type));
  if (overrides.hot_runner_drop_count != null) parts.push(`${overrides.hot_runner_drop_count} drops`);
  if (overrides.gate_type) parts.push(String(overrides.gate_type));
  if (overrides.ejection_type) parts.push(String(overrides.ejection_type));
  if (overrides.class_a_surface === true) parts.push("Class A");
  else if (overrides.appearance_level) parts.push(String(overrides.appearance_level));
  return parts.join(" · ") || "Quotation option";
}

export function draftsFromCombinations(
  combinations: ScenarioOverrides[],
  selectedKeys?: Set<string>,
): QuotationScenarioDraft[] {
  return combinations.map((overrides) => {
    const key = stableKey(overrides);
    return {
      key,
      name: englishScenarioName(overrides),
      overrides,
      selected: selectedKeys ? selectedKeys.has(key) : true,
    };
  });
}

export function selectedDrafts(drafts: QuotationScenarioDraft[]): QuotationScenarioDraft[] {
  return drafts.filter((draft) => draft.selected);
}

export function payloadFromDrafts(drafts: QuotationScenarioDraft[]): Array<{ name: string; overrides: ScenarioOverrides; sort_order: number }> {
  return selectedDrafts(drafts).map((draft, index) => ({
    name: draft.name.trim() || englishScenarioName(draft.overrides),
    overrides: draft.overrides,
    sort_order: index,
  }));
}
