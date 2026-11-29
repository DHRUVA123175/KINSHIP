"""Episodic memory: semantic recall over one subject's past events.

Spec: .kiro/specs/memory-tiers/requirements.md, section 5.

Layers, each behind a protocol so the dev/prod swap is one factory line:

* ``Embedder``: text to unit vectors. ``MiniLMEmbedder`` runs ``all-MiniLM-L6-v2`` locally
  through the ONNX build bundled with chromadb (no API call, no PyTorch). ``CachedEmbedder``
  adds a bounded LRU cache keyed by text hash.
* ``VectorStore``: ``ChromaVectorStore`` (dev, on-disk chromadb) or ``PgVectorStore`` (prod,
  pgvector). Both filter by ``subject_id`` inside the store query, never after it.
* ``EpisodicStore``: write and recall ``EpisodicMemory`` values.

chromadb and ONNX are synchronous libraries, so their calls run in ``asyncio.to_thread``.
"""

from __future__ import annotations

import asyncio
import hashlib
from collections import OrderedDict
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast, runtime_checkable
from uuid import UUID

import numpy as np
from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, String, Text, Uuid, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from kinship.log import get_logger, operation
from kinship.skeleton.contracts import EpisodicMemory
from kinship.skeleton.types import EventId, MemoryId, SubjectId

if TYPE_CHECKING:
    from chromadb import Collection
    from chromadb.api import ClientAPI
    from chromadb.api.types import Metadata

    from kinship.skeleton.memory.database import Database

log = get_logger(__name__)

MINILM_DIMENSIONS = 384
MAX_RECALL = 50


# =========================================================================== embedders
@runtime_checkable
class Embedder(Protocol):
    """Turns texts into L2-normalized vectors of ``dimensions`` floats."""

    @property
    def model_id(self) -> str: ...
    @property
    def dimensions(self) -> int: ...

    async def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


