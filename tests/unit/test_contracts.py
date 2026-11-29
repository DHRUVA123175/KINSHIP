"""The six protocols are runtime-checkable and implemented; schemas round-trip and validate.

Spec: .kiro/specs/skeleton-contract/requirements.md.
"""

from __future__ import annotations

import inspect
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import BaseModel, ValidationError

from kinship.skeleton.contracts import (
    INBOUND_EVENT_ADAPTER,
    AuditTrail,
    Channel,
    ChannelEvent,
    Citation,
    Claim,
    ClaimKind,
    Defect,
    DerivedState,
    EpisodicMemory,
    EscalationAction,
    EscalationDecision,
    EscalationLevel,
    EscalationPolicy,
    EscalationSignal,
    EscalationTarget,
    EventSource,
    EventSourceKind,
    Flag,
    Incident,
    MCPServer,
    MemoryBackend,
    OpenFlag,
    Plan,
    PlanStep,
    Recipient,
    ScheduledWake,
    Severity,
    SideEffect,
    StateMutation,
    Subject,
    SubjectState,
    Token,
    TokenKind,
    Tool,
    ToolCallRecord,
    ToolCallStatus,
    ToolRegistry,
    ToolSpec,
    UserTurn,
    Verdict,
    Verification,
    Verifier,
    Worker,
    WorkerContext,
    WorkerResult,
    WorkerStatus,
)
from kinship.skeleton.errors import HitlApprovalMissingError, ToolNotPermittedError
from kinship.skeleton.memory.backend import KinshipMemory
from kinship.skeleton.memory.working_memory import (
    WorkingMemory,
    merge_citations,
    merge_worker_results,
)
from kinship.skeleton.testing import (
    InMemoryToolRegistry,
    MaxLevelEscalationPolicy,
    QueueChannel,
    ScriptedVerifier,
    ScriptedWorker,
)
from kinship.skeleton.types import (
    JsonObject,
    new_event_id,
    new_plan_id,
    new_run_id,
    new_subject_id,
    new_tool_call_id,
)
from tests.support import SYSTEM, T0, audit, make_event, make_mutation, make_subject, rich_audit

APP = "a_family_caregiver"
PROTOCOLS = (Worker, Verifier, Channel, ToolRegistry, MemoryBackend, EscalationPolicy)
SID = new_subject_id()


def cite() -> Citation:
    return Citation.to_event(new_event_id(), at=T0)


def claim(text: str = "Synthetic observation.") -> Claim:
    return Claim(kind=ClaimKind.OBSERVATION, text=text, citations=(cite(),), confidence=0.9)


def worker_result(attempt: int = 1, status: WorkerStatus = WorkerStatus.OK) -> WorkerResult:
    return WorkerResult(
        worker="med_safety",
        step_id="s1",
        attempt=attempt,
        status=status,
        claims=(claim(),),
        tokens_used=10,
        audit=audit(),
    )


def signal(rule: EscalationLevel | None, assessed: EscalationLevel) -> EscalationSignal:
    return EscalationSignal(
        code="SYN_FLAG_ABC",
        observed_at=T0,
        evidence=(cite(),),
        rule_level=rule,
        assessed_level=assessed,
        raised_by="worker:symptom_triage",
    )


def subject_state() -> SubjectState:
    subject = make_subject(subject_id=SID)
    return SubjectState(
        subject=subject,
        derived=DerivedState(
            subject_id=SID,
            app_id=APP,
            profile={},
            baseline={},
            current_plan={},
            open_flags=(),
            last_reflected_at=None,
            version=0,
            computed_through=new_event_id(),
        ),
        recent_events=(),
    )


TARGET = EscalationTarget(role="care_team", contact_ref="contact_synthetic_1", channel="web")
POLICY = MaxLevelEscalationPolicy(
    app_id=APP,
    target=TARGET,
    safety_messages={EscalationLevel.EMERGENCY: "Call the local emergency number now."},
)


async def echo(args: JsonObject) -> JsonObject:
    return {"echo": args.get("q")}


ECHO = Tool(
    spec=ToolSpec(
        name="echo",
        description="Echo the query.",
        input_schema={"type": "object", "required": ["q"]},
        output_schema={"type": "object"},
        side_effect=SideEffect.READ,
        timeout_seconds=1.0,
        apps=(APP,),
    ),
    handler=echo,
)
SEND = Tool(
    spec=ECHO.spec.model_copy(update={"name": "send", "side_effect": SideEffect.EXTERNAL_SEND}),
    handler=echo,
)


