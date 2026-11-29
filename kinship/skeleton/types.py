"""Primitive types shared by every skeleton module: identifiers, time, JSON, base model.

Spec: .kiro/specs/skeleton-contract/requirements.md, section 3 (shared types),
and section 2 (design rules).
"""

from __future__ import annotations

import secrets
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, NewType, Protocol, runtime_checkable
from uuid import UUID

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, JsonValue

# --------------------------------------------------------------------------- identifiers
# Typed UUIDs: a SubjectId can never be passed where an EventId is expected (pyright enforces it).
SubjectId = NewType("SubjectId", UUID)
EventId = NewType("EventId", UUID)
MemoryId = NewType("MemoryId", UUID)
RunId = NewType("RunId", UUID)
ToolCallId = NewType("ToolCallId", UUID)
ClaimId = NewType("ClaimId", str)
PlanId = NewType("PlanId", str)


def uuid7() -> UUID:
    """Return a time-ordered UUIDv7 (RFC 9562). Python 3.12 has no ``uuid.uuid7``."""
    unix_ms = time.time_ns() // 1_000_000
    raw = bytearray(unix_ms.to_bytes(6, "big") + secrets.token_bytes(10))
    raw[6] = (raw[6] & 0x0F) | 0x70  # version 7
    raw[8] = (raw[8] & 0x3F) | 0x80  # RFC 4122 variant
    return UUID(bytes=bytes(raw))


def new_subject_id() -> SubjectId:
    return SubjectId(uuid7())


def new_event_id() -> EventId:
    return EventId(uuid7())


def new_memory_id() -> MemoryId:
    return MemoryId(uuid7())


def new_run_id() -> RunId:
    return RunId(uuid7())


def new_tool_call_id() -> ToolCallId:
    return ToolCallId(uuid7())


def new_claim_id() -> ClaimId:
    return ClaimId(f"clm_{uuid7().hex}")


def new_plan_id() -> PlanId:
    return PlanId(f"pln_{uuid7().hex}")


# --------------------------------------------------------------------------- time
def _to_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


UtcDatetime = Annotated[AwareDatetime, AfterValidator(_to_utc)]
"""Timezone-aware datetime, normalized to UTC. Naive datetimes are rejected."""


@runtime_checkable
class Clock(Protocol):
    """Source of the current time. Injected so tests and replays are deterministic."""

    def now(self) -> datetime:
        """Return the current time as an aware UTC datetime."""
        ...


class SystemClock:
    """Wall-clock implementation of ``Clock``."""

    def now(self) -> datetime:
        return datetime.now(UTC)


# --------------------------------------------------------------------------- JSON and text
JsonObject = dict[str, JsonValue]

TRUNCATION_RESERVE = 40  # room for the marker, so truncated output never exceeds the limit


def truncate_to(limit: int) -> Callable[[str], str]:
    """Build a validator that truncates text to at most ``limit`` characters.

    The result ends with ``...[truncated N chars]``. Applying it twice is a no-op, so audit
    records survive JSON round trips unchanged.
    """
    if limit <= TRUNCATION_RESERVE:
        msg = f"limit must exceed {TRUNCATION_RESERVE}"
        raise ValueError(msg)

    def _truncate(text: str) -> str:
        if len(text) <= limit:
            return text
        keep = limit - TRUNCATION_RESERVE
        return f"{text[:keep]}...[truncated {len(text) - keep} chars]"

    return _truncate


# --------------------------------------------------------------------------- base model
class Frozen(BaseModel):
    """Base for every value object crossing a protocol boundary: immutable, no extra keys."""

    model_config = ConfigDict(frozen=True, extra="forbid")
