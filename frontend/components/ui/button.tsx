import { cn } from "@/lib/utils";
import type { ButtonHTMLAttributes } from "react";

export function Button({
  className,
  variant = "primary",
  type = "button",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "ghost" | "outline" | "danger" }) {
  const styles = {
    primary: "bg-orange-600 text-white hover:bg-orange-500",
    ghost: "bg-transparent text-slate-200 hover:bg-slate-800",
    outline: "border border-slate-600 text-slate-100 hover:bg-slate-800",
    danger: "bg-red-700 text-white hover:bg-red-600",
  };
  return (
    <button
      type={type}
      className={cn(
        "inline-flex min-h-11 items-center justify-center rounded-md px-4 py-2 text-center text-sm font-medium leading-snug whitespace-normal disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-orange-400",
        styles[variant],
        className,
      )}
      {...props}
    />
  );
}