# =========================================================================== protocols
def test_all_six_protocols_are_runtime_checkable_with_documented_contracts() -> None:
    for proto in PROTOCOLS:
        assert getattr(proto, "_is_runtime_protocol", False), proto.__name__
        doc = inspect.getdoc(proto) or ""
        for section in ("Responsibility", "Lifecycle", "Invariants"):
            assert section in doc, f"{proto.__name__} docstring lacks {section}"
        assert not isinstance(object(), proto)


def test_each_protocol_has_a_concrete_implementation(tmp_path: Path) -> None:
    from kinship.skeleton.memory.database import Database  # noqa: PLC0415
    from kinship.skeleton.memory.derived_state import DerivedStateStore  # noqa: PLC0415
    from kinship.skeleton.memory.episodic import ChromaVectorStore, EpisodicStore  # noqa: PLC0415
    from kinship.skeleton.memory.event_log import EventLog  # noqa: PLC0415
    from kinship.skeleton.testing import FixedClock  # noqa: PLC0415
    from tests.support import HashingEmbedder  # noqa: PLC0415

    db = Database(f"sqlite+aiosqlite:///{tmp_path / 'x.sqlite'}")
    clock = FixedClock()
    events = EventLog(db, clock)
    memory = KinshipMemory(
        db=db,
        events=events,
        derived=DerivedStateStore(db, events, clock),
        episodic=EpisodicStore(HashingEmbedder(), ChromaVectorStore(tmp_path / "c", "x_test")),
    )
    worker = ScriptedWorker(name="w", app_id=APP, respond=lambda _c, _s: worker_result())
    verifier = ScriptedVerifier(
        name="v",
        target_worker="w",
        judge=lambda r, _s: Verification(
            verifier="v",
            target_worker=r.worker,
            step_id=r.step_id,
            attempt=r.attempt,
            verdict=Verdict.PASS,
            checked_at=T0,
        ),
    )
    impls: list[tuple[type[Any], object]] = [
        (Worker, worker),
        (Verifier, verifier),
        (Channel, QueueChannel()),
        (ToolRegistry, InMemoryToolRegistry([ECHO])),
        (MemoryBackend, memory),
        (EscalationPolicy, POLICY),
    ]
    for proto, impl in impls:
        assert isinstance(impl, proto), proto.__name__


# =========================================================================== round trips
def _samples() -> list[BaseModel]:
    run_id = new_run_id()
    step = PlanStep(step_id="s1", worker="med_safety", goal="Check the new medication.")
    samples: list[BaseModel] = [
        cite(),
        Citation.to_document("kb://a_family_caregiver/red_flags@2026.1#syn", at=T0, quote="x"),
        claim(),
        rich_audit(),
        make_event(SID, trail=rich_audit()),
        make_subject(),
        subject_state(),
        make_mutation(
            3,
            OpenFlag(
                flag=Flag(
                    flag_id="f1",
                    code="SYN",
                    level=EscalationLevel.URGENT,
                    opened_at=T0,
                    evidence=(cite(),),
                )
            ),
        ),
        EpisodicMemory(
            subject_id=SID,
            source_event_id=new_event_id(),
            event_type="symptom_reported",
            text="synthetic",
            occurred_at=T0,
            score=0.5,
        ),
        Plan(
            run_id=run_id,
            subject_id=SID,
            steps=(
                step,
                PlanStep(
                    step_id="s2", worker="family_comms", goal="Draft update.", depends_on=("s1",)
                ),
            ),
            rationale="Synthetic plan.",
            created_at=T0,
        ),
        worker_result(),
        Verification(
            verifier="med_safety_verifier",
            target_worker="med_safety",
            step_id="s1",
            attempt=1,
            verdict=Verdict.FAIL,
            defects=(Defect(code="CLAIM_UNCITED", severity=Severity.BLOCKING, message="x"),),
            checked_at=T0,
        ),
        Token(kind=TokenKind.CITATION, text="K7F2", citation=cite()),
        Incident(
            subject_id=SID,
            signals=(signal(EscalationLevel.URGENT, EscalationLevel.NONE),),
            opened_at=T0,
        ),
        POLICY.decide(
            Incident(
                subject_id=SID, signals=(signal(None, EscalationLevel.EMERGENCY),), opened_at=T0
            ),
            subject_state(),
        ),
        ECHO.spec,
        MCPServer(name="kinship-tools", version="0.1.0", transport="stdio", tools=(ECHO.spec,)),
        ToolCallRecord(
            tool_call_id=new_tool_call_id(),
            tool="echo",
            run_id=run_id,
            subject_id=SID,
            idempotency_key="k",
            input={"q": 1},
            output={"echo": 1},
            status=ToolCallStatus.OK,
            started_at=T0,
            finished_at=T0,
        ),
        Recipient(subject_id=SID, contact_ref="contact_synthetic_1", locale="sw-KE"),
    ]
    return samples


