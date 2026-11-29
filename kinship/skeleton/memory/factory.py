"""Build memory backends from settings. The dev/prod switch lives here and nowhere else.

``make_memory_backend`` returns ``KinshipMemory`` (a ``MemoryBackend``). The caller owns it and
must ``await backend.close()`` on shutdown.
"""

from __future__ import annotations

from kinship.config import Settings
from kinship.skeleton.memory.backend import KinshipMemory
from kinship.skeleton.memory.database import Database
from kinship.skeleton.memory.derived_state import DerivedStateStore
from kinship.skeleton.memory.episodic import (
    CachedEmbedder,
    ChromaVectorStore,
    Embedder,
    EpisodicStore,
    MiniLMEmbedder,
    PgVectorStore,
    VectorStore,
)
from kinship.skeleton.memory.event_log import EventLog
from kinship.skeleton.types import Clock, SystemClock


def make_embedder(config: Settings) -> Embedder:
    base = MiniLMEmbedder()
    if config.embedding_cache_size == 0:
        return base
    return CachedEmbedder(base, max_entries=config.embedding_cache_size)


def make_episodic_store(
    config: Settings, *, db: Database | None = None, embedder: Embedder | None = None
) -> EpisodicStore:
    """Chroma in dev and test, pgvector in prod. pgvector needs the shared ``db``."""
    embedder = embedder or make_embedder(config)
    vectors: VectorStore
    if config.vector_backend == "pgvector":
        if db is None:
            msg = "pgvector episodic store requires a Database"
            raise ValueError(msg)
        vectors = PgVectorStore(db, model_id=embedder.model_id)
    else:
        vectors = ChromaVectorStore(config.chroma_path, config.chroma_collection)
    return EpisodicStore(embedder, vectors)


def make_memory_backend(
    config: Settings, *, clock: Clock | None = None, embedder: Embedder | None = None
) -> KinshipMemory:
    clock = clock or SystemClock()
    db = Database(config.database_url, echo=config.database_echo)
    events = EventLog(db, clock)
    derived = DerivedStateStore(db, events, clock)
    episodic = make_episodic_store(config, db=db, embedder=embedder)
    return KinshipMemory(db=db, events=events, derived=derived, episodic=episodic)
