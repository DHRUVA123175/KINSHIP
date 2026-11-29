"""App A symptom-triage worker with deterministic red-flag pre-screening.

Spec: .kiro/specs/app-a-family-caregiver/requirements.md, section 2; escalation-policy.md.
This worker classifies the report for routing and does not diagnose or prescribe.
"""

from __future__ import annotations

from kinship.apps.worker_models import TriageResult
from kinship.apps.worker_support import WorkerBase
from kinship.skeleton.contracts import (
    EscalationLevel,
    EscalationSignal,
    SubjectState,
    WorkerContext,
    WorkerResult,
)
from kinship.skeleton.knowledge.red_flags import highest_red_flag


class SymptomTriageWorker(WorkerBase):
    """Classify a symptom report against deterministic safety terms and cited context."""

    _worker_name = "symptom_triage"
    _app_id = "a_family_caregiver"
    _description = "Compare a symptom report with cited history and route its urgency."
    _required_tools = ("medlineplus_search", "vec_recall")

    async def run(self, ctx: WorkerContext, state: SubjectState) -> WorkerResult:
        self._begin(ctx)
        text = self._event_text(state)
        matched = highest_red_flag(self.kb, self._app_id, text)
        classification = "routine"
        if matched is not None:
            classification = "red_flag" if matched.level is EscalationLevel.EMERGENCY else "urgent"
        event_citation = self._event_citation(state, ctx)
        _, education_citation = await self._call_tool(
            "medlineplus_search", {"term": text.casefold()[:200] or "symptom"}, ctx
        )
        _, recall_citation = await self._call_tool(
            "vec_recall", {"subject_id": str(ctx.subject_id), "query": text or "symptom"}, ctx
        )
        output = TriageResult(
            classification=classification,
            reasoning="The Phase 3 classifier used the event text and cited retrieval context.",
            recommended_action=(
                "Use the configured emergency pathway and human confirmation."
                if classification == "red_flag"
                else "Record the report and review it with the care team if it persists."
            ),
            citations=(event_citation, education_citation, recall_citation),
        )
        signals = ()
        if matched is not None and classification in {"red_flag", "urgent"}:
            signals = (
                EscalationSignal(
                    code=matched.code,
                    observed_at=ctx.clock.now(),
                    evidence=(event_citation,),
                    rule_level=matched.level,
                    assessed_level=matched.level,
                    raised_by=self.name,
                ),
            )
        return self._envelope(
            ctx,
            "The symptom-triage worker produced a cited routing classification.",
            output.citations,
            output.model_dump(mode="json"),
            escalation_signals=signals,
        )
