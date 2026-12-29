import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";
import { createServerClient } from "@supabase/ssr";
import { isNewProjectPath } from "@/lib/app-paths";
import { publicSupabaseAnonKey, publicSupabaseUrl } from "@/lib/env";
import { appRoutes, publicRoutes } from "@/lib/routes";
import { publicApiBase } from "@/lib/env";
import { isSupplierAccount } from "@/lib/account-role";

const STAFF_ROLES = new Set(["muju_operator", "muju_admin"]);
const SUPPLIER_ROLES = new Set(["supplier", "muju_operator", "muju_admin"]);

/** Paths that are always public (no auth gate) */
const AUTH_FREE_PATHS = new Set([
  "/", "/about", "/contact", "/privacy", "/terms",
  "/login", "/signup",
  "/verify-email", "/complete-profile",
  "/api/public-config",
]);

type CookieToSet = { name: string; value: string; options?: Record<string, unknown> };

function authEntry(request: NextRequest, path: string) {
  const dest = new URL(isNewProjectPath(path) ? "/signup" : "/login", request.url);
  dest.searchParams.set("next", `${path}${request.nextUrl.search}`);
  return dest;
}

/**
 * P0-02 FIX: Server-side fetch to verify the user's account status.
 * The middleware calls the backend /auth/onboarding-status endpoint
 * via the Next.js rewrite proxy (same-origin /api/v1/...) to check whether
 * the user is deleted or suspended before allowing access. This closes the
 * window where a deleted/suspended user with a valid JWT could briefly see
 * protected data.
 *
 * The fetch has a short timeout (5s). On timeout or network error, the
 * middleware fails CLOSED (redirects to login) rather than allowing access.
 *
 * NOTE: The previous implementation called a Supabase Edge Function URL
 * (${supabaseUrl}/functions/v1/api/...) but no edge function was deployed,
 * causing a 404 that made the middleware always fail closed — blocking ALL
 * authenticated users from /app and /portal after login.
 */
async function verifyAccountStatus(
  accessToken: string,
): Promise<{ is_deleted: boolean; is_suspended: boolean } | null> {
  try {
    // Server-side middleware cannot use same-origin /api rewrites the browser uses.
    // Prefer API_PROXY_URL (Docker/VPS: http://api:8000, E2E: http://localhost:8000),
    // then NEXT_PUBLIC_API_URL, then a host-appropriate fallback.
    // Do not default production to localhost — that fail-closes every /app and /portal
    // request inside the web container.
    const apiBase =
      process.env.API_PROXY_URL?.trim().replace(/\/$/, "") ||
      publicApiBase() ||
      (process.env.NODE_ENV === "production" ? "http://api:8000" : "http://localhost:8000");
    const resp = await fetch(
      `${apiBase}/api/v1/auth/onboarding-status`,
      {
        method: "GET",
        headers: {
          "Authorization": `Bearer ${accessToken}`,
          "Content-Type": "application/json",
        },
        signal: AbortSignal.timeout(5000),
      },
    );
    if (!resp.ok) return null;
    const data = await resp.json();
    return {
      is_deleted: !!data.is_deleted,
      is_suspended: !!data.is_suspended,
    };
  } catch {
    return null;
  }
}

export async function middleware(request: NextRequest) {
  const path = request.nextUrl.pathname;

  // ── Legacy /dashboard redirect ─────────────────────────────────────────
  if (path.startsWith("/dashboard")) {
    const canonical = path.replace(/^\/dashboard/, appRoutes.home);
    return NextResponse.redirect(new URL(canonical + request.nextUrl.search, request.url));
  }

  // ── Auth-free paths: skip middleware entirely ──────────────────────────
  if (AUTH_FREE_PATHS.has(path) || path.startsWith("/api/")) {
    return NextResponse.next();
  }

  const entry = authEntry(request, path);
  const url = publicSupabaseUrl();
  const key = publicSupabaseAnonKey();
  if (!url || !key) {
    return NextResponse.redirect(entry);
  }

  const response = NextResponse.next({ request });
  const supabase = createServerClient(url, key, {
    cookies: {
      getAll: () => request.cookies.getAll(),
      setAll: (cookies: CookieToSet[]) => {
        cookies.forEach(({ name, value, options }) => {
          request.cookies.set(name, value);
          response.cookies.set(name, value, options as never);
        });
      },
    },
  });
  const {
    data: { user },
  } = await supabase.auth.getUser();

  if (!user) {
    return NextResponse.redirect(entry);
  }

  // ── Supplier portal & opportunities: check supplier role ──────────────────
  if (path.startsWith("/portal") || path.startsWith("/opportunities")) {
    const role = typeof user.app_metadata?.role === "string" ? user.app_metadata.role : "";
    if (!SUPPLIER_ROLES.has(role)) {
      return NextResponse.redirect(new URL(appRoutes.home, request.url));
    }
    // P0-02: Verify account status server-side for supplier portal too
    const accessToken = await supabase.auth.getSession().then(s => s.data.session?.access_token);
    if (accessToken) {
      const status = await verifyAccountStatus(accessToken);
      if (!status || status.is_deleted || status.is_suspended) {
        // Fail closed: clear cookies and redirect to login
        const loginUrl = new URL("/login", request.url);
        return NextResponse.redirect(loginUrl);
      }
    }
    return response;
  }

  // ── Admin role check ──────────────────────────────────────────────────
  if (path.startsWith("/admin")) {
    const role = typeof user.app_metadata?.role === "string" ? user.app_metadata.role : "";
    if (!STAFF_ROLES.has(role)) {
      return NextResponse.redirect(new URL(appRoutes.home, request.url));
    }
    return response;
  }

  // ── Buyer app: check email verification + account status ────────────────
  if (path.startsWith("/app")) {
    const role = typeof user.app_metadata?.role === "string" ? user.app_metadata.role : "";
    if (isSupplierAccount({ role })) {
      return NextResponse.redirect(new URL("/portal", request.url));
    }

    const emailConfirmed = !!user.email_confirmed_at;
    if (!emailConfirmed) {
      const redirectUrl = new URL(publicRoutes.verifyEmail, request.url);
      redirectUrl.searchParams.set("email", user.email || "");
      redirectUrl.searchParams.set("next", path);
      return NextResponse.redirect(redirectUrl);
    }

    // P0-02 FIX: Server-side account status check.
    // Verify the user is not deleted or suspended before rendering /app content.
    // This prevents the ~1-2 second window where deleted users could see
    // protected data before the client-side onboarding guard fires.
    const accessToken = await supabase.auth.getSession().then(s => s.data.session?.access_token);
    if (accessToken) {
      const status = await verifyAccountStatus(accessToken);
      if (!status || status.is_deleted || status.is_suspended) {
        // Fail closed: redirect to login.
        // If status is null (timeout/error), we fail closed for safety.
        return NextResponse.redirect(new URL("/login", request.url));
      }
    }
  }

  return response;
}

export const config = {
  matcher: [
    "/app", "/app/:path*",
    "/portal", "/portal/:path*",
    "/opportunities", "/opportunities/:path*",
    "/dashboard", "/dashboard/:path*",
    "/admin/:path*",
  ],
};
