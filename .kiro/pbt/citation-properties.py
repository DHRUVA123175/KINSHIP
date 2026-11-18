"""Property suite: citation invariants for every user-facing output.

Spec: .kiro/steering/citation-policy.md, .kiro/specs/verifier-policies.md (base checks),
.kiro/specs/outer-graph.md (aggregator).

Properties:
    C1  Every rendered claim carries at least one citation that resolves.
    C2  No rendered claim cites another subject's data.
    C3  Unresolvable claims are dropped, never rendered uncited.
    C4  No channel renderer removes a citation: every citation of a rendered claim appears in the
        output for web, whatsapp, sms, and ussd.
    C5  The aggregator never invents claims: rendered claims are a subset of the inputs.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import pytest
from hypothesis import given
from hypothesis import strategies as st

Channel = Literal["web", "whatsapp", "sms", "ussd"]
CHANNELS: tuple[Channel, ...] = ("web", "whatsapp", "sms", "ussd")


@dataclass(frozen=True, slots=True)
class Cite:
    ref: str
    subject_id: str


@dataclass(frozen=True, slots=True)
class ClaimModel:
    claim_id: str
    subject_id: str
    text: str
    citations: tuple[Cite, ...]


def reference_aggregate(
    claims: tuple[ClaimModel, ...], known_refs: frozenset[str]
) -> tuple[ClaimModel, ...]:
    """Keep a claim only if it has citations, all resolve, and none cross subjects."""
    return tuple(
        c
        for c in claims
        if c.citations
        and all(x.ref in known_refs and x.subject_id == c.subject_id for x in c.citations)
    )


def reference_code(ref: str) -> str:
    """Short reference code used by SMS and USSD renderers (resolved in the web audit view)."""
    return "K" + format(sum(ref.encode()) % 0xFFF, "03X")


def reference_render(claims: tuple[ClaimModel, ...], channel: Channel) -> str:
    lines: list[str] = []
    for c in claims:
        if channel in ("sms", "ussd"):
            marks = "".join(f"[{reference_code(x.ref)}]" for x in c.citations)
        else:
            marks = "".join(f"[{x.ref}]" for x in c.citations)
        lines.append(f"{c.text} {marks}")
    return "\n".join(lines)


subject_ids = st.sampled_from(["subj-a", "subj-b", "subj-c"])
refs = st.from_regex(r"\A(evt|tc|kb)-[0-9a-f]{6}\Z")
texts = st.text(alphabet=st.characters(categories=["L", "N", "Zs"]), min_size=1, max_size=60)


@st.composite
def claim_sets(draw: st.DrawFn) -> tuple[tuple[ClaimModel, ...], frozenset[str]]:
    n = draw(st.integers(min_value=0, max_value=8))
    claims: list[ClaimModel] = []
    for i in range(n):
        subject = draw(subject_ids)
        cites = draw(
            st.lists(
                st.builds(Cite, ref=refs, subject_id=st.just(subject) | subject_ids), max_size=4
            )
        )
        claims.append(ClaimModel(f"clm-{i}", subject, draw(texts), tuple(cites)))
    all_refs = sorted({x.ref for c in claims for x in c.citations})
    known = frozenset(draw(st.sets(st.sampled_from(all_refs))) if all_refs else set[str]())
    return tuple(claims), known


ClaimWorld = tuple[tuple[ClaimModel, ...], frozenset[str]]


@given(claim_sets())
def test_c1_every_rendered_claim_has_a_resolvable_citation(world: ClaimWorld) -> None:
    claims, known = world
    for c in reference_aggregate(claims, known):
        assert c.citations
        assert all(x.ref in known for x in c.citations)


@given(claim_sets())
def test_c2_no_cross_subject_citations(world: ClaimWorld) -> None:
    claims, known = world
    for c in reference_aggregate(claims, known):
        assert all(x.subject_id == c.subject_id for x in c.citations)


@given(claim_sets())
def test_c3_unresolvable_claims_are_dropped(world: ClaimWorld) -> None:
    claims, known = world
    kept = {c.claim_id for c in reference_aggregate(claims, known)}
    for c in claims:
        if not c.citations or any(x.ref not in known for x in c.citations):
            assert c.claim_id not in kept


@given(claim_sets(), st.sampled_from(CHANNELS))
def test_c4_renderers_never_remove_citations(world: ClaimWorld, channel: Channel) -> None:
    claims, known = world
    kept = reference_aggregate(claims, known)
    out = reference_render(kept, channel)
    for c in kept:
        for x in c.citations:
            mark = reference_code(x.ref) if channel in ("sms", "ussd") else x.ref
            assert f"[{mark}]" in out


@given(claim_sets())
def test_c5_aggregator_never_invents_claims(world: ClaimWorld) -> None:
    claims, known = world
    assert set(reference_aggregate(claims, known)) <= set(claims)


def test_production_aggregator_matches_reference() -> None:
    """Binds C1 to C5 to the production aggregator and channel renderers once they exist."""
    pytest.importorskip(
        "kinship.skeleton.nodes.aggregator",
        reason="production aggregator lands in Phase 1; reference model covers Phase 0",
    )
    pytest.fail(
        "kinship.skeleton.nodes.aggregator now exists: replace this binding with the production "
        "aggregator and renderers so C1 to C5 run against them (Phase 8 task)."
    )
