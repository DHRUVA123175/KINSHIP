"""Sentry error tracking with turn context and PHI scrubbing.

Spec: .kiro/specs/observability/requirements.md, section 2.

``init_sentry`` configures the SDK once per process (it is a no-op without a DSN). Data collection
is switched off for anything that can carry health information (user info, bodies, query data,
frame locals), and ``before_send`` also drops request data, cookies, headers, breadcrumbs, and
exception messages, leaving the exception type, stack frames, and tags.

Every captured event carries ``subject_id``, ``turn_id``, ``user_id``, ``app_id``, and
``request_id`` when they are known. ``turn_scope`` sets them for a block (the background turn
task, an HTTP request), ``set_context`` adds them as they become known, and ``capture`` reports a
handled exception at a boundary that converts it into a typed outcome, so errors the API turns
into a 500 or a failed turn are still reported.
"""

from __future__ import annotations

from collections.abc import Generator, Mapping
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, cast

import sentry_sdk
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.integrations.starlette import StarletteIntegration

from kinship.log import get_logger

if TYPE_CHECKING:
    from sentry_sdk._types import Event, Hint

log = get_logger(__name__)

CONTEXT_KEYS = ("subject_id", "turn_id", "user_id", "app_id", "request_id")
SCRUBBED_REQUEST_KEYS = ("data", "cookies", "headers", "query_string", "env")


def _scrub(event: Event, _hint: Hint) -> Event | None:
    data = cast("dict[str, Any]", event)
    request = data.get("request")
    if isinstance(request, dict):
        for key in SCRUBBED_REQUEST_KEYS:
            cast("dict[str, Any]", request).pop(key, None)
    for exception in cast("list[dict[str, Any]]", data.get("exception", {}).get("values", [])):
        frames = exception.get("stacktrace", {}).get("frames", [])
        for frame in cast("list[dict[str, Any]]", frames):
            frame.pop("vars", None)
        # Exception messages can quote input; keep the type only.
        exception["value"] = ""
    data.pop("breadcrumbs", None)
    data.pop("extra", None)
    user = data.get("user")
    if isinstance(user, dict):
        data["user"] = {"id": cast("dict[str, Any]", user).get("id")}
    return event


def init_sentry(
    *,
    dsn: str | None,
    environment: str,
    release: str | None,
    traces_sample_rate: float = 0.0,
) -> bool:
    """Configure Sentry. Returns False (and does nothing) when no DSN is set."""
    if not dsn:
        log.info("sentry_configured", enabled=False)
        return False
    sentry_sdk.init(
        dsn=dsn,
        environment=environment,
        release=release,
        # Collect nothing that can hold PHI: no user info, bodies, query data, or frame locals.
        data_collection={
            "user_info": False,
            "http_bodies": [],
            "database_query_data": False,
            "queues": False,
            "stack_frame_variables": False,
        },
        traces_sample_rate=traces_sample_rate,
        before_send=_scrub,
        integrations=[
            StarletteIntegration(transaction_style="url"),
            FastApiIntegration(transaction_style="url"),
            # Log records never become Sentry events or breadcrumbs.
            LoggingIntegration(level=None, event_level=None),
        ],
    )
    log.info("sentry_configured", enabled=True, environment=environment)
    return True


def _apply(scope: sentry_sdk.Scope, context: Mapping[str, str | None]) -> None:
    for key in CONTEXT_KEYS:
        value = context.get(key)
        if value:
            scope.set_tag(key, value)
    user_id = context.get("user_id")
    if user_id:
        scope.set_user({"id": user_id})


@contextmanager
def turn_scope(
    *,
    subject_id: str | None = None,
    turn_id: str | None = None,
    user_id: str | None = None,
    app_id: str | None = None,
) -> Generator[None]:
    """Tag every Sentry event raised inside the block with the turn's identifiers."""
    with sentry_sdk.isolation_scope() as scope:
        _apply(
            scope,
            {"subject_id": subject_id, "turn_id": turn_id, "user_id": user_id, "app_id": app_id},
        )
        yield


def set_context(**context: str | None) -> None:
    """Add identifiers to the current scope as they become known (for example after auth)."""
    _apply(sentry_sdk.get_isolation_scope(), context)


def capture(exc: BaseException, **context: str | None) -> str | None:
    """Report a handled exception with turn identifiers. Returns the Sentry event id."""
    with sentry_sdk.new_scope() as scope:
        _apply(scope, context)
        return sentry_sdk.capture_exception(exc)


def flush(timeout_seconds: float = 2.0) -> None:
    sentry_sdk.flush(timeout=timeout_seconds)
