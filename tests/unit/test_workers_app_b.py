"""App B Phase 3 worker roster and cited output tests."""

from __future__ import annotations

from langchain_core.language_models.fake_chat_models import FakeListChatModel

from kinship.apps.b_post_discharge.config import AppConfigB
from kinship.apps.worker_support import make_mock_tool_registry
from kinship.skeleton.contracts import PlanStep, Worker, WorkerContext, WorkerResult
from kinship.skeleton.memory.backend import KinshipMemory
from kinship.skeleton.testing import FixedClock
from kinship.skeleton.types import new_plan_id, new_run_id
from tests.support import SYSTEM, T0, audit, make_event, make_subject


async def test_all_app_b_workers_implement_worker_and_return_cited_output(
    memory: KinshipMemory,
) -> None:
    app = AppConfigB()
    subject = make_subject(app_id="b_post_discharge")
    await memory.create_subject(subject, source=SYSTEM, audit=audit())
    await memory.append_event(
        make_event(subject.subject_id, payload={"text": "Synthetic discharge update"})
    )
    state = await memory.load_subject(subject.subject_id, recall_query="discharge update")
    tools = make_mock_tool_registry()
    clock = FixedClock(T0)

    assert len(app.workers) == 5
    for worker in app.workers:
        assert isinstance(worker, Worker)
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
        assert isinstance(result, WorkerResult)
        assert result.claims
        assert all(claim.citations for claim in result.claims)
        assert result.output is not None
