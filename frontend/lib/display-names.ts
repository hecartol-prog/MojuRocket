/** Demo/generic factory labels may be localized. Real supplier names must not. */
const DEMO_LABELS: Record<string, "demoFactoryA" | "demoFactoryB" | "demoFactoryC"> = {
  "Factory A": "demoFactoryA",
  "Factory B": "demoFactoryB",
  "Factory C": "demoFactoryC",
};

export function buyerFactoryLabel(
  name: string | null | undefined,
  identityRevealed: boolean | undefined,
  index: number,
  t: (key: "candidateFactory" | "demoFactoryA" | "demoFactoryB" | "demoFactoryC", values?: { n: number }) => string,
) {
  if (!identityRevealed) return t("candidateFactory", { n: index });
  const trimmed = (name || "").trim();
  const demoKey = DEMO_LABELS[trimmed];
  if (demoKey) return t(demoKey);
  return trimmed;
}
