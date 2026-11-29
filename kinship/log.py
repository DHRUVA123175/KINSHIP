"""Structured logging for KINSHIP (structlog).

Conventions (.kiro/steering/coding-standards.md, section 3): snake_case event names with
fields, ids and codes only, never PHI. ``redact_phi`` runs before rendering and replaces the
values of known free-text and contact fields, as a backstop for mistakes. Process-wide
configuration lives in ``kinship.skeleton.observability.logging``.
"""

from __future__ import annotations

import time
from collections.abc import Generator, MutableMapping
from contextlib import contextmanager
from typing import Any, cast

import structlog
from structlog.typing import FilteringBoundLogger

PHI_KEYS = frozenset(
    {
        "text",
        "body",
        "payload",
        "prompt",
        "response",
        "name",
        "phone",
        "address",
        "email",
        "query",
        "quote",
    }
)
REDACTED = "[redacted]"


def redact_phi(
    _logger: object, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    """Replace values of PHI-bearing keys. Keys are matched case-insensitively."""
    for key in list(event_dict):
        if key.lower() in PHI_KEYS:
            event_dict[key] = REDACTED
    return event_dict


def get_logger(name: str) -> FilteringBoundLogger:
    return cast("FilteringBoundLogger", structlog.get_logger(name))


@contextmanager
def operation(
    log: FilteringBoundLogger, name: str, **fields: object
) -> Generator[dict[str, object]]:
    """Log entry and exit of one operation with its duration.

    Yields a dict the caller can fill with result fields (for example ``seq``) that are added
    to the exit record. Failures are logged at warning with the exception type and re-raised.
    """
    started = time.perf_counter()
    result: dict[str, object] = {}
    log.debug(f"{name}.started", **fields)
    try:
        yield result
    except BaseException as exc:
        log.warning(
            f"{name}.failed",
            error=type(exc).__name__,
            duration_ms=round((time.perf_counter() - started) * 1000, 3),
            **fields,
        )
        raise
    log.debug(
        f"{name}.finished",
        duration_ms=round((time.perf_counter() - started) * 1000, 3),
        **fields,
        **result,
    )
