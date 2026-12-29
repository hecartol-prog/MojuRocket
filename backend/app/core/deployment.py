"""Build/runtime identity for proving which Git commit is serving production."""

from __future__ import annotations

from typing import Any


def short_commit(commit: str) -> str:
    value = (commit or "").strip()
    if not value or value.lower() in {"unknown", "undefined"}:
        return "unknown"
    return value[:7]


def version_payload(
    *,
    environment: str,
    commit: str,
    build_time: str,
    deployment_target: str,
    openrouter_configured: bool = False,
) -> dict[str, Any]:
    sha = (commit or "").strip() or "unknown"
    return {
        "app": "muju-rocket",
        "environment": (environment or "unknown").strip() or "unknown",
        "commit": sha,
        "short_commit": short_commit(sha),
        "build_time": (build_time or "").strip(),
        "deployment_target": (deployment_target or "unknown").strip() or "unknown",
        "openrouter_configured": bool(openrouter_configured),
    }
