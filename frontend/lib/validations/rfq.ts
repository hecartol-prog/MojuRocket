import { z } from "zod";
import type { RfqFormState } from "@/lib/rfq-form";

const positiveNumericString = z
  .string()
  .refine(
    (val) => val === "" || (!isNaN(Number(val)) && Number(val) > 0),
    { message: "Must be a positive number" }
  );

const nonNegativeNumericString = z
  .string()
  .refine(
    (val) => val === "" || (!isNaN(Number(val)) && Number(val) >= 0),
    { message: "Must be zero or greater" }
  );

const positiveIntegerString = z
  .string()
  .refine(
    (val) => val === "" || (!isNaN(Number(val)) && Number.isInteger(Number(val)) && Number(val) > 0),
    { message: "Must be a positive whole number" }
  );

export const rfqFormSchema = z.object({
  title: z.string().max(200, "Title cannot exceed 200 characters"),
  part_name: z.string().max(120, "Part name cannot exceed 120 characters"),
  part_number: z.string().max(120, "Part number cannot exceed 120 characters"),
  industry: z.string().max(100),
  annual_volume: positiveIntegerString,
  production_period: z.string().max(50),
  tool_completion_date: z.string(),
  destination_country: z.string().max(100),
  target_delivery_date: z.string(),
  project_notes: z.string().max(5000, "Notes cannot exceed 5000 characters"),

  // Tooling Requirements
  mold_life_band: z.string(),
  mold_life_shots: positiveIntegerString,
  mold_life_priority: z.string(),
  cavity_count: positiveIntegerString,
  cavity_requirement: z.string(),
  family_part_count: positiveIntegerString,

  // Geometry & Dimensions
  length_mm: positiveNumericString,
  width_mm: positiveNumericString,
  height_mm: positiveNumericString,
  estimated_part_weight_g: positiveNumericString,

  // Mechanical / Side Actions
  slider_count: nonNegativeNumericString,
  lifter_count: nonNegativeNumericString,
  hot_runner_drop_count: nonNegativeNumericString,
  glass_fiber_pct: z.string().refine(
    (val) => val === "" || (!isNaN(Number(val)) && Number(val) >= 0 && Number(val) <= 100),
    { message: "Percentage must be between 0 and 100" }
  ),
});

export type RfqValidationErrors = Partial<Record<keyof RfqFormState, string>>;

export function validateRfqForm(data: Partial<RfqFormState>): {
  isValid: boolean;
  errors: RfqValidationErrors;
} {
  const result = rfqFormSchema.safeParse(data);
  if (result.success) {
    return { isValid: true, errors: {} };
  }

  const errors: RfqValidationErrors = {};
  for (const issue of result.error.issues) {
    const field = issue.path[0] as keyof RfqFormState;
    if (field && !errors[field]) {
      errors[field] = issue.message;
    }
  }

  return { isValid: false, errors };
}
