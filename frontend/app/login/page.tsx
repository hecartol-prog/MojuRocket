"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";
import { LanguageSelector } from "@/components/language-selector";
import { Logo } from "@/components/logo";
import { MissingConfigScreen } from "@/components/missing-config";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { apiFetch } from "@/lib/api";
import { createClient } from "@/lib/supabase/client";
import { useSupabaseConfig } from "@/lib/supabase/public-config";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { zodResolver } from "@hookform/resolvers/zod";

const schema = z.object({
  email: z.string().email(),
  password: z.string().min(8),
});

type OnboardingStatus = {
  needs_email_verification: boolean;
  needs_profile_completion: boolean;
  is_active_buyer: boolean;
  is_suspended: boolean;
  is_deleted: boolean;
  is_supplier: boolean;
  role: string;
};

/** Validate that a redirect target is a safe relative path. */
function safeNext(raw: string | null, fallback: string): string {
  if (!raw) return fallback;
  const decoded = decodeURIComponent(raw);
  if (/^\/[a-zA-Z0-9/_-]*$/.test(decoded)) return decoded;
  return fallback;
}

/**
 * Wrap a promise with a timeout. Returns the resolved value or rejects
 * with a TimeoutError after `ms` milliseconds.
 * This prevents Supabase auth calls from hanging indefinitely and
 * freezing the login button (disabled with no error shown).
 */
class TimeoutError extends Error {
  constructor(ms: number) {
    super(`Operation timed out after ${ms}ms`);
    this.name = "TimeoutError";
  }
}

function withTimeout<T>(promise: Promise<T>, ms: number): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const timer = setTimeout(() => reject(new TimeoutError(ms)), ms);
    promise.then(
      (v) => { clearTimeout(timer); resolve(v); },
      (e) => { clearTimeout(timer); reject(e); },
    );
  });
}

/** Max time to wait for a Supabase auth call before showing a timeout error. */
const AUTH_TIMEOUT_MS = 15_000;

function LoginForm() {
  const router = useRouter();
  const next = safeNext(useSearchParams().get("next"), "/app");
  const [error, setError] = useState<string | null>(null);
  const form = useForm<z.infer<typeof schema>>({ resolver: zodResolver(schema) });
  const t = useTranslations("auth");
  const common = useTranslations("common");

  useEffect(() => {
    const supabase = createClient();
    supabase.auth.getSession().then(async ({ data }) => {
      if (!data.session) return;
      // Verify the session is still valid against the backend before redirecting.
      // A deleted/suspended user may still have a valid Supabase token.
      try {
        await apiFetch('/api/v1/auth/onboarding-status', { token: data.session.access_token });
        router.replace(next);
      } catch {
        // Session exists but backend rejected it (deleted, suspended, etc.).
        // Sign out the stale session so the user sees the login form.
        try {
          await withTimeout(supabase.auth.signOut({ scope: 'global' }), AUTH_TIMEOUT_MS);
        } catch {
          // signOut timeout or error — best effort, don't block the UI.
        }
      }
    });
  }, [next, router]);

  async function onSubmit(values: z.infer<typeof schema>) {
    setError(null);
    const supabase = createClient();

    // ── Step 1: Sign in with timeout ──────────────────────────────────────
    // Without a timeout, signInWithPassword can hang forever if the Supabase
    // auth endpoint is unreachable — leaving the button disabled with no error.
    let data: Awaited<ReturnType<typeof supabase.auth.signInWithPassword>>["data"];
    let authError: Awaited<ReturnType<typeof supabase.auth.signInWithPassword>>["error"];
    try {
      ({ data, error: authError } = await withTimeout(
        supabase.auth.signInWithPassword(values),
        AUTH_TIMEOUT_MS,
      ));
    } catch (err) {
      // Timeout or unexpected error from signInWithPassword itself.
      if (err instanceof TimeoutError) {
        setError(t("genericError"));
      } else {
        setError(t("genericError"));
      }
      return;
    }

    if (authError) {
      const mapped =
        /invalid login/i.test(authError.message) ? t("invalidCredentials")
        : /email not confirmed/i.test(authError.message) ? t("emailNotConfirmed")
        : t("genericError");
      setError(mapped);
      return;
    }

    // ── Step 2: Extract token ─────────────────────────────────────────────
    const token = data.session?.access_token;

    // Check onboarding status to route correctly.
    // A deleted or suspended user will get a 403 from the backend.
    let onboardingStatus: OnboardingStatus | null = null;
    if (token) {
      try {
        const status: OnboardingStatus = await apiFetch("/api/v1/auth/onboarding-status", { token });
        onboardingStatus = status;
        if (status.is_deleted) {
          setError(t("accountDeleted"));
          try {
            await withTimeout(supabase.auth.signOut({ scope: 'global' }), AUTH_TIMEOUT_MS);
          } catch { /* best effort */ }
          return;
        }
        if (status.is_suspended) {
          setError(t("accountSuspended"));
          try {
            await withTimeout(supabase.auth.signOut({ scope: 'global' }), AUTH_TIMEOUT_MS);
          } catch { /* best effort */ }
          return;
        }
        if (status.needs_email_verification) {
          router.replace(`/verify-email?email=${encodeURIComponent(values.email)}&next=${encodeURIComponent(next)}`);
          return;
        }
        if (status.needs_profile_completion) {
          router.replace(`/complete-profile?next=${encodeURIComponent(next)}`);
          return;
        }
      } catch {
        // Onboarding check failed (deleted user, network error, etc.).
        // Sign out and show an error — do NOT silently redirect to /app.
        try {
          await withTimeout(supabase.auth.signOut({ scope: 'global' }), AUTH_TIMEOUT_MS);
        } catch { /* best effort */ }
        setError(t("invalidCredentials"));
        return;
      }
    }

    // Role-aware routing: suppliers go to /portal, everyone else to /app (or `next`).
    // The `next` param is respected only if the user is already on the correct route.
    const target = onboardingStatus?.is_supplier || onboardingStatus?.role === 'supplier'
      ? (next.startsWith('/portal') || next.startsWith('/opportunities') ? next : '/portal')
      : next;

    router.refresh();
    router.replace(target);
  }

  const signupHref = next && next !== "/app" ? `/signup?next=${encodeURIComponent(next)}` : "/signup";

  return (
    <main className="mx-auto flex min-h-screen max-w-md items-center px-4">
      <Card className="w-full">
        <div className="mb-4 flex items-start justify-between gap-3">
          <Logo size="md" />
          <LanguageSelector compact />
        </div>
        <h1 className="text-xl font-semibold text-white">{t("signInTitle")}</h1>
        <form className="mt-6 space-y-4" onSubmit={form.handleSubmit(onSubmit)}>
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
            {common("continue")}
          </Button>
        </form>
        <p className="mt-4 text-sm text-slate-400">
          {t("noAccount")} <Link href={signupHref} className="text-orange-400">{t("createOne")}</Link>
        </p>
      </Card>
    </main>
  );
}

function LoginPageInner() {
  const common = useTranslations("common");
  const { ready, configured } = useSupabaseConfig();
  if (!ready) return <p className="p-8 text-slate-400">{common("loading")}</p>;
  if (!configured) return <MissingConfigScreen />;
  return (
    <Suspense fallback={<p className="p-8 text-slate-400">{common("loading")}</p>}>
      <LoginForm />
    </Suspense>
  );
}

export default function LoginPage() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <LoginPageInner />
    </ClientOnly>
  );
}
