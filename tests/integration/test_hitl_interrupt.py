"""Phase 2 HITL acceptance: interrupt, checkpoint, and resume."""

from __future__ import annotations

from pathlib import Path
from typing import cast

from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from kinship.apps.a_family_caregiver.workers._stub import StubWorker
from kinship.skeleton.contracts import EventSource, EventSourceKind, UserTurn
from kinship.skeleton.graph import build_graph, thread_config
from kinship.skeleton.memory.backend import KinshipMemory
from kinship.skeleton.nodes.common import GraphConfig
from kinship.skeleton.testing import FixedClock, InMemoryToolRegistry, QueueChannel
from tests.support import T0, audit, make_subject


async def test_hitl_gate_interrupts_and_resumes(memory: KinshipMemory, tmp_path: Path) -> None:
    subject = make_subject()
    await memory.create_subject(
        subject,
        source=EventSource(kind=EventSourceKind.SYSTEM, name="hitl_test"),
        audit=audit(),
    )
    inbound = UserTurn(
        app_id="a_family_caregiver",
        subject_id=subject.subject_id,
        received_at=T0,
        idempotency_key=f"hitl:{subject.subject_id}",
        actor=EventSource(kind=EventSourceKind.USER, name="synthetic_hitl_user"),
        channel="web",
        text="Approve this synthetic response.",
    )
    async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "checkpoints.sqlite")) as saver:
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
                require_hitl=True,
            )
        )
        config = cast("RunnableConfig", thread_config(subject.subject_id))
        paused = await graph.ainvoke({"inbound": inbound}, config=config)
        assert paused.get("__interrupt__")

        resumed = await graph.ainvoke(
            Command(resume={"option": "approve", "decided_by": "synthetic_human"}),
            config=config,
        )

    assert resumed["hitl_approved"] is True
    assert resumed["deliveries"]
    assert resumed["hitl_decisions"][0].decided_by == "synthetic_human"
