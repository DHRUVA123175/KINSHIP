"""Unit tests for API settings validation, the token-bucket limiter, CSRF, and contact hashing."""

from __future__ import annotations

import pytest
from pydantic import SecretStr

from kinship.api.config import ApiSettings, RateLimitRule
from kinship.api.errors import ApiError
from kinship.api.middleware import TokenBucketLimiter
from kinship.api.security import check_csrf, contact_hash, normalize_address, origin_allowed
from kinship.skeleton.errors import ConfigurationError

SYNTHETIC_SECRET = "synthetic-unit-test-secret-0123456789abcdef"  # noqa: S105 - synthetic


def _settings(**values: object) -> ApiSettings:
    return ApiSettings(_env_file=None, **values)  # pyright: ignore[reportCallIssue]  # pydantic-settings init kwargs


def test_placeholder_secrets_are_treated_as_unset() -> None:
    settings = _settings(
        kinship_env="dev",
        jwt_secret=SecretStr("replace-with-48-random-bytes"),
        twilio_auth_token=SecretStr("replace-me"),
        public_webhook_base_url="https://example.invalid",
    )
    assert settings.jwt_secret is None
    assert settings.twilio_auth_token is None
    assert settings.public_webhook_base_url is None
    assert settings.jwt_key() is None


def test_short_hs256_secret_is_rejected() -> None:
    with pytest.raises(ConfigurationError):
        _settings(jwt_secret=SecretStr("too-short"))


def test_prod_names_every_missing_setting() -> None:
    with pytest.raises(ConfigurationError) as raised:
        _settings(kinship_env="prod", jwt_secret=None, anthropic_api_key=None)
    message = str(raised.value)
    for name in ("JWT_SECRET", "TWILIO_AUTH_TOKEN", "CONTACT_HASH_KEY", "JWT_ISSUER (https)"):
        assert name in message
    assert SYNTHETIC_SECRET not in message


def test_prod_accepts_either_model_provider() -> None:
    """Spec api-backend 1.4: prod needs one model key, Anthropic or OpenAI (runtime.make_llm)."""
    openai_only = _settings(
        kinship_env="test", anthropic_api_key=None, openai_api_key=SecretStr("o" * 40)
    )
    assert "ANTHROPIC_API_KEY or OPENAI_API_KEY" not in openai_only.missing_for_prod()
    neither = _settings(kinship_env="test", anthropic_api_key=None, openai_api_key=None)
    assert "ANTHROPIC_API_KEY or OPENAI_API_KEY" in neither.missing_for_prod()


def test_prod_does_not_require_langfuse_or_sentry() -> None:
    """Spec api-backend 1.4: tracing and error reporting are optional; without them they are off."""
    missing = _settings(
        kinship_env="test", langfuse_public_key=None, langfuse_secret_key=None, sentry_dsn=None
    ).missing_for_prod()
    assert not {"LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "SENTRY_DSN"} & set(missing)


def test_rate_limit_overrides_fall_back_to_defaults() -> None:
    settings = _settings(api_rate_limits={"turns": RateLimitRule(capacity=1, per_seconds=1.0)})
    assert settings.rate_limit("turns").capacity == 1
    assert settings.rate_limit("auth").capacity == 20


def test_token_bucket_refills_over_time() -> None:
    now = [0.0]
    rule = RateLimitRule(capacity=2, per_seconds=10.0)
    limiter = TokenBucketLimiter(lambda _group: rule, monotonic=lambda: now[0])
    assert limiter.check("turns", "user:a") is None
    assert limiter.check("turns", "user:a") is None
    retry = limiter.check("turns", "user:a")
    assert retry == pytest.approx(5.0)
    assert limiter.check("turns", "user:b") is None
    now[0] = 5.0
    assert limiter.check("turns", "user:a") is None
    with pytest.raises(ApiError) as raised:
        limiter.enforce("turns", "user:a")
    assert raised.value.status_code == 429
    assert raised.value.headers["Retry-After"] == "5"


def test_token_bucket_key_map_is_bounded() -> None:
    rule = RateLimitRule(capacity=1, per_seconds=60.0)
    limiter = TokenBucketLimiter(lambda _group: rule, max_keys=3)
    for index in range(10):
        limiter.check("default", f"ip:{index}")
    assert limiter.check("default", "ip:0") is None  # evicted, so a fresh bucket


def test_csrf_requires_origin_and_matching_token() -> None:
    settings = _settings(cors_origins=("https://app.kinship.test",))
    cookies = {"kinship_csrf": "token-1"}
    good = {"origin": "https://app.kinship.test", "x-csrf-token": "token-1"}
    check_csrf(method="POST", headers=good, cookies=cookies, settings=settings)
    check_csrf(method="GET", headers={}, cookies={}, settings=settings)
    for headers in (
        {"x-csrf-token": "token-1"},
        {"origin": "https://evil.example.test", "x-csrf-token": "token-1"},
        {"origin": "https://app.kinship.test", "x-csrf-token": "token-2"},
    ):
        with pytest.raises(ApiError):
            check_csrf(method="POST", headers=headers, cookies=cookies, settings=settings)
    assert origin_allowed(None, "https://app.kinship.test/page", ("https://app.kinship.test",))


def test_contact_hash_normalizes_channel_prefixes_and_formatting() -> None:
    assert normalize_address("whatsapp:+1 (555) 555-0100") == "+15555550100"
    key = SYNTHETIC_SECRET
    assert contact_hash(key, "whatsapp:+15555550100") == contact_hash(key, "+1 555 555 0100")
    assert contact_hash(key, "+15555550100") != contact_hash(key + "x", "+15555550100")
    assert "5555550100" not in contact_hash(key, "+15555550100")
