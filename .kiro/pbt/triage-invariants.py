"""Property suite: triage and escalation invariants.

Spec: .kiro/specs/skeleton-contract.md (section 9), .kiro/steering/escalation-policy.md (section 3).

Properties:
    P1  A red-flag match always escalates at or above the knowledge-base level for that flag.
    P2  Monotonic: adding a signal never lowers the decided level.
    P3  An LLM assessment can raise a level but never lower one set by a deterministic rule.
    P4  Order independence: the decision does not depend on signal order.
    P5  EMERGENCY always carries an ungated user safety message.

Phase 0 checks the properties against ``reference_decide``, an executable restatement of the
spec. ``test_production_policy_matches_reference`` binds the same strategies to the production
policy and activates automatically once ``kinship.skeleton.policies.escalation`` exists
(Phase 1). Synthetic flag codes only; no clinical content lives here.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import TYPE_CHECKING

import pytest
from hypothesis import given
from hypothesis import strategies as st

if TYPE_CHECKING:
    import random


class Level(IntEnum):
    """Ordered mirror of ``EscalationLevel`` for the reference model."""

    NONE = 0
    MONITOR = 1
    ROUTINE = 2
    URGENT = 3
    EMERGENCY = 4


@dataclass(frozen=True, slots=True)
class Signal:
    code: str
    rule_level: Level | None  # level from a deterministic KB rule, None if no rule matched
    llm_level: Level  # level the worker's LLM assessed


@dataclass(frozen=True, slots=True)
class Decision:
    level: Level
    has_user_safety_message: bool
    safety_message_gated: bool


def reference_decide(signals: tuple[Signal, ...]) -> Decision:
    """Executable restatement of the spec: final level is the max over rules and assessments."""
    level = Level.NONE
    for s in signals:
        candidates = [s.llm_level] if s.rule_level is None else [s.rule_level, s.llm_level]
        level = max(level, *candidates)
    emergency = level is Level.EMERGENCY
    return Decision(level=level, has_user_safety_message=emergency, safety_message_gated=False)


levels = st.sampled_from(list(Level))
codes = st.from_regex(r"\ASYN_FLAG_[A-Z]{3}\Z")
signals = st.builds(Signal, code=codes, rule_level=st.none() | levels, llm_level=levels)
signal_sets = st.lists(signals, max_size=12).map(tuple)


@given(signal_sets, codes, levels)
def test_p1_red_flag_always_escalates_at_or_above_kb_level(
    base: tuple[Signal, ...], code: str, kb_level: Level
) -> None:
    red_flag = Signal(code=code, rule_level=kb_level, llm_level=Level.NONE)
    assert reference_decide((*base, red_flag)).level >= kb_level


@given(signal_sets, signals)
def test_p2_adding_a_signal_never_lowers_the_level(base: tuple[Signal, ...], extra: Signal) -> None:
    assert reference_decide((*base, extra)).level >= reference_decide(base).level


@given(signal_sets, levels, levels)
def test_p3_llm_cannot_lower_rule_level(
    base: tuple[Signal, ...], rule_level: Level, llm_level: Level
) -> None:
    decided = reference_decide((*base, Signal("SYN_FLAG_LLM", rule_level, llm_level)))
    assert decided.level >= rule_level
    assert decided.level >= llm_level


@given(signal_sets, st.randoms(use_true_random=False))
def test_p4_order_independence(base: tuple[Signal, ...], rnd: random.Random) -> None:
    shuffled = list(base)
    rnd.shuffle(shuffled)
    assert reference_decide(tuple(shuffled)) == reference_decide(base)


@given(signal_sets)
def test_p5_emergency_has_ungated_safety_message(base: tuple[Signal, ...]) -> None:
    decided = reference_decide(base)
    if decided.level is Level.EMERGENCY:
        assert decided.has_user_safety_message
        assert not decided.safety_message_gated


def test_production_policy_matches_reference() -> None:
    """Binds P1 to P5 to the production policy once it exists (Phase 1, hardened in Phase 8)."""
    pytest.importorskip(
        "kinship.skeleton.policies.escalation",
        reason="production EscalationPolicy lands in Phase 1; reference model covers Phase 0",
    )
    pytest.fail(
        "kinship.skeleton.policies.escalation now exists: replace this binding with the "
        "production adapter so P1 to P5 run against it (Phase 8 task)."
    )
