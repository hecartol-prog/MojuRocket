"use client";

import { useSyncExternalStore, type ReactNode } from "react";

const subscribe = () => () => {};

/**
 * Render children only after client mount.
 *
 * Docker/Alpine SSR of client components does not see NextIntlClientProvider
 * context. next-intl's production hook then throws Error(undefined) from
 * useTranslations. Skipping SSR of those trees avoids the 500 while the
 * provider still hydrates normally on the client.
 */
export function ClientOnly({
  children,
  fallback = null,
}: {
  children: ReactNode;
  fallback?: ReactNode;
}) {
  const mounted = useSyncExternalStore(subscribe, () => true, () => false);
  return mounted ? children : fallback;
}

export const CLIENT_ONLY_FALLBACK = (
  <div className="min-h-screen bg-slate-950" />
);
