"""Authentication, CSRF, webhook signature checks, and contact hashing.

Spec: .kiro/specs/api-backend/requirements.md, section 3, and design.md, section 4.

* JWTs are minted by the Auth.js frontend with the shared ``JWT_SECRET`` (HS256) or its private
  key (RS256). The API checks signature, ``iss``, ``aud``, ``exp``, ``iat``, ``sub``, ``jti``, and a
  maximum lifetime. Logout revokes a ``jti`` until its expiry.
* Browser requests authenticate with an HttpOnly session cookie. Unsafe methods authenticated by
  cookie must pass a double-submit CSRF check and an Origin allow-list check. Bearer requests are
  not CSRF-exposed and skip it.
* Twilio webhooks are verified with ``twilio.request_validator.RequestValidator`` against the
  public URL the provider called. Africa's Talking does not sign callbacks, so a shared secret is
  required in the ``X-Kinship-Webhook-Token`` header or the ``token`` query parameter.
* Channel addresses are stored only as HMAC-SHA256 digests keyed by ``CONTACT_HASH_KEY``.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, cast, get_args

import jwt
from twilio.request_validator import RequestValidator

from kinship.api.config import ApiSettings
from kinship.api.errors import ApiError, forbidden, unauthorized

Role = Literal["caregiver", "chw", "chw_supervisor", "clinician", "admin"]
KNOWN_ROLES: frozenset[str] = frozenset(get_args(Role))
AuthMethod = Literal["bearer", "cookie"]
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
SUB_PATTERN = re.compile(r"^[A-Za-z0-9_.:@|+-]{1,128}$")
JTI_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]{8,128}$")
REQUIRED_CLAIMS = ["exp", "iat", "sub", "jti", "iss", "aud"]
ContactChannel = Literal["sms", "whatsapp", "ussd"]


@dataclass(frozen=True, slots=True)
class Principal:
    """The authenticated caller. ``sub`` is an opaque id, never a name or email."""

    sub: str
    roles: frozenset[Role]
    token_id: str
    issued_at: datetime
    expires_at: datetime
    auth_method: AuthMethod

    def has_role(self, role: Role) -> bool:
        return role in self.roles


class JwtVerifier:
    """Verifies API JWTs. ``configured`` is False when no key is set; auth then fails closed."""

    def __init__(self, settings: ApiSettings) -> None:
        self._key = settings.jwt_key()
        self._algorithm = settings.jwt_algorithm
        self._audience = settings.jwt_audience
        self._issuer = settings.jwt_issuer
        self._leeway = settings.jwt_leeway_seconds
        self._max_lifetime = settings.jwt_max_lifetime_seconds

    @property
    def configured(self) -> bool:
        return self._key is not None

    def verify(self, token: str, *, auth_method: AuthMethod) -> Principal:
        """Return the principal for a valid token or raise a 401 ``ApiError``."""
        if self._key is None:
            raise ApiError(503, "auth_not_configured", "Authentication is not configured.")
        try:
            claims = cast(
                "dict[str, object]",
                jwt.decode(
                    token,
                    self._key,
                    algorithms=[self._algorithm],
                    audience=self._audience,
                    issuer=self._issuer,
                    leeway=self._leeway,
                    options={"require": REQUIRED_CLAIMS},
                ),
            )
        except jwt.ExpiredSignatureError as exc:
            raise unauthorized("token_expired", "The session has expired.") from exc
        except jwt.InvalidTokenError as exc:
            raise unauthorized("invalid_token", "The access token is invalid.") from exc
        return self._principal(claims, auth_method)

    def _principal(self, claims: Mapping[str, object], auth_method: AuthMethod) -> Principal:
        sub, jti, iat, exp = (
            claims.get("sub"),
            claims.get("jti"),
            claims.get("iat"),
            claims.get("exp"),
        )
        if not (isinstance(sub, str) and SUB_PATTERN.fullmatch(sub)):
            raise unauthorized("invalid_token", "The access token is invalid.")
        if not (isinstance(jti, str) and JTI_PATTERN.fullmatch(jti)):
            raise unauthorized("invalid_token", "The access token is invalid.")
        if not (isinstance(iat, int | float) and isinstance(exp, int | float)):
            raise unauthorized("invalid_token", "The access token is invalid.")
        if exp - iat > self._max_lifetime:
            raise unauthorized("token_lifetime_exceeded", "The access token lifetime is too long.")
        raw_roles = claims.get("roles", [])
        roles: set[Role] = set()
        if isinstance(raw_roles, list):
            for role in cast("list[object]", raw_roles):
                if isinstance(role, str) and role in KNOWN_ROLES:
                    roles.add(cast("Role", role))
        return Principal(
            sub=sub,
            roles=frozenset(roles),
            token_id=jti,
            issued_at=datetime.fromtimestamp(iat, UTC),
            expires_at=datetime.fromtimestamp(exp, UTC),
            auth_method=auth_method,
        )


def origin_allowed(origin: str | None, referer: str | None, allowed: tuple[str, ...]) -> bool:
    """True when the request's Origin (or the origin of its Referer) is on the allow-list."""
    candidate = origin
    if candidate is None and referer:
        match = re.match(r"^(https?://[^/]+)", referer)
        candidate = match.group(1) if match else None
    return candidate is not None and candidate.rstrip("/") in {o.rstrip("/") for o in allowed}


