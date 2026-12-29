import { appRoutes } from "@/lib/routes";

export const BUYER_HOME = appRoutes.home;

export function isBuyerAppPath(path: string): boolean {
  return path === BUYER_HOME || path.startsWith(`${BUYER_HOME}/`);
}

export function isNewProjectPath(path: string): boolean {
  return path === appRoutes.newProject;
}

/**
 * Always returns "/app" — the canonical buyer prefix.
 * Legacy "/dashboard" is no longer supported.
 */
// eslint-disable-next-line @typescript-eslint/no-unused-vars
export function buyerPrefix(_path: string): string {
  return BUYER_HOME;
}

/**
 * Prefix a relative path with the buyer prefix.
 * @example withBuyerPrefix("/projects/abc", "/app") → "/app/projects/abc"
 */
export function withBuyerPrefix(path: string, prefix: string): string {
  const suffix = path.startsWith("/") ? path : `/${path}`;
  return `${prefix}${suffix}`;
}
