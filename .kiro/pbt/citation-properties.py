"""Property suite: citation invariants, bound to the production citation builder.

Spec: .kiro/steering/citation-policy.md, .kiro/specs/outer-graph/requirements.md (section 5).

Properties:
    C1  Every rendered user-facing claim has at least one citation, and every citation it carries
        resolves: an event in this subject's event log, a tool call recorded for this subject, or a
        knowledge-base document at that exact version (and quote, when one is given).
    C2  No rendered claim cites another subject's event or tool call.
    C3  Claims with any unresolvable citation are dropped, never rendered and never fatal to the
        turn; claims whose citations all resolve are always kept.
    C4  The rendered text carries the reference code of every citation of every kept claim.
    C5  The builder never invents claims: rendered claims are a subset of its input.

The world holds two synthetic subjects with their own event logs and tool-call records, the
reviewed App A benefits document, and adversarial references: unknown ids, wrong document
versions and anchors, non-matching quotes, another app's namespace, and paths that try to leave
the knowledge base. Findings: .kiro/pbt/FINDINGS.md.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import cast
from uuid import UUID

from hypothesis import given, settings
from hypothesis import strategies as st
from langchain_core.language_models.fake_chat_models import FakeListChatModel

from kinship.apps.worker_support import make_mock_tool_registry
from kinship.skeleton.contracts import (
    Citation,
    CitationSource,
    Claim,
    ClaimKind,
    MemoryBackend,
    StoredEvent,
)
from kinship.skeleton.knowledge.loader import KBLoader
from kinship.skeleton.nodes.citation_builder import citation_builder, citation_code
from kinship.skeleton.nodes.common import GraphConfig, KinshipState
from kinship.skeleton.testing import FixedClock, InMemoryToolRegistry, QueueChannel
from kinship.skeleton.testing.pbt import T0, run, stored_event
from kinship.skeleton.types import (
    EventId,
    SubjectId,
    ToolCallId,
    new_event_id,
    new_run_id,
    new_subject_id,
)

APP = "a_family_caregiver"
KB = KBLoader()
DOC = "kb://a_family_caregiver/benefits/phase3@1"
GOOD_DOCS = (f"{DOC}#part-a", f"{DOC}#part-b", f"{DOC}#medicaid", DOC)
BAD_DOCS = (
    "kb://a_family_caregiver/benefits/phase3@999#part-a",  # wrong version
    f"{DOC}#no-such-anchor",
    "kb://a_family_caregiver/nope@1",
    "kb://b_post_discharge/benefits/phase3@1#part-a",  # another app's namespace
    "kb://a_family_caregiver/../../../../README@1",  # path traversal out of the KB
    "kb://a_family_caregiver/documents/../../../../../README@1",
)


@dataclass
class FakeMemory:
    """Only what the citation builder reads: events by id."""

    events: dict[EventId, StoredEvent] = field(default_factory=dict[EventId, StoredEvent])

    async def get_event(self, event_id: EventId) -> StoredEvent | None:
        return self.events.get(event_id)


@dataclass(frozen=True, slots=True)
class World:
    me: SubjectId
    memory: FakeMemory
    tools: InMemoryToolRegistry
    claims: tuple[Claim, ...]
    resolvable: frozenset[str]  # claim ids whose citations all resolve for ``me``


def _cite(source: CitationSource, ref: str, quote: str | None = None) -> Citation:
    return Citation(source=source, ref=ref, retrieved_at=T0, quote=quote)


async def _tool_calls(tools: InMemoryToolRegistry, subject: SubjectId, n: int) -> list[str]:
    run_id = new_run_id()
    refs: list[str] = []
    for i in range(n):
        record = await tools.call(
            "vec_recall",
            {"query": f"pbt {i}"},
            run_id=run_id,
            subject_id=subject,
            idempotency_key=f"pbt:{subject}:{i}",
        )
        refs.append(str(record.tool_call_id))
    return refs


@st.composite
def worlds(draw: st.DrawFn) -> World:
    me, other = new_subject_id(), new_subject_id()
    memory = FakeMemory()
    mine: list[str] = []
    theirs: list[str] = []
    owners = [me] * draw(st.integers(1, 4)) + [other] * draw(st.integers(1, 3))
    for seq, owner in enumerate(owners):
        event = stored_event(owner, seq=seq + 2, payload={"text": f"synthetic note {seq}"})
        memory.events[event.event_id] = event
        (mine if owner == me else theirs).append(str(event.event_id))
    tools = make_mock_tool_registry()
    my_calls = run(_tool_calls(tools, me, draw(st.integers(0, 2))))
    their_calls = run(_tool_calls(tools, other, draw(st.integers(1, 2))))

    good = (
        [_cite(CitationSource.EVENT, ref) for ref in mine]
        + [_cite(CitationSource.EVENT, mine[0], quote="synthetic note")]
        + [_cite(CitationSource.TOOL_CALL, ref) for ref in my_calls]
        + [_cite(CitationSource.DOCUMENT, ref) for ref in GOOD_DOCS]
    )
    bad = (
        [_cite(CitationSource.EVENT, ref) for ref in theirs]
        + [_cite(CitationSource.EVENT, str(new_event_id()))]
        + [_cite(CitationSource.EVENT, mine[0], quote="text that is not in the event")]
        + [_cite(CitationSource.TOOL_CALL, ref) for ref in their_calls]
        + [_cite(CitationSource.TOOL_CALL, str(UUID(int=7)))]
        + [_cite(CitationSource.DOCUMENT, ref) for ref in BAD_DOCS]
        + [_cite(CitationSource.DOCUMENT, GOOD_DOCS[0], quote="words not in the document")]
    )
    claims: list[Claim] = []
    resolvable: set[str] = set()
    for i in range(draw(st.integers(1, 6))):
        n_good = draw(st.integers(0, 3))
        n_bad = draw(st.integers(0 if n_good else 1, 2))
        citations = [draw(st.sampled_from(good)) for _ in range(n_good)] + [
            draw(st.sampled_from(bad)) for _ in range(n_bad)
        ]
        claim = Claim(
            kind=ClaimKind.OBSERVATION,
            text=f"Synthetic claim {i}.",
            citations=tuple(draw(st.permutations(citations))),
            confidence=1.0,
        )
        claims.append(claim)
        if n_bad == 0:
            resolvable.add(str(claim.claim_id))
    return World(me, memory, tools, tuple(claims), frozenset(resolvable))


def build(world: World) -> dict[str, object]:
    config = GraphConfig(
        app_id=APP,
        memory=cast("MemoryBackend", world.memory),
        workers={},
        tools=world.tools,
        channel=QueueChannel("web"),
        llm=FakeListChatModel(responses=["plan"]),
        clock=FixedClock(T0),
        knowledge=KB,
    )
    state: KinshipState = {
        "run_id": new_run_id(),
        "subject_id": world.me,
        "aggregated_output": world.claims,
    }
    return run(citation_builder(state, config))


def rendered(update: dict[str, object]) -> Sequence[Claim]:
    return cast("Sequence[Claim]", update.get("aggregated_output") or ())


# ---------------------------------------------------------------------------- properties
@settings(max_examples=200, deadline=None)
@given(worlds())
def test_c1_every_rendered_claim_has_a_resolvable_citation(world: World) -> None:
    for claim in rendered(build(world)):
        assert claim.citations
        assert str(claim.claim_id) in world.resolvable, f"unresolvable claim rendered: {claim}"


@settings(max_examples=200, deadline=None)
@given(worlds())
def test_c2_no_cross_subject_citations(world: World) -> None:
    for claim in rendered(build(world)):
        for citation in claim.citations:
            if citation.source is CitationSource.EVENT:
                event = world.memory.events[EventId(UUID(citation.ref))]
                assert event.subject_id == world.me
            if citation.source is CitationSource.TOOL_CALL:
                record = run(world.tools.get_record(ToolCallId(citation.ref_uuid())))
                assert record is not None
                assert record.subject_id == world.me


@settings(max_examples=200, deadline=None)
@given(worlds())
def test_c3_unresolvable_claims_are_dropped_and_resolvable_ones_kept(world: World) -> None:
    kept = {str(c.claim_id) for c in rendered(build(world))}
    assert kept == set(world.resolvable)


@settings(max_examples=200, deadline=None)
@given(worlds())
def test_c4_rendered_text_keeps_every_citation_code(world: World) -> None:
    update = build(world)
    text = str(update.get("response_text", ""))
    for claim in rendered(update):
        for citation in claim.citations:
            assert f"[{citation_code(citation.ref)}]" in text


@settings(max_examples=200, deadline=None)
@given(worlds())
def test_c5_the_builder_never_invents_claims(world: World) -> None:
    given_ids = {str(c.claim_id) for c in world.claims}
    assert {str(c.claim_id) for c in rendered(build(world))} <= given_ids