def check_csrf(
    *,
    method: str,
    headers: Mapping[str, str],
    cookies: Mapping[str, str],
    settings: ApiSettings,
) -> None:
    """Double-submit token plus Origin check for unsafe cookie-authenticated requests."""
    if method.upper() in SAFE_METHODS:
        return
    if not origin_allowed(headers.get("origin"), headers.get("referer"), settings.cors_origins):
        raise forbidden("origin_not_allowed", "The request origin is not allowed.")
    sent = headers.get(settings.csrf_header_name.lower())
    expected = cookies.get(settings.csrf_cookie_name)
    if not sent or not expected or not hmac.compare_digest(sent.encode(), expected.encode()):
        raise forbidden("csrf_failed", "The CSRF token is missing or invalid.")


def public_webhook_url(settings: ApiSettings, path: str, query: str) -> str | None:
    """The URL the provider signed: the public base URL plus the request path and query."""
    if settings.public_webhook_base_url is None:
        return None
    return f"{settings.public_webhook_base_url}{path}{'?' + query if query else ''}"


def twilio_signature_valid(
    auth_token: str, url: str, params: Mapping[str, str], signature: str | None
) -> bool:
    """Verify Twilio's ``X-Twilio-Signature`` (HMAC-SHA1 over the URL and sorted form fields)."""
    if not signature:
        return False
    validator = RequestValidator(auth_token)
    validate = cast(
        "Callable[[str, dict[str, str], str], object]",
        validator.validate,  # pyright: ignore[reportUnknownMemberType]  # twilio ships no type hints
    )
    valid = validate(url, dict(params), signature)
    return valid is True


def shared_secret_valid(expected: str, provided: str | None) -> bool:
    """Constant-time comparison for the Africa's Talking shared secret."""
    if not provided:
        return False
    return hmac.compare_digest(expected.encode(), provided.encode())


def normalize_address(address: str) -> str:
    """Normalize a phone address: drop a ``whatsapp:`` prefix, spaces, dashes, and parentheses."""
    value = address.strip()
    if value.lower().startswith("whatsapp:"):
        value = value[len("whatsapp:") :]
    return re.sub(r"[\s\-().]", "", value)


def contact_hash(key: str, address: str) -> str:
    """Keyed digest of a normalized address. The same number hashes identically on every channel."""
    return hmac.new(key.encode(), normalize_address(address).encode(), hashlib.sha256).hexdigest()