@pytest.mark.parametrize("model", _samples(), ids=lambda m: type(m).__name__)
def test_schema_round_trips_through_json(model: BaseModel) -> None:
    assert type(model).model_validate_json(model.model_dump_json()) == model


@pytest.mark.parametrize(
    "event",
    [
        UserTurn(
            app_id=APP,
            subject_id=SID,
            received_at=T0,
            idempotency_key="t1",
            actor=SYSTEM,
            channel="web",
            text="She seems more tired.",
        ),
        ScheduledWake(
            app_id=APP,
            subject_id=SID,
            received_at=T0,
            idempotency_key="w1",
            actor=EventSource(kind=EventSourceKind.HOOK, name="weekly-reflection"),
            hook="weekly-reflection",
            wake_kind="weekly_reflection",
        ),
        ChannelEvent(
            app_id="b_post_discharge",
            subject_id=SID,
            received_at=T0,
            idempotency_key="sms1",
            actor=SYSTEM,
            channel="sms",
            provider="twilio",
            provider_message_id="SM1",
            text="3",
        ),
    ],
    ids=lambda e: e.event_type,
)
def test_inbound_events_round_trip_through_the_discriminated_union(
    event: UserTurn | ScheduledWake | ChannelEvent,
) -> None:
    parsed = INBOUND_EVENT_ADAPTER.validate_json(INBOUND_EVENT_ADAPTER.dump_json(event))
    assert parsed == event
    assert type(parsed) is type(event)


def test_tool_handler_is_not_serialized() -> None:
    assert "handler" not in ECHO.model_dump()
    assert MCPServer(
        name="k", version="1", transport="stdio", tools=(ECHO.spec,)
    ).tools_list_result()["tools"] == [ECHO.spec.to_mcp()]


# =========================================================================== validation rules
def test_claim_without_citation_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Claim(kind=ClaimKind.SOURCED_FACT, text="Uncited fact.", citations=(), confidence=1.0)


@pytest.mark.parametrize(
    ("source", "ref"),
    [("document", "https://example.invalid/doc"), ("event", "not-a-uuid"), ("tool_call", "x")],
)
def test_malformed_citation_refs_are_rejected(source: str, ref: str) -> None:
    with pytest.raises(ValidationError):
        Citation.model_validate({"source": source, "ref": ref, "retrieved_at": T0})


def test_naive_datetimes_are_rejected() -> None:
    with pytest.raises(ValidationError):
        Citation.model_validate(
            {"source": "event", "ref": str(new_event_id()), "retrieved_at": "2026-01-05T09:00:00"}
        )


def test_plan_rejects_cycles_and_unknown_dependencies() -> None:
    def plan(*steps: PlanStep) -> Plan:
        return Plan(run_id=new_run_id(), subject_id=SID, steps=steps, rationale="r", created_at=T0)

    a = PlanStep(step_id="a", worker="w", goal="g", depends_on=("b",))
    b = PlanStep(step_id="b", worker="w", goal="g", depends_on=("a",))
    with pytest.raises(ValidationError, match="cycle"):
        plan(a, b)
    with pytest.raises(ValidationError, match="invalid dependencies"):
        plan(PlanStep(step_id="a", worker="w", goal="g", depends_on=("zzz",)))
    ok = plan(
        PlanStep(step_id="a", worker="w", goal="g"),
        PlanStep(step_id="b", worker="w", goal="g"),
        PlanStep(step_id="c", worker="w", goal="g", depends_on=("a", "b")),
    )
    assert [[s.step_id for s in wave] for wave in ok.waves()] == [["a", "b"], ["c"]]
    assert [s.step_id for s in ok.ready_steps({"a"})] == ["b"]


