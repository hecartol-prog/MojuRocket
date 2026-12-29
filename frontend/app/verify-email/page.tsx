"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";

import { LanguageSelector } from "@/components/language-selector";
import { Logo } from "@/components/logo";
import { MissingConfigScreen } from "@/components/missing-config";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiFetch, isAPIError } from "@/lib/api";
import { createClient } from "@/lib/supabase/client";
import { useSupabaseConfig } from "@/lib/supabase/public-config";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";

const POLL_INTERVAL = 4_000;

/** Validate that a redirect target is a safe relative path. */
function safeNext(raw: string | null, fallback: string): string {
  if (!raw) return fallback;
  const decoded = decodeURIComponent(raw);
  if (/^\/[a-zA-Z0-9/_-]*$/.test(decoded)) return decoded;
  return fallback;
}

function VerifyEmailForm() {
  const router = useRouter();
  const params = useSearchParams();
  const email = params.get("email") || "";
  const nextParam = safeNext(params.get("next"), "/app");
  const t = useTranslations("verifyEmail");
  const [status, setStatus] = useState<"idle" | "sending" | "sent" | "already_verified" | "error">("idle");
  const [errorMsg, setErrorMsg] = useState("");

  const checkVerification = useCallback(async () => {
    const supabase = createClient();
    const { data } = await supabase.auth.getSession();
    // If no session at all, redirect to login
    if (!data.session) {
      router.replace("/login");
      return true;
    }
    const user = data.session?.user;
    if (user?.email_confirmed_at) {
      try {
        const token = data.session?.access_token;
        const onboarding = await apiFetch<{ needs_profile_completion: boolean; is_active_buyer: boolean }>(
          "/api/v1/auth/onboarding-status",
          { token },
        );
        if (onboarding.is_active_buyer) {
          router.refresh();
          router.replace(nextParam);
        } else {
          router.replace(`/complete-profile?next=${encodeURIComponent(nextParam)}`);
        }
      } catch {
        router.replace(`/complete-profile?next=${encodeURIComponent(nextParam)}`);
      }
      return true;
    }
    return false;
  }, [router, nextParam]);

  useEffect(() => {
    checkVerification();
    const timer = setInterval(checkVerification, POLL_INTERVAL);
    return () => clearInterval(timer);
  }, [checkVerification]);

  async function handleResend() {
    if (!email) return;
    setStatus("sending");
    setErrorMsg("");
    try {
      await apiFetch("/api/v1/auth/resend-verification", {
        method: "POST",
        body: JSON.stringify({ email }),
      });
      setStatus("sent");
    } catch (err) {
      if (isAPIError(err) && err.code === "already_confirmed") {
        setStatus("already_verified");
        return;
      }
      setStatus("error");
      setErrorMsg(t("resendFailed"));
    }
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-md items-center px-4">
      <Card className="w-full">
        <div className="mb-4 flex items-start justify-between gap-3">
          <Logo size="md" />
          <LanguageSelector compact />
        </div>

        <h1 className="text-xl font-semibold text-white">{t("title")}</h1>
        <p className="mt-2 text-sm text-slate-400">
          {t("subtitle", { email: email || "your email" })}
        </p>

        {status === "sent" && (
          <p className="mt-4 rounded-md bg-green-900/30 px-3 py-2 text-sm text-green-400">
            {t("resendSuccess")}
          </p>
        )}

        {status === "already_verified" && (
          <p className="mt-4 rounded-md bg-green-900/30 px-3 py-2 text-sm text-green-400">
            {t("alreadyVerified")}
          </p>
        )}

        {status === "error" && errorMsg && (
          <p className="mt-4 text-sm text-red-400">{errorMsg}</p>
        )}

        <div className="mt-6 flex flex-col gap-3">
          <Button
            className="w-full"
            variant="outline"
            onClick={handleResend}
            disabled={status === "sending" || status === "sent"}
          >
            {status === "sending" ? "..." : t("resendButton")}
          </Button>
        </div>

        <div className="mt-6 flex items-center justify-between text-sm">
          <Link href="/login" className="text-slate-400 hover:text-slate-200">
            {t("backToLogin")}
          </Link>
          <Link href="/signup" className="text-orange-400 hover:text-orange-300">
            {t("changeEmail")}
          </Link>
        </div>
      </Card>
    </main>
  );
}

function VerifyEmailPage() {
  const t = useTranslations("verifyEmail");
  const common = useTranslations("common");
  const { ready, configured } = useSupabaseConfig();

  if (!ready) return <p className="p-8 text-slate-400">{common("loading")}</p>;
  if (!configured) return <MissingConfigScreen />;

  return (
    <Suspense fallback={<p className="p-8 text-slate-400">{t("checkingStatus")}</p>}>
      <VerifyEmailForm />
    </Suspense>
  );
}

export default function VerifyEmailPageBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <VerifyEmailPage />
    </ClientOnly>
  );
}

