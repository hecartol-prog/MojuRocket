"use client";

import { AppShell } from "@/components/app-shell";
import { Button } from "@/components/ui/button";

export default function BuyerErrorBoundary({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <AppShell>
      <div className="flex flex-col items-center justify-center py-20 text-center">
        <h1 className="text-xl font-semibold text-white">Something went wrong</h1>
        <p className="mt-2 text-sm text-slate-400">
          We couldn&apos;t load this page. Please try again.
        </p>
        <Button onClick={reset} className="mt-4">Try Again</Button>
      </div>
    </AppShell>
  );
}
