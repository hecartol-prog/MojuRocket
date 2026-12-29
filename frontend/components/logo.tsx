"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { cn } from "@/lib/utils";

/** Official lockup is 558×448. Sizes keep that ratio so the rocket + wordmark are not cropped. */
const SIZES = {
  sm: { width: 135, height: 108 },
  md: { width: 179, height: 144 },
  lg: { width: 420, height: 337 },
} as const;

export function Logo({
  href = "/",
  size = "md",
  className,
  showWordmark = false,
}: {
  href?: string;
  size?: keyof typeof SIZES;
  className?: string;
  showWordmark?: boolean;
}) {
  const t = useTranslations("common");
  const { width, height } = SIZES[size];
  return (
    <Link
      href={href}
      className={cn("inline-block max-w-full shrink-0", size === "lg" && "w-full max-w-[420px]", className)}
      aria-label={t("productName")}
    >
      {/* Public PNG must be a normal GET; next/image optimizer treats the 400 HTML page as a bad image. */}
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src="/moju-rocket-logo.png"
        alt=""
        width={width}
        height={height}
        decoding="async"
        fetchPriority={size === "lg" || showWordmark || size === "md" ? "high" : "auto"}
        className={cn(
          "block h-auto max-w-full object-contain object-left",
          size === "sm" && "w-[135px] max-h-[108px]",
          size === "md" && "w-[179px] max-h-[144px]",
          size === "lg" && "w-full max-h-[337px]",
        )}
      />
    </Link>
  );
}
