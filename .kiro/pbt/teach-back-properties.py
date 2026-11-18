"""Property suite: teach-back protocol.

Spec: .kiro/specs/app-b-post-discharge.md (section 5), .kiro/specs/hitl-interrupts.md.

Properties:
    T1  Every session ends PASSED (final score >= threshold) or ESCALATED. Never silently below.
    T2  No session runs more than 3 attempts (initial teach plus 2 re-teaches) without escalating.
    T3  Comprehension at termination is the maximum score observed, unless the session escalated.
    T4  Literacy level drops one level per re-teach (floor L1) and never increases.
    T5  Escalation happens exactly when the second re-teach fails.

The patient's replies are modelled as an arbitrary score sequence: the properties must hold for
any patient behaviour, including scores that go down.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from itertools import pairwise

import pytest
from hypothesis import given
from hypothesis import strategies as st

THRESHOLD = 0.8
MAX_ATTEMPTS = 3


class Outcome(StrEnum):
    PASSED = "passed"
    ESCALATED = "escalated"


@dataclass(frozen=True, slots=True)
class Attempt:
    literacy_level: int  # 3 = L3 (highest), 1 = L1 (simplest)
    score: float


@dataclass(frozen=True, slots=True)
class Session:
    attempts: tuple[Attempt, ...]
    outcome: Outcome


def reference_run_session(scores: tuple[float, ...], start_level: int) -> Session:
    """Executable restatement of the teach-back protocol over a stream of patient scores."""
    attempts: list[Attempt] = []
    level = start_level
    for score in scores[:MAX_ATTEMPTS]:
        attempts.append(Attempt(literacy_level=level, score=score))
        if score >= THRESHOLD:
            return Session(tuple(attempts), Outcome.PASSED)
        level = max(1, level - 1)
    return Session(tuple(attempts), Outcome.ESCALATED)


scores = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)
score_streams = st.lists(scores, min_size=MAX_ATTEMPTS, max_size=6).map(tuple)
start_levels = st.integers(min_value=1, max_value=3)


@given(score_streams, start_levels)
def test_t1_ends_passed_or_escalated(stream: tuple[float, ...], level: int) -> None:
    session = reference_run_session(stream, level)
    if session.outcome is Outcome.PASSED:
        assert session.attempts[-1].score >= THRESHOLD
    else:
        assert all(a.score < THRESHOLD for a in session.attempts)


@given(score_streams, start_levels)
def test_t2_bounded_attempts(stream: tuple[float, ...], level: int) -> None:
    assert 1 <= len(reference_run_session(stream, level).attempts) <= MAX_ATTEMPTS


@given(score_streams, start_levels)
def test_t3_final_comprehension_is_max_or_escalated(stream: tuple[float, ...], level: int) -> None:
    session = reference_run_session(stream, level)
    if session.outcome is Outcome.PASSED:
        assert session.attempts[-1].score == max(a.score for a in session.attempts)


@given(score_streams, start_levels)
def test_t4_literacy_steps_down(stream: tuple[float, ...], level: int) -> None:
    attempts = reference_run_session(stream, level).attempts
    for prev, nxt in pairwise(attempts):
        assert nxt.literacy_level == max(1, prev.literacy_level - 1)


@given(score_streams, start_levels)
def test_t5_escalates_exactly_on_second_failed_reteach(
    stream: tuple[float, ...], level: int
) -> None:
    session = reference_run_session(stream, level)
    failed_all_three = all(s < THRESHOLD for s in stream[:MAX_ATTEMPTS])
    assert (session.outcome is Outcome.ESCALATED) == failed_all_three


def test_production_educator_matches_reference() -> None:
    """Binds T1 to T5 to the production health_educator once it exists."""
    pytest.importorskip(
        "kinship.apps.b_post_discharge.workers.health_educator",
        reason="production HealthEducator lands with App B; reference model covers Phase 0",
    )
    pytest.fail(
        "health_educator now exists: replace this binding with the production session driver "
        "so T1 to T5 run against it (Phase 8 task)."
    )
