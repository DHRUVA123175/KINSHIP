"""App B danger-sign triage worker.

Spec: .kiro/specs/app-b-post-discharge/requirements.md, sections 2 and 6. It routes danger-sign
language to a human pathway and never diagnoses or changes treatment.
"""

from __future__ import annotations

from kinship.apps.worker_models import DangerSignResult
from kinship.apps.worker_support import WorkerBase
from kinship.skeleton.contracts import (
    EscalationSignal,
    SubjectState,
    WorkerContext,
    WorkerResult,
)
from kinship.skeleton.knowledge.red_flags import highest_red_flag


class DangerSignTriageWorker(WorkerBase):
    """Detect configured danger-sign terms before selecting a human follow-up pathway."""

    _worker_name = "danger_sign_triage"
    _app_id = "b_post_discharge"
    _description = "Triage an inbound reply against cited discharge danger-sign context."
    _required_tools = ("vec_recall", "who_clinical_guidelines")

    async def run(self, ctx: WorkerContext, state: SubjectState) -> WorkerResult:
        self._begin(ctx)
        text = self._event_text(state)
        event_citation = self._event_citation(state, ctx)
        _, recall_citation = await self._call_tool(
            "vec_recall", {"subject_id": str(ctx.subject_id), "query": "danger signs"}, ctx
        )
        _, guideline_citation = await self._call_tool(
            "who_clinical_guidelines", {"query": "post-discharge danger signs"}, ctx
        )
        matched = highest_red_flag(self.kb, self._app_id, text)
        urgent = matched is not None
        output = DangerSignResult(
            classification="ESCALATE_CHW" if urgent else "WATCH",
            recommended_action=(
                "Notify the assigned CHW for human review."
                if urgent
                else "Record the reply and review it at the next contact."
            ),
            urgency="same_day" if urgent else "monitor",
            citations=(event_citation, recall_citation, guideline_citation),
        )
        signals = ()
        if matched is not None:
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
            "The danger-sign worker produced a cited human-routing classification.",
            output.citations,
            output.model_dump(mode="json"),
            escalation_signals=signals,
        )
