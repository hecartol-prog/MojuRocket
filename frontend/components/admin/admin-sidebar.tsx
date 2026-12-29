"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { adminNavGroups, type NavGroup } from "@/lib/routes";
import { cn } from "@/lib/utils";

const GROUP_LABELS: Record<string, string> = {
  primary: "Primary",
  operations: "Operations",
  system: "System",
};

export function AdminSidebar() {
  const pathname = usePathname();

  return (
    <aside className="hidden w-56 shrink-0 border-r border-slate-800 bg-slate-950/60 md:block">
      <nav className="flex h-full flex-col gap-1 overflow-y-auto p-3 text-sm">
        {adminNavGroups.map((group: NavGroup) => (
          <div key={group.label} className="mb-4">
            <p className="mb-1 px-3 text-[10px] font-semibold uppercase tracking-widest text-slate-600">
              {GROUP_LABELS[group.label] || group.label}
            </p>
            {group.items.map((item) => (
              <Link
                key={item.href}
                href={item.href}
                className={cn(
                  "block rounded-md px-3 py-1.5 transition",
                  item.match(pathname)
                    ? "bg-slate-800 font-medium text-white"
                    : "text-slate-400 hover:bg-slate-900 hover:text-white",
                )}
              >
                {item.label}
              </Link>
            ))}
          </div>
        ))}
      </nav>
    </aside>
  );
}

/**
 * Mobile admin nav — a compact dropdown-style bar for small screens.
 * The AdminSidebar (desktop) is hidden on mobile; this component shows instead.
 */
export function AdminMobileNav() {
  const pathname = usePathname();

  return (
    <nav className="flex items-center gap-1 overflow-x-auto px-2 py-2 text-xs text-slate-400 md:hidden">
      {adminNavGroups.flatMap((g: NavGroup) => g.items).map((item) => (
        <Link
          key={item.href}
          href={item.href}
          className={cn(
            "shrink-0 rounded-md px-2.5 py-1 transition",
            item.match(pathname)
              ? "bg-slate-800 font-medium text-white"
              : "hover:bg-slate-900 hover:text-white",
          )}
        >
          {item.label}
        </Link>
      ))}
    </nav>
  );
}
