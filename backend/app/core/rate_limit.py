# ═══════════════════════════════════════════════════════════════════════════
# Rate Limiting — In-Memory Per-IP Rate Limiter
# ═══════════════════════════════════════════════════════════════════════════
# Minimal production-appropriate rate limiting using an in-memory token bucket.
# For distributed deployments, replace with Redis-backed or infrastructure-level
# rate limiting (nginx, Cloudflare, etc.).
#
# This module provides:
#   1. Per-IP rate limiting on sensitive auth endpoints
#   2. Per-IP rate limiting on expensive AI endpoints
#   3. Per-user rate limiting on supplier quotation operations
# ═══════════════════════════════════════════════════════════════════════════

from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import dataclass, field
from threading import Lock

from fastapi import HTTPException, Request, status

from app.core.logging import logger


@dataclass
class _Bucket:
    """Simple token bucket for rate limiting."""
    tokens: float
    max_tokens: float
    refill_rate: float  # tokens per second
    last_refill: float = field(default_factory=time.monotonic)

    def consume(self, count: float = 1.0) -> bool:
        now = time.monotonic()
        elapsed = now - self.last_refill
        self.tokens = min(self.max_tokens, self.tokens + elapsed * self.refill_rate)
        self.last_refill = now
        if self.tokens >= count:
            self.tokens -= count
            return True
        return False


@dataclass
class _RateLimitConfig:
    """Configuration for a rate limit rule."""
    max_tokens: float
    refill_rate: float
    window_name: str


# ── Rate limit rules ─────────────────────────────────────────────────────────

# ── Legacy configs (used by middleware) ───────────────────────────────────────
AUTH_LIMITS = _RateLimitConfig(
    max_tokens=10,       # 10 requests
    refill_rate=1.0/60,  # per minute (1 token every 60 seconds)
    window_name="auth",
)

AI_LIMITS = _RateLimitConfig(
    max_tokens=5,        # 5 requests
    refill_rate=1.0/60,  # per minute
    window_name="ai",
)

# DEPRECATED: Credit system is retired in Year-1.
# Kept for backward compatibility with existing middleware references.
CREDIT_LIMITS = _RateLimitConfig(
    max_tokens=20,       # 20 requests
    refill_rate=1.0/10,  # per 10 seconds
    window_name="credits",
)

# ── Granular configs for route-level dependencies ─────────────────────────────
REGISTER_LIMITS = _RateLimitConfig(
    max_tokens=5,        # 5 requests
    refill_rate=5.0/60,  # per minute
    window_name="register",
)

RESEND_VERIFICATION_LIMITS = _RateLimitConfig(
    max_tokens=3,        # 3 requests
    refill_rate=3.0/60,  # per minute
    window_name="resend_verification",
)

PROJECT_CREATE_LIMITS = _RateLimitConfig(
    max_tokens=10,       # 10 requests
    refill_rate=10.0/60, # per minute
    window_name="project_create",
)

AI_ANALYZE_LIMITS = _RateLimitConfig(
    max_tokens=5,        # 5 requests
    refill_rate=5.0/60,  # per minute
    window_name="ai_analyze",
)

COST_ESTIMATE_LIMITS = _RateLimitConfig(
    max_tokens=10,       # 10 requests
    refill_rate=10.0/60, # per minute
    window_name="cost_estimate",
)

QUOTATION_SUBMIT_LIMITS = _RateLimitConfig(
    max_tokens=5,        # 5 requests
    refill_rate=5.0/60,  # per minute
    window_name="quotation_submit",
)

DISCLOSURE_LIMITS = _RateLimitConfig(
    max_tokens=10,       # 10 requests
    refill_rate=10.0/60, # per minute
    window_name="disclosure",
)

MEMBERSHIP_CHECKOUT_LIMITS = _RateLimitConfig(
    max_tokens=5,        # 5 requests
    refill_rate=5.0/60,  # per minute
    window_name="membership_checkout",
)

WEBHOOK_LIMITS = _RateLimitConfig(
    max_tokens=100,       # 100 requests
    refill_rate=100.0/60, # per minute
    window_name="webhook",
)


