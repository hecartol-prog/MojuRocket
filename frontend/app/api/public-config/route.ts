import { publicSupabaseAnonKey, publicSupabaseUrl } from "@/lib/env";
import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";

/** Public anon key only — same value the browser client already needs. */
export function GET() {
  const url = publicSupabaseUrl();
  const anonKey = publicSupabaseAnonKey();
  return NextResponse.json({
    url,
    anonKey,
    configured: Boolean(url && anonKey),
  });
}
