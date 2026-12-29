"use client";

import { TermHint, TerminologyScope } from "@/components/term-hint";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Label, Textarea } from "@/components/ui/input";
import { apiFetchAuth, isAPIError, safeErrorMessage } from "@/lib/api";
import { buyerPrefix, withBuyerPrefix } from "@/lib/app-paths";
import { getAccessToken } from "@/lib/session";
import { computeRfqCompleteness, reviewAssumptions, type AssumptionKey, type CompletenessAspect } from "@/lib/rfq-completeness";
import { validateRfqForm, type RfqValidationErrors } from "@/lib/validations/rfq";
import { RfqFilePicker } from "@/components/rfq/rfq-file-picker";
import { RFQ_CAD_ACCEPT, prepareRfqFile } from "@/lib/rfq-files";
import {
  attachmentFromApi,
  clearRfqDraft,
  draftEditableStatus,
  fileIdentity,
  isCadAttachment,
  persistableAttachments,
  provisionalRfqTitle,
  readRfqDraft,
  readSubmittedRfq,
  writeRfqDraft,
  writeSubmittedRfq,
  type SavedRfqAttachment,
} from "@/lib/rfq-draft";
import {
  CAVITY_BANDS,
  EMPTY_RFQ_FORM,
  LIFE_BANDS,
  PRIORITY_OPTIONS,
  STEEL_OPTIONS,
  formToSpecification,
  type RfqFormState,
  type TriState,
} from "@/lib/rfq-form";
import { QuotationOptionsBuilder, QuotationReviewTable } from "@/components/rfq/quotation-options-builder";
import { payloadFromDrafts, type QuotationScenarioDraft } from "@/lib/quotation-scenarios";
import { LOGIN_FALLBACK_HREF } from "@/lib/routes";
import { cn } from "@/lib/utils";
import type { GlossaryTermId } from "@/i18n/glossary";
import { useTranslations } from "next-intl";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";

const STEPS = ["files", "project", "life", "config", "runner", "materials", "part", "options", "review"] as const;
const SELECT_CLASS =
  "w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-orange-500";

function mergeAttachments(current: SavedRfqAttachment[], incoming: SavedRfqAttachment[]): SavedRfqAttachment[] {
  const byId = new Map(current.filter((file) => file.id).map((file) => [file.id as string, file]));
  const extras = current.filter((file) => !file.id);
  for (const file of incoming) {
    if (file.id) byId.set(file.id, { ...byId.get(file.id), ...file, uploading: false, error: false });
  }
  return [...byId.values(), ...extras];
}

type Option = { value: string; label: string };

function Field({
  label,
  hint,
  term,
  children,
}: {
  label: ReactNode;
  hint?: string;
  term?: GlossaryTermId;
  children: ReactNode;
}) {
  return (
    <div>
      <Label className="flex flex-wrap items-center gap-1">
        {term ? <TermHint term={term}>{label}</TermHint> : label}
      </Label>
      {hint ? <p className="mb-1 text-xs text-slate-500">{hint}</p> : null}
      {children}
    </div>
  );
}

function ChoiceCards({
  name,
  value,
  onChange,
  options,
}: {
  name: string;
  value: string;
  onChange: (value: string) => void;
  options: Option[];
}) {
  return (
    <div className="grid gap-2 sm:grid-cols-2">
      {options.map((option) => (
        <label
          key={option.value}
          className={cn(
            "flex cursor-pointer items-start gap-2 rounded-lg border px-3 py-2 text-sm",
            value === option.value ? "border-orange-500 bg-orange-950/40 text-white" : "border-slate-700 text-slate-200",
          )}
        >
          <input
            type="radio"
            name={name}
            className="mt-1"
            checked={value === option.value}
            onChange={() => onChange(option.value)}
          />
          <span>{option.label}</span>
        </label>
      ))}
    </div>
  );
}

function TriSelect({
  value,
  onChange,
  yes,
  no,
  unsure,
}: {
  value: TriState;
  onChange: (value: TriState) => void;
  yes: string;
  no: string;
  unsure: string;
}) {
  return (
    <select className={SELECT_CLASS} value={value} onChange={(e) => onChange(e.target.value as TriState)}>
      <option value="">{unsure}</option>
      <option value="yes">{yes}</option>
      <option value="no">{no}</option>
      <option value="unsure">{unsure}</option>
    </select>
  );
}

