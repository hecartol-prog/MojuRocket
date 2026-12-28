from functools import lru_cache
from urllib.parse import urlparse

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    app_url: str = "http://localhost:3000"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    git_sha: str = "unknown"
    build_time: str = ""
    deployment_target: str = "local"
    # Comma-separated extra browser origins (Hostinger domain, www, preview URLs).
    cors_origins: str = ""

    supabase_url: str = ""
    supabase_service_role_key: str = ""
    supabase_jwt_secret: str = ""
    next_public_supabase_url: str = ""
    next_public_supabase_anon_key: str = ""

    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    # Local-only. Ignored when app_env is production — production never uses the mock adapter.
    ai_use_mock: bool = False
    # Canonical task-class models (preferred). Legacy names remain as fallbacks.
    ai_model_fast: str = "openai/gpt-4o-mini"
    ai_model_extraction: str = ""
    ai_model_vision: str = ""
    ai_model_normalization: str = ""
    ai_model_recommendation: str = "openai/gpt-4o-mini"
    ai_model_fallback: str = "openai/gpt-4o-mini"
    ai_model_rfq_extraction: str = "openai/gpt-4o-mini"
    ai_model_drawing_analysis: str = "openai/gpt-4o-mini"
    ai_model_quote_normalization: str = "openai/gpt-4o-mini"

    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    # Stripe Price ID for Buyer Pro annual subscription (recurring, mode=subscription)
    stripe_buyer_pro_price_id: str = ""
    # Stripe Price ID for Supplier Membership annual subscription (recurring, mode=subscription)
    stripe_supplier_membership_price_id: str = ""
    # Explicit local-only payment simulation. Production must never set this.
    allow_dev_payments: bool = False

    email_provider: str = "console"
    resend_api_key: str = ""
    email_from: str = "MOJU ROCKET <noreply@example.com>"
    admin_notification_email: str = "info@mojurocket.com"

    @property
    def model_fast(self) -> str:
        return self.ai_model_fast or self.ai_model_fallback

    @property
    def model_extraction(self) -> str:
        return self.ai_model_extraction or self.ai_model_rfq_extraction

    @property
    def model_vision(self) -> str:
        return self.ai_model_vision or self.ai_model_drawing_analysis

    @property
    def model_normalization(self) -> str:
        return self.ai_model_normalization or self.ai_model_quote_normalization

    @property
    def supabase_rest_url(self) -> str:
        return self.supabase_url or self.next_public_supabase_url

    @property
    def is_dev(self) -> bool:
        return self.app_env.lower() in {"development", "dev", "local", "test"}

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() in {"production", "prod"}

    @property
    def allow_simulated_payments(self) -> bool:
        """Dev checkout is allowed only in non-production with an explicit flag."""
        if self.is_production:
            return False
        return self.is_dev and self.allow_dev_payments

    @property
    def openrouter_configured(self) -> bool:
        return bool((self.openrouter_api_key or "").strip())

    @property
    def allow_mock_ai(self) -> bool:
        """Mock adapter is local-development only. Production must use OpenRouter or fail."""
        if not self.is_dev:
            return False
        if self.ai_use_mock:
            return True
        return not self.openrouter_configured

    @property
    def cors_allow_origins(self) -> list[str]:
        origins: list[str] = []
        defaults = [
            self.app_url,
            "https://mojurocket.com",
            "https://www.mojurocket.com",
            *self.cors_origins.split(","),
        ]
        if not self.is_production:
            defaults.extend(["http://localhost:3000", "http://127.0.0.1:3000"])
        for raw in defaults:
            origin = raw.strip().rstrip("/")
            if self.is_production and urlparse(origin).hostname in {"localhost", "127.0.0.1", "::1"}:
                continue
            if origin and origin not in origins:
                origins.append(origin)
        return origins


@lru_cache
def get_settings() -> Settings:
    return Settings()
