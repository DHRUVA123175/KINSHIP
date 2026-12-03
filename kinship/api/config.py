"""API settings: authentication, CORS, rate limits, webhook secrets, and observability keys.

Spec: .kiro/specs/api-backend/requirements.md, section 2. Values come from environment variables
(``.env`` in development). Secrets are ``SecretStr`` and are never logged. A secret whose value
still contains a ``.env.example`` placeholder marker is treated as unset, so copying the example
file can never enable a guessable key. In ``prod`` every secret the API depends on is required and
startup fails, naming the missing variables (never their values). In ``dev`` and ``test`` a missing
secret disables the feature that needs it, and that feature fails closed (401, 403, or 503).
"""

from __future__ import annotations

from typing import Literal, Self

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, SecretStr, field_validator
from pydantic import model_validator as pydantic_model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from kinship.skeleton.errors import ConfigurationError

PLACEHOLDER_MARKERS = ("replace-me", "replace-with")
MIN_HS256_SECRET_BYTES = 32

RateLimitGroup = Literal[
    "default", "auth", "subjects", "turns", "streams", "hitl", "webhooks", "admin"
]


class RateLimitRule(BaseModel):
    """A token bucket: ``capacity`` requests, refilled evenly over ``per_seconds``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    capacity: int = Field(ge=1, le=100_000)
    per_seconds: float = Field(gt=0.0, le=86_400.0)

    @property
    def refill_per_second(self) -> float:
        return self.capacity / self.per_seconds


DEFAULT_RATE_LIMITS: dict[RateLimitGroup, RateLimitRule] = {
    "default": RateLimitRule(capacity=120, per_seconds=60.0),
    "auth": RateLimitRule(capacity=20, per_seconds=60.0),
    "subjects": RateLimitRule(capacity=120, per_seconds=60.0),
    "turns": RateLimitRule(capacity=30, per_seconds=60.0),
    "streams": RateLimitRule(capacity=60, per_seconds=60.0),
    "hitl": RateLimitRule(capacity=60, per_seconds=60.0),
    "webhooks": RateLimitRule(capacity=300, per_seconds=60.0),
    "admin": RateLimitRule(capacity=10, per_seconds=60.0),
}


def _unset_placeholder(value: SecretStr | None) -> SecretStr | None:
    if value is None:
        return None
    raw = value.get_secret_value().strip()
    if not raw or any(marker in raw for marker in PLACEHOLDER_MARKERS):
        return None
    return value


class ApiSettings(BaseSettings):
    """FastAPI backend configuration."""

    model_config = SettingsConfigDict(
        env_file=".env", extra="ignore", frozen=True, populate_by_name=True
    )

    kinship_env: Literal["dev", "test", "prod"] = "dev"

    # ------------------------------------------------------------------ JWT, minted by Auth.js
    jwt_algorithm: Literal["HS256", "RS256"] = "HS256"
    jwt_secret: SecretStr | None = None
    jwt_public_key: SecretStr | None = None
    jwt_audience: str = Field(default="kinship-api", min_length=1)
    jwt_issuer: str = Field(
        default="http://localhost:3000",
        min_length=1,
        validation_alias=AliasChoices("JWT_ISSUER", "AUTH_URL", "jwt_issuer"),
    )
    jwt_leeway_seconds: int = Field(default=30, ge=0, le=300)
    jwt_max_lifetime_seconds: int = Field(default=43_200, ge=60, le=604_800)

    # ------------------------------------------------------------------ browser session
    cors_origins: tuple[str, ...] = ("http://localhost:3000",)
    session_cookie_name: str = Field(default="kinship_session", pattern=r"^[A-Za-z0-9_]{1,64}$")
    csrf_cookie_name: str = Field(default="kinship_csrf", pattern=r"^[A-Za-z0-9_]{1,64}$")
    csrf_header_name: str = "X-CSRF-Token"

    # ------------------------------------------------------------------ rate limiting
    rate_limit_enabled: bool = True
    api_rate_limits: dict[RateLimitGroup, RateLimitRule] = Field(
        default_factory=dict[RateLimitGroup, RateLimitRule]
    )

    # ------------------------------------------------------------------ webhooks and contacts
    twilio_auth_token: SecretStr | None = None
    africas_talking_webhook_secret: SecretStr | None = None
    public_webhook_base_url: str | None = None
    contact_hash_key: SecretStr | None = None
    ussd_reply_timeout_seconds: float = Field(default=8.0, gt=0.0, le=20.0)
    ussd_received_message: str = Field(default="Your message was received.", max_length=160)

    # ------------------------------------------------------------------ observability
    langfuse_public_key: SecretStr | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_host: str = "https://cloud.langfuse.com"
    sentry_dsn: SecretStr | None = None
    sentry_traces_sample_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    kinship_release: str | None = Field(default=None, max_length=100)
    metrics_token: SecretStr | None = None

    # ------------------------------------------------------------------ model providers
    anthropic_api_key: SecretStr | None = None
    anthropic_model: str = "claude-sonnet-4-5"
    openai_api_key: SecretStr | None = None
    openai_model: str = "gpt-4o"

    # ------------------------------------------------------------------ runtime
    scheduler_enabled: bool = True
    hitl_all_deliveries: bool = Field(
        default=False, description="Require human approval before every outbound delivery."
    )
    scheduler_jobstore_url: str = "sqlite:///./var/scheduler.sqlite"
    turn_event_buffer: int = Field(default=5000, ge=100, le=100_000)
    turn_retention_seconds: float = Field(default=3600.0, ge=0.0)
    sse_ping_seconds: float = Field(default=15.0, gt=0.0, le=60.0)
    shutdown_grace_seconds: float = Field(default=10.0, ge=0.0, le=120.0)

    @field_validator(
        "jwt_secret",
        "jwt_public_key",
        "twilio_auth_token",
        "africas_talking_webhook_secret",
        "contact_hash_key",
        "langfuse_public_key",
        "langfuse_secret_key",
        "sentry_dsn",
        "metrics_token",
        "anthropic_api_key",
        "openai_api_key",
        mode="after",
    )
    @classmethod
    def _drop_placeholders(cls, value: SecretStr | None) -> SecretStr | None:
        return _unset_placeholder(value)

    @field_validator("public_webhook_base_url", mode="after")
    @classmethod
    def _drop_placeholder_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip() or value.endswith(".invalid"):
            return None
        return value.rstrip("/")

    @pydantic_model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.jwt_secret is not None and (
            len(self.jwt_secret.get_secret_value().encode()) < MIN_HS256_SECRET_BYTES
        ):
            msg = f"JWT_SECRET must be at least {MIN_HS256_SECRET_BYTES} bytes"
            raise ConfigurationError(msg)
        if self.kinship_env == "prod":
            missing = self.missing_for_prod()
            if missing:
                raise ConfigurationError(f"prod requires: {', '.join(missing)}")
        return self

    def missing_for_prod(self) -> list[str]:
        """Names of the settings prod refuses to start without."""
        required: dict[str, object | None] = {
            "TWILIO_AUTH_TOKEN": self.twilio_auth_token,
            "AFRICAS_TALKING_WEBHOOK_SECRET": self.africas_talking_webhook_secret,
            "PUBLIC_WEBHOOK_BASE_URL": self.public_webhook_base_url,
            "CONTACT_HASH_KEY": self.contact_hash_key,
            "LANGFUSE_PUBLIC_KEY": self.langfuse_public_key,
            "LANGFUSE_SECRET_KEY": self.langfuse_secret_key,
            "SENTRY_DSN": self.sentry_dsn,
            "METRICS_TOKEN": self.metrics_token,
            # make_llm uses Claude when its key is set, else GPT-4o; either one is enough.
            "ANTHROPIC_API_KEY or OPENAI_API_KEY": self.anthropic_api_key or self.openai_api_key,
        }
        if self.jwt_algorithm == "HS256":
            required["JWT_SECRET"] = self.jwt_secret
        else:
            required["JWT_PUBLIC_KEY"] = self.jwt_public_key
        missing = [name for name, value in required.items() if value is None]
        if not self.jwt_issuer.startswith("https://"):
            missing.append("JWT_ISSUER (https)")
        if any(not origin.startswith("https://") for origin in self.cors_origins):
            missing.append("CORS_ORIGINS (https only)")
        if self.public_webhook_base_url and not self.public_webhook_base_url.startswith("https://"):
            missing.append("PUBLIC_WEBHOOK_BASE_URL (https)")
        return missing

    def jwt_key(self) -> str | None:
        """The verification key for the configured algorithm, or None when auth is disabled."""
        secret = self.jwt_secret if self.jwt_algorithm == "HS256" else self.jwt_public_key
        return None if secret is None else secret.get_secret_value()

    def rate_limit(self, group: RateLimitGroup) -> RateLimitRule:
        """The configured rule for a route group, falling back to the built-in defaults."""
        return self.api_rate_limits.get(group) or DEFAULT_RATE_LIMITS[group]

    def langfuse_enabled(self) -> bool:
        return self.langfuse_public_key is not None and self.langfuse_secret_key is not None
