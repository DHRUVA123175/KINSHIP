"""Phase 2 App B stub worker used to prove the shared execution spine.

The result is non-clinical and synthetic. Real discharge parsing, teach-back, adherence, triage,
and CHW briefing workers land in later phases.
"""

from __future__ import annotations

from kinship.skeleton.contracts import (
    AuditTrail,
    Citation,
    Claim,
    ClaimKind,
    SubjectState,
    WorkerContext,
    WorkerResult,
    WorkerStatus,
)


class StubWorker:
    """Concrete App B Worker implementation for Phase 2 integration tests."""

    name = "stub_worker"
    app_id = "b_post_discharge"
    version = "0.1.0"
    description = "Phase 2 spine stub; returns one cited non-clinical observation."
    required_tools: tuple[str, ...] = ()

    async def run(self, ctx: WorkerContext, state: SubjectState) -> WorkerResult:
        """Return a deterministic result citing the latest subject event."""
        if not state.recent_events:
            raise ValueError("stub worker requires at least one subject event")
        citation = Citation.to_event(state.recent_events[-1].event_id, at=ctx.clock.now())
        claim = Claim(
            kind=ClaimKind.OBSERVATION,
            text="The Phase 2 continuity stub worker completed a cited turn.",
            citations=(citation,),
            confidence=1.0,
        )
        return WorkerResult(
            worker=self.name,
            step_id=ctx.step.step_id,
            attempt=ctx.attempt,
            status=WorkerStatus.OK,
            claims=(claim,),
            tokens_used=0,
            audit=AuditTrail.instant(ctx.clock.now(), node=self.name, run_id=ctx.run_id),
        )
