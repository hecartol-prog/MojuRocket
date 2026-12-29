"use client";

import { CLIENT_ONLY_FALLBACK, ClientOnly } from "@/components/client-only";

import { AppShell } from "@/components/app-shell";
import { RfqWizard } from "@/components/rfq/rfq-wizard";
import { useAuthToken } from "@/lib/use-auth";

function NewProjectPage() {
  const { token, ready } = useAuthToken();
  return (
    <AppShell>
      <RfqWizard token={token} ready={ready} />
    </AppShell>
  );
}

export default function NewProjectPageBoundary() {
  return (
    <ClientOnly fallback={CLIENT_ONLY_FALLBACK}>
      <NewProjectPage />
    </ClientOnly>
  );
}

