"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";
import { LanguageSelector } from "@/components/language-selector";
import { Logo } from "@/components/logo";
import { MissingConfigScreen } from "@/components/missing-config";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { isSupplierAccount, registrationRole, signupDestination, signupRole } from "@/lib/account-role";
import { apiFetch, isAPIError } from "@/lib/api";
import { createClient } from "@/lib/supabase/client";
import { useSupabaseConfig } from "@/lib/supabase/public-config";
import { zodResolver } from "@hookform/resolvers/zod";
import { useLocale, useTranslations } from "next-intl";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

const schema = z.object({
  full_name: z.string().min(2),
  company_name: z.string().min(2),
  email: z.string().email(),
  password: z.string().min(8),
});

/** Validate that a redirect target is a safe relative path. */
function safeNext(raw: string | null, fallback: string): string {
  if (!raw) return fallback;
  const decoded = decodeURIComponent(raw);
  if (/^\/[a-zA-Z0-9/_-]*$/.test(decoded)) return decoded;
  return fallback;
}

function SignupForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const role = signupRole(searchParams.get("role"));
  const requestedNext = safeNext(searchParams.get("next"), signupDestination(role));
  const next = role === "manufacturer" ? signupDestination(role) : requestedNext;
  const locale = useLocale();
  const t = useTranslations("auth");
  const nav = useTranslations("navigation");
  const [error, setError] = useState<string | null>(null);
  const form = useForm<z.infer<typeof schema>>({ resolver: zodResolver(schema) });

  useEffect(() => {
    const supabase = createClient();
    supabase.auth.getSession().then(async ({ data }) => {
      if (!data.session) return;
      try {
        const status = await apiFetch<{ is_supplier?: boolean; role?: string }>(
          "/api/v1/auth/onboarding-status",
          { token: data.session.access_token },
        );
        router.replace(isSupplierAccount(status) ? "/portal" : next);
      } catch {
        await supabase.auth.signOut({ scope: 'global' });
      }
    });
  }, [next, router]);

  async function onSubmit(values: z.infer<typeof schema>) {
    setError(null);
    try {
      const result = await apiFetch<{ ok: boolean; needs_verification?: boolean }>("/api/v1/auth/register", {
        method: "POST",
        body: JSON.stringify({
          email: values.email,
          password: values.password,
          full_name: values.full_name,
          company_name: values.company_name,
          role: registrationRole(role),
        }),
      });

      if (result.needs_verification) {
        // Redirect to verify-email page
        const params = new URLSearchParams({ email: values.email });
        if (next !== "/app") params.set("next", next);
        router.replace(`/verify-email?${params.toString()}`);
        return;
      }

      // Fallback: try signing in (legacy path)
      const supabase = createClient();
      const { data, error: authError } = await supabase.auth.signInWithPassword({
        email: values.email,
        password: values.password,
      });
      if (authError || !data.session?.access_token) {
        setError(t("signupFailed"));
        return;
      }
      try {
        await apiFetch("/api/v1/me", {
          method: "PATCH",
          token: data.session.access_token,
          body: JSON.stringify({ preferred_language: locale, communication_language: locale }),
        });
      } catch {
        // Non-critical
      }
      router.refresh();
      router.replace(next);
    } catch (err) {
      if (isAPIError(err) && (err.status === 409 || err.code === "already_registered")) {
        setError(t("accountExists"));
        return;
      }
      setError(t("signupFailed"));
    }
  }

  const loginHref = next && next !== "/app" ? `/login?next=${encodeURIComponent(next)}` : "/login";

  return (
    <main className="mx-auto flex min-h-screen max-w-md items-center px-4 py-8">
      <Card className="w-full">
        <div className="mb-4 flex items-start justify-between gap-3">
          <Logo size="md" />
          <LanguageSelector compact />
        </div>
        <p className="text-xs font-medium uppercase tracking-widest text-orange-400">
          {role === "manufacturer" ? nav("manufacturer") : t("buyer")}
        </p>
        <h1 className="mt-2 text-xl font-semibold text-white">
          {role === "manufacturer" ? t("createManufacturerTitle") : t("createBuyerTitle")}
        </h1>
        {role === "manufacturer" ? (
          <p className="mt-2 text-sm text-slate-400">
            {t("createManufacturerBody")}
          </p>
        ) : null}
        <form className="mt-6 space-y-4" onSubmit={form.handleSubmit(onSubmit)}>
          <div>
            <Label>{t("yourName")}</Label>
            <Input {...form.register("full_name")} />
          </div>
          <div>
            <Label>{t("company")}</Label>
            <Input {...form.register("company_name")} />
          </div>
          <div>
            <Label>{t("email")}</Label>
            <Input type="email" {...form.register("email")} />
          </div>
          <div>
            <Label>{t("password")}</Label>
            <Input type="password" {...form.register("password")} />
          </div>
          {error ? <p className="text-sm text-red-400">{error}</p> : null}
          <Button type="submit" className="w-full" disabled={form.formState.isSubmitting}>
            {form.formState.isSubmitting ? t("creatingAccount") : t("createAccount")}
          </Button>
        </form>
        <p className="mt-4 text-sm text-slate-400">
          {t("alreadyRegistered")}{" "}
          <Link href={loginHref} className="text-orange-400">
            {t("signInTitle")}
          </Link>
        </p>
        {role === "manufacturer" ? (
          <p className="mt-3 text-sm text-slate-500">
            Looking to source?{" "}
            <Link href="/signup?role=buyer&next=%2Fapp%2Fprojects%2Fnew" className="text-orange-400">Continue as buyer</Link>
          </p>
        ) : (
          <p className="mt-3 text-sm text-slate-500">
            Manufacture injection molds?{" "}
            <Link href="/signup?role=manufacturer&next=%2Fportal" className="text-orange-400">Create a manufacturer account</Link>
          </p>
        )}
      </Card>
    </main>
  );
}

function SignupPageInner() {
  const common = useTranslations("common");
  const { ready, configured } = useSupabaseConfig();
  if (!ready) return <p className="p-8 text-slate-400">{common("loading")}</p>;
  if (!configured) return <MissingConfigScreen />;
  return (
    <Suspense fallback={<p className="p-8 text-slate-400">{common("loading")}</p>}>
      <SignupForm />
    </Suspense>
  );
}

export default function SignupPage() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <SignupPageInner />
    </ClientOnly>
  );
}
