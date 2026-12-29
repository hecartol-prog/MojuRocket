"use client";

import { Button } from "@/components/ui/button";
import { Input, Label } from "@/components/ui/input";
import {
  APPEARANCE_VALUES,
  CAVITY_COMPARE_VALUES,
  HR_BRAND_VALUES,
  HR_DROP_VALUES,
  HR_GATE_VALUES,
  LIFE_COMPARE_VALUES,
  MAX_SCENARIOS,
  RUNNER_COMPARE_VALUES,
  STEEL_COMPARE_VALUES,
  cartesianScenarios,
  draftsFromCombinations,
  type DimensionKey,
  type QuotationScenarioDraft,
} from "@/lib/quotation-scenarios";
import { cn } from "@/lib/utils";
import { useTranslations } from "next-intl";
import { useMemo, useState } from "react";

type Mode = "single" | "compare";

const DIMENSION_VALUES: Record<DimensionKey, readonly string[]> = {
  cavity_count: CAVITY_COMPARE_VALUES,
  runner_system: RUNNER_COMPARE_VALUES,
  steel_preference: STEEL_COMPARE_VALUES,
  mold_life_band: LIFE_COMPARE_VALUES,
  hot_runner_brand: HR_BRAND_VALUES,
  hot_runner_gate_type: HR_GATE_VALUES,
  hot_runner_drop_count: HR_DROP_VALUES,
  gate_type: [],
  ejection_type: [],
  appearance_level: APPEARANCE_VALUES,
};

