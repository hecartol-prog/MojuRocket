/** Values baked at Docker build time. Safe to show in the browser — not secrets. */
export function frontendCommit(): string {
  return (process.env.NEXT_PUBLIC_GIT_SHA || "").trim();
}

export function frontendBuildTime(): string {
  return (process.env.NEXT_PUBLIC_BUILD_TIME || "").trim();
}

export function frontendDeploymentTarget(): string {
  return (process.env.NEXT_PUBLIC_DEPLOYMENT_TARGET || "").trim();
}
