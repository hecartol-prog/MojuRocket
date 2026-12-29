import { EMPTY_RFQ_FORM, type RfqFormState } from "@/lib/rfq-form";
import { rfqFileSuffix } from "@/lib/rfq-files";
import type { QuotationScenarioDraft } from "@/lib/quotation-scenarios";

export const RFQ_SUBMITTED_KEY = "muju.rfq.wizard.submitted";
export const RFQ_DRAFT_KEY = "muju.rfq.wizard.draft";

export type SavedRfqAttachment = {
  key: string;
  name: string;
  size: number;
  id?: string;
  cad_status?: string | null;
  extraction_status?: string | null;
  uploading?: boolean;
  error?: boolean;
};

export type RfqWizardDraft = {
  projectId: string | null;
  files: SavedRfqAttachment[];
  form: RfqFormState;
  step: number;
  optionMode: "single" | "compare";
  scenarioDrafts: QuotationScenarioDraft[];
};

export type SubmittedRfq = { id: string; status: string };

export function fileIdentity(file: { name: string; size: number; lastModified: number }): string {
  return `${file.name}:${file.size}:${file.lastModified}`;
}

export function filenameStem(filename: string): string {
  const base = filename.split(/[/\\]/).pop() || filename;
  const suffix = rfqFileSuffix(base);
  return suffix ? base.slice(0, -suffix.length) : base;
}

export function isCadAttachment(filename: string): boolean {
  const suffix = rfqFileSuffix(filename);
  return suffix === ".step" || suffix === ".stp" || suffix === ".p21";
}

export function provisionalRfqTitle(
  form: Pick<RfqFormState, "title" | "part_name">,
  files: Array<{ name: string }>,
  fallback: string,
): string {
  const named = form.title.trim() || form.part_name.trim();
  if (named.length >= 3) return named;
  const stem = filenameStem(files[0]?.name || "").trim();
  if (stem.length >= 3) return stem;
  return fallback;
}

export function attachmentFromApi(file: {
  id?: string;
  file_name?: string;
  original_file_name?: string;
  file_size?: number;
  cad_status?: string | null;
  extraction_status?: string | null;
}): SavedRfqAttachment | null {
  const name = file.original_file_name || file.file_name || "";
  if (!name || !file.id) return null;
  return {
    key: `saved:${file.id}`,
    name,
    size: file.file_size || 0,
    id: file.id,
    cad_status: file.cad_status ?? null,
    extraction_status: file.extraction_status ?? null,
  };
}

export function persistableAttachments(files: SavedRfqAttachment[]): SavedRfqAttachment[] {
  return files
    .filter((file) => Boolean(file.id) && !file.uploading)
    .map(({ key, name, size, id, cad_status, extraction_status }) => ({
      key,
      name,
      size,
      id,
      cad_status: cad_status ?? null,
      extraction_status: extraction_status ?? null,
    }));
}

export function readSubmittedRfq(): SubmittedRfq | null {
  if (typeof sessionStorage === "undefined") return null;
  try {
    const raw = sessionStorage.getItem(RFQ_SUBMITTED_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { id?: string; status?: string };
    if (!parsed?.id) return null;
    return { id: parsed.id, status: parsed.status || "submitted" };
  } catch {
    return null;
  }
}

export function writeSubmittedRfq(value: SubmittedRfq): void {
  if (typeof sessionStorage === "undefined") return;
  try {
    sessionStorage.setItem(RFQ_SUBMITTED_KEY, JSON.stringify(value));
  } catch {
    /* ignore quota / private mode */
  }
}

export function readRfqDraft(): RfqWizardDraft | null {
  if (typeof sessionStorage === "undefined") return null;
  try {
    const raw = sessionStorage.getItem(RFQ_DRAFT_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<RfqWizardDraft>;
    const form = { ...EMPTY_RFQ_FORM, ...(parsed.form || {}) };
    const files = Array.isArray(parsed.files) ? persistableAttachments(parsed.files) : [];
    return {
      projectId: typeof parsed.projectId === "string" && parsed.projectId ? parsed.projectId : null,
      files,
      form,
      step: typeof parsed.step === "number" && parsed.step >= 0 ? parsed.step : 0,
      optionMode: parsed.optionMode === "compare" ? "compare" : "single",
      scenarioDrafts: Array.isArray(parsed.scenarioDrafts) ? parsed.scenarioDrafts : [],
    };
  } catch {
    return null;
  }
}

export function writeRfqDraft(draft: RfqWizardDraft): void {
  if (typeof sessionStorage === "undefined") return;
  try {
    sessionStorage.setItem(
      RFQ_DRAFT_KEY,
      JSON.stringify({
        ...draft,
        files: persistableAttachments(draft.files),
      }),
    );
  } catch {
    /* ignore quota / private mode */
  }
}

export function clearRfqDraft(): void {
  if (typeof sessionStorage === "undefined") return;
  try {
    sessionStorage.removeItem(RFQ_DRAFT_KEY);
  } catch {
    /* ignore */
  }
}

export function draftEditableStatus(status: string | undefined | null): boolean {
  return !status || status === "draft" || status === "uploaded" || status === "analysis_failed";
}
