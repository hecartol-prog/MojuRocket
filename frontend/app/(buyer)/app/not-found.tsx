"use client";

import { AppShell } from "@/components/app-shell";
import { Button } from "@/components/ui/button";
import { appRoutes } from "@/lib/routes";
import Link from "next/link";

export default function BuyerNotFoundError() {
  return (
    <AppShell>
      <div className="flex flex-col items-center justify-center py-20 text-center">
        <h1 className="text-4xl font-bold text-white">404</h1>
        <p className="mt-2 text-slate-400">This page doesn&apos;t exist.</p>
        <Link href={appRoutes.home} className="mt-4">
          <Button>Go to Dashboard</Button>
        </Link>
      </div>
    </AppShell>
  );
}
