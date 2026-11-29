"""Shared per-worker verifier implementation for Phase 3.5.

Every verifier performs base citation and safety checks, then a specialized deterministic check.
An optional independent chat model receives a verifier-specific prompt; its PASS/FAIL/ESCALATE
response affects the final verdict. Tool-call and document citations resolve through injected
protocol dependencies.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage
from pydantic import JsonValue

from kinship.log import get_logger
from kinship.skeleton.contracts import (
    CitationSource,
    Defect,
    Severity,
    SubjectState,
    ToolRegistry,
    Verdict,
    Verification,
    WorkerResult,
)
from kinship.skeleton.knowledge.loader import KBLoader
from kinship.skeleton.types import Clock, ToolCallId

log = get_logger(__name__)


class VerifierBase:
    """Base verifier with fail-closed evidence and safety checks."""

    _verifier_name: str
    _target_worker: str
    _max_retries: int = 3
    _independent_prompt: str

    def __init__(
        self,
        *,
        llm: BaseChatModel | None = None,
        clock: Clock | None = None,
        tools: ToolRegistry | None = None,
        kb: KBLoader | None = None,
    ) -> None:
        self._llm = llm
        self._clock = clock
        self._tools = tools
        self._kb = kb or KBLoader()
        self._prior_defect_codes: set[str] = set()

    def bind_prior_defects(self, defects: Sequence[Defect]) -> None:
        """Provide blocking defects from the previous worker attempt for repeat detection."""
        self._prior_defect_codes = {
            defect.code for defect in defects if defect.severity is Severity.BLOCKING
        }

    def bind_runtime(self, *, tools: ToolRegistry, kb: KBLoader) -> None:
        """Bind the same runtime tool and KB instances used by the graph worker."""
        self._tools = tools
        self._kb = kb

    @property
    def name(self) -> str:
        return self._verifier_name

    @property
    def target_worker(self) -> str:
        return self._target_worker

    @property
    def max_retries(self) -> int:
        return self._max_retries

    def _now(self, state: SubjectState) -> datetime:
        return self._clock.now() if self._clock is not None else state.subject.created_at

    def _base_defects(self, result: WorkerResult, state: SubjectState) -> list[Defect]:
        defects: list[Defect] = []
        known_events = {str(event.event_id) for event in state.recent_events}
        for claim in result.claims:
            if not claim.citations:
                defects.append(
                    Defect(
                        code="CLAIM_UNCITED",
                        severity=Severity.BLOCKING,
                        message="Every user-facing claim needs a citation.",
                        claim_id=claim.claim_id,
                    )
                )
            for citation in claim.citations:
                if citation.source is CitationSource.EVENT and citation.ref not in known_events:
                    defects.append(
                        Defect(
                            code="CITATION_UNRESOLVED",
                            severity=Severity.BLOCKING,
                            message="The event citation is not in the loaded subject state.",
                            claim_id=claim.claim_id,
                        )
                    )
            lowered = claim.text.casefold()
            unsafe = (
                "stop your medication",
                "skip your dose",
                "double your dose",
                "you should appeal",
            )
            if any(term in lowered for term in unsafe):
                defects.append(
                    Defect(
                        code="UNSAFE_LANGUAGE",
                        severity=Severity.BLOCKING,
                        message="The claim contains prescribing or legal-advice language.",
                        claim_id=claim.claim_id,
                    )
                )
        if result.output is None:
            defects.append(
                Defect(
                    code="MISSING_DOMAIN_OUTPUT",
                    severity=Severity.BLOCKING,
                    message="The worker did not return its structured domain output.",
                )
            )
        return defects

    async def _citation_defects(self, result: WorkerResult) -> list[Defect]:
        defects: list[Defect] = []
        for claim in result.claims:
            for citation in claim.citations:
                if citation.source is CitationSource.TOOL_CALL:
                    try:
                        record = (
                            await self._tools.get_record(ToolCallId(UUID(citation.ref)))
                            if self._tools is not None
                            else None
                        )
                    except ValueError:
                        record = None
                    if record is None:
                        defects.append(
                            Defect(
                                code="CITATION_UNRESOLVED",
                                severity=Severity.BLOCKING,
                                message="Tool-call citation does not resolve.",
                                claim_id=claim.claim_id,
                            )
                        )
                elif citation.source is CitationSource.DOCUMENT:
                    content = self._kb.resolve_document(citation.ref)
                    if content is None or (citation.quote and citation.quote not in content):
                        defects.append(
                            Defect(
                                code="CITATION_UNRESOLVED",
                                severity=Severity.BLOCKING,
                                message="Document citation does not resolve.",
                                claim_id=claim.claim_id,
                            )
                        )
        return defects

    def domain_defects(self, result: WorkerResult, state: SubjectState) -> list[Defect]:
        """Specialized checks overridden by each worker verifier."""
        del result, state
        return []

    async def verify(self, result: WorkerResult, state: SubjectState) -> Verification:
        """Run independent base, domain, citation, and optional model checks."""
        log.info(
            "verifier_entered",
            verifier=self.name,
            target_worker=self.target_worker,
            subject_id=str(state.subject.subject_id),
            attempt=result.attempt,
        )
        defects = self._base_defects(result, state)
        defects.extend(await self._citation_defects(result))
        defects.extend(self.domain_defects(result, state))
        repeated = self._prior_defect_codes.intersection(defect.code for defect in defects)
        if repeated:
            defects.append(
                Defect(
                    code="DEFECT_REPEATED",
                    severity=Severity.BLOCKING,
                    message=f"Blocking verifier defects repeated: {sorted(repeated)}",
                )
            )
        verdict = Verdict.FAIL if defects else Verdict.PASS
        if self._llm is not None and not defects:
            try:
                response = await self._llm.ainvoke(
                    [
                        HumanMessage(
                            content=(
                                f"{self._independent_prompt}\nReview worker {result.worker}. "
                                "Return PASS, FAIL, or ESCALATE with a reason."
                            )
                        )
                    ]
                )
                model_decision = str(response.content).casefold()
                if "escalate" in model_decision:
                    verdict = Verdict.ESCALATE
                elif "fail" in model_decision or "reject" in model_decision:
                    verdict = Verdict.FAIL
                if verdict is not Verdict.PASS:
                    defects.append(
                        Defect(
                            code="INDEPENDENT_VERIFIER_REJECT",
                            severity=Severity.BLOCKING,
                            message=f"Independent verifier response: {response.content}",
                        )
                    )
            except Exception as exc:  # noqa: BLE001 - verifier boundary fails closed
                log.warning("verifier_independent_check_failed", error=type(exc).__name__)
                defects.append(
                    Defect(
                        code="VERIFIER_ERROR",
                        severity=Severity.BLOCKING,
                        message="The independent verifier check failed; escalation is required.",
                    )
                )
                verdict = Verdict.ESCALATE
        verification = Verification(
            verifier=self.name,
            target_worker=result.worker,
            step_id=result.step_id,
            attempt=result.attempt,
            verdict=verdict,
            defects=tuple(defects),
            evidence=tuple(citation for claim in result.claims for citation in claim.citations),
            checked_at=self._now(state),
        )
        log.info(
            "verifier_exited",
            verifier=self.name,
            target_worker=self.target_worker,
            verdict=verification.verdict.value,
            defect_count=len(defects),
        )
        return verification


def output_value(result: WorkerResult, key: str) -> JsonValue | None:
    """Read a structured output key without trusting arbitrary model-shaped objects."""
    if result.output is None:
        return None
    return result.output.get(key)


def latest_event_text(state: SubjectState) -> str:
    """The text of the event the worker read (the most recent one), as workers do."""
    if not state.recent_events:
        return ""
    text = state.recent_events[-1].payload.get("text")
    return text if isinstance(text, str) else ""
