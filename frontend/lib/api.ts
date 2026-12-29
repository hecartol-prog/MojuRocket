import { LOCALE_COOKIE, matchSupportedLocale } from "@/i18n/locales";
import { publicApiBase } from "@/lib/env";
import { getAccessToken } from "@/lib/session";

export class APIError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown>;

  constructor(status: number, code: string, message: string, details?: Record<string, unknown>) {
    super(message);
    this.name = "APIError";
    this.status = status;
    this.code = code;
    this.details = details || {};
  }
}

export function isAPIError(error: unknown): error is APIError {
  return error instanceof APIError;
}

const TECHNICAL = /traceback|openrouter|supabase|sqlalchemy|psycopg|httpx\.|file \//i;

export function safeErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof APIError) {
    if (error.status === 401 || error.code === "http_error" && error.message.toLowerCase().includes("token")) {
      return fallback;
    }
    if (error.message && !TECHNICAL.test(error.message) && error.message !== "requestFailed") {
      return error.message;
    }
  }
  if (error instanceof Error && error.message === "timeout") return fallback;
  if (error instanceof Error && error.message === "apiDown") return fallback;
  return fallback;
}

export function clientLocale(): string {
  if (typeof document !== "undefined") {
    const fromHtml = matchSupportedLocale(document.documentElement.lang);
    if (fromHtml) return fromHtml;
  }
  if (typeof document === "undefined") return "en";
  const match = document.cookie.match(new RegExp(`(?:^|; )${LOCALE_COOKIE}=([^;]+)`));
  const value = match ? decodeURIComponent(match[1]) : "";
  return matchSupportedLocale(value) ?? "en";
}

function parseErrorBody(status: number, body: unknown): APIError {
  const record = body && typeof body === "object" ? (body as Record<string, unknown>) : null;
  const nested = record?.detail && typeof record.detail === "object" ? (record.detail as Record<string, unknown>) : null;
  const source = nested?.error_code ? nested : record;
  const code = typeof source?.error_code === "string" ? source.error_code : "requestFailed";
  const message =
    typeof source?.message === "string" && source.message.trim()
      ? source.message
      : typeof record?.detail === "string"
        ? record.detail
        : "requestFailed";
  const details = source?.details && typeof source.details === "object" ? (source.details as Record<string, unknown>) : {};
  return new APIError(status, code, message, details);
}

export async function apiFetch<T>(
  path: string,
  init: RequestInit & { token?: string; timeoutMs?: number } = {},
): Promise<T> {
  const { token, timeoutMs = 25_000, ...rest } = init;
  const headers = new Headers(rest.headers);
  if (!(rest.body instanceof FormData)) {
    headers.set("Content-Type", headers.get("Content-Type") || "application/json");
  }
  if (token) headers.set("Authorization", `Bearer ${token}`);
  headers.set("X-Muju-Locale", clientLocale());
  const base = publicApiBase();
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  if (rest.signal) {
    rest.signal.addEventListener("abort", () => controller.abort(), { once: true });
  }
  try {
    const response = await fetch(`${base}${path}`, { ...rest, headers, signal: controller.signal });
    if (!response.ok) {
      let parsed: unknown = null;
      try {
        parsed = await response.json();
      } catch {
        parsed = null;
      }
      throw parseErrorBody(response.status, parsed);
    }
    const contentType = response.headers.get("content-type") || "";
    if (contentType.includes("application/pdf")) {
      return (await response.blob()) as T;
    }
    return (await response.json()) as T;
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new Error("timeout");
    }
    if (err instanceof TypeError) {
      throw new Error("apiDown");
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

export async function apiFetchAuth<T>(
  path: string,
  init: RequestInit & { token?: string; timeoutMs?: number } = {},
): Promise<T> {
  const token = init.token || (await getAccessToken());
  try {
    return await apiFetch<T>(path, { ...init, token: token || undefined });
  } catch (error) {
    if (!isAPIError(error) || error.status !== 401) throw error;
    const refreshed = await getAccessToken(true);
    if (!refreshed || refreshed === token) throw error;
    return apiFetch<T>(path, { ...init, token: refreshed });
  }
}
