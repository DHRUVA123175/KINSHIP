"""Phase 2 streaming acceptance: graph.astream_events(version="v2") emits node events."""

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
from tests.support import T0, audit, make_subject


async def test_astream_events_v2_emits_more_than_five_graph_events(
    memory: KinshipMemory, tmp_path: Path
) -> None:
    subject = make_subject()
    await memory.create_subject(
        subject,
        source=EventSource(kind=EventSourceKind.SYSTEM, name="streaming_test"),
        audit=audit(),
    )
    inbound = UserTurn(
        app_id="a_family_caregiver",
        subject_id=subject.subject_id,
        received_at=T0,
        idempotency_key=f"stream:{subject.subject_id}",
        actor=EventSource(kind=EventSourceKind.USER, name="synthetic_stream_user"),
        channel="web",
        text="Stream this synthetic turn.",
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
            )
        )
        events = [
            event
            async for event in graph.astream_events(
                {"inbound": inbound},
                config=cast("RunnableConfig", thread_config(subject.subject_id)),
                version="v2",
            )
        ]

    assert len(events) > 5
    names = {str(event.get("name")) for event in events}
    assert {"inbound_event_router", "planner", "executor", "memory_writer"} <= names
