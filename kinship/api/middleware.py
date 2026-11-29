"""Request context, error envelopes, and per-route token-bucket rate limiting.

Spec: .kiro/specs/api-backend/requirements.md, sections 4 to 6.

``RequestContextMiddleware`` is pure ASGI (not ``BaseHTTPMiddleware``) so SSE responses stream
without buffering. For every HTTP request it assigns a request id, binds it to structlog
contextvars, opens a tracing span, adds security headers, logs one ``http_request`` record (method,
route template, status, duration; never query strings or bodies), and converts any unhandled
exception into the 500 error envelope. Handled errors are rendered by the exception handlers
installed with ``install_error_handlers``.
"""

from __future__ import annotations

import json
import math
import re
import time
from collections import OrderedDict
from collections.abc import Callable, MutableMapping
from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.routing import Route
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from kinship.api.config import RateLimitGroup, RateLimitRule
from kinship.api.errors import ApiError, code_for_status, envelope
from kinship.log import get_logger
from kinship.skeleton.observability import sentry
from kinship.skeleton.observability.langfuse import GraphTracer
from kinship.skeleton.types import uuid7

log = get_logger(__name__)

REQUEST_ID_HEADER = "x-request-id"
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"x-frame-options", b"DENY"),
)
NO_STORE: tuple[bytes, bytes] = (b"cache-control", b"no-store")
DOCS_PATHS = frozenset({"/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"})


def request_id_of(request: Request) -> str:
    """The request id assigned by the middleware (``unknown`` outside it)."""
    value = request.scope.get("state", {}).get("request_id")
    return value if isinstance(value, str) else "unknown"


def _route_template(scope: Scope) -> str:
    route = scope.get("route")
    return route.path if isinstance(route, Route) else "unmatched"


class RequestContextMiddleware:
    """Request id, tracing span, access log, security headers, and the 500 fallback."""

    def __init__(self, app: ASGIApp, *, tracer: Callable[[], GraphTracer]) -> None:
        self.app = app
        self._tracer = tracer

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        incoming = _header(scope, REQUEST_ID_HEADER)
        request_id = (
            incoming if incoming and REQUEST_ID_PATTERN.fullmatch(incoming) else str(uuid7())
        )
        state: MutableMapping[str, Any] = scope.setdefault("state", {})
        state["request_id"] = request_id
        method = str(scope.get("method", "GET"))
        path = str(scope.get("path", ""))
        status = {"code": 500, "started": False}
        started = time.perf_counter()

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                status["code"] = int(message["status"])
                status["started"] = True
                headers: list[tuple[bytes, bytes]] = list(message.get("headers", []))
                present = {name.lower() for name, _ in headers}
                headers.append((REQUEST_ID_HEADER.encode(), request_id.encode()))
                headers.extend(h for h in SECURITY_HEADERS if h[0] not in present)
                if b"cache-control" not in present and path not in DOCS_PATHS:
                    headers.append(NO_STORE)
                message["headers"] = headers
            await send(message)

        with (
            structlog.contextvars.bound_contextvars(request_id=request_id),
            sentry.turn_scope(),
            self._tracer().span(
                f"http.{method}",
                kind="span",
                metadata={"method": method, "request_id": request_id},
            ) as span,
        ):
            sentry.set_context(request_id=request_id)
            try:
                await self.app(scope, receive, send_wrapper)
            except Exception as exc:
                log.exception("http_unhandled_error", method=method, route=_route_template(scope))
                sentry.capture(exc, request_id=request_id)
                if not status["started"]:
                    await _send_json(
                        send_wrapper,
                        500,
                        envelope("internal_error", "An internal error occurred.", request_id),
                    )
            duration_ms = round((time.perf_counter() - started) * 1000, 3)
            route = _route_template(scope)
            span.set(status_code=int(status["code"]), route=route, duration_ms=duration_ms)
            log.info(
                "http_request",
                method=method,
                route=route,
                status_code=status["code"],
                duration_ms=duration_ms,
            )


