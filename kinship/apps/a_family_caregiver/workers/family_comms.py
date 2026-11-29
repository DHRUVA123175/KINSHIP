"""App A family-communications drafting worker.

Spec: .kiro/specs/app-a-family-caregiver/requirements.md, sections 2 and 3. This worker drafts
messages only; it never sends them and never introduces clinical advice.
"""

from __future__ import annotations

from kinship.apps.worker_models import CommsResult
from kinship.apps.worker_support import WorkerBase
from kinship.skeleton.contracts import SubjectState, WorkerContext, WorkerResult
from kinship.skeleton.nodes.common import REQUIRES_HITL


class FamilyCommsWorker(WorkerBase):
    """Draft a neutral, empathetic family update for human approval."""

    _worker_name = "family_comms"
    _app_id = "a_family_caregiver"
    _description = "Draft a cited family update without sending or adding new facts."
    _required_tools: tuple[str, ...] = ()

    async def run(self, ctx: WorkerContext, state: SubjectState) -> WorkerResult:
        self._begin(ctx)
        event_citation = self._event_citation(state, ctx)
        source_event = next(
            (
                event
                for event in reversed(state.recent_events)
                if event.event_type == "worker_result_accepted"
            ),
            None,
        )
        summary = "A cited care update is ready for your review."
        if source_event is not None:
            summary = "A cited worker update is ready for your review."
        raw_contacts = state.subject.profile.get("family_contacts", ["designated_family_contact"])
        recipients = (
            tuple(str(item) for item in raw_contacts)
            if isinstance(raw_contacts, list)
            else ("designated_family_contact",)
        )
        output = CommsResult(
            drafted_messages=(summary,),
            recipients=recipients,
            suggested_channel="web",
            citations=(event_citation,),
        )
        result_output = output.model_dump(mode="json")
        # Messages to third parties are drafts until the caregiver approves them
        # (safety-rules.md, rule 8): the HITL gate pauses the turn before delivery.
        result_output[REQUIRES_HITL] = True
        return self._envelope(
            ctx,
            "The family-communications worker prepared a draft for human approval.",
            output.citations,
            result_output,
        )
