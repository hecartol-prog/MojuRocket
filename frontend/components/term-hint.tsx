"use client";

import { TERM_POLICY, TOOLTIP_TERMS, type GlossaryTermId } from "@/i18n/glossary";
import { cn } from "@/lib/utils";
import { useTranslations } from "next-intl";
import { createContext, useContext, useRef, type ReactNode } from "react";

const FirstUseContext = createContext<{ mark: (id: string) => boolean } | null>(null);

export function TerminologyScope({ children }: { children: ReactNode }) {
  const seen = useRef(new Set<string>());
  const mark = (id: string) => {
    if (seen.current.has(id)) return false;
    seen.current.add(id);
    return true;
  };
  return <FirstUseContext.Provider value={{ mark }}>{children}</FirstUseContext.Provider>;
}

export function TermHint({
  term,
  className,
  children,
  expand = false,
}: {
  term: GlossaryTermId;
  className?: string;
  children?: React.ReactNode;
  expand?: boolean;
}) {
  const t = useTranslations("terms");
  const firstUse = useContext(FirstUseContext);
  if (!TOOLTIP_TERMS.includes(term)) return children ?? null;
  const isFirst = expand || firstUse?.mark(term) === true;
  const showExpanded = expand || (TERM_POLICY[term] === "C" && isFirst);
  const label = t(`${term}.label`);
  const hint = t(`${term}.hint`);
  const short = t(`${term}.short`);
  return (
    <span className={cn("inline-flex max-w-full items-center gap-1", className)}>
      {children ?? <span>{showExpanded ? label : short}</span>}
      <span className="group relative inline-flex shrink-0">
        <button
          type="button"
          className="inline-flex h-4 w-4 items-center justify-center rounded-full border border-slate-500 text-[10px] leading-none text-slate-300 hover:border-orange-400 hover:text-orange-200"
          aria-label={hint}
          title={hint}
        >
          i
        </button>
        <span
          role="tooltip"
          className="pointer-events-none absolute left-1/2 top-full z-30 mt-2 hidden w-64 -translate-x-1/2 rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-left text-xs leading-relaxed text-slate-200 shadow-lg group-hover:block group-focus-within:block"
        >
          <span className="block font-medium text-white">{label}</span>
          <span className="mt-1 block text-slate-300">{hint}</span>
        </span>
      </span>
    </span>
  );
}