export function QuotationOptionsBuilder({
  mode,
  onModeChange,
  drafts,
  onDraftsChange,
  preselected,
}: {
  mode: Mode;
  onModeChange: (mode: Mode) => void;
  drafts: QuotationScenarioDraft[];
  onDraftsChange: (drafts: QuotationScenarioDraft[]) => void;
  preselected?: Partial<Record<DimensionKey, string>>;
}) {
  const t = useTranslations("wizard.options");
  const steelT = useTranslations("wizard");
  const [selections, setSelections] = useState<Partial<Record<DimensionKey, string[]>>>(() => {
    const initial: Partial<Record<DimensionKey, string[]>> = {};
    if (preselected?.cavity_count && CAVITY_COMPARE_VALUES.includes(preselected.cavity_count as (typeof CAVITY_COMPARE_VALUES)[number])) {
      initial.cavity_count = [preselected.cavity_count];
    }
    if (preselected?.runner_system === "hot" || preselected?.runner_system === "cold") {
      initial.runner_system = [preselected.runner_system];
    }
    if (preselected?.steel_preference && STEEL_COMPARE_VALUES.includes(preselected.steel_preference as (typeof STEEL_COMPARE_VALUES)[number])) {
      initial.steel_preference = [preselected.steel_preference];
    }
    if (preselected?.mold_life_band && LIFE_COMPARE_VALUES.includes(preselected.mold_life_band as (typeof LIFE_COMPARE_VALUES)[number])) {
      initial.mold_life_band = [preselected.mold_life_band];
    }
    return initial;
  });
  const [advanced, setAdvanced] = useState(false);
  const [customizing, setCustomizing] = useState(false);
  const [customCavity, setCustomCavity] = useState("");
  const [customLife, setCustomLife] = useState("");
  const [customGate, setCustomGate] = useState("");
  const [customEjection, setCustomEjection] = useState("");

  const runnerIncludesHot = (selections.runner_system || []).includes("hot");
  const combinations = useMemo(() => cartesianScenarios(selections), [selections]);
  const count = combinations.length;
  const overLimit = count > MAX_SCENARIOS;

  function toggleValue(dimension: DimensionKey, value: string) {
    setCustomizing(false);
    setSelections((current) => {
      const existing = current[dimension] || [];
      const next = existing.includes(value) ? existing.filter((item) => item !== value) : [...existing, value];
      const copy = { ...current };
      if (next.length) copy[dimension] = next;
      else delete copy[dimension];
      return copy;
    });
  }

  function addCustom(dimension: DimensionKey, raw: string, prefix: string) {
    const trimmed = raw.trim();
    if (!trimmed) return;
    const value = prefix ? `${prefix}${trimmed}` : trimmed;
    toggleValue(dimension, value);
  }

  function applyAll() {
    if (overLimit || count < 2) return;
    onDraftsChange(draftsFromCombinations(combinations));
    setCustomizing(false);
  }

  function applyCustomize() {
    if (count < 2) return;
    const previous = new Set(drafts.filter((draft) => draft.selected).map((draft) => draft.key));
    const next = draftsFromCombinations(combinations, previous.size ? previous : undefined);
    onDraftsChange(next);
    setCustomizing(true);
  }

  function dimensionLabel(dimension: DimensionKey): string {
    const map: Record<DimensionKey, string> = {
      cavity_count: t("dimCavities"),
      runner_system: t("dimRunner"),
      steel_preference: t("dimSteel"),
      mold_life_band: t("dimLife"),
      hot_runner_brand: t("dimHrBrand"),
      hot_runner_gate_type: t("dimHrGate"),
      hot_runner_drop_count: t("dimHrDrops"),
      gate_type: t("dimGate"),
      ejection_type: t("dimEjection"),
      appearance_level: t("dimSurface"),
    };
    return map[dimension];
  }

  function valueLabel(dimension: DimensionKey, value: string): string {
    if (dimension === "runner_system") return value === "hot" ? steelT("hot") : steelT("cold");
    if (dimension === "steel_preference" && !value.startsWith("other:")) {
      return steelT(`steel.${value}` as "steel.p20");
    }
    if (dimension === "mold_life_band") {
      if (value === "500k") return t("shots500k");
      if (value === "1m") return t("shots1m");
      if (value.startsWith("shots:")) return t("nameShots", { count: value.slice(6) });
    }
    if (dimension === "cavity_count") {
      if (value.startsWith("custom:")) return t("nameCavities", { count: value.slice(7) });
      return t("nameCavities", { count: value });
    }
    if (dimension === "hot_runner_gate_type") return value === "valve" ? steelT("valve") : steelT("open");
    if (dimension === "appearance_level") {
      if (value === "class_a") return steelT("classA");
      if (value === "high") return steelT("levelHigh");
      return steelT("levelStandard");
    }
    if (dimension === "hot_runner_drop_count") return t("nameDrops", { count: value });
    return value.replace(/^(other:|custom:|shots:)/, "");
  }

  const visibleAdvanced: DimensionKey[] = ADVANCED_VISIBLE(runnerIncludesHot);

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-lg font-medium text-white">{t("title")}</h2>
        <p className="mt-1 text-sm text-slate-400">{t("question")}</p>
      </div>
      <div className="grid gap-2 sm:grid-cols-2">
        {(
          [
            ["single", t("single")],
            ["compare", t("compare")],
          ] as const
        ).map(([value, label]) => (
          <label
            key={value}
            className={cn(
              "flex cursor-pointer items-start gap-2 rounded-lg border px-3 py-2 text-sm",
              mode === value ? "border-orange-500 bg-orange-950/40 text-white" : "border-slate-700 text-slate-200",
            )}
          >
            <input type="radio" className="mt-1" checked={mode === value} onChange={() => onModeChange(value)} />
            <span>{label}</span>
          </label>
        ))}
      </div>

      {mode === "compare" ? (
        <>
          <p className="text-sm text-slate-300">{t("selectCompare")}</p>
          {(["cavity_count", "runner_system", "steel_preference", "mold_life_band"] as const).map((dimension) => (
            <DimensionChips
              key={dimension}
              label={dimensionLabel(dimension)}
              values={[...DIMENSION_VALUES[dimension], ...(selections[dimension] || []).filter((value) => !DIMENSION_VALUES[dimension].includes(value as never))]}
              selected={selections[dimension] || []}
              onToggle={(value) => toggleValue(dimension, value)}
              renderLabel={(value) => valueLabel(dimension, value)}
            />
          ))}
          <div className="grid gap-2 sm:grid-cols-2">
            <div>
              <Label>{t("customCavity")}</Label>
              <div className="mt-1 flex gap-2">
                <Input inputMode="numeric" value={customCavity} onChange={(e) => setCustomCavity(e.target.value)} />
                <Button type="button" variant="outline" onClick={() => { addCustom("cavity_count", customCavity, "custom:"); setCustomCavity(""); }}>
                  {t("addValue")}
                </Button>
              </div>
            </div>
            <div>
              <Label>{t("otherLife")}</Label>
              <div className="mt-1 flex gap-2">
                <Input inputMode="numeric" value={customLife} onChange={(e) => setCustomLife(e.target.value)} />
                <Button type="button" variant="outline" onClick={() => { addCustom("mold_life_band", customLife, "shots:"); setCustomLife(""); }}>
                  {t("addValue")}
                </Button>
              </div>
            </div>
          </div>
          <Button type="button" variant="ghost" onClick={() => setAdvanced((value) => !value)}>
            {advanced ? t("hideMore") : t("moreOptions")}
          </Button>
          {advanced
            ? visibleAdvanced.map((dimension) => (
                <div key={dimension} className="space-y-2">
                  <DimensionChips
                    label={dimensionLabel(dimension)}
                    values={[
                      ...DIMENSION_VALUES[dimension],
                      ...(selections[dimension] || []).filter((value) => !DIMENSION_VALUES[dimension].includes(value as never)),
                    ]}
                    selected={selections[dimension] || []}
                    onToggle={(value) => toggleValue(dimension, value)}
                    renderLabel={(value) => valueLabel(dimension, value)}
                  />
                  {dimension === "gate_type" ? (
                    <div className="flex gap-2">
                      <Input value={customGate} onChange={(e) => setCustomGate(e.target.value)} />
                      <Button type="button" variant="outline" onClick={() => { addCustom("gate_type", customGate, ""); setCustomGate(""); }}>
                        {t("addValue")}
                      </Button>
                    </div>
                  ) : null}
                  {dimension === "ejection_type" ? (
                    <div className="flex gap-2">
                      <Input value={customEjection} onChange={(e) => setCustomEjection(e.target.value)} />
                      <Button type="button" variant="outline" onClick={() => { addCustom("ejection_type", customEjection, ""); setCustomEjection(""); }}>
                        {t("addValue")}
                      </Button>
                    </div>
                  ) : null}
                </div>
              ))
            : null}

          {count >= 2 ? <p className="text-sm text-orange-200">{t("count", { count })}</p> : <p className="text-sm text-slate-500">{t("noneSelected")}</p>}
          {overLimit ? <p className="text-sm text-amber-200">{t("tooMany", { count })}</p> : null}
          <div className="flex flex-wrap gap-3">
            <Button type="button" onClick={applyAll} disabled={overLimit || count < 2}>
              {t("createAll")}
            </Button>
            <Button type="button" variant="outline" onClick={applyCustomize} disabled={count < 2}>
              {t("customize")}
            </Button>
          </div>
          {(customizing || drafts.length > 0) && drafts.length ? (
            <div className="space-y-2 rounded-lg border border-slate-800 p-3">
              {drafts.map((draft) => (
                <label key={draft.key} className="flex items-start gap-2 text-sm text-slate-200">
                  <input
                    type="checkbox"
                    className="mt-1"
                    checked={draft.selected}
                    onChange={() =>
                      onDraftsChange(
                        drafts.map((item) => (item.key === draft.key ? { ...item, selected: !item.selected } : item)),
                      )
                    }
                  />
                  <span className="flex-1">
                    <Input
                      value={draft.name}
                      onChange={(e) =>
                        onDraftsChange(drafts.map((item) => (item.key === draft.key ? { ...item, name: e.target.value } : item)))
                      }
                    />
                  </span>
                </label>
              ))}
            </div>
          ) : null}
        </>
      ) : null}
    </div>
  );
}

