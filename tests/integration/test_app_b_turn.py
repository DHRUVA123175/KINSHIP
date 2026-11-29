"""App B Phase 3 real-worker integration turn."""

from __future__ import annotations

from pathlib import Path
from typing import cast

from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from kinship.apps.b_post_discharge.config import AppConfigB
from kinship.apps.worker_support import make_mock_tool_registry
from kinship.skeleton.contracts import EventSource, EventSourceKind, UserTurn
from kinship.skeleton.graph import build_graph, thread_config
from kinship.skeleton.memory.backend import KinshipMemory
from kinship.skeleton.nodes.common import GraphConfig
from kinship.skeleton.testing import FixedClock, QueueChannel
from tests.support import T0, audit, make_subject


async def test_app_b_turn_uses_real_worker_and_verifier_roster(
    memory: KinshipMemory, tmp_path: Path
) -> None:
    app = AppConfigB()
    subject = make_subject(app_id="b_post_discharge")
    await memory.create_subject(
        subject, source=EventSource(kind=EventSourceKind.SYSTEM, name="app_b_test"), audit=audit()
    )
    inbound = UserTurn(
        app_id="b_post_discharge",
        subject_id=subject.subject_id,
        received_at=T0,
        idempotency_key=f"app-b:{subject.subject_id}",
        actor=EventSource(kind=EventSourceKind.USER, name="synthetic_user"),
        channel="web",
        text="Please review this synthetic discharge update.",
    )
    async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "checkpoints.sqlite")) as saver:
        graph = build_graph(
            GraphConfig(
                app_id="b_post_discharge",
                memory=memory,
                workers=app.worker_map,
                verifiers=app.verifier_map,
                tools=make_mock_tool_registry(),
                channel=QueueChannel("web"),
                llm=FakeListChatModel(responses=["plan"]),
                clock=FixedClock(T0),
                checkpointer=saver,
            )
        )
        result = await graph.ainvoke(
            {"inbound": inbound},
            config=cast("RunnableConfig", thread_config(subject.subject_id)),
        )
    assert result["worker_results"]
    assert result["verifications"][0].verdict.value == "pass"
    assert result["deliveries"]
