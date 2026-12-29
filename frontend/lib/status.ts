export const CUSTOMER_STATUS = {
  submitted: ["draft", "uploaded"],
  under_review: ["extracting", "pending_review"],
  analysis_failed: ["analysis_failed"],
  rfq_ready: ["specs_approved", "cost_ready"],
  sourcing: ["matching", "discovery_unlocked", "rfq_dispatched"],
  supplier_responses: ["quotes_received"],
  quote_comparison: ["normalized"],
  recommendation_ready: ["recommended"],
  completed: ["completed"],
  cancelled: ["cancelled"],
} as const;

export type CustomerStatus = keyof typeof CUSTOMER_STATUS;

const INTERNAL_TO_CUSTOMER: Record<string, CustomerStatus> = Object.fromEntries(
  Object.entries(CUSTOMER_STATUS).flatMap(([customer, internals]) => internals.map((internal) => [internal, customer as CustomerStatus])),
);

export function customerFacingStatus(internalStatus: string | null | undefined): CustomerStatus {
  if (!internalStatus) return "submitted";
  return INTERNAL_TO_CUSTOMER[internalStatus] || "submitted";
}
