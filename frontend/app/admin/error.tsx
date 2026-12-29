"use client";

import { useEffect } from "react";
import { Button } from "@/components/ui/button";

export default function AdminError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error("Admin portal error:", error);
  }, [error]);

  return (
    <div className="flex min-h-[60vh] flex-col items-center justify-center p-8 text-center">
      <div className="max-w-md w-full bg-slate-900 border border-slate-800 rounded-xl p-6 shadow-xl">
        <div className="inline-flex items-center justify-center w-10 h-10 rounded-full bg-amber-500/10 text-amber-400 mb-3 font-bold text-lg">
          !
        </div>
        <h2 className="text-lg font-semibold text-white">Admin Console Error</h2>
        <p className="mt-2 text-sm text-slate-400">
          An error occurred while loading this admin view.
        </p>
        {error.digest && (
          <p className="mt-1 text-xs font-mono text-slate-500">
            Digest: {error.digest}
          </p>
        )}
        <div className="mt-6 flex justify-center gap-3">
          <Button onClick={() => reset()} variant="primary">
            Try Again
          </Button>
          <Button onClick={() => window.location.href = "/admin"} variant="outline">
            Admin Dashboard
          </Button>
        </div>
      </div>
    </div>
  );
}
