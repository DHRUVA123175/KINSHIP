"""App B adherence-monitor worker.

Spec: .kiro/specs/app-b-post-discharge/requirements.md, section 2. It proposes scheduled
check-ins and does not directly send messages; the channel/tool gate remains downstream.
"""

from __future__ import annotations

from kinship.apps.worker_models import AdherenceResult
from kinship.apps.worker_support import WorkerBase
from kinship.skeleton.contracts import SubjectState, WorkerContext, WorkerResult


class AdherenceMonitorWorker(WorkerBase):
    """Create the post-discharge cadence and report unknown adherence without guessing."""

    _worker_name = "adherence_monitor"
    _app_id = "b_post_discharge"
    _description = "Schedule cited check-ins and summarize available adherence evidence."
    _required_tools = ("vec_recall",)

    async def run(self, ctx: WorkerContext, state: SubjectState) -> WorkerResult:
        self._begin(ctx)
        event_citation = self._event_citation(state, ctx)
        _, recall_citation = await self._call_tool(
            "vec_recall", {"subject_id": str(ctx.subject_id), "query": "dose adherence"}, ctx
        )
        cadence = self.kb.load_checkin_cadence(self._app_id)
        dose_events = [
            event for event in state.recent_events if event.event_type == "dose_reported"
        ]
        reported = sum(1 for event in dose_events if event.payload.get("taken") is True)
        expected = len(dose_events)
        trend = "unknown" if expected == 0 else "stable" if reported == expected else "declining"
        flags = tuple(
            f"missed_dose:{event.event_id}"
            for event in dose_events
            if event.payload.get("taken") is False
        )
        output = AdherenceResult(
            scheduled_checkins=tuple(entry.day for entry in cadence),
            adherence_trend=trend,
            flags=flags,
            citations=(event_citation, recall_citation),
        )
        return self._envelope(
            ctx,
            "The adherence worker prepared the cited post-discharge check-in cadence.",
            output.citations,
            output.model_dump(mode="json"),
        )