def _normalize(rows: np.ndarray) -> list[list[float]]:
    norms = np.linalg.norm(rows, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return cast("list[list[float]]", (rows / norms).astype(np.float64).tolist())


class MiniLMEmbedder:
    """``sentence-transformers/all-MiniLM-L6-v2`` via chromadb's bundled ONNX runtime.

    The model (about 80 MB) is downloaded once to ``~/.cache/chroma/onnx_models`` by
    ``make models``; after that it runs fully offline.
    """

    def __init__(self) -> None:
        from chromadb.utils.embedding_functions.onnx_mini_lm_l6_v2 import (  # noqa: PLC0415
            ONNXMiniLM_L6_V2,
        )

        self._fn = ONNXMiniLM_L6_V2()
        self._lock = asyncio.Lock()  # ONNX sessions are not guaranteed thread-safe

    @property
    def model_id(self) -> str:
        return "sentence-transformers/all-MiniLM-L6-v2"

    @property
    def dimensions(self) -> int:
        return MINILM_DIMENSIONS

    def _embed_sync(self, texts: list[str]) -> list[list[float]]:
        raw = self._fn(texts)
        return _normalize(np.asarray(raw, dtype=np.float64))

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        async with self._lock:
            return await asyncio.to_thread(self._embed_sync, list(texts))


class CachedEmbedder:
    """Bounded LRU cache in front of another embedder, keyed by sha256(model_id, text)."""

    def __init__(self, inner: Embedder, *, max_entries: int) -> None:
        self._inner = inner
        self._max = max_entries
        self._cache: OrderedDict[str, list[float]] = OrderedDict()
        self.hits = 0
        self.misses = 0

    @property
    def model_id(self) -> str:
        return self._inner.model_id

    @property
    def dimensions(self) -> int:
        return self._inner.dimensions

    @property
    def size(self) -> int:
        """Number of cached vectors (never more than ``max_entries``)."""
        return len(self._cache)

    def _key(self, text: str) -> str:
        return hashlib.sha256(f"{self.model_id}\x00{text}".encode()).hexdigest()

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        keys = [self._key(t) for t in texts]
        missing = list(dict.fromkeys(k for k in keys if k not in self._cache))
        self.hits += len(keys) - sum(1 for k in keys if k in missing)
        self.misses += len(missing)
        if missing:
            by_key = {self._key(t): t for t in texts}
            vectors = await self._inner.embed([by_key[k] for k in missing])
            for key, vec in zip(missing, vectors, strict=True):
                self._cache[key] = vec
        result: list[list[float]] = []
        for key in keys:
            self._cache.move_to_end(key)
            result.append(self._cache[key])
        while len(self._cache) > self._max:
            self._cache.popitem(last=False)
        return result


# =========================================================================== vector stores
@runtime_checkable
class VectorStore(Protocol):
    """Subject-scoped vector index. Similarity is cosine, higher is closer."""

    async def upsert(self, memory: EpisodicMemory, vector: Sequence[float]) -> None: ...
    async def query(
        self, subject_id: SubjectId, vector: Sequence[float], k: int
    ) -> list[EpisodicMemory]: ...
    async def list_by_subject(self, subject_id: SubjectId, limit: int) -> list[EpisodicMemory]: ...
    async def close(self) -> None: ...


def _memory_metadata(memory: EpisodicMemory) -> Metadata:
    return {
        "subject_id": str(memory.subject_id),
        "source_event_id": str(memory.source_event_id),
        "event_type": memory.event_type,
        "occurred_at": memory.occurred_at.isoformat(),
        "occurred_at_ts": memory.occurred_at.timestamp(),
    }


def _memory_from_chroma(
    memory_id: str, document: str | None, meta: Metadata | None, score: float | None
) -> EpisodicMemory:
    if document is None or meta is None:
        msg = f"chroma row {memory_id} is missing its document or metadata"
        raise ValueError(msg)
    return EpisodicMemory(
        memory_id=MemoryId(UUID(memory_id)),
        subject_id=SubjectId(UUID(str(meta["subject_id"]))),
        source_event_id=EventId(UUID(str(meta["source_event_id"]))),
        event_type=str(meta["event_type"]),
        text=document,
        occurred_at=datetime.fromisoformat(str(meta["occurred_at"])),
        score=None if score is None else max(-1.0, min(1.0, score)),
    )


class ChromaVectorStore:
    """Development store: an on-disk chromadb collection with cosine distance."""

    def __init__(self, path: Path, collection: str) -> None:
        import chromadb  # noqa: PLC0415 - heavy import, only needed for the dev backend
        from chromadb.config import Settings as ChromaSettings  # noqa: PLC0415

        path.mkdir(parents=True, exist_ok=True)
        self._client: ClientAPI = chromadb.PersistentClient(
            path=str(path), settings=ChromaSettings(anonymized_telemetry=False)
        )
        self._collection: Collection = self._client.get_or_create_collection(
            collection, configuration={"hnsw": {"space": "cosine"}}, embedding_function=None
        )

    async def upsert(self, memory: EpisodicMemory, vector: Sequence[float]) -> None:
        await asyncio.to_thread(
            self._collection.upsert,
            ids=[str(memory.memory_id)],
            embeddings=[list(vector)],
            documents=[memory.text],
            metadatas=[_memory_metadata(memory)],
        )

    async def query(
        self, subject_id: SubjectId, vector: Sequence[float], k: int
    ) -> list[EpisodicMemory]:
        res = await asyncio.to_thread(
            self._collection.query,
            query_embeddings=[list(vector)],
            n_results=k,
            where={"subject_id": str(subject_id)},
            include=["documents", "metadatas", "distances"],
        )
        ids = res["ids"][0]
        docs = (res["documents"] or [[]])[0]
        metas = (res["metadatas"] or [[]])[0]
        dists = (res["distances"] or [[]])[0]
        return [
            _memory_from_chroma(i, d, m, 1.0 - dist)
            for i, d, m, dist in zip(ids, docs, metas, dists, strict=True)
        ]

    async def list_by_subject(self, subject_id: SubjectId, limit: int) -> list[EpisodicMemory]:
        res = await asyncio.to_thread(
            self._collection.get,
            where={"subject_id": str(subject_id)},
            include=["documents", "metadatas"],
        )
        docs = res["documents"] or []
        metas = res["metadatas"] or []
        memories = [
            _memory_from_chroma(i, d, m, None)
            for i, d, m in zip(res["ids"], docs, metas, strict=True)
        ]
        memories.sort(key=lambda m: m.occurred_at, reverse=True)
        return memories[:limit]

    async def close(self) -> None:
        return None


class _PgBase(DeclarativeBase):
    """Separate metadata: this table exists only on Postgres (created by migration 0001)."""


class EpisodicRow(_PgBase):
    __tablename__ = "episodic_memories"

    memory_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    subject_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), index=True)
    source_event_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True))
    event_type: Mapped[str] = mapped_column(String(64))
    text: Mapped[str] = mapped_column(Text)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    model_id: Mapped[str] = mapped_column(String(200))
    embedding: Mapped[list[float]] = mapped_column(Vector(MINILM_DIMENSIONS))


