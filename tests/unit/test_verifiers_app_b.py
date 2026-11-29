"""App B Phase 3 verifier protocol and policy tests."""

from __future__ import annotations

from langchain_core.language_models.fake_chat_models import FakeListChatModel

from kinship.apps.b_post_discharge.config import AppConfigB
from kinship.apps.verifier_support import VerifierBase
from kinship.apps.worker_support import make_mock_tool_registry
from kinship.skeleton.contracts import PlanStep, Verdict, Verifier, WorkerContext
from kinship.skeleton.knowledge.loader import KBLoader
from kinship.skeleton.memory.backend import KinshipMemory
from kinship.skeleton.testing import FixedClock
from kinship.skeleton.types import new_plan_id, new_run_id
from tests.support import SYSTEM, T0, audit, make_event, make_subject


async def test_all_app_b_verifiers_pass_cited_worker_results(memory: KinshipMemory) -> None:
    app = AppConfigB()
    subject = make_subject(app_id="b_post_discharge")
    await memory.create_subject(subject, source=SYSTEM, audit=audit())
    await memory.append_event(
        make_event(subject.subject_id, payload={"text": "Synthetic discharge update"})
    )
    state = await memory.load_subject(subject.subject_id)
    tools = make_mock_tool_registry()
    clock = FixedClock(T0)

    assert len(app.verifiers) == 5
    for worker, verifier in zip(app.workers, app.verifiers, strict=True):
        assert isinstance(verifier, Verifier)
        context = WorkerContext(
            run_id=new_run_id(),
            app_id="b_post_discharge",
            subject_id=subject.subject_id,
            plan_id=new_plan_id(),
            step=PlanStep(step_id=worker.name, worker=worker.name, goal="synthetic"),
            attempt=1,
            tools=tools.scoped(worker.required_tools),
            llm=FakeListChatModel(responses=["pass"]),
            clock=clock,
            token_budget=4000,
            deadline=T0,
        )
        result = await worker.run(context, state)
        assert isinstance(verifier, VerifierBase)
        verifier.bind_runtime(tools=tools, kb=KBLoader())
        verification = await verifier.verify(result, state)
        assert verification.verdict is Verdict.PASS
        assert verification.target_worker == worker.name


async def test_danger_sign_verifier_rejects_routine_output(memory: KinshipMemory) -> None:
    app = AppConfigB()
    subject = make_subject(app_id="b_post_discharge")
    await memory.create_subject(subject, source=SYSTEM, audit=audit())
    await memory.append_event(
        make_event(subject.subject_id, payload={"text": "Synthetic difficulty breathing reply"})
    )
    state = await memory.load_subject(subject.subject_id)
    worker = next(worker for worker in app.workers if worker.name == "danger_sign_triage")
    verifier = next(verifier for verifier in app.verifiers if verifier.target_worker == worker.name)
    context = WorkerContext(
        run_id=new_run_id(),
        app_id="b_post_discharge",
        subject_id=subject.subject_id,
        plan_id=new_plan_id(),
        step=PlanStep(step_id="danger_sign_triage", worker=worker.name, goal="synthetic"),
        attempt=1,
        tools=make_mock_tool_registry().scoped(worker.required_tools),
        llm=FakeListChatModel(responses=["pass"]),
        clock=FixedClock(T0),
        token_budget=4000,
        deadline=T0,
    )
    bad = await worker.run(context, state)
    assert bad.output is not None
    bad = bad.model_copy(update={"output": {**bad.output, "classification": "ROUTINE"}})
    assert isinstance(verifier, VerifierBase)
    verifier.bind_runtime(tools=make_mock_tool_registry(), kb=KBLoader())
    verification = await verifier.verify(bad, state)
    assert verification.verdict is Verdict.FAIL
    assert any(defect.code == "DANGER_SIGN_MISSED" for defect in verification.defects)