def test_escalation_decision_invariants() -> None:
    base: dict[str, Any] = {
        "incident_id": new_event_id(),
        "rationale": (claim(),),
        "policy_version": "t",
        "decided_at": T0,
    }
    with pytest.raises(ValidationError, match="user_safety_message"):
        EscalationDecision(
            **base,
            action=EscalationAction.ESCALATE_EMERGENCY,
            level=EscalationLevel.EMERGENCY,
            targets=(TARGET,),
            requires_hitl=True,
        )
    with pytest.raises(ValidationError, match="not allowed"):
        EscalationDecision(
            **base,
            action=EscalationAction.WATCH_AND_WAIT,
            level=EscalationLevel.URGENT,
            requires_hitl=False,
        )
    with pytest.raises(ValidationError, match="require HITL"):
        EscalationDecision(
            **base,
            action=EscalationAction.ESCALATE_HUMAN,
            level=EscalationLevel.URGENT,
            targets=(TARGET,),
            requires_hitl=False,
        )
    with pytest.raises(ValidationError, match="must not contact"):
        EscalationDecision(
            **base,
            action=EscalationAction.INFORM_USER,
            level=EscalationLevel.ROUTINE,
            targets=(TARGET,),
            requires_hitl=True,
        )


def test_verification_and_result_invariants() -> None:
    blocking = Defect(code="CLAIM_UNCITED", severity=Severity.BLOCKING, message="x")
    with pytest.raises(ValidationError, match="PASS"):
        Verification(
            verifier="v",
            target_worker="w",
            step_id="s",
            attempt=1,
            verdict=Verdict.PASS,
            defects=(blocking,),
            checked_at=T0,
        )
    with pytest.raises(ValidationError, match="FAIL"):
        Verification(
            verifier="v",
            target_worker="w",
            step_id="s",
            attempt=1,
            verdict=Verdict.FAIL,
            checked_at=T0,
        )
    with pytest.raises(ValidationError, match="NEEDS_ESCALATION"):
        worker_result(status=WorkerStatus.NEEDS_ESCALATION)


def test_subject_state_rejects_mixed_subjects() -> None:
    state = subject_state()
    other = make_event(new_subject_id())
    stored_like = {
        **other.model_dump(),
        "seq": 1,
        "recorded_at": T0,
        "prev_hash": "0" * 64,
        "hash": "0" * 64,
    }
    with pytest.raises(ValidationError, match="more than one subject"):
        SubjectState.model_validate({**state.model_dump(), "recent_events": [stored_like]})


def test_audit_trail_truncation_is_idempotent() -> None:
    trail = rich_audit()
    assert AuditTrail.model_validate_json(trail.model_dump_json()) == trail
    with pytest.raises(ValidationError):
        AuditTrail(started_at=T0 + timedelta(seconds=1), finished_at=T0)


def test_state_mutation_requires_changes() -> None:
    with pytest.raises(ValidationError):
        StateMutation(
            expected_version=0, changes=(), reason="r", timestamp=T0, source=SYSTEM, audit=audit()
        )


# =========================================================================== reference policy
LEVELS = st.sampled_from(list(EscalationLevel))
SIGNALS = st.builds(signal, st.none() | LEVELS, LEVELS)


@given(st.lists(SIGNALS, min_size=1, max_size=6), SIGNALS)
def test_reference_policy_is_monotonic_and_respects_floors(
    signals: list[EscalationSignal], extra: EscalationSignal
) -> None:
    state = subject_state()
    before = POLICY.decide(Incident(subject_id=SID, signals=tuple(signals), opened_at=T0), state)
    after = POLICY.decide(Incident(subject_id=SID, signals=(*signals, extra), opened_at=T0), state)
    assert after.level.rank >= before.level.rank
    assert all(before.level.rank >= s.floor.rank for s in signals)
    if after.level is EscalationLevel.EMERGENCY:
        assert after.user_safety_message is not None


