"""End-to-end Phase 2 outer graph execution with a real memory backend and stub worker."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import cast

from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from kinship.apps.a_family_caregiver.workers._stub import StubWorker
from kinship.skeleton.contracts import AuditTrail, EventSource, EventSourceKind, Subject, UserTurn
from kinship.skeleton.graph import build_graph, thread_config
from kinship.skeleton.memory.backend import KinshipMemory
from kinship.skeleton.nodes.common import GraphConfig
from kinship.skeleton.testing import FixedClock, InMemoryToolRegistry, QueueChannel
from tests.support import T0, audit, make_subject


@asynccontextmanager
async def _graph_context(
    memory: KinshipMemory,
    subject: Subject,
    checkpoint: Path,
    *,
    require_hitl: bool = False,
) -> AsyncGenerator[tuple[GraphConfig, UserTurn], None]:
    await memory.create_subject(
        subject,
        source=EventSource(kind=EventSourceKind.SYSTEM, name="integration_test"),
        audit=audit(),
    )
    inbound = UserTurn(
        app_id="a_family_caregiver",
        subject_id=subject.subject_id,
        received_at=T0,
        idempotency_key=f"integration:{subject.subject_id}:{require_hitl}",
        actor=EventSource(kind=EventSourceKind.USER, name="synthetic_test_user"),
        channel="web",
        text="Please summarize this synthetic turn.",
    )
    clock = FixedClock(T0)
    async with AsyncSqliteSaver.from_conn_string(str(checkpoint)) as saver:
        yield (
            GraphConfig(
                app_id="a_family_caregiver",
                memory=memory,
                workers={"stub_worker": StubWorker()},
                tools=InMemoryToolRegistry([]),
                channel=QueueChannel("web"),
                llm=FakeListChatModel(responses=["plan"]),
                clock=clock,
                checkpointer=saver,
                require_hitl=require_hitl,
            ),
            inbound,
        )


async def test_outer_graph_executes_and_writes_audited_output(
    memory: KinshipMemory, tmp_path: Path
) -> None:
    subject = make_subject()
    async with _graph_context(memory, subject, tmp_path / "checkpoints.sqlite") as (
        config,
        inbound,
    ):
        graph = build_graph(config)
        result = await graph.ainvoke(
            {"inbound": inbound},
            config=cast("RunnableConfig", thread_config(subject.subject_id)),
        )

        assert result["response_text"]
        assert result["deliveries"]
        events = await memory.get_events(subject.subject_id)
        event_types = [event.event_type for event in events]
        assert "plan_created" in event_types
        assert "worker_result_accepted" in event_types
        assert "run_completed" in event_types
        completed = next(event for event in events if event.event_type == "run_completed")
        assert completed.audit.node == "outer_graph"
        assert completed.audit.run_id == result["run_id"]
        assert completed.payload["audit_spans"]


async def test_outer_graph_preserves_subject_thread_isolation(
    memory: KinshipMemory, tmp_path: Path
) -> None:
    first, second = make_subject(), make_subject()
    async with _graph_context(memory, first, tmp_path / "checkpoints.sqlite") as (
        config,
        inbound,
    ):
        await memory.create_subject(
            second,
            source=EventSource(kind=EventSourceKind.SYSTEM, name="integration_test"),
            audit=AuditTrail.instant(T0, node="integration_test"),
        )
        graph = build_graph(config)
        result = await graph.ainvoke(
            {"inbound": inbound},
            config=cast("RunnableConfig", thread_config(first.subject_id)),
        )
        assert result["subject_id"] == first.subject_id
        assert all(
            event.subject_id == first.subject_id
            for event in await memory.get_events(first.subject_id)
        )
        assert [event.event_type for event in await memory.get_events(second.subject_id)] == [
            "subject_created"
        ]
