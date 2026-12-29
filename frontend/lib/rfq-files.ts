export const RFQ_MAX_FILE_BYTES = 50 * 1024 * 1024;
export const STEP_MAGIC = "ISO-10303-21";

const DOCUMENT_SUFFIXES = [
  ".pdf",
  ".xlsx",
  ".xls",
  ".png",
  ".jpg",
  ".jpeg",
  ".webp",
  ".tif",
  ".tiff",
  ".txt",
  ".md",
  ".csv",
  ".eml",
] as const;

const CAD_SUFFIXES = [".step", ".stp", ".p21"] as const;

const ALLOWED = new Set<string>([...CAD_SUFFIXES, ...DOCUMENT_SUFFIXES]);

export const RFQ_CAD_ACCEPT = [".step", ".stp", ".p21", ".STEP", ".STP", ".P21"].join(",");

export const RFQ_FILE_ACCEPT = [RFQ_CAD_ACCEPT, ...DOCUMENT_SUFFIXES].join(",");

export function rfqFileSuffix(filename: string): string {
  const base = filename.split(/[/\\]/).pop() || filename;
  const dot = base.lastIndexOf(".");
  return dot >= 0 ? base.slice(dot).toLowerCase() : "";
}

export type RfqFileIssue = "tooLarge" | "typeNotAllowed" | null;

export function looksLikeStep(text: string): boolean {
  return text.replace(/^\uFEFF/, "").trimStart().startsWith(STEP_MAGIC);
}

export function validateRfqFile(file: File): RfqFileIssue {
  if (file.size > RFQ_MAX_FILE_BYTES) return "tooLarge";
  if (!ALLOWED.has(rfqFileSuffix(file.name))) return "typeNotAllowed";
  return null;
}

function withStepName(file: File): File {
  const suffix = rfqFileSuffix(file.name);
  const base = file.name.split(/[/\\]/).pop() || "model";
  const named = suffix ? base.slice(0, -suffix.length) + ".step" : `${base}.step`;
  return new File([file], named, { type: "application/octet-stream", lastModified: file.lastModified });
}

const CAD = new Set<string>(CAD_SUFFIXES);

export async function prepareRfqFile(file: File): Promise<{ file: File; issue: RfqFileIssue }> {
  if (file.size > RFQ_MAX_FILE_BYTES) return { file, issue: "tooLarge" };
  const suffix = rfqFileSuffix(file.name);
  if (CAD.has(suffix)) return { file, issue: null };
  try {
    const head = await file.slice(0, 80).text();
    if (looksLikeStep(head)) return { file: withStepName(file), issue: null };
  } catch {
    /* binary or unreadable head — fall through */
  }
  if (ALLOWED.has(suffix)) return { file, issue: null };
  return { file, issue: "typeNotAllowed" };
}