# =========================================================================== working memory
def test_worker_results_reducer_keeps_highest_attempt() -> None:
    first, second = worker_result(1), worker_result(2)
    merged = merge_worker_results({"s1": second}, {"s1": first})
    assert merged["s1"] is second
    assert merge_worker_results({"s1": first}, {"s1": second})["s1"] is second
    with pytest.raises(ValueError, match="conflicting"):
        merge_worker_results({"s1": first}, {"s1": worker_result(1)})


def test_citation_reducer_deduplicates() -> None:
    c = cite()
    assert merge_citations([c], [c, c]) == [c]


def test_working_memory_schema_fields() -> None:
    assert set(WorkingMemory.__annotations__) >= {
        "subject_id",
        "current_event",
        "plan",
        "worker_results",
        "verifications",
        "aggregated_output",
        "citations",
        "hitl_decisions",
        "audit_spans",
    }
    assert WorkingMemory.__required_keys__ == frozenset({"run_id", "subject_id", "current_event"})


# =========================================================================== reference impls
async def test_reference_registry_scopes_records_and_gates_external_sends() -> None:
    registry = InMemoryToolRegistry([ECHO, SEND])
    scoped = registry.scoped(["echo"])
    run_id = new_run_id()

    first = await scoped.call("echo", {"q": 1}, run_id=run_id, subject_id=SID, idempotency_key="k")
    again = await scoped.call("echo", {"q": 2}, run_id=run_id, subject_id=SID, idempotency_key="k")
    bad = await scoped.call("echo", {}, run_id=run_id, subject_id=SID, idempotency_key="k2")

    assert first.output == {"echo": 1}
    assert again == first
    assert bad.status == "error"
    assert await registry.get_record(first.tool_call_id) == first
    assert [t.name for t in await scoped.list_tools()] == ["echo"]
    with pytest.raises(ToolNotPermittedError):
        await scoped.get_tool("send")
    with pytest.raises(HitlApprovalMissingError):
        await registry.call("send", {"q": 1}, run_id=run_id, subject_id=SID, idempotency_key="s")
    registry.approved_hitl.add("hitl-1")
    sent = await registry.call(
        "send",
        {"q": 1},
        run_id=run_id,
        subject_id=SID,
        idempotency_key="s",
        hitl_request_id="hitl-1",
    )
    assert sent.status == "ok"
    assert (await registry.as_mcp_server()).tools == (ECHO.spec, SEND.spec)


async def test_queue_channel_send_and_receive() -> None:
    channel = QueueChannel("sms", streaming=False)

    async def tokens() -> AsyncIterator[Token]:
        yield Token(kind=TokenKind.TEXT, text="Reply 1 if you can go. ")
        yield Token(kind=TokenKind.CITATION, text="K7F2", citation=cite())
        yield Token(kind=TokenKind.END)

    recipient = Recipient(subject_id=SID, contact_ref="contact_synthetic_1", locale="sw-KE")
    receipt = await channel.send(tokens(), recipient=recipient)
    inbound = UserTurn(
        app_id=APP,
        subject_id=SID,
        received_at=T0,
        idempotency_key="u",
        actor=SYSTEM,
        channel="sms",
        text="1",
    )
    await channel.deliver(inbound)

    assert receipt.citations_rendered == 1
    assert channel.sent[0][1] == "Reply 1 if you can go. [K7F2]"
    assert await channel.receive() == inbound


def test_worker_context_holds_protocol_typed_collaborators() -> None:
    from langchain_core.language_models.fake_chat_models import FakeListChatModel  # noqa: PLC0415

    from kinship.skeleton.testing import FixedClock  # noqa: PLC0415

    ctx = WorkerContext(
        run_id=new_run_id(),
        app_id=APP,
        subject_id=SID,
        plan_id=new_plan_id(),
        step=PlanStep(step_id="s1", worker="med_safety", goal="g"),
        attempt=1,
        tools=InMemoryToolRegistry([ECHO]).scoped(["echo"]),
        llm=FakeListChatModel(responses=["ok"]),
        clock=FixedClock(),
        token_budget=1000,
        deadline=T0 + timedelta(minutes=1),
    )
    assert isinstance(ctx.tools, ToolRegistry)
    with pytest.raises(ValidationError):
        WorkerContext.model_validate({**ctx.__dict__, "tools": object()})
    _ = make_subject  # synthetic builders are shared with the memory tests
    _ = Subject
