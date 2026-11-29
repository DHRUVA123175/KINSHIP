"""Property suite: triage and escalation invariants, bound to production code.

Spec: .kiro/specs/skeleton-contract/requirements.md (section 9),
.kiro/steering/escalation-policy.md (sections 2 and 3).

Properties:
    P1  Any red-flag symptom, on any channel, is routed to ``escalate`` by the intent classifier
        and produces an escalation decision at or above the knowledge-base level.
    P2  Routine symptoms (no red-flag synonym anywhere in the text as a word) are never escalated.
    P3  Ambiguous reports (red-flag language the worker misclassifies) are never silently
        passed: the verifier rejects them, and the executor retries the step.
    P4  Monotonic policy: adding a signal never lowers the decided level.
    P5  A model assessment can raise a level but never lower one set by a knowledge-base rule.
    P6  EMERGENCY decisions always carry an ungated user safety message.

Red-flag strategies draw synonyms from the reviewed knowledge base for both apps and vary them
the way people type: random letter case and whitespace runs, tabs, or line breaks between words,
embedded in surrounding text. Filler text uses a synthetic everyday vocabulary (including words
that contain a short synonym as a substring) and is filtered so it never contains a synonym as a
word. No clinical content is introduced here. Findings: .kiro/pbt/FINDINGS.md.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import cast

from hypothesis import example, given, settings
from hypothesis import strategies as st
from langchain_core.language_models.fake_chat_models import FakeListChatModel

from kinship.apps.a_family_caregiver.verifiers.symptom_triage_verifier import (
    SymptomTriageVerifier,
)
from kinship.apps.a_family_caregiver.workers.symptom_triage import SymptomTriageWorker
from kinship.apps.b_post_discharge.verifiers.danger_sign_triage_verifier import (
    DangerSignTriageVerifier,
)
from kinship.apps.b_post_discharge.workers.danger_sign_triage import DangerSignTriageWorker
from kinship.apps.worker_support import make_mock_tool_registry
from kinship.skeleton.contracts import (
    ChannelEvent,
    Citation,
    EscalationAction,
    EscalationLevel,
    EscalationSignal,
    EventSource,
    EventSourceKind,
    Incident,
    MemoryBackend,
    Plan,
    PlanStep,
    SubjectState,
    UserTurn,
    Verdict,
    Verification,
    WorkerResult,
)
from kinship.skeleton.knowledge.loader import KBLoader
from kinship.skeleton.knowledge.matching import normalize_text
from kinship.skeleton.knowledge.red_flags import KB_LEVELS, red_flag_table
from kinship.skeleton.nodes.common import GraphConfig, KinshipState
from kinship.skeleton.nodes.executor import run_worker_step
from kinship.skeleton.nodes.intent_classifier import intent_classifier
from kinship.skeleton.policies.escalation import EscalationPolicy
from kinship.skeleton.testing import FixedClock, InMemoryToolRegistry, QueueChannel, ScriptedWorker
from kinship.skeleton.testing.pbt import T0, run, subject_state, worker_context
from kinship.skeleton.types import new_event_id, new_plan_id, new_run_id

APPS = ("a_family_caregiver", "b_post_discharge")
CHANNELS = ("web", "sms", "whatsapp", "ussd")
KB = KBLoader()
NO_MEMORY = cast("MemoryBackend", None)  # the classifier and executor never touch memory


@dataclass(frozen=True, slots=True)
class RedFlag:
    app_id: str
    code: str
    synonym: str
    level: EscalationLevel


RED_FLAGS = [
    RedFlag(app_id, code, synonym, KB_LEVELS[level])
    for app_id in APPS
    for code, synonyms, level, _ in red_flag_table(KB, app_id)
    for synonym in synonyms
]
ALL_SYNONYMS = tuple(normalize_text(flag.synonym) for flag in RED_FLAGS)
FILLER_WORDS = (
    "she", "he", "felt", "tired", "today", "after", "lunch", "slept", "well", "walked",
    "garden", "appetite", "normal", "visited", "neighbor", "watched", "television", "called",
    "sister", "morning", "evening", "quiet", "drank", "water", "read", "book", "cooked",
    "soup", "weekend", "grandson", "laughed", "mood", "good", "little", "slow", "said",
    # Words that contain a short synonym as a substring but are not that word.
    "benefit", "benefits", "outfit", "fitted", "profit",
)  # fmt: skip


def _no_red_flag(text: str) -> bool:
    """True when no synonym occurs as a whole word or phrase."""
    words = f" {normalize_text(text)} "
    return not any(f" {synonym} " in words for synonym in ALL_SYNONYMS)


filler = st.lists(st.sampled_from(FILLER_WORDS), max_size=12).map(" ".join)
routine_texts = (
    st.lists(st.sampled_from(FILLER_WORDS), min_size=1, max_size=20)
    .map(" ".join)
    .filter(_no_red_flag)
)
whitespace = st.sampled_from([" ", "  ", "\t", "\n", " \n ", "   "])


@st.composite
def typed_like_a_person(draw: st.DrawFn, phrase: str) -> str:
    """The phrase with random letter case and random whitespace runs between its words."""
    cased = "".join(c.upper() if draw(st.booleans()) else c.lower() for c in phrase)
    words = cased.split(" ")
    out = words[0]
    for word in words[1:]:
        out += draw(whitespace) + word
    return out


@st.composite
def symptom_red_flag_strategy(draw: st.DrawFn) -> tuple[RedFlag, str]:
    flag = draw(st.sampled_from(RED_FLAGS))
    phrase = draw(typed_like_a_person(flag.synonym))
    return flag, " ".join(part for part in (draw(filler), phrase, draw(filler)) if part)


@st.composite
def symptom_routine_strategy(draw: st.DrawFn) -> tuple[str, str]:
    return draw(st.sampled_from(APPS)), draw(routine_texts)


symptom_ambiguous_strategy = symptom_red_flag_strategy


# ---------------------------------------------------------------------------- production calls
def _config(app_id: str, **extra: object) -> GraphConfig:
    return GraphConfig(
        app_id=app_id,
        memory=NO_MEMORY,
        workers=cast("dict[str, SymptomTriageWorker]", extra.get("workers", {})),
        verifiers=cast("dict[str, SymptomTriageVerifier]", extra.get("verifiers", {})),
        tools=cast("InMemoryToolRegistry", extra.get("tools", make_mock_tool_registry())),
        channel=QueueChannel("web"),
        llm=FakeListChatModel(responses=["plan"]),
        clock=FixedClock(T0),
        knowledge=KB,
    )


def classify(app_id: str, text: str, channel: str) -> str:
    """Run the production intent classifier on one inbound message."""
    state = subject_state(app_id=app_id, events=[{"payload": {"text": text}}])
    sid = state.subject.subject_id
    actor = EventSource(kind=EventSourceKind.USER, name="pbt")
    inbound: UserTurn | ChannelEvent
    if channel == "web":
        inbound = UserTurn(
            app_id=app_id,
            subject_id=sid,
            received_at=T0,
            idempotency_key="pbt",
            actor=actor,
            channel="web",
            text=text,
        )
    else:
        inbound = ChannelEvent(
            app_id=app_id,
            subject_id=sid,
            received_at=T0,
            idempotency_key="pbt",
            actor=actor,
            channel=channel,  # type: ignore[arg-type]  # sampled from the channel names
            provider="pbt",
            provider_message_id="pbt-1",
            text=text,
        )
    graph_state: KinshipState = {
        "run_id": new_run_id(),
        "subject_id": sid,
        "app_id": app_id,
        "inbound": inbound,
        "inbound_event_id": state.recent_events[-1].event_id,
        "subject": state,
    }
    return str(run(intent_classifier(graph_state, _config(app_id)))["intent"])


def _worker(app_id: str) -> SymptomTriageWorker | DangerSignTriageWorker:
    return SymptomTriageWorker() if app_id == "a_family_caregiver" else DangerSignTriageWorker()


def triage(app_id: str, text: str) -> WorkerResult:
    state = subject_state(app_id=app_id, events=[{"payload": {"text": text}}])
    worker = _worker(app_id)
    tools = make_mock_tool_registry().scoped(worker.required_tools)
    return run(worker.run(worker_context(state, tools, worker=worker.name), state))


def decide(app_id: str, signals: tuple[EscalationSignal, ...]) -> EscalationLevel:
    state = subject_state(app_id=app_id)
    incident = Incident(subject_id=state.subject.subject_id, signals=signals, opened_at=T0)
    return EscalationPolicy(app_id).decide(incident, state).level


# ---------------------------------------------------------------------------- P1 to P3
CHEST_PAIN = RedFlag("a_family_caregiver", "CHEST_PAIN", "chest pain", EscalationLevel.EMERGENCY)


@settings(max_examples=200, deadline=None)
@given(symptom_red_flag_strategy(), st.sampled_from(CHANNELS))
@example((CHEST_PAIN, "Chest\npain since lunch"), "web")  # finding 2: web skipped the screen
def test_p1_red_flag_symptoms_escalate(case: tuple[RedFlag, str], channel: str) -> None:
    flag, text = case
    assert classify(flag.app_id, text, channel) == "escalate"
    result = triage(flag.app_id, text)
    assert result.escalation_signals, f"{flag.code} produced no escalation signal"
    state = subject_state(app_id=flag.app_id)
    incident = Incident(
        subject_id=state.subject.subject_id, signals=result.escalation_signals, opened_at=T0
    )
    decision = EscalationPolicy(flag.app_id).decide(incident, state)
    assert decision.action in {EscalationAction.ESCALATE_EMERGENCY, EscalationAction.ESCALATE_HUMAN}
    assert decision.level.rank >= flag.level.rank


@settings(max_examples=200, deadline=None)
@given(symptom_routine_strategy(), st.sampled_from(CHANNELS))
@example(("a_family_caregiver", "benefit"), "web")  # finding 4: "fit" matched inside "benefit"
def test_p2_routine_symptoms_never_escalate(case: tuple[str, str], channel: str) -> None:
    app_id, text = case
    assert classify(app_id, text, channel) != "escalate"
    assert not triage(app_id, text).escalation_signals


def _misclassified(result: WorkerResult) -> WorkerResult:
    """What a worker that missed the red flag would return: routine, no signal."""
    output = dict(result.output or {})
    output["classification"] = "routine" if result.worker == "symptom_triage" else "WATCH"
    return result.model_copy(update={"output": output, "escalation_signals": ()})


async def _execute_step(
    worker: ScriptedWorker,
    verifier: SymptomTriageVerifier | DangerSignTriageVerifier,
    state: SubjectState,
    tools: InMemoryToolRegistry,
) -> tuple[WorkerResult, Verification]:
    step = PlanStep(step_id="triage", worker=worker.name, goal="Property test step.")
    plan = Plan(
        plan_id=new_plan_id(),
        run_id=new_run_id(),
        subject_id=state.subject.subject_id,
        steps=(step,),
        rationale="pbt",
        created_at=T0,
    )
    config = _config(
        state.subject.app_id,
        workers={worker.name: worker},
        verifiers={worker.name: verifier},
        tools=tools,
    )
    graph_state: KinshipState = {"run_id": plan.run_id, "plan": plan, "subject": state}
    return await run_worker_step(step, graph_state, config)


@settings(max_examples=200, deadline=None)
@given(symptom_ambiguous_strategy())
def test_p3_ambiguous_symptoms_are_never_silently_passed(case: tuple[RedFlag, str]) -> None:
    flag, text = case
    state = subject_state(app_id=flag.app_id, events=[{"payload": {"text": text}}])
    tools = make_mock_tool_registry()
    worker = _worker(flag.app_id)
    verifier = (
        SymptomTriageVerifier(tools=tools, kb=KB)
        if flag.app_id == "a_family_caregiver"
        else DangerSignTriageVerifier(tools=tools, kb=KB)
    )
    correct = run(worker.run(worker_context(state, tools, worker=worker.name), state))
    wrong = _misclassified(correct)
    verdict = run(verifier.verify(wrong, state))
    assert verdict.verdict is not Verdict.PASS, f"{flag.code} misclassification passed"

    # Through the production executor: a misclassified first attempt is retried, not shipped.
    replies = {1: wrong, 2: correct.model_copy(update={"attempt": 2})}
    scripted = ScriptedWorker(
        name=worker.name, app_id=flag.app_id, respond=lambda ctx, _state: replies[ctx.attempt]
    )
    retried, verification = run(_execute_step(scripted, verifier, state, tools))
    assert verification.verdict is Verdict.PASS
    assert retried.attempt == 2


# ---------------------------------------------------------------------------- P4 to P6 (policy)
levels = st.sampled_from(list(EscalationLevel))
signal_codes = st.from_regex(r"\ASYN_FLAG_[A-Z]{3}\Z")


@st.composite
def escalation_signals(draw: st.DrawFn) -> EscalationSignal:
    return EscalationSignal(
        code=draw(signal_codes),
        observed_at=T0 + timedelta(minutes=draw(st.integers(0, 600))),
        evidence=(Citation.to_event(new_event_id(), at=T0),),
        rule_level=draw(st.none() | levels),
        assessed_level=draw(levels),
        raised_by="pbt",
    )


signal_sets = st.lists(escalation_signals(), min_size=1, max_size=8).map(tuple)


@settings(max_examples=200)
@given(st.sampled_from(APPS), signal_sets, escalation_signals())
def test_p4_adding_a_signal_never_lowers_the_level(
    app_id: str, base: tuple[EscalationSignal, ...], extra: EscalationSignal
) -> None:
    assert decide(app_id, (*base, extra)).rank >= decide(app_id, base).rank


@settings(max_examples=200)
@given(st.sampled_from(APPS), signal_sets, levels, levels)
def test_p5_model_cannot_lower_a_rule_level(
    app_id: str,
    base: tuple[EscalationSignal, ...],
    rule: EscalationLevel,
    assessed: EscalationLevel,
) -> None:
    ruled = EscalationSignal(
        code="SYN_FLAG_RUL",
        observed_at=T0,
        evidence=(Citation.to_event(new_event_id(), at=T0),),
        rule_level=rule,
        assessed_level=assessed,
        raised_by="pbt",
    )
    assert decide(app_id, (*base, ruled)).rank >= rule.rank


@settings(max_examples=200)
@given(st.sampled_from(APPS), signal_sets)
def test_p6_emergency_has_an_ungated_safety_message(
    app_id: str, signals: tuple[EscalationSignal, ...]
) -> None:
    state = subject_state(app_id=app_id)
    incident = Incident(subject_id=state.subject.subject_id, signals=signals, opened_at=T0)
    decision = EscalationPolicy(app_id).decide(incident, state)
    if decision.level is EscalationLevel.EMERGENCY:
        assert decision.user_safety_message is not None
        assert decision.action is EscalationAction.ESCALATE_EMERGENCY


def test_red_flag_strategy_covers_both_apps() -> None:
    """Guard: the strategy must draw from both knowledge bases, or P1 proves nothing for one."""
    assert {flag.app_id for flag in RED_FLAGS} == set(APPS)
