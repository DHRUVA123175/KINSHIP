"""A GraphTracer that records spans in memory, for tests that assert what gets traced."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from kinship.skeleton.observability.langfuse import Metadata, MetadataValue, Observation, SpanKind

# Async tasks copy the context, so concurrent workers nest under the right parent.
_CURRENT: ContextVar[str | None] = ContextVar("recording_tracer_current", default=None)


@dataclass
class RecordedSpan:
    name: str
    kind: SpanKind
    metadata: dict[str, MetadataValue]
    parent: str | None
    error: str | None = None


@dataclass
class _Handle:
    span: RecordedSpan

    def set(self, **metadata: MetadataValue) -> None:
        self.span.metadata.update(metadata)


@dataclass
class RecordingTracer:
    spans: list[RecordedSpan] = field(default_factory=list[RecordedSpan])

    @property
    def backend(self) -> str:
        return "recording"

    @contextmanager
    def span(
        self, name: str, *, kind: SpanKind = "span", metadata: Metadata | None = None
    ) -> Generator[Observation]:
        record = RecordedSpan(name, kind, dict(metadata or {}), _CURRENT.get())
        self.spans.append(record)
        token = _CURRENT.set(name)
        try:
            yield _Handle(record)
        except BaseException as exc:
            record.error = type(exc).__name__
            raise
        finally:
            _CURRENT.reset(token)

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
        with self.span(
            name,
            kind="agent",
            metadata={
                **metadata,
                "user_id": user_id,
                "session_id": session_id,
                "tags": ",".join(tags),
            },
        ) as observation:
            yield observation

    def flush(self) -> None:
        return None
