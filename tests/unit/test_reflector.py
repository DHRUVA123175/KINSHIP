"""Phase 4 reflector statistical drift tests."""

from __future__ import annotations

from datetime import timedelta

from langchain_core.language_models.fake_chat_models import FakeListChatModel

from kinship.skeleton.contracts import EventSource, EventSourceKind
from kinship.skeleton.memory.backend import KinshipMemory
from kinship.skeleton.nodes.common import GraphConfig, KinshipState
from kinship.skeleton.nodes.reflector import ReflectorNode
from kinship.skeleton.testing import FixedClock, InMemoryToolRegistry, QueueChannel
from tests.support import T0, audit, make_event, make_subject


async def test_reflector_writes_first_class_event_and_profile(memory: KinshipMemory) -> None:
    subject = make_subject()
    await memory.create_subject(
        subject,
        source=EventSource(kind=EventSourceKind.SYSTEM, name="reflector_test"),
        audit=audit(),
    )
    for index in range(10):
        await memory.append_event(
            make_event(
                subject.subject_id,
                event_type="vital_recorded",
                at=T0 - timedelta(days=20 - index),
                payload={"metric": "weight_kg", "value": 70.0},
            )
        )
    for index in range(3):
        await memory.append_event(
            make_event(
                subject.subject_id,
                event_type="vital_recorded",
                at=T0 - timedelta(days=2 - index),
                payload={"metric": "weight_kg", "value": 80.0},
            )
        )
    state_subject = await memory.load_subject(subject.subject_id)
    state: KinshipState = {"subject_id": subject.subject_id, "subject": state_subject}
    config = GraphConfig(
        app_id="a_family_caregiver",
        memory=memory,
        workers={},
        tools=InMemoryToolRegistry([]),
        channel=QueueChannel("web"),
        llm=FakeListChatModel(responses=["signal"]),
        clock=FixedClock(T0),
    )

    result = await ReflectorNode().run(state, config)

    assert result["drift_route"] in {"surface", "escalate"}
    events = await memory.get_events(subject.subject_id)
    assert any(event.event_type == "reflection_recorded" for event in events)
    updated = await memory.get_derived_state(subject.subject_id)
    assert updated.last_reflected_at == T0
