"""Shared Phase 3 worker helpers and mock tool registry.

Real external tools are deferred to Phase 5. Workers still call the ``ToolRegistry`` protocol;
this module supplies deterministic, auditable mock tools for local execution and unit tests.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable, Sequence
from typing import cast

from pydantic import JsonValue

from kinship.log import get_logger
from kinship.skeleton.contracts import (
    AuditTrail,
    Citation,
    Claim,
    ClaimKind,
    EscalationSignal,
    SideEffect,
    SubjectState,
    Tool,
    ToolSpec,
    WorkerContext,
    WorkerResult,
    WorkerStatus,
)
from kinship.skeleton.knowledge.loader import KBLoader
from kinship.skeleton.testing import InMemoryToolRegistry
from kinship.skeleton.types import JsonObject

log = get_logger(__name__)

MOCK_TOOL_NAMES = (
    "rxnorm_lookup",
    "medlineplus_search",
    "vec_recall",
    "medicare_eligibility",
    "twilio_send",
    "ussd_session",
    "ocr_document",
    "who_clinical_guidelines",
)


def _mock_tool_handler(name: str) -> Callable[[JsonObject], Awaitable[JsonObject]]:
    async def handler(arguments: JsonObject) -> JsonObject:  # noqa: PLR0911
        query = str(arguments.get("query", arguments.get("term", "")))
        if name == "rxnorm_lookup":
            ingredient = query.casefold().strip() or "unknown ingredient"
            return {
                "rxcui": f"MOCK-{sum(ingredient.encode()) % 10000:04d}",
                "ingredients": [ingredient],
                "dose_form": "unknown",
                "strength": "unknown",
            }
        if name == "medlineplus_search":
            return {
                "topic_uri": "kb://a_family_caregiver/education/phase3@1#topic",
                "snippet": "Reviewed education retrieval placeholder.",
                "url": "https://medlineplus.gov/",
            }
        if name == "who_clinical_guidelines":
            return {
                "guideline_id": "WHO-MOCK-PHASE3",
                "condition": query or "post-discharge follow-up",
                "danger_signs": ["difficulty breathing", "unconscious"],
                "url": "https://www.who.int/publications/i/item/9789241548144",
            }
        if name == "medicare_eligibility":
            return {
                "program": str(arguments.get("program", "unknown")),
                "eligible": False,
                "rationale": "Insufficient facts in the Phase 3 mock.",
                "statute_citation": "42 U.S.C. §1395c",
            }
        if name == "twilio_send":
            return {"message_sid": "MOCK-SM-PHASE3", "status": "queued"}
        if name == "ussd_session":
            return {"session_id": "MOCK-USSD-PHASE3", "next_menu": "1. Continue", "state": {}}
        if name == "ocr_document":
            text = str(arguments.get("pasted_text", ""))
            boxes = cast(
                "list[JsonValue]", [{"text": word, "confidence": 0.85} for word in text.split()]
            )
            return {"text": text, "bounding_boxes": boxes, "confidence": 0.85}
        return {"memories": [], "scores": []}

    return handler


def make_mock_tool_registry() -> InMemoryToolRegistry:
    """Create deterministic mocks with production side-effect metadata and explicit approvals."""
    tools = [
        Tool(
            spec=ToolSpec(
                name=name,
                description=f"Phase 3 deterministic mock for {name}.",
                input_schema={"type": "object"},
                output_schema={"type": "object"},
                side_effect=(
                    SideEffect.EXTERNAL_SEND
                    if name == "twilio_send"
                    else SideEffect.WRITE
                    if name == "ussd_session"
                    else SideEffect.READ
                ),
                timeout_seconds=2.0,
                apps=("a_family_caregiver", "b_post_discharge"),
            ),
            handler=_mock_tool_handler(name),
        )
        for name in MOCK_TOOL_NAMES
    ]
    return InMemoryToolRegistry(
        tools,
        approved_hitl={f"phase3-mock:{name}" for name in MOCK_TOOL_NAMES},
    )


def _arguments_digest(arguments: JsonObject) -> str:
    canonical = json.dumps(arguments, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


class WorkerBase:
    """Common Worker implementation: scoped tool calls, citations, audit, and envelopes."""

    _worker_name: str
    _app_id: str
    _description: str
    _required_tools: tuple[str, ...]

    def __init__(self, *, kb: KBLoader | None = None) -> None:
        self.kb = kb or KBLoader()

    @property
    def name(self) -> str:
        return self._worker_name

    @property
    def app_id(self) -> str:
        return self._app_id

    @property
    def version(self) -> str:
        return "0.3.0"

    @property
    def description(self) -> str:
        return self._description

    @property
    def required_tools(self) -> Sequence[str]:
        return self._required_tools

    def _event_citation(self, state: SubjectState, ctx: WorkerContext) -> Citation:
        if not state.recent_events:
            raise ValueError(f"{self.name} requires a cited event")
        return Citation.to_event(state.recent_events[-1].event_id, at=ctx.clock.now())

    async def _call_tool(
        self,
        name: str,
        arguments: JsonObject,
        ctx: WorkerContext,
    ) -> tuple[JsonObject, Citation]:
        record = await ctx.tools.call(
            name,
            arguments,
            run_id=ctx.run_id,
            subject_id=ctx.subject_id,
            # Keyed by the arguments too: two different calls to one tool in an attempt must not
            # replay each other's record (found by .kiro/pbt/med-safety-properties.py, M1).
            idempotency_key=(
                f"{ctx.run_id}:{ctx.step.step_id}:{ctx.attempt}:{name}:{_arguments_digest(arguments)}"
            ),
            hitl_request_id=f"phase3-mock:{name}",
        )
        if record.output is None or not isinstance(record.output, dict):
            raise RuntimeError(f"mock tool {name} returned no object output")
        return cast("JsonObject", record.output), Citation.to_tool_call(
            record.tool_call_id, at=ctx.clock.now()
        )

    def _event_text(self, state: SubjectState) -> str:
        if not state.recent_events:
            return ""
        payload = state.recent_events[-1].payload
        text = payload.get("text")
        return text if isinstance(text, str) else ""

    def _envelope(
        self,
        ctx: WorkerContext,
        claim_text: str,
        citations: Sequence[Citation],
        output: object,
        escalation_signals: Sequence[EscalationSignal] = (),
    ) -> WorkerResult:
        citation_tuple = tuple(citations)
        claim = Claim(
            kind=ClaimKind.OBSERVATION,
            text=claim_text,
            citations=citation_tuple,
            confidence=1.0,
        )
        result = WorkerResult(
            worker=self.name,
            step_id=ctx.step.step_id,
            attempt=ctx.attempt,
            status=WorkerStatus.OK,
            claims=(claim,),
            output=cast("JsonObject", output),
            escalation_signals=tuple(escalation_signals),
            tokens_used=0,
            audit=AuditTrail.instant(ctx.clock.now(), node=self.name, run_id=ctx.run_id),
        )
        log.info(
            "worker_exited",
            worker=self.name,
            run_id=str(ctx.run_id),
            subject_id=str(ctx.subject_id),
            attempt=ctx.attempt,
            citation_count=len(citation_tuple),
        )
        return result

    def _begin(self, ctx: WorkerContext) -> None:
        log.info(
            "worker_entered",
            worker=self.name,
            run_id=str(ctx.run_id),
            subject_id=str(ctx.subject_id),
            attempt=ctx.attempt,
        )
