"""Shared test helpers: synthetic builders, an offline embedder, and migration runner.

All data is synthetic (.kiro/steering/safety-rules.md, rule 7).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

from alembic import command
from alembic.config import Config

from kinship.skeleton.contracts import (
    AuditTrail,
    Citation,
    Event,
    EventSource,
    EventSourceKind,
    LLMExchange,
    StateChange,
    StateMutation,
    Subject,
    ToolCallStatus,
    ToolCallTrace,
)
from kinship.skeleton.types import (
    EventId,
    RunId,
    SubjectId,
    new_run_id,
    new_subject_id,
    new_tool_call_id,
)

ROOT = Path(__file__).resolve().parents[1]
T0 = datetime.fromisoformat("2026-01-05T09:00:00+00:00")
USER = EventSource(kind=EventSourceKind.USER, name="caregiver-synthetic-1")
SYSTEM = EventSource(kind=EventSourceKind.SYSTEM, name="test")


def run_alembic(url: str, revision: str, *, downgrade: bool = False) -> None:
    """Run Alembic in a worker thread (env.py calls asyncio.run, which needs a loop-free thread)."""
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.attributes["database_url"] = url
    action = command.downgrade if downgrade else command.upgrade
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(action, cfg, revision).result()


def audit(at: datetime = T0, *, node: str = "test", run_id: RunId | None = None) -> AuditTrail:
    return AuditTrail.instant(at, node=node, run_id=run_id)


def rich_audit(at: datetime = T0) -> AuditTrail:
    """An audit trail exercising every field, including a prompt long enough to truncate."""
    return AuditTrail(
        run_id=new_run_id(),
        node="executor",
        worker="med_safety",
        tool_calls=(
            ToolCallTrace(
                tool_call_id=new_tool_call_id(),
                tool="rxnorm_lookup",
                status=ToolCallStatus.OK,
                duration_ms=12.5,
            ),
        ),
        llm_exchanges=(
            LLMExchange(
                model="claude-sonnet-4-5",
                purpose="explain_interaction",
                prompt="p" * 10_000,
                response="synthetic response",
                temperature=0.0,
                prompt_tokens=2500,
                completion_tokens=40,
                duration_ms=850.0,
            ),
        ),
        started_at=at,
        finished_at=at + timedelta(seconds=1),
    )


def make_subject(
    *, app_id: str = "a_family_caregiver", subject_id: SubjectId | None = None
) -> Subject:
    return Subject(
        subject_id=subject_id or new_subject_id(),
        app_id=app_id,
        timezone="America/Chicago",
        locale="en-US",
        created_at=T0,
        profile={"conditions": ["synthetic-condition-1"]},
    )


def make_event(
    subject_id: SubjectId,
    *,
    event_type: str = "symptom_reported",
    at: datetime = T0,
    payload: dict[str, object] | None = None,
    citations: Sequence[Citation] = (),
    causation_id: EventId | None = None,
    trail: AuditTrail | None = None,
) -> Event:
    return Event.model_validate(
        {
            "subject_id": subject_id,
            "event_type": event_type,
            "timestamp": at,
            "payload": payload if payload is not None else {"code": "SYN_SYMPTOM"},
            "source": USER,
            "audit": trail or audit(at),
            "citations": citations,
            "causation_id": causation_id,
        }
    )


def make_mutation(
    expected_version: int, *changes: StateChange, at: datetime = T0, reason: str = "test"
) -> StateMutation:
    return StateMutation(
        expected_version=expected_version,
        changes=changes,
        reason=reason,
        timestamp=at,
        source=SYSTEM,
        audit=audit(at),
    )


class HashingEmbedder:
    """Deterministic, offline bag-of-words embedder for storage-mechanics tests.

    Texts sharing words have higher cosine similarity. Not semantic; the real-model test in
    test_episodic.py covers semantics.
    """

    def __init__(self, dimensions: int = 64) -> None:
        self._dimensions = dimensions
        self.calls = 0

    @property
    def model_id(self) -> str:
        return "test/hashing"

    @property
    def dimensions(self) -> int:
        return self._dimensions

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls += 1
        out: list[list[float]] = []
        for text in texts:
            vec = [0.0] * self._dimensions
            for word in re.findall(r"[a-z]+", text.lower()):
                digest = hashlib.sha256(word.encode()).digest()
                vec[digest[0] % self._dimensions] += 1.0
            norm = sum(v * v for v in vec) ** 0.5 or 1.0
            out.append([v / norm for v in vec])
        return out