class InMemoryRateLimiter:
    """Thread-safe in-memory rate limiter using token buckets."""

    def __init__(self) -> None:
        self._buckets: dict[str, _Bucket] = {}
        self._lock = Lock()
        # Cleanup threshold — purge buckets older than this
        self._max_age = 3600  # 1 hour
        self._last_cleanup = time.monotonic()

    def _make_key(self, prefix: str, identifier: str) -> str:
        return f"{prefix}:{identifier}"

    def _cleanup(self) -> None:
        """Periodically purge stale buckets to prevent memory leak."""
        now = time.monotonic()
        if now - self._last_cleanup < 300:  # Cleanup every 5 minutes
            return
        self._last_cleanup = now
        cutoff = now - self._max_age
        stale = [
            k for k, b in self._buckets.items()
            if b.last_refill < cutoff
        ]
        for k in stale:
            del self._buckets[k]

    def check(self, identifier: str, config: _RateLimitConfig) -> None:
        """Check rate limit. Raises HTTPException 429 if exceeded."""
        key = self._make_key(config.window_name, identifier)
        with self._lock:
            self._cleanup()
            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = _Bucket(
                    tokens=config.max_tokens - 1,  # Consume 1 on first request
                    max_tokens=config.max_tokens,
                    refill_rate=config.refill_rate,
                )
                self._buckets[key] = bucket
                return
            if not bucket.consume():
                logger.warning(
                    "rate_limit_exceeded identifier=%s window=%s",
                    identifier, config.window_name,
                )
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Rate limit exceeded. Please try again later.",
                )


# Singleton instance
_limiter = InMemoryRateLimiter()


# ── Path-based rate limit classification ─────────────────────────────────────

AUTH_PATHS = {
    "/api/v1/register",
    "/api/v1/auth/login",
}

AI_PATH_PREFIXES = (
    "/api/v1/projects/",
)

# DEPRECATED: Credit paths reference retired endpoints.
# The /credits/spend endpoint is hard-disabled (raises 402).
CREDIT_PATHS: set[str] = set()


def check_rate_limit(request: Request) -> None:
    """FastAPI dependency/middleware for rate limiting.

    Classifies the request path and applies the appropriate rate limit.
    Uses client IP as the identifier.
    """
    path = request.url.path
    client_ip = request.client.host if request.client else "unknown"

    # Auth endpoints
    if path in AUTH_PATHS:
        _limiter.check(client_ip, AUTH_LIMITS)
        return

    # AI/expensive endpoints
    for prefix in AI_PATH_PREFIXES:
        if path.startswith(prefix) and path.endswith("/analyze"):
            _limiter.check(client_ip, AI_LIMITS)
            return

    # Credit paths are retired — no rate limit check needed


# ── FastAPI Dependencies for route-level rate limiting ────────────────────────
#
# Per-IP endpoints:  use as `Depends(rate_limit_register)` etc.
# Per-user endpoints: call `check_project_create_limit(user.id)` at the top
#   of the handler body (after the user has been resolved by Depends).
# ──────────────────────────────────────────────────────────────────────────────


def _client_ip(request: Request) -> str:
    """Extract client IP from the request."""
    return request.client.host if request.client else "unknown"


# ── Per-IP dependencies (use with Depends) ────────────────────────────────────

def rate_limit_register(request: Request) -> None:
    """Per-IP rate limit for registration: 5/min."""
    _limiter.check(_client_ip(request), REGISTER_LIMITS)


def rate_limit_resend_verification(request: Request) -> None:
    """Per-IP rate limit for email resend: 3/min."""
    _limiter.check(_client_ip(request), RESEND_VERIFICATION_LIMITS)


def rate_limit_webhook(request: Request) -> None:
    """Per-IP rate limit for webhooks: 100/min."""
    _limiter.check(_client_ip(request), WEBHOOK_LIMITS)


# ── Per-user check functions (call in handler body with user.id) ───────────────

def check_project_create_limit(user_id: str) -> None:
    """Per-user rate limit for RFQ creation: 10/min."""
    _limiter.check(user_id, PROJECT_CREATE_LIMITS)


def check_ai_analyze_limit(user_id: str) -> None:
    """Per-user rate limit for AI analysis: 5/min."""
    _limiter.check(user_id, AI_ANALYZE_LIMITS)


def check_cost_estimate_limit(user_id: str) -> None:
    """Per-user rate limit for cost estimation: 10/min."""
    _limiter.check(user_id, COST_ESTIMATE_LIMITS)


def check_quotation_submit_limit(user_id: str) -> None:
    """Per-user rate limit for quote submission: 5/min."""
    _limiter.check(user_id, QUOTATION_SUBMIT_LIMITS)


def check_disclosure_limit(user_id: str) -> None:
    """Per-user rate limit for disclosure payment: 10/min."""
    _limiter.check(user_id, DISCLOSURE_LIMITS)


def check_membership_checkout_limit(user_id: str) -> None:
    """Per-user rate limit for membership checkout: 5/min."""
    _limiter.check(user_id, MEMBERSHIP_CHECKOUT_LIMITS)