function ADVANCED_VISIBLE(runnerIncludesHot: boolean): DimensionKey[] {
  const extra: DimensionKey[] = runnerIncludesHot
    ? ["hot_runner_brand", "hot_runner_gate_type", "hot_runner_drop_count", "gate_type", "ejection_type", "appearance_level"]
    : ["gate_type", "ejection_type", "appearance_level"];
  return extra;
}

function DimensionChips({
  label,
  values,
  selected,
  onToggle,
  renderLabel,
}: {
  label: string;
  values: string[];
  selected: string[];
  onToggle: (value: string) => void;
  renderLabel: (value: string) => string;
}) {
  return (
    <div>
      <p className="mb-2 text-sm text-slate-300">{label}</p>
      <div className="flex flex-wrap gap-2">
        {values.map((value) => (
          <button
            key={value}
            type="button"
            onClick={() => onToggle(value)}
            className={cn(
              "rounded-lg border px-3 py-1.5 text-sm",
              selected.includes(value) ? "border-orange-500 bg-orange-950/40 text-white" : "border-slate-700 text-slate-200",
            )}
          >
            {renderLabel(value)}
          </button>
        ))}
      </div>
    </div>
  );
}

export function QuotationReviewTable({
  drafts,
  onChange,
}: {
  drafts: QuotationScenarioDraft[];
  onChange?: (drafts: QuotationScenarioDraft[]) => void;
}) {
  const t = useTranslations("wizard.options");
  const selected = drafts.filter((draft) => draft.selected);
  if (!selected.length) return null;
  return (
    <div className="rounded-lg border border-slate-800 p-4">
      <h2 className="text-lg font-medium text-white">{t("reviewTitle")}</h2>
      <p className="mt-1 text-sm text-slate-400">{t("reviewHelp")}</p>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full text-left text-sm text-slate-200">
          <thead className="text-xs uppercase tracking-wide text-slate-500">
            <tr>
              <th className="py-2 pr-3">{t("colOption")}</th>
              <th className="py-2 pr-3">{t("colCavities")}</th>
              <th className="py-2 pr-3">{t("colRunner")}</th>
              <th className="py-2 pr-3">{t("colSteel")}</th>
              <th className="py-2 pr-3">{t("colLife")}</th>
              {onChange ? <th className="py-2">{t("remove")}</th> : null}
            </tr>
          </thead>
          <tbody>
            {selected.map((draft) => (
              <tr key={draft.key} className="border-t border-slate-800">
                <td className="py-2 pr-3">
                  {onChange ? (
                    <Input
                      value={draft.name}
                      onChange={(e) =>
                        onChange(drafts.map((item) => (item.key === draft.key ? { ...item, name: e.target.value } : item)))
                      }
                    />
                  ) : (
                    draft.name
                  )}
                </td>
                <td className="py-2 pr-3">{String(draft.overrides.cavity_count ?? "—")}</td>
                <td className="py-2 pr-3">{draft.overrides.runner_system === "hot" ? t("nameHot") : draft.overrides.runner_system === "cold" ? t("nameCold") : "—"}</td>
                <td className="py-2 pr-3">{String(draft.overrides.mold_steel ?? "—")}</td>
                <td className="py-2 pr-3">{draft.overrides.mold_life_shots ? String(draft.overrides.mold_life_shots) : "—"}</td>
                {onChange ? (
                  <td className="py-2">
                    <Button
                      type="button"
                      variant="ghost"
                      onClick={() =>
                        onChange(drafts.map((item) => (item.key === draft.key ? { ...item, selected: false } : item)))
                      }
                    >
                      {t("remove")}
                    </Button>
                  </td>
                ) : null}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
