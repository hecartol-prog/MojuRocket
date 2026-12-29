import { cn } from "@/lib/utils";

export function Card({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("rounded-xl border border-slate-800 bg-slate-900/70 p-5", className)} {...props} />;
}

export function Badge({ children, tone = "slate" }: { children: React.ReactNode; tone?: "slate" | "orange" | "green" | "red" | "amber" }) {
  const map = {
    slate: "bg-slate-800 text-slate-200",
    orange: "bg-orange-950 text-orange-300",
    green: "bg-emerald-950 text-emerald-300",
    red: "bg-red-950 text-red-300",
    amber: "bg-amber-950 text-amber-200",
  };
  return <span className={cn("inline-block max-w-full rounded-full px-2.5 py-0.5 text-xs font-medium leading-snug break-words whitespace-normal", map[tone])}>{children}</span>;
}
