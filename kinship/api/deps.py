"""FastAPI dependency providers: runtime, principal, subject access, turn access, rate limits.

Spec: .kiro/specs/api-backend/design.md, section 4. Providers are plain functions consumed through
``fastapi.Depends``; tests override them with ``app.dependency_overrides`` or by building the app
with their own ``ApiRuntime``. Subject and turn lookups return 404 both for missing resources and
for resources the caller cannot access, so ids cannot be probed.

This module evaluates annotations eagerly (no ``from __future__ import annotations``): the
dependency factories close over local ``Depends`` objects, which FastAPI can only see in a resolved
annotation.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Path, Request

from kinship.api.config import ApiSettings, RateLimitGroup
from kinship.api.errors import ApiError, forbidden, not_found, unauthorized
from kinship.api.middleware import TokenBucketLimiter
from kinship.api.runtime import TurnManager
from kinship.api.security import AuthMethod, JwtVerifier, Principal, Role, check_csrf
from kinship.api.store import ApiStore, TurnRecord
from kinship.skeleton.contracts import Subject
from kinship.skeleton.errors import SubjectNotFoundError
from kinship.skeleton.memory.backend import KinshipMemory
from kinship.skeleton.observability import sentry
from kinship.skeleton.observability.langfuse import GraphTracer
from kinship.skeleton.observability.metrics import KinshipMetrics
from kinship.skeleton.scheduler import Scheduler
from kinship.skeleton.types import Clock, SubjectId


@dataclass(frozen=True, slots=True)
class ApiRuntime:
    """Everything a request handler may use. Built once per process in the lifespan."""

    settings: ApiSettings
    memory: KinshipMemory
    store: ApiStore
    turns: TurnManager
    jwt: JwtVerifier
    limiter: TokenBucketLimiter
    tracer: GraphTracer
    metrics: KinshipMetrics
    clock: Clock
    scheduler: Scheduler | None


class RuntimeHolder:
    """Set by the lifespan; read by middleware and providers."""

    def __init__(self) -> None:
        self.runtime: ApiRuntime | None = None


def get_runtime(request: Request) -> ApiRuntime:
    holder: object = request.app.state.runtime_holder
    if not isinstance(holder, RuntimeHolder) or holder.runtime is None:
        raise ApiError(503, "starting", "The service is starting.")
    return holder.runtime


RuntimeDep = Annotated[ApiRuntime, Depends(get_runtime)]


def _token_from(request: Request, settings: ApiSettings) -> tuple[str, AuthMethod] | None:
    header = request.headers.get("authorization")
    if header is not None:
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            raise unauthorized("invalid_authorization_header", "Use a Bearer token.")
        return token.strip(), "bearer"
    cookie = request.cookies.get(settings.session_cookie_name)
    return (cookie, "cookie") if cookie else None


async def authenticate(request: Request, runtime: ApiRuntime) -> Principal:
    """Verify the bearer token or session cookie, revocation, and CSRF for cookie writes."""
    found = _token_from(request, runtime.settings)
    if found is None:
        raise unauthorized("not_authenticated", "Authentication is required.")
    token, method = found
    principal = runtime.jwt.verify(token, auth_method=method)
    if await runtime.store.is_revoked(principal.token_id):
        raise unauthorized("token_revoked", "The session has ended.")
    sentry.set_context(user_id=principal.sub)
    if method == "cookie":
        check_csrf(
            method=request.method,
            headers=request.headers,
            cookies=request.cookies,
            settings=runtime.settings,
        )
    return principal


async def current_principal(request: Request, runtime: RuntimeDep) -> Principal:
    return await authenticate(request, runtime)


PrincipalDep = Annotated[Principal, Depends(current_principal)]


def client_key(request: Request) -> str:
    """Rate-limit key for unauthenticated routes: the peer address uvicorn reports."""
    return request.client.host if request.client is not None else "unknown"


def user_rate_limit(group: RateLimitGroup) -> Callable[..., Awaitable[Principal]]:
    """Authenticate, then consume one token from the caller's bucket for ``group``."""

    async def dependency(principal: PrincipalDep, runtime: RuntimeDep) -> Principal:
        runtime.limiter.enforce(group, f"user:{principal.sub}")
        return principal

    return dependency


def ip_rate_limit(group: RateLimitGroup) -> Callable[..., Awaitable[None]]:
    """Consume one token from the client address bucket for ``group``."""

    async def dependency(request: Request, runtime: RuntimeDep) -> None:
        runtime.limiter.enforce(group, f"ip:{client_key(request)}")

    return dependency


def require_role(role: Role, group: RateLimitGroup) -> Callable[..., Awaitable[Principal]]:
    limited = user_rate_limit(group)

    async def dependency(principal: Annotated[Principal, Depends(limited)]) -> Principal:
        if not principal.has_role(role):
            raise forbidden("role_required", f"The {role} role is required.")
        return principal

    return dependency


async def accessible_subject(
    runtime: ApiRuntime, principal: Principal, subject_id: UUID
) -> Subject:
    """The subject when the principal has an access grant; 404 otherwise."""
    sid = SubjectId(subject_id)
    if await runtime.store.access_role(sid, principal.sub) is None:
        raise not_found("subject_not_found", "Subject not found.")
    try:
        subject = await runtime.memory.derived.get_subject(sid)
    except SubjectNotFoundError as exc:
        raise not_found("subject_not_found", "Subject not found.") from exc
    sentry.set_context(subject_id=str(sid), app_id=subject.app_id)
    return subject


async def accessible_turn(runtime: ApiRuntime, principal: Principal, turn_id: UUID) -> TurnRecord:
    """The turn when the principal can access its subject; 404 otherwise."""
    turn = await runtime.store.get_turn(turn_id)
    if turn is None or await runtime.store.access_role(turn.subject_id, principal.sub) is None:
        raise not_found("turn_not_found", "Turn not found.")
    sentry.set_context(
        turn_id=str(turn.turn_id), subject_id=str(turn.subject_id), app_id=turn.app_id
    )
    return turn


SubjectIdPath = Annotated[UUID, Path(description="Subject id (UUIDv7).")]
TurnIdPath = Annotated[UUID, Path(description="Turn id, equal to the graph run id.")]
