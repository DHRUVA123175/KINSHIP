"""Consecutive turns on one subject thread start from clean turn-scoped state.

Regression: the thread is the subject, so reducer fields persisted across turns. A second turn
whose stub worker cited a newer event raised "conflicting results for step" in
``merge_worker_results``, and citations and audit spans accumulated across turns.
"""

from __future__ import annotations

from pathlib import Path
from typing import cast

from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from kinship.apps.a_family_caregiver.workers._stub import StubWorker
from kinship.skeleton.contracts import EventSource, EventSourceKind, UserTurn
from kinship.skeleton.graph import build_graph, thread_config
from kinship.skeleton.memory.backend import KinshipMemory
from kinship.skeleton.nodes.common import GraphConfig
from kinship.skeleton.testing import FixedClock, InMemoryToolRegistry, QueueChannel
from kinship.skeleton.types import new_run_id
from tests.support import T0, audit, make_subject


def _turn(subject_id: object, key: str) -> UserTurn:
    return UserTurn(
        app_id="a_family_caregiver",
        subject_id=subject_id,  # type: ignore[arg-type]  # SubjectId from make_subject
        received_at=T0,
        idempotency_key=key,
        actor=EventSource(kind=EventSourceKind.USER, name="synthetic_user"),
        channel="web",
        text="Synthetic check-in.",
    )


async def test_second_turn_on_a_subject_does_not_inherit_the_first(
    memory: KinshipMemory, tmp_path: Path
) -> None:
    subject = make_subject()
    await memory.create_subject(
        subject, source=EventSource(kind=EventSourceKind.SYSTEM, name="test"), audit=audit()
    )
    async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "cp.sqlite")) as saver:
        graph = build_graph(
            GraphConfig(
                app_id="a_family_caregiver",
                memory=memory,
                workers={"stub_worker": StubWorker()},
                tools=InMemoryToolRegistry([]),
                channel=QueueChannel("web"),
                llm=FakeListChatModel(responses=["plan"]),
                clock=FixedClock(T0),
                checkpointer=saver,
            )
        )
        config = cast("RunnableConfig", thread_config(subject.subject_id))
        first_run, second_run = new_run_id(), new_run_id()
        first = await graph.ainvoke(
            {"inbound": _turn(subject.subject_id, "turn-1"), "run_id": first_run}, config=config
        )
        second = await graph.ainvoke(
            {"inbound": _turn(subject.subject_id, "turn-2"), "run_id": second_run}, config=config
        )
    assert second["run_id"] == second_run
    assert len(second["worker_results"]) == 1
    assert len(second["deliveries"]) == 1
    first_refs = {c.ref for c in first["citations"]}
    second_refs = {c.ref for c in second["citations"]}
    assert second_refs
    assert first_refs.isdisjoint(second_refs)
    assert len(second["audit_spans"]) == len(first["audit_spans"])
