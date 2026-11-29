"""Property suite: teach-back protocol, bound to the production health-educator worker.

Spec: .kiro/specs/app-b-post-discharge/requirements.md (section 5),
.kiro/steering/escalation-policy.md (trigger 4), .kiro/steering/persona-chw.md.

Properties:
    T1  Across a session the reported comprehension score never decreases, and every session
        ends PASSED or ESCALATED within three scored attempts. Escalation (TEACH_BACK_FAILURE at
        ROUTINE) happens exactly when the first teach and both re-teaches fail.
    T2  Answerable: every lesson's explanation contains every term its reply is scored on, and a
        reply that only repeats the explanation passes. The question is a single question.
    T3  Literacy steps down one level per re-teach (floor L1) and never goes up.
    T4  The session matches the spec model on every score stream.

The session is driven turn by turn the way the graph drives it: each accepted educator result is
appended to the event log, followed by the patient's reply. Replies cover a random subset of the
lesson's answer terms, so scores can go up or down. Medicine names and schedules are synthetic.
Findings: .kiro/pbt/FINDINGS.md.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise
from typing import cast

from hypothesis import given, settings
from hypothesis import strategies as st

from kinship.apps.b_post_discharge.teach_back import (
    MAX_ATTEMPTS,
    PlanFacts,
    Session,
    advance,
    build_lesson,
    score_reply,
)
from kinship.apps.b_post_discharge.workers.health_educator import HealthEducatorWorker
from kinship.apps.worker_support import make_mock_tool_registry
from kinship.skeleton.contracts import EscalationLevel, EventSourceKind, WorkerResult
from kinship.skeleton.knowledge.loader import KBLoader
from kinship.skeleton.knowledge.matching import contains_phrase
from kinship.skeleton.testing.pbt import run, subject_state, worker_context
from kinship.skeleton.types import JsonObject

APP = "b_post_discharge"
RUBRIC = KBLoader().load_teach_back_rubric(APP, "medication_adherence")
THRESHOLD = RUBRIC.pass_threshold

med_names = st.lists(st.from_regex(r"\ASynmed[a-z]{3,6}\Z"), min_size=1, max_size=3, unique=True)
schedules = st.sampled_from(
    ["every morning", "morning and evening", "at night", "after breakfast", "twice a day"]
)


@dataclass(frozen=True, slots=True)
class Plan:
    names: tuple[str, ...]
    times: tuple[str, ...]

    def as_output(self) -> JsonObject:
        lines: list[JsonObject] = [
            {"name": n, "dose": "1 tablet", "schedule": t}
            for n, t in zip(self.names, self.times, strict=True)
        ]
        return {"medication_lines": cast("list[object]", lines), "danger_signs": []}  # type: ignore[dict-item]

    def facts(self) -> PlanFacts:
        return PlanFacts(medications=self.names, schedules=self.times)


@st.composite
def plans(draw: st.DrawFn) -> Plan:
    names = tuple(draw(med_names))
    return Plan(names, tuple(draw(schedules) for _ in names))


@st.composite
def replies(draw: st.DrawFn, terms: tuple[str, ...]) -> str:
    """A patient reply covering a random subset of the answer terms, plus filler."""
    chosen = draw(st.lists(st.sampled_from(terms), unique=True)) if terms else []
    filler = draw(st.sampled_from(["", "I think", "ok so", "yes"]))
    return " ".join([filler, *chosen]).strip() or "not sure"


# ---------------------------------------------------------------------------- driving turns
def _turn(plan: Plan, history: list[dict[str, object]], *, new_note: bool) -> WorkerResult:
    state = subject_state(app_id=APP, events=history)
    worker = HealthEducatorWorker()
    inputs: JsonObject = {"discharge_parser": plan.as_output()} if new_note else {}
    tools = make_mock_tool_registry().scoped(worker.required_tools)
    ctx = worker_context(state, tools, worker=worker.name, inputs=inputs)
    return run(worker.run(ctx, state))


def _record(history: list[dict[str, object]], result: WorkerResult) -> None:
    history.append(
        {
            "event_type": "worker_result_accepted",
            "payload": {"result": result.model_dump(mode="json")},
            "source": EventSourceKind.WORKER,
        }
    )


def _out(result: WorkerResult) -> dict[str, object]:
    return dict(result.output or {})


@st.composite
def sessions(draw: st.DrawFn) -> tuple[Plan, tuple[WorkerResult, ...]]:
    plan = draw(plans())
    history: list[dict[str, object]] = [{"payload": {"text": "Discharge note (synthetic)."}}]
    results = [_turn(plan, history, new_note=True)]
    _record(history, results[0])
    for _ in range(MAX_ATTEMPTS + 1):  # one more than allowed, to prove it stops
        out = _out(results[-1])
        if out.get("outcome") in {"passed", "escalated"}:
            break
        raw_terms = out.get("answer_terms", [])
        terms = (
            tuple(str(t) for t in cast("list[object]", raw_terms))
            if isinstance(raw_terms, list)
            else ()
        )
        history.append({"payload": {"text": draw(replies(terms))}})
        result = _turn(plan, history, new_note=False)
        results.append(result)
        _record(history, result)
    return plan, tuple(results)


# ---------------------------------------------------------------------------- properties
@settings(max_examples=200, deadline=None)
@given(sessions())
def test_t1_comprehension_rises_or_the_session_escalates(
    case: tuple[Plan, tuple[WorkerResult, ...]],
) -> None:
    _, results = case
    outs = [_out(r) for r in results]
    scores = [float(cast("float", o["comprehension_score"])) for o in outs]
    assert all(b >= a for a, b in pairwise(scores)), f"comprehension went down: {scores}"
    final = outs[-1]
    assert final["outcome"] in {"passed", "escalated"}, f"session never ended: {final['outcome']}"
    attempts = int(cast("int", final["attempts_count"]))
    assert 1 <= attempts <= MAX_ATTEMPTS
    escalated = final["outcome"] == "escalated"
    assert escalated == (attempts == MAX_ATTEMPTS and scores[-1] < THRESHOLD)
    signals = [s for r in results for s in r.escalation_signals]
    if escalated:
        assert [s.code for s in signals] == ["TEACH_BACK_FAILURE"]
        assert signals[0].floor is EscalationLevel.ROUTINE
    else:
        assert not signals


@settings(max_examples=200, deadline=None)
@given(plans(), st.integers(min_value=1, max_value=3))
def test_t2_the_question_is_answerable_from_the_explanation(plan: Plan, level: int) -> None:
    lesson = build_lesson(RUBRIC, plan.facts(), level)
    assert lesson is not None
    for facet in lesson.facets:
        assert any(contains_phrase(lesson.explanation, t) for t in facet.terms), facet.key
    # A reply made only of what the explanation says passes the rubric.
    assert score_reply(lesson.explanation, lesson.facets) >= THRESHOLD
    assert lesson.question.count("?") == 1, "one question per message (persona-chw)"
    # The production worker hands the same terms to its verifier.
    out = _out(_turn(plan, [{"payload": {"text": "note"}}], new_note=True))
    explanation = str(out["explanation"])
    terms = [str(t) for t in cast("list[object]", out["answer_terms"])]
    assert terms
    assert all(contains_phrase(explanation, t) for t in terms)


@settings(max_examples=200, deadline=None)
@given(sessions())
def test_t3_literacy_steps_down_and_never_rises(
    case: tuple[Plan, tuple[WorkerResult, ...]],
) -> None:
    _, results = case
    session = cast("dict[str, object]", _out(results[-1])["session"])
    levels = [int(cast("int", level)) for level in cast("list[object]", session["levels"])]
    for prev, nxt in pairwise(levels):
        assert nxt == max(1, prev - 1)


@settings(max_examples=200)
@given(st.lists(st.floats(0.0, 1.0, allow_nan=False), min_size=MAX_ATTEMPTS, max_size=6))
def test_t4_session_matches_the_spec_model(scores: list[float]) -> None:
    session = Session(topic="medication_adherence")
    for score in scores:
        session = advance(session, score, THRESHOLD)
    passed_at = next((i for i, s in enumerate(scores[:MAX_ATTEMPTS]) if s >= THRESHOLD), None)
    if passed_at is None:
        assert session.outcome == "escalated"
        assert len(session.scores) == MAX_ATTEMPTS
    else:
        assert session.outcome == "passed"
        assert len(session.scores) == passed_at + 1
    assert session.comprehension == max(session.scores)
