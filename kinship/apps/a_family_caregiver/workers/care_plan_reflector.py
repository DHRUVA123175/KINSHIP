"""App A care-plan reflection worker, separate from the Phase 4 drift node.

Spec: .kiro/specs/app-a-family-caregiver/requirements.md, section 2; reflector worker scope.
"""

from __future__ import annotations

from kinship.apps.worker_models import ReflectionResult
from kinship.apps.worker_support import WorkerBase
from kinship.skeleton.contracts import SubjectState, WorkerContext, WorkerResult

REFLECTION_WINDOW_DAYS = 7


class CarePlanReflectorWorker(WorkerBase):
    """Summarize cited changes without claiming statistical drift before Phase 4."""

    _worker_name = "care_plan_reflector"
    _app_id = "a_family_caregiver"
    _description = "Prepare a weekly brief from cited recent events and recall."
    _required_tools = ("vec_recall", "medlineplus_search")

    async def run(self, ctx: WorkerContext, state: SubjectState) -> WorkerResult:
        self._begin(ctx)
        event_citation = self._event_citation(state, ctx)
        _, recall_citation = await self._call_tool(
            "vec_recall", {"subject_id": str(ctx.subject_id), "query": "weekly care changes"}, ctx
        )
        _, education_citation = await self._call_tool(
            "medlineplus_search", {"term": "care plan review"}, ctx
        )
        recent = tuple(
            event
            for event in state.recent_events
            if (ctx.clock.now() - event.timestamp).days <= REFLECTION_WINDOW_DAYS
        )
        watch_items = tuple(f"Review open flag {flag.code}." for flag in state.derived.open_flags)
        if not watch_items:
            watch_items = (f"Review {len(recent)} recent cited events.",)
        questions = tuple(
            "What changed before the upcoming appointment?"
            for event in recent
            if event.event_type == "appointment_scheduled"
        ) or ("Which recent change needs discussion at the next visit?",)
        output = ReflectionResult(
            drift_summary=(
                "Phase 4 owns statistical drift computation; no drift claim is made here."
            ),
            watch_items=watch_items,
            visit_prep_questions=questions,
            citations=(event_citation, recall_citation, education_citation),
        )
        return self._envelope(
            ctx,
            "The care-plan reflection worker prepared a cited weekly brief.",
            output.citations,
            output.model_dump(mode="json"),
        )
