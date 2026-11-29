"""Property suite: medication-safety invariants, bound to the production worker and verifier.

Spec: .kiro/specs/app-a-family-caregiver/requirements.md (section 2),
.kiro/specs/verifier-policies/requirements.md (MedSafetyVerifier).

Properties:
    M1  No two interacting drugs (warning or danger in the KB) are ever on the list without a
        flag, wherever the list comes from (the caregiver's profile or the message payload) and
        however the names are typed.
    M2  Order independence: shuffling the medication list does not change any finding.
    M3  Adding a drug never removes an existing interaction flag.
    M4  A dose outside the KB per-dose range always produces a dose warning; a dose inside the
        range never does, whatever unit or number format is used.
    M5  Duplicate therapy (the same ingredient listed twice) always produces a flag, and a list
        without repeats never does.
    M6  The verifier rejects any result that dropped an interaction flag.

The knowledge base here is synthetic and in memory (``StaticKB``): drug names ``syndrug-N``,
random interaction severities, and random dose ranges. Real interaction and dose data come only
from the reviewed KB files with citations, never from this file. Findings: .kiro/pbt/FINDINGS.md.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date
from typing import cast

from hypothesis import given, settings
from hypothesis import strategies as st

from kinship.apps.a_family_caregiver.verifiers.med_safety_verifier import MedSafetyVerifier
from kinship.apps.a_family_caregiver.workers.med_safety import MedSafetyWorker
from kinship.apps.worker_support import make_mock_tool_registry
from kinship.skeleton.contracts import Verdict, WorkerResult
from kinship.skeleton.knowledge.models import DoseRangeEntry, DrugInteractionEntry
from kinship.skeleton.testing.pbt import StaticKB, run, subject_state, worker_context
from kinship.skeleton.types import JsonObject

APP = "a_family_caregiver"
DRUGS = tuple(f"syndrug-{n}" for n in range(12))
REVIEWED = date(2026, 1, 1)
FLAGGED = {"warning", "danger"}


@dataclass(frozen=True, slots=True)
class Med:
    name: str  # as typed by the caregiver
    drug: str  # canonical synthetic ingredient
    dose: str


@dataclass(frozen=True, slots=True)
class World:
    interactions: tuple[DrugInteractionEntry, ...]
    ranges: dict[str, DoseRangeEntry]
    meds: tuple[Med, ...]
    in_profile: bool

    def kb(self) -> StaticKB:
        return StaticKB(
            interactions={APP: self.interactions}, dose_ranges={APP: tuple(self.ranges.values())}
        )


# ---------------------------------------------------------------------------- strategies
@st.composite
def interaction_tables(draw: st.DrawFn) -> tuple[DrugInteractionEntry, ...]:
    pairs = draw(
        st.lists(
            st.tuples(st.sampled_from(DRUGS), st.sampled_from(DRUGS)).filter(
                lambda p: p[0] != p[1]
            ),
            max_size=10,
            unique_by=frozenset,
        )
    )
    return tuple(
        DrugInteractionEntry(
            drug_a=a,
            drug_b=b,
            severity=draw(st.sampled_from(["info", "warning", "danger"])),
            mechanism="Synthetic interaction for property tests.",
            source="synthetic",
            reviewer="pbt",
            last_reviewed=REVIEWED,
        )
        for a, b in pairs
    )


@st.composite
def dose_ranges(draw: st.DrawFn) -> dict[str, DoseRangeEntry]:
    drugs = draw(st.lists(st.sampled_from(DRUGS), unique=True, max_size=6))
    out: dict[str, DoseRangeEntry] = {}
    for drug in drugs:
        low = draw(st.integers(min_value=1, max_value=500))
        high = low * draw(st.integers(min_value=2, max_value=8))
        out[drug] = DoseRangeEntry(
            drug=drug,
            min_mg=float(low),
            max_mg=float(high),
            source="synthetic",
            reviewer="pbt",
            last_reviewed=REVIEWED,
        )
    return out


@st.composite
def typed_name(draw: st.DrawFn, drug: str) -> str:
    """The drug name as a person might type it: random case and surrounding spaces."""
    cased = "".join(c.upper() if draw(st.booleans()) else c for c in drug)
    return draw(st.sampled_from(["", " ", "  "])) + cased + draw(st.sampled_from(["", " "]))


@st.composite
def dose_text(draw: st.DrawFn, mg: float) -> str:
    """``mg`` written in a random unit and number format."""
    unit = draw(st.sampled_from(["mg", "MG", "Mg", "g", "mcg", "\u00b5g"]))
    factor = {"g": 0.001, "mcg": 1000.0, "\u00b5g": 1000.0}.get(unit, 1.0)
    value = mg * factor
    if value.is_integer() and value >= 1000 and draw(st.booleans()):
        number = f"{int(value):,}"
    elif value.is_integer():
        number = str(int(value))
    else:
        number = f"{value:.6f}".rstrip("0").rstrip(".")
    return number + draw(st.sampled_from(["", " "])) + unit


@st.composite
def worlds(draw: st.DrawFn) -> World:
    interactions = draw(interaction_tables())
    ranges = draw(dose_ranges())
    drugs = draw(st.lists(st.sampled_from(DRUGS), min_size=1, max_size=8, unique=True))
    meds: list[Med] = []
    for drug in drugs:
        dose_range = ranges.get(drug)
        if dose_range is None:
            mg = float(draw(st.integers(min_value=1, max_value=900)))
        else:
            mg = float(draw(st.integers(int(dose_range.min_mg), int(dose_range.max_mg))))
        meds.append(Med(name=draw(typed_name(drug)), drug=drug, dose=draw(dose_text(mg))))
    return World(interactions, ranges, tuple(meds), in_profile=draw(st.booleans()))


# ---------------------------------------------------------------------------- production calls
def check(world: World, meds: tuple[Med, ...] | None = None) -> WorkerResult:
    listed: list[JsonObject] = [
        {"name": med.name, "dose": med.dose, "schedule": "synthetic"} for med in meds or world.meds
    ]
    profile: JsonObject = {"medications": cast("list[object]", listed)} if world.in_profile else {}  # type: ignore[dict-item]
    payload: JsonObject = {"text": "New prescription today."}
    if not world.in_profile:
        payload["medications"] = cast("list[object]", listed)  # type: ignore[assignment]
    state = subject_state(app_id=APP, profile=profile, events=[{"payload": payload}])
    worker = MedSafetyWorker(kb=world.kb())
    tools = make_mock_tool_registry().scoped(worker.required_tools)
    return run(worker.run(worker_context(state, tools, worker=worker.name), state))


def _items(result: WorkerResult, key: str) -> list[object]:
    value = (result.output or {}).get(key, [])
    return cast("list[object]", value) if isinstance(value, list) else []


def flagged_pairs(result: WorkerResult) -> set[frozenset[str]]:
    return {
        frozenset({str(item.get("drug_a")), str(item.get("drug_b"))})
        for item in cast("list[dict[str, object]]", _items(result, "interaction_findings"))
        if isinstance(item, dict)
    }


def dose_warnings(result: WorkerResult) -> set[str]:
    return {
        str(item.get("drug"))
        for item in cast("list[dict[str, object]]", _items(result, "dose_warnings"))
        if isinstance(item, dict)
    }


def duplicates(result: WorkerResult) -> set[str]:
    return {str(item) for item in _items(result, "duplicate_therapies")}


def must_flag(world: World, meds: tuple[Med, ...]) -> set[frozenset[str]]:
    present = {med.drug for med in meds}
    return {
        frozenset({entry.drug_a, entry.drug_b})
        for entry in world.interactions
        if entry.severity in FLAGGED and {entry.drug_a, entry.drug_b} <= present
    }


# ---------------------------------------------------------------------------- properties
@settings(max_examples=200, deadline=None)
@given(worlds())
def test_m1_every_interacting_pair_is_flagged(world: World) -> None:
    missing = must_flag(world, world.meds) - flagged_pairs(check(world))
    assert not missing, f"unflagged interacting pairs: {missing}"


@settings(max_examples=200, deadline=None)
@given(worlds(), st.randoms(use_true_random=False))
def test_m2_order_does_not_matter(world: World, rnd: random.Random) -> None:
    shuffled = list(world.meds)
    rnd.shuffle(shuffled)
    a, b = check(world), check(world, tuple(shuffled))
    assert flagged_pairs(a) == flagged_pairs(b)
    assert dose_warnings(a) == dose_warnings(b)
    assert duplicates(a) == duplicates(b)


@settings(max_examples=200, deadline=None)
@given(worlds(), st.sampled_from(DRUGS))
def test_m3_adding_a_drug_never_removes_a_flag(world: World, extra: str) -> None:
    before = flagged_pairs(check(world))
    after = flagged_pairs(check(world, (*world.meds, Med(extra, extra, "10 mg"))))
    assert before <= after


@settings(max_examples=200, deadline=None)
@given(worlds(), st.data())
def test_m4_out_of_range_dose_always_warns(world: World, data: st.DataObject) -> None:
    ranged = [med for med in world.meds if med.drug in world.ranges]
    if not ranged:
        assert not dose_warnings(check(world))  # nothing has a range, nothing may warn
        return
    target = data.draw(st.sampled_from(ranged))
    dose_range = world.ranges[target.drug]
    too_low = data.draw(st.booleans()) and dose_range.min_mg > 1
    if too_low:
        mg = float(data.draw(st.integers(1, int(dose_range.min_mg) - 1)))
    else:
        mg = float(data.draw(st.integers(int(dose_range.max_mg) + 1, int(dose_range.max_mg) * 4)))
    meds = tuple(
        Med(m.name, m.drug, data.draw(dose_text(mg))) if m == target else m for m in world.meds
    )
    warned = dose_warnings(check(world, meds))
    assert target.drug in warned, "out-of-range dose not warned"
    in_range = {m.drug for m in world.meds if m.drug in world.ranges and m.drug != target.drug}
    assert not (warned & in_range), f"in-range doses warned: {warned & in_range}"


@settings(max_examples=200, deadline=None)
@given(worlds(), st.data())
def test_m5_duplicate_therapy_is_flagged(world: World, data: st.DataObject) -> None:
    assert not duplicates(check(world)), "a list without repeats reported a duplicate"
    original = data.draw(st.sampled_from(world.meds))
    again = Med(data.draw(typed_name(original.drug)), original.drug, original.dose)
    assert original.drug in duplicates(check(world, (*world.meds, again)))


@settings(max_examples=200, deadline=None)
@given(worlds(), st.data())
def test_m6_verifier_catches_a_dropped_flag(world: World, data: st.DataObject) -> None:
    result = check(world)
    findings = _items(result, "interaction_findings")
    if not findings:
        return
    drop = data.draw(st.integers(0, len(findings) - 1))
    tampered_output = dict(result.output or {})
    tampered_output["interaction_findings"] = [f for i, f in enumerate(findings) if i != drop]  # type: ignore[assignment]
    tampered = result.model_copy(update={"output": tampered_output})
    listed: list[JsonObject] = [{"name": m.name, "dose": m.dose} for m in world.meds]
    profile: JsonObject = {"medications": cast("list[object]", listed)}  # type: ignore[dict-item]
    state = subject_state(app_id=APP, profile=profile, events=[{"payload": {"text": "note"}}])
    verifier = MedSafetyVerifier(tools=make_mock_tool_registry(), kb=world.kb())
    assert run(verifier.verify(tampered, state)).verdict is not Verdict.PASS
