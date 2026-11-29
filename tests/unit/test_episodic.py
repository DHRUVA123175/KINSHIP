"""Episodic memory: semantic recall, subject isolation, source-event rule, embedding cache.

Spec: .kiro/specs/memory-tiers/requirements.md, section 5.
"""

from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path

import pytest

from kinship.skeleton.contracts import EpisodicMemory
from kinship.skeleton.errors import CrossSubjectReferenceError, EpisodicSourceError
from kinship.skeleton.memory.backend import KinshipMemory
from kinship.skeleton.memory.episodic import (
    CachedEmbedder,
    ChromaVectorStore,
    EpisodicStore,
    MiniLMEmbedder,
)
from kinship.skeleton.types import SubjectId, new_event_id, new_subject_id
from tests.support import SYSTEM, T0, HashingEmbedder, audit, make_event, make_subject

MODEL_CACHE = Path.home() / ".cache" / "chroma" / "onnx_models" / "all-MiniLM-L6-v2"


async def _seed(
    memory: KinshipMemory, subject_id: SubjectId, texts: list[str]
) -> list[EpisodicMemory]:
    """Append one event per text and index it as an episodic memory, a day apart."""
    written: list[EpisodicMemory] = []
    for i, text in enumerate(texts):
        at = T0 + timedelta(days=i)
        event_id = await memory.append_event(make_event(subject_id, at=at, payload={"text": text}))
        memory_ = EpisodicMemory(
            subject_id=subject_id,
            source_event_id=event_id,
            event_type="symptom_reported",
            text=text,
            occurred_at=at,
        )
        await memory.write_episodic(memory_)
        written.append(memory_)
    return written


@pytest.mark.skipif(
    not MODEL_CACHE.exists() and not os.environ.get("CI"),
    reason="run `make models` to fetch MiniLM once (CI always runs this test)",
)
async def test_minilm_recall_ranks_the_semantically_similar_memory_first(tmp_path: Path) -> None:
    store = EpisodicStore(MiniLMEmbedder(), ChromaVectorStore(tmp_path / "chroma", "semantic"))
    subject_id = new_subject_id()
    texts = {
        "dizzy": "She felt dizzy and had to sit down after getting out of bed.",
        "invoice": "The pharmacy invoice for October was paid by card.",
        "garden": "We spent the afternoon planting tomatoes in the garden.",
    }
    ids = {}
    for i, (key, text) in enumerate(texts.items()):
        mem = EpisodicMemory(
            subject_id=subject_id,
            source_event_id=new_event_id(),
            event_type="symptom_reported",
            text=text,
            occurred_at=T0 + timedelta(days=i),
        )
        ids[key] = await store.write_episodic(mem)

    results = await store.recall_episodic("lightheaded when standing up", subject_id, k=3)

    assert results[0].memory_id == ids["dizzy"]
    scores = [r.score or 0.0 for r in results]
    assert scores == sorted(scores, reverse=True)
    assert scores[0] - scores[1] > 0.2


async def test_recall_is_isolated_per_subject(memory: KinshipMemory) -> None:
    a, b = make_subject(), make_subject()
    for s in (a, b):
        await memory.create_subject(s, source=SYSTEM, audit=audit())
    await _seed(memory, a.subject_id, ["ankle swelling in the evening"])
    await _seed(memory, b.subject_id, ["ankle swelling in the evening", "swelling again"])

    results = await memory.recall_episodic("ankle swelling", a.subject_id, k=10)

    assert len(results) == 1
    assert {r.subject_id for r in results} == {a.subject_id}


async def test_recall_orders_by_similarity(memory: KinshipMemory) -> None:
    subject = make_subject()
    await memory.create_subject(subject, source=SYSTEM, audit=audit())
    written = await _seed(
        memory,
        subject.subject_id,
        ["blood pressure reading taken", "ankle swelling reported", "ankle swelling worse today"],
    )

    results = await memory.recall_episodic("ankle swelling worse", subject.subject_id, k=3)

    assert results[0].memory_id == written[2].memory_id
    assert results[-1].memory_id == written[0].memory_id
    assert all(r.score is not None for r in results)


async def test_memory_must_point_at_an_existing_event_of_the_subject(
    memory: KinshipMemory,
) -> None:
    mine, theirs = make_subject(), make_subject()
    for s in (mine, theirs):
        await memory.create_subject(s, source=SYSTEM, audit=audit())
    their_event = await memory.append_event(make_event(theirs.subject_id))

    def mem(source: object, event_type: str = "symptom_reported") -> EpisodicMemory:
        return EpisodicMemory.model_validate(
            {
                "subject_id": mine.subject_id,
                "source_event_id": source,
                "event_type": event_type,
                "text": "synthetic",
                "occurred_at": T0,
            }
        )

    with pytest.raises(EpisodicSourceError):
        await memory.write_episodic(mem(new_event_id()))
    with pytest.raises(CrossSubjectReferenceError):
        await memory.write_episodic(mem(their_event))
    own_event = await memory.append_event(make_event(mine.subject_id))
    with pytest.raises(EpisodicSourceError):
        await memory.write_episodic(mem(own_event, event_type="vital_recorded"))


async def test_recall_by_subject_is_newest_first(memory: KinshipMemory) -> None:
    subject = make_subject()
    await memory.create_subject(subject, source=SYSTEM, audit=audit())
    written = await _seed(memory, subject.subject_id, ["first", "second", "third"])

    recent = await memory.episodic.recall_by_subject(subject.subject_id, limit=2)

    assert [m.memory_id for m in recent] == [written[2].memory_id, written[1].memory_id]


async def test_load_subject_assembles_all_tiers(memory: KinshipMemory) -> None:
    subject = make_subject()
    await memory.create_subject(subject, source=SYSTEM, audit=audit())
    await _seed(memory, subject.subject_id, ["ankle swelling reported", "slept well"])

    state = await memory.load_subject(subject.subject_id, recall_query="swelling")

    assert state.subject == subject
    assert state.derived.version == 0
    assert len(state.recent_events) == 3
    assert state.recalled[0].text == "ankle swelling reported"


async def test_cached_embedder_reuses_vectors_and_stays_bounded() -> None:
    inner = HashingEmbedder()
    cached = CachedEmbedder(inner, max_entries=2)

    first = await cached.embed(["alpha", "beta"])
    again = await cached.embed(["alpha", "beta"])
    await cached.embed(["gamma"])

    assert first == again
    assert inner.calls == 2
    assert cached.hits == 2
    assert cached.misses == 3
    assert cached.size == 2


async def test_empty_query_returns_nothing(memory: KinshipMemory) -> None:
    assert await memory.recall_episodic("   ", new_subject_id()) == []
