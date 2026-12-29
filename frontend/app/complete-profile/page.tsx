"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";

import { LanguageSelector } from "@/components/language-selector";
import { Logo } from "@/components/logo";
import { MissingConfigScreen } from "@/components/missing-config";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { apiFetch, isAPIError } from "@/lib/api";
import { createClient } from "@/lib/supabase/client";
import { useSupabaseConfig } from "@/lib/supabase/public-config";
import { useLocale, useTranslations } from "next-intl";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { zodResolver } from "@hookform/resolvers/zod";

const schema = z.object({
  full_name: z.string().min(2),
  company_name: z.string().min(2),
});

/** Validate that a redirect target is a safe relative path. */
function safeNext(raw: string | null, fallback: string): string {
  if (!raw) return fallback;
  const decoded = decodeURIComponent(raw);
  if (/^\/[a-zA-Z0-9/_-]*$/.test(decoded)) return decoded;
  return fallback;
}

type FormValues = z.infer<typeof schema>;

function CompleteProfileForm() {
  const router = useRouter();
  const next = safeNext(useSearchParams().get("next"), "/app");
  const locale = useLocale();
  const t = useTranslations("completeProfile");
  const [error, setError] = useState("");
  const form = useForm<FormValues>({ resolver: zodResolver(schema) });

  // Redirect if already active
  useEffect(() => {
    async function check() {
      const supabase = createClient();
      const { data } = await supabase.auth.getSession();
      const token = data.session?.access_token;
      if (!token) {
        router.replace("/login");
        return;
      }
      try {
        const status = await apiFetch<{
          is_active_buyer: boolean;
          is_supplier: boolean;
          needs_email_verification: boolean;
          needs_profile_completion: boolean;
        }>(
          "/api/v1/auth/onboarding-status",
          { token },
        );
        if (status.needs_email_verification) {
          router.replace("/verify-email");
          return;
        }
        if (!status.needs_profile_completion && (status.is_active_buyer || status.is_supplier)) {
          router.refresh();
          router.replace(next);
          return;
        }
      } catch {
        // Stay on page if check fails
      }
    }
    check();
  }, [router, next]);

  // Pre-fill name from metadata
  useEffect(() => {
    const supabase = createClient();
    supabase.auth.getUser().then(({ data }) => {
      const meta = data.user?.user_metadata || {};
      if (meta.full_name) form.setValue("full_name", meta.full_name);
      if (meta.company_name) form.setValue("company_name", meta.company_name);
    });
  }, [form]);

  async function onSubmit(values: FormValues) {
    setError("");
    try {
      const supabase = createClient();
      const { data } = await supabase.auth.getSession();
      const token = data.session?.access_token;
      if (!token) {
        router.replace("/login");
        return;
      }

      await apiFetch("/api/v1/auth/complete-profile", {
        method: "POST",
        token,
        body: JSON.stringify(values),
      });

      // Update locale preferences
      try {
        await apiFetch("/api/v1/me", {
          method: "PATCH",
          token,
          body: JSON.stringify({ preferred_language: locale, communication_language: locale }),
        });
      } catch {
        // Non-critical
      }

      router.refresh();
      router.replace(next);
    } catch (err) {
      if (isAPIError(err)) {
        setError(err.message);
      } else {
        setError(t("saveFailed"));
      }
    }
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-md items-center px-4 py-8">
      <Card className="w-full">
        <div className="mb-4 flex items-start justify-between gap-3">
          <Logo size="md" />
          <LanguageSelector compact />
        </div>

        <p className="text-xs font-medium uppercase tracking-widest text-orange-400">One quick check</p>
        <h1 className="mt-2 text-xl font-semibold text-white">Confirm your account</h1>
        <p className="mt-1 text-sm text-slate-400">
          We only need your name and company to protect project and opportunity ownership. Add other profile details later.
        </p>

        <form className="mt-6 space-y-4" onSubmit={form.handleSubmit(onSubmit)}>
          <div>
            <Label>{t("yourName")}</Label>
            <Input placeholder={t("yourNamePlaceholder")} {...form.register("full_name")} />
          </div>

          <div>
            <Label>{t("companyName")}</Label>
            <Input placeholder={t("companyNamePlaceholder")} {...form.register("company_name")} />
          </div>

          {error ? <p className="text-sm text-red-400">{error}</p> : null}

          <Button type="submit" className="w-full" disabled={form.formState.isSubmitting}>
            {form.formState.isSubmitting ? t("submitting") : t("submit")}
          </Button>
        </form>
      </Card>
    </main>
  );
}

function CompleteProfilePage() {
  const common = useTranslations("common");
  const { ready, configured } = useSupabaseConfig();
  if (!ready) return <p className="p-8 text-slate-400">{common("loading")}</p>;
  if (!configured) return <MissingConfigScreen />;
  return (
    <Suspense fallback={<p className="p-8 text-slate-400">{common("loading")}</p>}>
      <CompleteProfileForm />
    </Suspense>
  );
}

export default function CompleteProfilePageBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <CompleteProfilePage />
    </ClientOnly>
  );
}

