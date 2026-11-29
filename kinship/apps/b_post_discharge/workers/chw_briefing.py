"""App B CHW pre-visit briefing worker.

Spec: .kiro/specs/app-b-post-discharge/requirements.md, section 2; persona-chw.md. Every
briefing item points back to a subject event through the envelope citation trail.
"""

from __future__ import annotations

from kinship.apps.worker_models import BriefingResult
from kinship.apps.worker_support import WorkerBase
from kinship.skeleton.contracts import SubjectState, WorkerContext, WorkerResult


class CHWBriefingWorker(WorkerBase):
    """Prepare a short, prioritized, cited briefing for a community health worker."""

    _worker_name = "chw_briefing"
    _app_id = "b_post_discharge"
    _description = "Synthesize cited recent events into a CHW-friendly pre-visit briefing."
    _required_tools = ("vec_recall",)

    async def run(self, ctx: WorkerContext, state: SubjectState) -> WorkerResult:
        self._begin(ctx)
        event_citation = self._event_citation(state, ctx)
        _, recall_citation = await self._call_tool(
            "vec_recall", {"subject_id": str(ctx.subject_id), "query": "CHW visit briefing"}, ctx
        )
        flags = tuple(f"Open flag: {flag.code}" for flag in state.derived.open_flags)
        plan = ctx.step.inputs.get("discharge_parser")
        lesson = ctx.step.inputs.get("health_educator")
        upstream: list[str] = []
        if isinstance(plan, dict):
            medicines = plan.get("medications")
            names = ", ".join(str(m) for m in medicines) if isinstance(medicines, list) else ""
            upstream.append(
                f"New discharge note: medicines {names}." if names else "New discharge note."
            )
            signs = plan.get("danger_signs")
            if isinstance(signs, list) and signs:
                upstream.append(f"Danger signs listed on the note: {', '.join(map(str, signs))}.")
        if isinstance(lesson, dict):
            upstream.append(
                f"Teach-back on {lesson.get('topic', 'medicines')}: "
                f"{lesson.get('outcome', 'asked')}, "
                f"best score {lesson.get('comprehension_score', 0)}."
            )
        recent = tuple(
            f"Recent {event.event_type} event"
            for event in state.recent_events[-5:]
            if event.event_type != "subject_created"
        )
        concerns = (
            (
                *flags,
                *upstream,
            )
            or recent
            or ("No unresolved concern was found in the loaded event window.",)
        )
        output = BriefingResult(
            prioritized_concerns=concerns,
            suggested_questions=("What changed since the last contact?",),
            drift_summary=(
                "Phase 4 owns statistical drift computation; no drift claim is made here."
            ),
            citations=(event_citation, recall_citation),
        )
        return self._envelope(
            ctx,
            "The CHW briefing worker prepared a prioritized cited briefing.",
            output.citations,
            output.model_dump(mode="json"),
        )
