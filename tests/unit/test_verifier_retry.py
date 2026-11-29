"""Phase 3 verifier retry-loop test with a deliberately failed first attempt."""

from __future__ import annotations

from langchain_core.language_models.fake_chat_models import FakeListChatModel

from kinship.skeleton.contracts import (
    AuditTrail,
    Citation,
    Claim,
    ClaimKind,
    Defect,
    Plan,
    PlanStep,
    Severity,
    SubjectState,
    Verdict,
    Verification,
    WorkerContext,
    WorkerResult,
    WorkerStatus,
)
from kinship.skeleton.memory.backend import KinshipMemory
from kinship.skeleton.nodes.common import GraphConfig, KinshipState
from kinship.skeleton.nodes.executor import run_worker_step
from kinship.skeleton.testing import FixedClock, InMemoryToolRegistry, QueueChannel, ScriptedWorker
from kinship.skeleton.types import new_plan_id, new_run_id
from tests.support import SYSTEM, T0, audit, make_event, make_subject


class RetryVerifier:
    """Fail once with a defect, then pass the corrected retry."""

    name = "retry_verifier"
    target_worker = "retry_worker"
    max_retries = 3

    def __init__(self) -> None:
        self.calls = 0

    async def verify(self, result: WorkerResult, state: SubjectState) -> Verification:
        del state
        self.calls += 1
        if self.calls == 1:
            return Verification(
                verifier=self.name,
                target_worker=result.worker,
                step_id=result.step_id,
                attempt=result.attempt,
                verdict=Verdict.FAIL,
                defects=(
                    Defect(
                        code="SYNTHETIC_DEFECT",
                        severity=Severity.BLOCKING,
                        message="Retry once.",
                    ),
                ),
                checked_at=T0,
            )
        return Verification(
            verifier=self.name,
            target_worker=result.worker,
            step_id=result.step_id,
            attempt=result.attempt,
            verdict=Verdict.PASS,
            checked_at=T0,
        )


async def test_executor_retries_failed_verification(memory: KinshipMemory) -> None:
    subject = make_subject()
    await memory.create_subject(subject, source=SYSTEM, audit=audit())
    event_id = await memory.append_event(make_event(subject.subject_id, payload={"text": "retry"}))
    state_subject = await memory.load_subject(subject.subject_id)
    run_id = new_run_id()

    def respond(ctx: WorkerContext, state: SubjectState) -> WorkerResult:
        citation = Citation.to_event(state.recent_events[-1].event_id, at=ctx.clock.now())
        claim = Claim(
            kind=ClaimKind.OBSERVATION,
            text="Synthetic retry result.",
            citations=(citation,),
            confidence=1.0,
        )
        return WorkerResult(
            worker="retry_worker",
            step_id="retry_worker",
            attempt=ctx.attempt,
            status=WorkerStatus.OK,
            claims=(claim,),
            tokens_used=0,
            audit=AuditTrail.instant(ctx.clock.now(), node="retry_worker", run_id=ctx.run_id),
        )

    worker = ScriptedWorker(name="retry_worker", app_id="a_family_caregiver", respond=respond)
    verifier = RetryVerifier()
    plan = Plan(
        plan_id=new_plan_id(),
        run_id=run_id,
        subject_id=subject.subject_id,
        steps=(PlanStep(step_id="retry_worker", worker="retry_worker", goal="retry"),),
        rationale="synthetic retry",
        created_at=T0,
    )
    state: KinshipState = {
        "run_id": run_id,
        "subject_id": subject.subject_id,
        "subject": state_subject,
        "plan": plan,
        "inbound_event_id": event_id,
    }
    config = GraphConfig(
        app_id="a_family_caregiver",
        memory=memory,
        workers={"retry_worker": worker},
        verifiers={"retry_worker": verifier},
        tools=InMemoryToolRegistry([]),
        channel=QueueChannel("web"),
        llm=FakeListChatModel(responses=["pass"]),
        clock=FixedClock(T0),
    )

    result, verification = await run_worker_step(plan.steps[0], state, config)

    assert result.attempt == 2
    assert verification.verdict is Verdict.PASS
    assert worker.calls == [("retry_worker", 1), ("retry_worker", 2)]
    assert verifier.calls == 2