class PgVectorStore:
    """Production store: pgvector table ``episodic_memories`` with cosine distance."""

    def __init__(self, db: Database, *, model_id: str) -> None:
        self._db = db
        self._model_id = model_id

    async def upsert(self, memory: EpisodicMemory, vector: Sequence[float]) -> None:
        async with self._db.write() as session:
            await session.merge(
                EpisodicRow(
                    memory_id=memory.memory_id,
                    subject_id=memory.subject_id,
                    source_event_id=memory.source_event_id,
                    event_type=memory.event_type,
                    text=memory.text,
                    occurred_at=memory.occurred_at,
                    model_id=self._model_id,
                    embedding=list(vector),
                )
            )

    async def query(
        self, subject_id: SubjectId, vector: Sequence[float], k: int
    ) -> list[EpisodicMemory]:
        distance = EpisodicRow.embedding.cosine_distance(list(vector)).label("distance")
        stmt = (
            select(EpisodicRow, distance)
            .where(EpisodicRow.subject_id == subject_id)
            .order_by(distance)
            .limit(k)
        )
        async with self._db.read() as session:
            rows = (await session.execute(stmt)).all()
        return [_memory_from_row(row[0], 1.0 - float(row[1])) for row in rows]

    async def list_by_subject(self, subject_id: SubjectId, limit: int) -> list[EpisodicMemory]:
        stmt = (
            select(EpisodicRow)
            .where(EpisodicRow.subject_id == subject_id)
            .order_by(EpisodicRow.occurred_at.desc())
            .limit(limit)
        )
        async with self._db.read() as session:
            rows = (await session.scalars(stmt)).all()
        return [_memory_from_row(r, None) for r in rows]

    async def close(self) -> None:
        return None


def _memory_from_row(row: EpisodicRow, score: float | None) -> EpisodicMemory:
    return EpisodicMemory(
        memory_id=MemoryId(row.memory_id),
        subject_id=SubjectId(row.subject_id),
        source_event_id=EventId(row.source_event_id),
        event_type=row.event_type,
        text=row.text,
        occurred_at=row.occurred_at,
        score=None if score is None else max(-1.0, min(1.0, score)),
    )


# =========================================================================== episodic store
class EpisodicStore:
    """Writes and recalls episodic memories for one deployment."""

    def __init__(self, embedder: Embedder, vectors: VectorStore) -> None:
        self._embedder = embedder
        self._vectors = vectors

    @property
    def embedder(self) -> Embedder:
        return self._embedder

    async def write_episodic(self, memory: EpisodicMemory) -> MemoryId:
        """Embed and index ``memory``. Re-writing the same ``memory_id`` replaces it."""
        with operation(
            log,
            "episodic.write",
            subject_id=str(memory.subject_id),
            memory_id=str(memory.memory_id),
            source_event_id=str(memory.source_event_id),
        ):
            [vector] = await self._embedder.embed([memory.text])
            await self._vectors.upsert(memory.model_copy(update={"score": None}), vector)
            return memory.memory_id

    async def recall_episodic(
        self, query: str, subject_id: SubjectId, k: int = 8
    ) -> list[EpisodicMemory]:
        """Top ``k`` memories for ``subject_id``, most similar first, with ``score`` set."""
        k = max(1, min(k, MAX_RECALL))
        with operation(log, "episodic.recall", subject_id=str(subject_id), k=k) as result:
            if not query.strip():
                return []
            [vector] = await self._embedder.embed([query])
            memories = await self._vectors.query(subject_id, vector, k)
            leaked = [m for m in memories if m.subject_id != subject_id]
            if leaked:  # defense in depth; the store filters by subject already
                log.error("episodic_cross_subject_result", subject_id=str(subject_id))
                memories = [m for m in memories if m.subject_id == subject_id]
            result["count"] = len(memories)
            return sorted(memories, key=lambda m: m.score or 0.0, reverse=True)

    async def recall_by_subject(
        self, subject_id: SubjectId, *, limit: int = 20
    ) -> list[EpisodicMemory]:
        """Most recent memories for a subject, newest first (no query)."""
        limit = max(1, min(limit, MAX_RECALL))
        with operation(log, "episodic.recall_by_subject", subject_id=str(subject_id)) as result:
            memories = await self._vectors.list_by_subject(subject_id, limit)
            result["count"] = len(memories)
            return memories

    async def close(self) -> None:
        await self._vectors.close()