export function RfqWizard({ token, ready }: { token: string | null; ready: boolean }) {
  const t = useTranslations("wizard");
  const rfq = useTranslations("rfq");
  const common = useTranslations("common");
  const router = useRouter();
  const pathname = usePathname();
  const [step, setStep] = useState(0);
  const [form, setForm] = useState<RfqFormState>(EMPTY_RFQ_FORM);
  const [attachments, setAttachments] = useState<SavedRfqAttachment[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState<{ id: string; status: string } | null>(null);
  const [advanced, setAdvanced] = useState(false);
  const [validationErrors, setValidationErrors] = useState<RfqValidationErrors>({});
  const [optionMode, setOptionMode] = useState<"single" | "compare">("single");
  const [scenarioDrafts, setScenarioDrafts] = useState<QuotationScenarioDraft[]>([]);
  const [hydrated, setHydrated] = useState(false);
  const createdProjectId = useRef<string | null>(null);
  const uploadedKeys = useRef<Set<string>>(new Set());
  const pendingFiles = useRef<Map<string, File>>(new Map());
  const draftCreate = useRef<Promise<string> | null>(null);
  const errorRef = useRef<HTMLParagraphElement | null>(null);
  const currentStep = STEPS[step];
  const uploading = attachments.some((file) => file.uploading);
  const hasSavedFiles = attachments.some((file) => Boolean(file.id) && !file.error && !file.uploading);

  useEffect(() => {
    const done = readSubmittedRfq();
    if (done?.id) {
      setSubmitted(done);
      createdProjectId.current = done.id;
      setHydrated(true);
      return;
    }
    const draft = readRfqDraft();
    if (draft) {
      createdProjectId.current = draft.projectId;
      setForm(draft.form);
      setAttachments(draft.files);
      setStep(Math.min(draft.step, STEPS.length - 1));
      setOptionMode(draft.optionMode);
      setScenarioDrafts(draft.scenarioDrafts);
      for (const file of draft.files) {
        if (file.id) uploadedKeys.current.add(file.key);
      }
    }
    setHydrated(true);
  }, []);

  useEffect(() => {
    if (!hydrated || submitted || !token) return;
    const projectId = createdProjectId.current;
    if (!projectId) return;
    let cancelled = false;
    void (async () => {
      try {
        const bundle = await apiFetchAuth<{
          project?: { status?: string };
          files?: Array<{
            id?: string;
            file_name?: string;
            original_file_name?: string;
            file_size?: number;
            cad_status?: string | null;
            extraction_status?: string | null;
          }>;
        }>(`/api/v1/projects/${projectId}`, { token });
        if (cancelled) return;
        const status = bundle.project?.status;
        if (status && !draftEditableStatus(status)) {
          markSubmitted(projectId, status);
          return;
        }
        const restored = (bundle.files || []).map(attachmentFromApi).filter((row): row is SavedRfqAttachment => Boolean(row));
        if (restored.length) {
          setAttachments((current) => mergeAttachments(current, restored));
          for (const file of restored) uploadedKeys.current.add(file.key);
        }
      } catch {
        /* keep local draft if the API is temporarily unavailable */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [hydrated, submitted, token]);

  useEffect(() => {
    if (!hydrated || submitted) return;
    writeRfqDraft({
      projectId: createdProjectId.current,
      files: persistableAttachments(attachments),
      form,
      step,
      optionMode,
      scenarioDrafts,
    });
  }, [hydrated, submitted, attachments, form, step, optionMode, scenarioDrafts]);

  const completeness = useMemo(() => computeRfqCompleteness(form), [form]);
  const assumptions = useMemo(() => reviewAssumptions(form), [form]);

  function patch<K extends keyof RfqFormState>(key: K, value: RfqFormState[K]) {
    setForm((current) => ({ ...current, [key]: value }));
  }

  function togglePriority(value: string) {
    setForm((current) => {
      const selected = current.customer_priorities.includes(value)
        ? current.customer_priorities.filter((item) => item !== value)
        : [...current.customer_priorities, value];
      return { ...current, customer_priorities: selected };
    });
  }

  function showError(message: string) {
    setError(message);
    queueMicrotask(() => errorRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" }));
  }

  function fail(err: unknown, fallback: string) {
    if (err instanceof Error && err.message === "timeout") showError(t("timeout"));
    else if (err instanceof Error && err.message === "apiDown") showError(t("apiDown"));
    else if (isAPIError(err) && err.status === 401) showError(common("signInAgain"));
    else if (isAPIError(err) && (err.status === 400 || err.code.startsWith("scenario_"))) {
      showError(safeErrorMessage(err, t("validationFailed")));
    } else {
      showError(safeErrorMessage(err, fallback));
    }
  }

  function markSubmitted(projectId: string, status = "submitted") {
    const next = { id: projectId, status };
    setSubmitted(next);
    createdProjectId.current = projectId;
    writeSubmittedRfq(next);
    clearRfqDraft();
  }

  async function authToken(): Promise<string | null> {
    return (await getAccessToken(true)) || token;
  }

  async function ensureDraftProject(accessToken: string, title: string): Promise<string> {
    if (createdProjectId.current) return createdProjectId.current;
    if (!draftCreate.current) {
      draftCreate.current = (async () => {
        const project = await apiFetchAuth<{ id: string }>("/api/v1/projects", {
          method: "POST",
          token: accessToken,
          body: JSON.stringify({ title, process_code: "injection_mold" }),
        });
        if (!project?.id) throw new Error("createFailed");
        createdProjectId.current = project.id;
        return project.id;
      })();
    }
    try {
      return await draftCreate.current;
    } catch (err) {
      draftCreate.current = null;
      throw err;
    }
  }

  async function syncTitle(accessToken: string, projectId: string) {
    const title = provisionalRfqTitle(form, attachments, t("untitledDraft"));
    if (title.length < 3) return;
    try {
      await apiFetchAuth(`/api/v1/projects/${projectId}`, {
        method: "PATCH",
        token: accessToken,
        body: JSON.stringify({ title }),
      });
    } catch {
      /* title sync is best-effort; submit still proceeds */
    }
  }

  function reportUploadError(err: unknown) {
    if (isAPIError(err) && err.status === 401) showError(common("signInAgain"));
    else if (err instanceof Error && err.message === "timeout") showError(t("timeout"));
    else if (err instanceof Error && err.message === "apiDown") showError(t("apiDown"));
    else {
      const fallback = t("uploadFailedUnknown");
      const message = safeErrorMessage(err, fallback);
      const ref = isAPIError(err) && typeof err.details.reference_id === "string" ? err.details.reference_id : "";
      showError(ref ? `${message} ${t("uploadReference", { reference_id: ref })}` : message);
    }
  }

  async function uploadAttachment(file: File, key: string, accessToken: string, projectId: string) {
    const body = new FormData();
    body.append("file", file);
    const uploaded = await apiFetchAuth<{
      id?: string;
      file_name?: string;
      cad_status?: string | null;
      extraction_status?: string | null;
      file_size?: number;
    }>(`/api/v1/projects/${projectId}/files`, {
      method: "POST",
      token: accessToken,
      body,
      timeoutMs: 120_000,
    });
    uploadedKeys.current.add(key);
    pendingFiles.current.delete(key);
    setAttachments((current) =>
      current.map((item) =>
        item.key === key
          ? {
              ...item,
              id: uploaded.id,
              name: uploaded.file_name || item.name,
              size: uploaded.file_size || item.size,
              cad_status: uploaded.cad_status ?? item.cad_status,
              extraction_status: uploaded.extraction_status ?? item.extraction_status,
              uploading: false,
              error: false,
            }
          : item,
      ),
    );
  }

  async function persistSelectedFiles(incoming: File[]) {
    if (!incoming.length) return;
    const accessToken = await authToken();
    if (!accessToken) {
      showError(common("signInAgain"));
      return;
    }
    const accepted: File[] = [];
    for (const incomingFile of incoming) {
      const { file, issue } = await prepareRfqFile(incomingFile);
      if (issue === "tooLarge") {
        showError(t("fileTooLarge"));
        continue;
      }
      if (issue === "typeNotAllowed") {
        showError(t("fileTypeNotAllowed", { filename: incomingFile.name }));
        continue;
      }
      const key = fileIdentity(file);
      if (uploadedKeys.current.has(key) || pendingFiles.current.has(key)) continue;
      pendingFiles.current.set(key, file);
      accepted.push(file);
    }
    if (!accepted.length) return;
    setError(null);
    setAttachments((current) => [
      ...current,
      ...accepted.map((file) => ({
        key: fileIdentity(file),
        name: file.name,
        size: file.size,
        uploading: true,
        error: false,
      })),
    ]);
    try {
      const projectId = await ensureDraftProject(
        accessToken,
        provisionalRfqTitle(form, [...attachments, ...accepted], t("untitledDraft")),
      );
      for (const file of accepted) {
        const key = fileIdentity(file);
        try {
          await uploadAttachment(file, key, accessToken, projectId);
        } catch (err) {
          setAttachments((current) =>
            current.map((item) => (item.key === key ? { ...item, uploading: false, error: true } : item)),
          );
          reportUploadError(err);
        }
      }
    } catch (err) {
      for (const file of accepted) {
        const key = fileIdentity(file);
        pendingFiles.current.delete(key);
        setAttachments((current) =>
          current.map((item) => (item.key === key ? { ...item, uploading: false, error: true } : item)),
        );
      }
      fail(err, t("createFailed"));
    }
  }

  async function retryAttachment(key: string) {
    const file = pendingFiles.current.get(key);
    if (!file) return;
    const accessToken = await authToken();
    if (!accessToken) {
      showError(common("signInAgain"));
      return;
    }
    setAttachments((current) => current.map((item) => (item.key === key ? { ...item, uploading: true, error: false } : item)));
    try {
      const projectId = await ensureDraftProject(accessToken, provisionalRfqTitle(form, attachments, t("untitledDraft")));
      await uploadAttachment(file, key, accessToken, projectId);
      setError(null);
    } catch (err) {
      setAttachments((current) => current.map((item) => (item.key === key ? { ...item, uploading: false, error: true } : item)));
      reportUploadError(err);
    }
  }

  async function goNext() {
    if (uploading) {
      showError(t("uploadingWait"));
      return;
    }
    // Per-step Zod validation: only check fields rendered on the current step.
    const { errors } = validateRfqForm(form);
    const stepFields: Partial<Record<string, (keyof RfqValidationErrors)[]>> = {
      config: ["cavity_count", "family_part_count"],
      materials: ["glass_fiber_pct"],
      part: ["length_mm", "width_mm", "height_mm", "estimated_part_weight_g", "slider_count", "lifter_count"],
      life: ["mold_life_shots"],
      project: ["title", "part_name", "part_number", "industry", "annual_volume", "project_notes"],
    };
    const fieldsForStep = stepFields[currentStep] ?? [];
    const stepErrors: RfqValidationErrors = {};
    for (const f of fieldsForStep) {
      if (errors[f]) stepErrors[f] = errors[f];
    }
    if (Object.keys(stepErrors).length > 0) {
      setValidationErrors(stepErrors);
      return;
    }
    setValidationErrors({});
    if (currentStep === "project" && createdProjectId.current) {
      const accessToken = await authToken();
      if (accessToken) await syncTitle(accessToken, createdProjectId.current);
    }
    setStep((value) => Math.min(value + 1, STEPS.length - 1));
  }

  async function submit(fromUpload = false) {
    if (submitting || submitted) return;
    if (fromUpload && !hasSavedFiles) {
      showError(t("uploadBeforeAnalyze"));
      return;
    }
    const resolvedTitle = provisionalRfqTitle(form, attachments, "");
    if (resolvedTitle.length < 3 && form.title.trim().length < 3 && form.part_name.trim().length < 3) {
      showError(t("titleRequired"));
      return;
    }
    if (!fromUpload && !form.buyer_confirmed_review) {
      showError(t("confirmRequired"));
      return;
    }
    if (uploading) {
      showError(t("uploadingWait"));
      return;
    }
    setError(null);
    setSubmitting(true);
    try {
      const accessToken = await authToken();
      if (!accessToken) {
        showError(common("signInAgain"));
        return;
      }
      const title = provisionalRfqTitle(form, attachments, t("untitledDraft"));
      const spec = formToSpecification(form);
      const notes = [form.project_notes.trim(), form.quote_notes.trim()].filter(Boolean).join("\n\n");
      const scenarios = optionMode === "compare" ? payloadFromDrafts(scenarioDrafts) : [];
      let projectId = createdProjectId.current;
      if (!projectId) {
        try {
          projectId = await ensureDraftProject(accessToken, title);
        } catch (err) {
          fail(err, t("createFailed"));
          return;
        }
      }
      await syncTitle(accessToken, projectId);
      const pending = attachments.filter((item) => !item.id && pendingFiles.current.has(item.key));
      for (const item of pending) {
        const file = pendingFiles.current.get(item.key);
        if (!file) continue;
        try {
          await uploadAttachment(file, item.key, accessToken, projectId);
        } catch (err) {
          reportUploadError(err);
          return;
        }
      }
      try {
        await apiFetchAuth(`/api/v1/projects/${projectId}/analyze`, {
          method: "POST",
          token: accessToken,
          timeoutMs: 60_000,
          body: JSON.stringify({ notes, spec, buyer_confirmed: fromUpload ? false : true, scenarios }),
        });
      } catch (err) {
        if (isAPIError(err) && err.status === 409) {
          markSubmitted(projectId, typeof err.details.status === "string" ? err.details.status : "submitted");
          return;
        }
        fail(err, t("analyzeStartFailed"));
        return;
      }
      markSubmitted(projectId);
    } catch (err) {
      fail(err, t("submitFailed"));
    } finally {
      setSubmitting(false);
    }
  }

  const yes = t("yes");
  const no = t("no");
  const unsure = t("notSure");
  const unsureHelp = t("notSureHelp");
  const unsureMuju = t("notSureMuju");

  return (
    <TerminologyScope>
      <Card className="max-w-3xl">
        {submitted ? (
          <div>
            <p className="text-xs uppercase tracking-widest text-orange-400">{t("eyebrow")}</p>
            <h1 className="mt-2 text-2xl font-semibold text-white">{t("submitSuccessTitle")}</h1>
            <p className="mt-2 text-sm text-slate-300">{t("submitSuccessBody", { reference: submitted.id })}</p>
            <p className="mt-1 text-xs text-slate-500">{t("submitSuccessStatus", { status: submitted.status })}</p>
            <div className="mt-6">
              <Button type="button" onClick={() => router.push(withBuyerPrefix(`/projects/${submitted.id}`, buyerPrefix(pathname || "")))}>
                {t("openSubmittedRfq")}
              </Button>
            </div>
          </div>
        ) : (
          <>
        <p className="text-xs uppercase tracking-widest text-orange-400">{t("eyebrow")}</p>
        <h1 className="mt-2 text-2xl font-semibold text-white">{t("title")}</h1>
        <p className="mt-2 text-sm text-slate-400">{t("subtitle")}</p>
        <p className="mt-4 text-xs text-slate-500">{t("stepOf", { current: step + 1, total: STEPS.length })}</p>
        <div className="mt-2 flex flex-wrap gap-2">
          {STEPS.map((key, index) => (
            <button
              key={key}
              type="button"
              onClick={() => setStep(index)}
              className={cn(
                "rounded-full px-2.5 py-1 text-xs",
                index === step ? "bg-orange-950 text-orange-200" : "bg-slate-900 text-slate-500",
              )}
            >
              {index + 1}. {t(`step.${key}`)}
            </button>
          ))}
        </div>

        <div className="mt-6 space-y-4">
          {currentStep === "project" ? (
            <>
              <Field label={t("projectName")}>
                <Input value={form.title} onChange={(e) => patch("title", e.target.value)} placeholder={t("projectNamePh")} />
              </Field>
              <Field label={t("partName")}>
                <Input value={form.part_name} onChange={(e) => patch("part_name", e.target.value)} placeholder={t("partNamePh")} />
              </Field>
              <Field label={t("partNumber")} hint={t("optional")}>
                <Input value={form.part_number} onChange={(e) => patch("part_number", e.target.value)} placeholder={t("partNumberPh")} />
              </Field>
              <Field label={t("industry")} hint={t("optional")}>
                <Input value={form.industry} onChange={(e) => patch("industry", e.target.value)} placeholder={t("industryPh")} />
              </Field>
              <Field label={t("annualVolume")} hint={t("annualVolumeHelp")}>
                <Input
                  inputMode="numeric"
                  value={form.annual_volume}
                  onChange={(e) => patch("annual_volume", e.target.value)}
                  placeholder={t("annualVolumePh")}
                />
              </Field>
              <Field label={t("productionPeriod")} hint={t("optional")}>
                <Input value={form.production_period} onChange={(e) => patch("production_period", e.target.value)} placeholder={t("productionPeriodPh")} />
              </Field>
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label={t("toolDate")} hint={t("optional")}>
                  <Input type="date" value={form.tool_completion_date} onChange={(e) => patch("tool_completion_date", e.target.value)} />
                </Field>
                <Field label={t("deliveryDate")} hint={t("optional")}>
                  <Input type="date" value={form.target_delivery_date} onChange={(e) => patch("target_delivery_date", e.target.value)} />
                </Field>
              </div>
              <Field label={t("destCountry")} hint={t("optional")}>
                <Input value={form.destination_country} onChange={(e) => patch("destination_country", e.target.value)} placeholder={t("destCountryPh")} />
              </Field>
              <Field label={t("projectNotes")} hint={t("optional")}>
                <Textarea rows={4} value={form.project_notes} onChange={(e) => patch("project_notes", e.target.value)} placeholder={t("projectNotesPh")} />
              </Field>
              <p className="text-xs text-amber-200/90">{t("volumeVsLifeNote")}</p>
            </>
          ) : null}

          {currentStep === "life" ? (
            <>
              <h2 className="text-lg font-medium text-white">{t("lifeTitle")}</h2>
              <p className="text-sm text-slate-400">{t("lifeExplain")}</p>
              <Field label={t("lifeQuestion")} term="moldLife" hint={t("lifeHint")}>
                <ChoiceCards
                  name="mold_life_band"
                  value={form.mold_life_band}
                  onChange={(value) => patch("mold_life_band", value)}
                  options={LIFE_BANDS.map((band) => ({
                    value: band,
                    label: band === "unsure" ? unsureHelp : t(`lifeBand.${band}`),
                  }))}
                />
              </Field>
              <Field label={t("lifeCustom")} hint={t("optional")}>
                <Input
                  inputMode="numeric"
                  value={form.mold_life_shots}
                  onChange={(e) => patch("mold_life_shots", e.target.value)}
                  placeholder={t("lifeCustomPh")}
                />
              </Field>
              <Field label={t("lifeImportance")}>
                <ChoiceCards
                  name="mold_life_priority"
                  value={form.mold_life_priority}
                  onChange={(value) => patch("mold_life_priority", value)}
                  options={[
                    { value: "lowest_cost", label: t("lifeLowest") },
                    { value: "balanced", label: t("lifeBalanced") },
                    { value: "long_life", label: t("lifeLong") },
                    { value: "max_durability", label: t("lifeMax") },
                  ]}
                />
              </Field>
            </>
          ) : null}

          {currentStep === "config" ? (
            <>
              <Field label={t("cavityReq")} term="cavity" hint={t("cavityHint")}>
                <ChoiceCards
                  name="cavity_requirement"
                  value={form.cavity_requirement}
                  onChange={(value) => patch("cavity_requirement", value)}
                  options={CAVITY_BANDS.map((band) => ({
                    value: band,
                    label: band === "unsure" ? unsureHelp : t(`cavityBand.${band}`),
                  }))}
                />
              </Field>
              <Field label={t("cavitiesKnown")} hint={t("optional")}>
                <Input inputMode="numeric" value={form.cavity_count} onChange={(e) => patch("cavity_count", e.target.value)} />
                {validationErrors.cavity_count ? (
                  <p className="mt-1 text-xs text-red-400" role="alert">{validationErrors.cavity_count}</p>
                ) : null}
              </Field>
              <Field label={t("familyMold")} hint={t("familyHint")}>
                <TriSelect value={form.family_mold} onChange={(value) => patch("family_mold", value)} yes={yes} no={no} unsure={unsure} />
              </Field>
              {form.family_mold === "yes" ? (
                <>
                  <Field label={t("familyCount")}>
                    <Input inputMode="numeric" value={form.family_part_count} onChange={(e) => patch("family_part_count", e.target.value)} />
                  </Field>
                  <Field label={t("familyRefs")} hint={t("optional")}>
                    <Input value={form.family_part_references} onChange={(e) => patch("family_part_references", e.target.value)} />
                  </Field>
                </>
              ) : null}
              <Field label={t("construction")}>
                <select className={SELECT_CLASS} value={form.mold_construction} onChange={(e) => patch("mold_construction", e.target.value)}>
                  <option value="">{unsure}</option>
                  <option value="single_color">{t("constructionSingle")}</option>
                  <option value="two_shot">{t("constructionTwoShot")}</option>
                  <option value="insert">{t("constructionInsert")}</option>
                  <option value="overmold">{t("constructionOvermold")}</option>
                  <option value="other">{t("constructionOther")}</option>
                </select>
              </Field>
            </>
          ) : null}

          {currentStep === "runner" ? (
            <>
              <Field label={t("runnerTitle")} term="hotRunner" hint={t("runnerHelp")}>
                <ChoiceCards
                  name="runner_system"
                  value={form.runner_system}
                  onChange={(value) => patch("runner_system", value)}
                  options={[
                    { value: "cold", label: t("cold") },
                    { value: "hot", label: t("hot") },
                    { value: "unsure", label: unsureMuju },
                  ]}
                />
              </Field>
              {form.runner_system === "hot" ? (
                <>
                  <Field label={t("hrBrand")} hint={t("optional")}>
                    <Input value={form.hot_runner_brand} onChange={(e) => patch("hot_runner_brand", e.target.value)} placeholder={t("hrBrandPh")} />
                  </Field>
                  <Field label={t("hrDrops")} hint={t("optional")}>
                    <Input inputMode="numeric" value={form.hot_runner_drop_count} onChange={(e) => patch("hot_runner_drop_count", e.target.value)} />
                  </Field>
                  <Field label={t("hrGate")} term="gateType">
                    <select className={SELECT_CLASS} value={form.hot_runner_gate_type} onChange={(e) => patch("hot_runner_gate_type", e.target.value)}>
                      <option value="">{unsure}</option>
                      <option value="valve">{t("valve")}</option>
                      <option value="open">{t("open")}</option>
                      <option value="unsure">{unsure}</option>
                    </select>
                  </Field>
                </>
              ) : null}
              {form.runner_system === "cold" ? (
                <Field label={t("coldType")} term="coldRunner">
                  <select className={SELECT_CLASS} value={form.cold_runner_type} onChange={(e) => patch("cold_runner_type", e.target.value)}>
                    <option value="conventional">{t("coldConventional")}</option>
                    <option value="unsure">{t("coldUnknown")}</option>
                  </select>
                </Field>
              ) : null}
            </>
          ) : null}

          {currentStep === "materials" ? (
            <>
              <Field label={t("steelTitle")} term="steelGrade" hint={t("steelHelp")}>
                <ChoiceCards
                  name="steel_preference"
                  value={form.steel_preference}
                  onChange={(value) => patch("steel_preference", value)}
                  options={STEEL_OPTIONS.map((option) => ({
                    value: option,
                    label: option === "unsure" ? unsureHelp : option === "no_preference" ? t("noPreference") : option === "other" ? t("steelOther") : t(`steel.${option}`),
                  }))}
                />
              </Field>
              <p className="text-xs text-slate-500">{t("steelRecommend")}</p>
              {form.steel_preference === "other" ? (
                <Field label={t("steelOther")}>
                  <Input value={form.steel_other} onChange={(e) => patch("steel_other", e.target.value)} placeholder={t("steelOtherPh")} />
                </Field>
              ) : null}
              <Field label={t("resin")} hint={t("resinHint")}>
                <Input value={form.plastic_material} onChange={(e) => patch("plastic_material", e.target.value)} placeholder={t("resinPh")} />
              </Field>
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label={t("grade")} hint={t("optional")}>
                  <Input value={form.material_grade} onChange={(e) => patch("material_grade", e.target.value)} placeholder={t("gradePh")} />
                </Field>
                <Field label={t("brand")} hint={t("optional")}>
                  <Input value={form.resin_brand} onChange={(e) => patch("resin_brand", e.target.value)} placeholder={t("brandPh")} />
                </Field>
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label={t("filled")}>
                  <TriSelect value={form.filled} onChange={(value) => patch("filled", value)} yes={yes} no={no} unsure={unsure} />
                </Field>
                <Field label={t("gfPct")} hint={t("optional")}>
                  <Input inputMode="decimal" value={form.glass_fiber_pct} onChange={(e) => patch("glass_fiber_pct", e.target.value)} />
                  {validationErrors.glass_fiber_pct ? (
                    <p className="mt-1 text-xs text-red-400" role="alert">{validationErrors.glass_fiber_pct}</p>
                  ) : null}
                </Field>
                <Field label={t("flame")}>
                  <TriSelect value={form.flame_retardant} onChange={(value) => patch("flame_retardant", value)} yes={yes} no={no} unsure={unsure} />
                </Field>
                <Field label={t("corrosive")}>
                  <TriSelect value={form.corrosive_material} onChange={(value) => patch("corrosive_material", value)} yes={yes} no={no} unsure={unsure} />
                </Field>
                <Field label={t("abrasive")}>
                  <TriSelect value={form.abrasive_material} onChange={(value) => patch("abrasive_material", value)} yes={yes} no={no} unsure={unsure} />
                </Field>
              </div>
            </>
          ) : null}

          {currentStep === "part" ? (
            <>
              <div className="grid gap-4 sm:grid-cols-3">
                <Field label={t("dimsL")}>
                  <Input inputMode="decimal" value={form.length_mm} onChange={(e) => patch("length_mm", e.target.value)} />
                </Field>
                <Field label={t("dimsW")}>
                  <Input inputMode="decimal" value={form.width_mm} onChange={(e) => patch("width_mm", e.target.value)} />
                </Field>
                <Field label={t("dimsH")}>
                  <Input inputMode="decimal" value={form.height_mm} onChange={(e) => patch("height_mm", e.target.value)} />
                </Field>
              </div>
              <Field label={t("weight")} hint={t("optional")}>
                <Input inputMode="decimal" value={form.estimated_part_weight_g} onChange={(e) => patch("estimated_part_weight_g", e.target.value)} placeholder={t("weightPh")} />
              </Field>
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label={t("surface")}>
                  <Input value={form.surface_finish} onChange={(e) => patch("surface_finish", e.target.value)} />
                </Field>
                <Field label={t("textureField")}>
                  <Input value={form.texture} onChange={(e) => patch("texture", e.target.value)} />
                </Field>
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label={t("cosmetic")}>
                  <TriSelect value={form.cosmetic_part} onChange={(value) => patch("cosmetic_part", value)} yes={yes} no={no} unsure={unsure} />
                </Field>
                <Field label={t("visible")}>
                  <TriSelect value={form.visible_surface} onChange={(value) => patch("visible_surface", value)} yes={yes} no={no} unsure={unsure} />
                </Field>
                <Field label={t("classA")}>
                  <TriSelect value={form.class_a_surface} onChange={(value) => patch("class_a_surface", value)} yes={yes} no={no} unsure={unsure} />
                </Field>
                <Field label={t("tightTol")}>
                  <TriSelect value={form.tight_tolerances} onChange={(value) => patch("tight_tolerances", value)} yes={yes} no={no} unsure={unsure} />
                </Field>
                <Field label={t("undercuts")}>
                  <TriSelect value={form.undercuts} onChange={(value) => patch("undercuts", value)} yes={yes} no={no} unsure={unsure} />
                </Field>
                <Field label={t("inserts")}>
                  <TriSelect value={form.inserts} onChange={(value) => patch("inserts", value)} yes={yes} no={no} unsure={unsure} />
                </Field>
              </div>
              <Field label={t("appearance")}>
                <select className={SELECT_CLASS} value={form.appearance_level} onChange={(e) => patch("appearance_level", e.target.value)}>
                  <option value="">{unsure}</option>
                  <option value="standard">{t("levelStandard")}</option>
                  <option value="high">{t("levelHigh")}</option>
                  <option value="very_high">{t("levelVeryHigh")}</option>
                  <option value="unsure">{unsure}</option>
                </select>
              </Field>
              <button type="button" className="text-sm text-orange-300" onClick={() => setAdvanced((value) => !value)}>
                {advanced ? t("hideAdvanced") : t("showAdvanced")}
              </button>
              {advanced ? (
                <div className="grid gap-4 rounded-lg border border-slate-800 p-4 sm:grid-cols-2">
                  <Field label={t("optical")}>
                    <TriSelect value={form.optical_requirements} onChange={(value) => patch("optical_requirements", value)} yes={yes} no={no} unsure={unsure} />
                  </Field>
                  <Field label={t("threads")}>
                    <TriSelect value={form.threads} onChange={(value) => patch("threads", value)} yes={yes} no={no} unsure={unsure} />
                  </Field>
                  <Field label={t("sliders")} term="slider">
                    <TriSelect value={form.sliders} onChange={(value) => patch("sliders", value)} yes={yes} no={no} unsure={unsure} />
                  </Field>
                  <Field label={t("sliderCount")} hint={t("optional")}>
                    <Input inputMode="numeric" value={form.slider_count} onChange={(e) => patch("slider_count", e.target.value)} />
                  </Field>
                  <Field label={t("lifters")} term="lifter">
                    <Input inputMode="numeric" value={form.lifter_count} onChange={(e) => patch("lifter_count", e.target.value)} />
                  </Field>
                  <Field label={t("unscrewing")}>
                    <TriSelect value={form.unscrewing} onChange={(value) => patch("unscrewing", value)} yes={yes} no={no} unsure={unsure} />
                  </Field>
                  <Field label={t("sideActions")}>
                    <TriSelect value={form.side_actions} onChange={(value) => patch("side_actions", value)} yes={yes} no={no} unsure={unsure} />
                  </Field>
                  <Field label={t("gateType")} term="gateType">
                    <Input value={form.gate_type} onChange={(e) => patch("gate_type", e.target.value)} placeholder={unsureMuju} />
                  </Field>
                  <Field label={t("gateLocation")}>
                    <Input value={form.gate_location} onChange={(e) => patch("gate_location", e.target.value)} placeholder={unsureMuju} />
                  </Field>
                  <Field label={t("ejectionType")} term="ejection">
                    <Input value={form.ejection_type} onChange={(e) => patch("ejection_type", e.target.value)} placeholder={unsureMuju} />
                  </Field>
                  <Field label={t("weld")}>
                    <select className={SELECT_CLASS} value={form.weld_line_restriction} onChange={(e) => patch("weld_line_restriction", e.target.value)}>
                      <option value="">{unsure}</option>
                      <option value="standard">{t("levelStandard")}</option>
                      <option value="high">{t("levelHigh")}</option>
                      <option value="very_high">{t("levelVeryHigh")}</option>
                    </select>
                  </Field>
                  <Field label={t("sink")}>
                    <select className={SELECT_CLASS} value={form.sink_mark_restriction} onChange={(e) => patch("sink_mark_restriction", e.target.value)}>
                      <option value="">{unsure}</option>
                      <option value="standard">{t("levelStandard")}</option>
                      <option value="high">{t("levelHigh")}</option>
                      <option value="very_high">{t("levelVeryHigh")}</option>
                    </select>
                  </Field>
                  <Field label={t("flash")}>
                    <select className={SELECT_CLASS} value={form.flash_tolerance} onChange={(e) => patch("flash_tolerance", e.target.value)}>
                      <option value="">{unsure}</option>
                      <option value="standard">{t("levelStandard")}</option>
                      <option value="high">{t("levelHigh")}</option>
                      <option value="very_high">{t("levelVeryHigh")}</option>
                    </select>
                  </Field>
                  <Field label={t("polish")}>
                    <select className={SELECT_CLASS} value={form.polish_requirement} onChange={(e) => patch("polish_requirement", e.target.value)}>
                      <option value="">{unsure}</option>
                      <option value="standard">{t("levelStandard")}</option>
                      <option value="high">{t("levelHigh")}</option>
                      <option value="very_high">{t("levelVeryHigh")}</option>
                    </select>
                  </Field>
                </div>
              ) : null}
            </>
          ) : null}

          {currentStep === "options" ? (
            <QuotationOptionsBuilder
              mode={optionMode}
              onModeChange={(value) => {
                setOptionMode(value);
                if (value === "single") setScenarioDrafts([]);
              }}
              drafts={scenarioDrafts}
              onDraftsChange={setScenarioDrafts}
              preselected={{
                cavity_count: form.cavity_requirement === "32_plus" ? "16" : form.cavity_requirement || form.cavity_count,
                runner_system: form.runner_system,
                steel_preference: form.steel_preference,
                mold_life_band: form.mold_life_band,
              }}
            />
          ) : null}

          {currentStep === "files" ? (
            <>
              <h2 className="text-lg font-medium text-white">{t("filesTitle")}</h2>
              <p className="text-sm text-slate-400">{t("filesFirstBody")}</p>
              <p className="text-xs text-emerald-300">{t("filesSavedNote")}</p>
              <p className="text-xs text-slate-500">{hasSavedFiles ? t("analyzeFromFilesHint") : t("filesOptionalNote")}</p>
              <Field label={t("filesAdd")} hint={t("fileTypes")}>
                <RfqFilePicker
                  accept={RFQ_CAD_ACCEPT}
                  onFiles={(files) => void persistSelectedFiles(files)}
                  chooseLabel={t("filesChoose")}
                  dropLabel={t("filesDropHint")}
                  browseAllLabel={t("filesBrowseAll")}
                />
                <p className="mt-1 text-xs text-slate-500">{rfq("cadNote")}</p>
              </Field>
              {attachments.length ? (
                <ul className="space-y-2 rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                  {attachments.map((file) => (
                    <li key={file.key} className="flex flex-wrap items-center justify-between gap-2 text-sm" data-testid="rfq-saved-file">
                      <span className="min-w-0 break-all text-slate-100">{file.name}</span>
                      <span className="text-xs text-slate-400" data-testid="rfq-file-status">
                        {file.uploading
                          ? t("filesUploading", { filename: file.name })
                          : file.error
                            ? t("uploadFailedUnknown")
                            : file.id && isCadAttachment(file.name)
                              ? t("filesCadStored")
                              : t("filesSaved")}
                      </span>
                      {file.error ? (
                        <Button type="button" variant="outline" onClick={() => void retryAttachment(file.key)}>
                          {t("retryUpload")}
                        </Button>
                      ) : null}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-xs text-slate-500">{t("filesNone")}</p>
              )}
              <Field label={t("quoteQuestion")}>
                <TriSelect value={form.has_supplier_quote} onChange={(value) => patch("has_supplier_quote", value)} yes={yes} no={no} unsure={unsure} />
              </Field>
              {form.has_supplier_quote === "yes" ? (
                <Field label={t("quoteNotes")} hint={t("optional")}>
                  <Textarea rows={4} value={form.quote_notes} onChange={(e) => patch("quote_notes", e.target.value)} placeholder={t("quoteNotesPh")} />
                </Field>
              ) : null}
            </>
          ) : null}

          {currentStep === "review" ? (
            <ReviewStep
              form={form}
              attachments={attachments}
              completeness={completeness}
              assumptions={assumptions}
              drafts={optionMode === "compare" ? scenarioDrafts : []}
              onDraftsChange={setScenarioDrafts}
              onTogglePriority={togglePriority}
              onConfirm={(value) => patch("buyer_confirmed_review", value)}
            />
          ) : null}
        </div>

        {error ? (
          <p ref={errorRef} className="mt-4 text-sm text-red-400" role="alert">
            {error}
          </p>
        ) : null}
        {!ready ? <p className="mt-4 text-sm text-slate-500">{rfq("checkingSession")}</p> : null}
        {ready && !token ? (
          <p className="mt-4 text-sm text-red-400">
            {common("signInAgain")}{" "}
            <a className="underline" href={LOGIN_FALLBACK_HREF}>
              {common("login")}
            </a>
          </p>
        ) : null}

        <div className="mt-6 flex flex-wrap gap-3">
          {step > 0 ? (
            <Button type="button" variant="outline" onClick={() => { setValidationErrors({}); setStep((value) => value - 1); }} disabled={submitting}>
              {t("back")}
            </Button>
          ) : null}
          {uploading ? <p className="w-full text-xs text-slate-400">{t("uploadingWait")}</p> : null}
          {currentStep === "files" ? (
            <>
              {hasSavedFiles ? (
                <Button
                  type="button"
                  onClick={() => void submit(true)}
                  disabled={!ready || submitting || uploading}
                  data-testid="rfq-wizard-analyze-upload"
                >
                  {submitting ? t("submitting") : t("analyzeFromFiles")}
                </Button>
              ) : null}
              <Button type="button" variant={hasSavedFiles ? "outline" : "primary"} onClick={() => void goNext()} disabled={uploading}>
                {hasSavedFiles ? t("addDetails") : t("next")}
              </Button>
            </>
          ) : step < STEPS.length - 1 ? (
            <Button type="button" onClick={() => void goNext()} disabled={uploading || Object.keys(validationErrors).length > 0}>
              {t("next")}
            </Button>
          ) : (
            <div className="flex min-w-0 flex-col gap-2">
              {!form.buyer_confirmed_review ? <p className="text-xs text-amber-200">{t("confirmHint")}</p> : null}
              <Button
                type="button"
                onClick={() => void submit()}
                disabled={!ready || submitting}
                data-testid="rfq-wizard-submit"
              >
                {submitting ? t("submitting") : rfq("analyzeCta")}
              </Button>
            </div>
          )}
        </div>
          </>
        )}
      </Card>
    </TerminologyScope>
  );
}

function ReviewStep({
  form,
  attachments,
  completeness,
  assumptions,
  drafts,
  onDraftsChange,
  onTogglePriority,
  onConfirm,
}: {
  form: RfqFormState;
  attachments: SavedRfqAttachment[];
  completeness: ReturnType<typeof computeRfqCompleteness>;
  assumptions: AssumptionKey[];
  drafts: QuotationScenarioDraft[];
  onDraftsChange: (drafts: QuotationScenarioDraft[]) => void;
  onTogglePriority: (value: string) => void;
  onConfirm: (value: boolean) => void;
}) {
  const t = useTranslations("wizard");
  const dash = useTranslations("common")("emDash");
  const spec = formToSpecification(form);
  const lifeLabel = form.mold_life_shots || (form.mold_life_band ? t(`lifeBand.${form.mold_life_band}` as "lifeBand.prototype") : dash);
  const cavityLabel = form.cavity_count || (form.cavity_requirement ? t(`cavityBand.${form.cavity_requirement}` as "cavityBand.1") : dash);
  const runnerLabel =
    form.runner_system === "hot" ? t("hot") : form.runner_system === "cold" ? t("cold") : dash;
  const steelLabel =
    form.steel_preference && !["unsure", "no_preference", "other"].includes(form.steel_preference)
      ? t(`steel.${form.steel_preference}` as "steel.p20")
      : form.steel_other || dash;
  const mechanisms = [
    form.sliders === "yes" ? t("sliders") : null,
    form.lifter_count ? t("lifters") : null,
    form.inserts === "yes" ? t("inserts") : null,
    form.undercuts === "yes" ? t("undercuts") : null,
    form.unscrewing === "yes" ? t("unscrewing") : null,
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <>
      <Field label={t("priorityTitle")}>
        <div className="grid gap-2 sm:grid-cols-2">
          {PRIORITY_OPTIONS.map((option) => (
            <label key={option} className="flex items-center gap-2 text-sm text-slate-200">
              <input
                type="checkbox"
                checked={form.customer_priorities.includes(option)}
                onChange={() => onTogglePriority(option)}
              />
              {t(`priority.${option}`)}
            </label>
          ))}
        </div>
      </Field>

      <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-4">
        <p className="text-xs uppercase tracking-widest text-orange-400">{t("completenessTitle")}</p>
        <p className="mt-2 text-lg font-medium text-white">{t(`level.${completeness.level}`)}</p>
        <p className="mt-1 text-sm text-slate-400">{t(`levelMsg.${completeness.level}`)}</p>
        {completeness.recommendBeforeCost ? <p className="mt-2 text-sm text-amber-200">{t("recommendLifeCavities")}</p> : null}
        {completeness.missingHighImpact.length ? (
          <p className="mt-2 text-xs text-slate-500">
            {t("missingPrefix")}{" "}
            {completeness.missingHighImpact.map((aspect: CompletenessAspect) => t(`impact.${aspect}`)).join(" · ")}
          </p>
        ) : null}
        <p className="mt-2 text-xs text-slate-600">{t("coverageNote", { score: completeness.score })}</p>
      </div>

      <div className="rounded-lg border border-slate-800 p-4">
        <h2 className="text-lg font-medium text-white">{t("reviewTitle")}</h2>
        <p className="mt-1 text-sm text-slate-400">{t("reviewLead")}</p>
        <dl className="mt-4 grid gap-2 text-sm">
          <Row label={t("rowPart")} value={(spec.part_name as string) || form.title || dash} />
          <Row
            label={t("rowFiles")}
            value={attachments.length ? attachments.map((file) => file.name).join(" · ") : dash}
          />
          <Row label={t("rowVolume")} value={form.annual_volume || dash} />
          <Row label={t("rowLife")} value={lifeLabel} />
          <Row label={t("rowCavities")} value={cavityLabel} />
          <Row label={t("rowMaterial")} value={form.plastic_material || dash} />
          <Row label={t("rowRunner")} value={runnerLabel} />
          <Row label={t("rowSteel")} value={steelLabel} />
          <Row label={t("rowSurface")} value={form.surface_finish || form.appearance_level || dash} />
          <Row label={t("rowMechanisms")} value={mechanisms || dash} />
          <Row label={t("rowDelivery")} value={form.target_delivery_date || form.tool_completion_date || dash} />
        </dl>
      </div>

      <QuotationReviewTable drafts={drafts} onChange={onDraftsChange} />

      <div className="rounded-lg border border-amber-900/60 bg-amber-950/20 p-4">
        <h3 className="font-medium text-amber-100">{t("sectionAssumptions")}</h3>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-300">
          {(assumptions.length ? assumptions : (["noneSpecified"] as const)).map((key) => (
            <li key={key}>{t(key)}</li>
          ))}
        </ul>
      </div>

      <label className="flex items-start gap-3 text-sm text-slate-200">
        <input
          type="checkbox"
          className="mt-1"
          checked={form.buyer_confirmed_review}
          onChange={(e) => onConfirm(e.target.checked)}
        />
        <span>{t("confirmLabel")}</span>
      </label>
    </>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="grid grid-cols-[10rem_1fr] gap-3">
      <dt className="text-slate-500">{label}</dt>
      <dd className="text-slate-100">{value}</dd>
    </div>
  );
}
