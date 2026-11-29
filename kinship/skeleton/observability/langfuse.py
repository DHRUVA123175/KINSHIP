"""Langfuse tracing for turns, graph nodes, tool calls, and HTTP requests.

Spec: .kiro/specs/observability/requirements.md, section 1; architecture section 5.6.

Every turn opens one root ``agent`` observation; every LangGraph node (through ``execute_node``)
opens a child ``chain`` span and every tool call (through the tool registry) a child ``tool``
span. Langfuse v5 is OpenTelemetry based, so nesting follows the async context automatically.
The trace carries ``user_id`` (the opaque principal id) and ``session_id`` (the subject id), so a
subject's turns group into one Langfuse session.

Privacy: spans carry ids, names, codes, counts, statuses, and durations only. Inputs and outputs
are never attached, because tool arguments and model text can hold health information.

``NoopTracer`` is used when Langfuse keys are absent (tests, local runs). Components receive the
tracer through their constructors; there is no module-level client.
"""

from __future__ import annotations

import time
from collections.abc import Generator, Mapping
from contextlib import AbstractContextManager, contextmanager, nullcontext
from typing import Literal, Protocol

from langfuse import Langfuse, propagate_attributes
from langgraph.errors import GraphBubbleUp

from kinship.log import get_logger

log = get_logger(__name__)

SpanKind = Literal["span", "agent", "chain", "tool"]
MetadataValue = str | int | float | bool | None
Metadata = Mapping[str, MetadataValue]


class Observation(Protocol):
    """A live span. ``set`` adds metadata; errors are recorded by the tracer on exit."""

    def set(self, **metadata: MetadataValue) -> None: ...


class GraphTracer(Protocol):
    @property
    def backend(self) -> str: ...

    def span(
        self, name: str, *, kind: SpanKind = "span", metadata: Metadata | None = None
    ) -> AbstractContextManager[Observation]: ...

    def turn(
        self,
        name: str,
        *,
        user_id: str | None,
        session_id: str,
        metadata: Metadata,
        tags: tuple[str, ...] = (),
    ) -> AbstractContextManager[Observation]: ...

    def flush(self) -> None: ...


def _clean(metadata: Mapping[str, MetadataValue]) -> dict[str, str | int | float | bool]:
    return {key: value for key, value in metadata.items() if value is not None}


class _NoopObservation:
    def set(self, **metadata: MetadataValue) -> None:
        del metadata


class NoopTracer:
    """Records nothing. Used when Langfuse is not configured."""

    @property
    def backend(self) -> str:
        return "none"

    def span(
        self, name: str, *, kind: SpanKind = "span", metadata: Metadata | None = None
    ) -> AbstractContextManager[Observation]:
        del name, kind, metadata
        return nullcontext(_NoopObservation())

    def turn(
        self,
        name: str,
        *,
        user_id: str | None,
        session_id: str,
        metadata: Metadata,
        tags: tuple[str, ...] = (),
    ) -> AbstractContextManager[Observation]:
        del name, user_id, session_id, metadata, tags
        return nullcontext(_NoopObservation())

    def flush(self) -> None:
        return None


class _LangfuseObservation:
    def __init__(self) -> None:
        self.metadata: dict[str, str | int | float | bool] = {}

    def set(self, **metadata: MetadataValue) -> None:
        self.metadata.update(_clean(metadata))


class LangfuseTracer:
    """Langfuse v5 observations via ``start_as_current_observation``."""

    def __init__(self, client: Langfuse) -> None:
        self._client = client

    @property
    def backend(self) -> str:
        return "langfuse"

    @contextmanager
    def span(
        self, name: str, *, kind: SpanKind = "span", metadata: Metadata | None = None
    ) -> Generator[Observation]:
        started = time.perf_counter()
        base = _clean(metadata or {})
        with self._client.start_as_current_observation(
            name=name, as_type=kind, metadata=base
        ) as raw:
            handle = _LangfuseObservation()
            try:
                yield handle
            except GraphBubbleUp:
                # A HITL interrupt pauses the run; it is not a failure.
                raw.update(metadata={**base, **handle.metadata, "paused": True})
                raise
            except BaseException as exc:
                raw.update(
                    level="ERROR",
                    status_message=type(exc).__name__,
                    metadata={**base, **handle.metadata, "error": type(exc).__name__},
                )
                raise
            duration = round((time.perf_counter() - started) * 1000, 3)
            raw.update(metadata={**base, **handle.metadata, "duration_ms": duration})

    @contextmanager
    def turn(
        self,
        name: str,
        *,
        user_id: str | None,
        session_id: str,
        metadata: Metadata,
        tags: tuple[str, ...] = (),
    ) -> Generator[Observation]:
        string_metadata = {key: str(value) for key, value in _clean(metadata).items()}
        with (
            propagate_attributes(
                user_id=user_id,
                session_id=session_id,
                trace_name=name,
                tags=list(tags),
                metadata=string_metadata,
            ),
            self.span(name, kind="agent", metadata=metadata) as observation,
        ):
            yield observation

    def flush(self) -> None:
        self._client.flush()


def make_tracer(
    *,
    public_key: str | None,
    secret_key: str | None,
    host: str,
    environment: str,
    release: str | None = None,
) -> GraphTracer:
    """A Langfuse tracer when both keys are set, otherwise the no-op tracer."""
    if not public_key or not secret_key:
        log.info("tracing_configured", backend="none")
        return NoopTracer()
    client = Langfuse(
        public_key=public_key,
        secret_key=secret_key,
        host=host,
        environment=environment,
        release=release,
    )
    log.info("tracing_configured", backend="langfuse")
    return LangfuseTracer(client)
