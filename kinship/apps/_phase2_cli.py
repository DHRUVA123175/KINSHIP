"""Shared CLI runner for the Phase 2 App A and App B spine demonstrations.

The runner uses real Phase 5 tool adapters with safe provider fallbacks.
"""

from __future__ import annotations

import sys
from collections.abc import AsyncIterator, Sequence
from typing import Any, cast

from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.runnables import RunnableConfig

from kinship.config import Settings
from kinship.skeleton.checkpoint import open_checkpointer
from kinship.skeleton.contracts import (
    AuditTrail,
    EventSource,
    EventSourceKind,
    Subject,
    UserTurn,
    Verifier,
    Worker,
)
from kinship.skeleton.errors import SubjectNotFoundError
from kinship.skeleton.graph import build_graph, thread_config
from kinship.skeleton.memory.factory import make_memory_backend
from kinship.skeleton.nodes.common import GraphConfig
from kinship.skeleton.testing import QueueChannel
from kinship.skeleton.tools.factory import make_real_registry
from kinship.skeleton.types import SubjectId, SystemClock, new_subject_id


async def run_app(
    app_id: str,
    workers: Sequence[Worker],
    verifiers: Sequence[Verifier],
    user_text: str,
) -> int:
    """Run one complete synthetic turn for an app variant."""
    settings = Settings()
    clock = SystemClock()
    memory = make_memory_backend(settings, clock=clock)
    tools = make_real_registry(memory)
    tools.approve_hitl("phase3-mock:twilio_send")
    now = clock.now()
    subject_id: SubjectId = new_subject_id()
    subject = Subject(
        subject_id=subject_id,
        app_id=app_id,
        timezone="UTC",
        locale="en-US",
        created_at=now,
        profile={"synthetic": True},
    )
    try:
        try:
            await memory.get_derived_state(subject_id)
        except SubjectNotFoundError:
            await memory.create_subject(
                subject,
                source=EventSource(kind=EventSourceKind.SYSTEM, name="phase2_cli"),
                audit=AuditTrail.instant(now, node="phase2_cli"),
            )
        inbound = UserTurn(
            app_id=app_id,
            subject_id=subject_id,
            received_at=now,
            idempotency_key=f"phase2-cli:{subject_id}",
            actor=EventSource(kind=EventSourceKind.USER, name="synthetic_cli_user"),
            channel="web",
            text=user_text,
        )
        channel = QueueChannel("web")
        llm = FakeListChatModel(responses=["plan"])
        async with open_checkpointer(settings) as saver:
            graph: Any = build_graph(
                config=GraphConfig(
                    app_id=app_id,
                    memory=memory,
                    workers={worker.name: worker for worker in workers},
                    verifiers={verifier.target_worker: verifier for verifier in verifiers},
                    tools=tools,
                    channel=channel,
                    llm=llm,
                    clock=clock,
                    checkpointer=saver,
                )
            )
            response_text = ""
            sys.stdout.write(f"KINSHIP {app_id} Phase 2 turn\n")
            events = cast(
                "AsyncIterator[dict[str, object]]",
                graph.astream_events(
                    {"inbound": inbound},
                    config=cast("RunnableConfig", thread_config(subject_id)),
                    version="v2",
                ),
            )
            async for event in events:
                name = str(event.get("name", "unknown"))
                event_type = str(event.get("event", "unknown"))
                if event_type in {"on_chain_start", "on_chain_end", "on_chain_error"}:
                    sys.stdout.write(f"{event_type}: {name}\n")
                if event_type == "on_chain_end" and name == "citation_builder":
                    raw_data: object = event.get("data")
                    data = cast("dict[str, object]", raw_data) if isinstance(raw_data, dict) else {}
                    raw_output: object = data.get("output")
                    output = (
                        cast("dict[str, object]", raw_output)
                        if isinstance(raw_output, dict)
                        else {}
                    )
                    response_text = str(output.get("response_text", ""))
            sys.stdout.write(f"output: {response_text}\n")
            sys.stdout.write(f"deliveries: {len(channel.sent)}\n")
        return 0
    finally:
        await memory.close()
