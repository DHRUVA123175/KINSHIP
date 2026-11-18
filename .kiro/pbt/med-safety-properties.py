"""Property suite: medication-safety invariants.

Spec: .kiro/specs/app-a-family-caregiver.md (section 2), .kiro/specs/verifier-policies.md
(MedSafetyVerifier).

Properties:
    M1  No two interacting drugs (moderate or higher) are ever on the list without a flag.
    M2  Flags are symmetric: the order of drugs in the list does not change the flag set.
    M3  Adding a drug never removes an existing flag.
    M4  Drugs the interaction source cannot resolve yield INSUFFICIENT_DATA, never a silent pass.
    M5  The verifier catches any flag the worker dropped.

Drug identifiers and interaction tables are synthetic (``syn-0001`` and so on). Real interaction
data comes only from the configured InteractionSource with citations, never from this file.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from itertools import combinations
from typing import TYPE_CHECKING

import pytest
from hypothesis import given
from hypothesis import strategies as st

if TYPE_CHECKING:
    import random


class InteractionSeverity(IntEnum):
    MINOR = 1
    MODERATE = 2
    MAJOR = 3


FLAG_AT = InteractionSeverity.MODERATE

Pair = frozenset[str]


@dataclass(frozen=True, slots=True)
class CheckResult:
    flags: frozenset[Pair]
    unresolved: frozenset[str]

    @property
    def insufficient_data(self) -> bool:
        return bool(self.unresolved)


def reference_check(
    meds: tuple[str, ...],
    table: dict[Pair, InteractionSeverity],
    known: frozenset[str],
) -> CheckResult:
    """Executable restatement of the med-safety rule over a synthetic interaction table."""
    resolved = sorted({m for m in meds if m in known})
    flags = frozenset(
        pair
        for a, b in combinations(resolved, 2)
        if (pair := frozenset((a, b))) in table and table[pair] >= FLAG_AT
    )
    return CheckResult(flags=flags, unresolved=frozenset(m for m in meds if m not in known))


def reference_verify(worker: CheckResult, truth: CheckResult) -> bool:
    """A verifier passes only if the worker reported every true flag and every unresolved drug."""
    return truth.flags <= worker.flags and truth.unresolved <= worker.unresolved


drug_ids = st.integers(min_value=1, max_value=40).map(lambda i: f"syn-{i:04d}")


@st.composite
def worlds(
    draw: st.DrawFn,
) -> tuple[tuple[str, ...], dict[Pair, InteractionSeverity], frozenset[str]]:
    meds = tuple(draw(st.lists(drug_ids, min_size=0, max_size=10, unique=True)))
    universe = sorted(set(meds) | set(draw(st.lists(drug_ids, max_size=10))))
    known = frozenset(draw(st.sets(st.sampled_from(universe))) if universe else set[str]())
    pairs = [frozenset(p) for p in combinations(universe, 2)]
    chosen = draw(st.sets(st.sampled_from(pairs))) if pairs else set[Pair]()
    table = {p: draw(st.sampled_from(list(InteractionSeverity))) for p in chosen}
    return meds, table, known


World = tuple[tuple[str, ...], dict[Pair, InteractionSeverity], frozenset[str]]


@given(worlds())
def test_m1_every_interacting_pair_is_flagged(world: World) -> None:
    meds, table, known = world
    result = reference_check(meds, table, known)
    for a, b in combinations([m for m in meds if m in known], 2):
        pair = frozenset((a, b))
        if table.get(pair, InteractionSeverity.MINOR) >= FLAG_AT:
            assert pair in result.flags


@given(worlds(), st.randoms(use_true_random=False))
def test_m2_order_does_not_matter(world: World, rnd: random.Random) -> None:
    meds, table, known = world
    shuffled = list(meds)
    rnd.shuffle(shuffled)
    assert reference_check(tuple(shuffled), table, known) == reference_check(meds, table, known)


@given(worlds(), drug_ids)
def test_m3_adding_a_drug_never_removes_a_flag(world: World, extra: str) -> None:
    meds, table, known = world
    before = reference_check(meds, table, known).flags
    after = reference_check((*meds, extra), table, known | {extra}).flags
    assert before <= after


@given(worlds())
def test_m4_unresolved_drugs_mean_insufficient_data(world: World) -> None:
    meds, table, known = world
    result = reference_check(meds, table, known)
    assert result.insufficient_data == any(m not in known for m in meds)


@given(worlds(), st.data())
def test_m5_verifier_catches_dropped_flag(world: World, data: st.DataObject) -> None:
    meds, table, known = world
    truth = reference_check(meds, table, known)
    if not truth.flags:
        return
    dropped = data.draw(st.sampled_from(sorted(truth.flags, key=sorted)))
    lossy = CheckResult(flags=truth.flags - {dropped}, unresolved=truth.unresolved)
    assert not reference_verify(lossy, truth)
    assert reference_verify(truth, truth)


def test_production_med_safety_matches_reference() -> None:
    """Binds M1 to M5 to the production MedSafety worker and verifier once they exist."""
    pytest.importorskip(
        "kinship.apps.a_family_caregiver.workers.med_safety",
        reason="production MedSafety lands with App A; reference model covers Phase 0",
    )
    pytest.fail(
        "med_safety now exists: replace this binding with the production adapter backed by a "
        "fake InteractionSource so M1 to M5 run against it (Phase 8 task)."
    )