def _header(scope: Scope, name: str) -> str | None:
    target = name.encode()
    for key, value in scope.get("headers", []):
        if key.lower() == target:
            return bytes(value).decode("latin-1")
    return None


async def _send_json(send: Send, status_code: int, body: object) -> None:
    payload = json.dumps(body).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(payload)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": payload})


# ---------------------------------------------------------------------- error handlers
def _error_response(
    request: Request, status_code: int, code: str, message: str, headers: dict[str, str] | None
) -> JSONResponse:
    return JSONResponse(
        envelope(code, message, request_id_of(request)), status_code=status_code, headers=headers
    )


async def _api_error(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, ApiError):
        raise exc
    if exc.status_code >= 500:  # noqa: PLR2004 - HTTP 5xx
        log.warning("api_error", code=exc.code, status_code=exc.status_code)
    return _error_response(request, exc.status_code, exc.code, exc.message, exc.headers)


async def _http_error(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, StarletteHTTPException):
        raise exc
    code, message = code_for_status(exc.status_code)
    headers = dict(exc.headers) if exc.headers else None
    return _error_response(request, exc.status_code, code, message, headers)


async def _validation_error(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):
        raise exc
    fields: list[str] = []
    for error in exc.errors()[:5]:
        location = ".".join(str(part) for part in error.get("loc", ()))
        fields.append(f"{location}: {error.get('type', 'invalid')}")
    message = "The request failed validation"
    message = f"{message} ({'; '.join(fields)})." if fields else f"{message}."
    return _error_response(request, 422, "validation_error", message, None)


def install_error_handlers(app: FastAPI) -> None:
    """Render every handled error as the structured envelope. Input values are never echoed."""
    app.add_exception_handler(ApiError, _api_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _validation_error)


# ---------------------------------------------------------------------- rate limiting
class TokenBucketLimiter:
    """In-process token buckets keyed by ``(group, client key)``.

    Buckets live in this process only; a multi-instance deployment needs a shared store (the
    design records this). The key map is LRU-bounded so a flood of distinct keys cannot grow memory
    without limit. All operations are synchronous, so no awaits interleave inside a check.
    """

    def __init__(
        self,
        rules: Callable[[RateLimitGroup], RateLimitRule],
        *,
        enabled: bool = True,
        monotonic: Callable[[], float] = time.monotonic,
        max_keys: int = 100_000,
    ) -> None:
        self._rules = rules
        self._enabled = enabled
        self._now = monotonic
        self._max_keys = max_keys
        self._buckets: OrderedDict[tuple[str, str], tuple[float, float]] = OrderedDict()

    def check(self, group: RateLimitGroup, key: str) -> float | None:
        """Consume one token. Returns None when allowed, else seconds until a token is free."""
        if not self._enabled:
            return None
        rule = self._rules(group)
        now = self._now()
        bucket_key = (group, key)
        tokens, updated = self._buckets.pop(bucket_key, (float(rule.capacity), now))
        tokens = min(float(rule.capacity), tokens + (now - updated) * rule.refill_per_second)
        if tokens >= 1.0:
            self._buckets[bucket_key] = (tokens - 1.0, now)
            retry_after = None
        else:
            self._buckets[bucket_key] = (tokens, now)
            retry_after = (1.0 - tokens) / rule.refill_per_second
        while len(self._buckets) > self._max_keys:
            self._buckets.popitem(last=False)
        return retry_after

    def enforce(self, group: RateLimitGroup, key: str) -> None:
        """Raise the 429 envelope with ``Retry-After`` when the bucket is empty."""
        retry_after = self.check(group, key)
        if retry_after is not None:
            log.info("rate_limited", group=group)
            raise ApiError(
                429,
                "rate_limited",
                "Too many requests. Retry later.",
                headers={"Retry-After": str(max(1, math.ceil(retry_after)))},
            )
