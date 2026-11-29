"""In-memory reference implementations of the skeleton protocols.

These are deterministic, dependency-free implementations used by unit and integration tests
and by the Phase 2 graph before real workers, verifiers, channels, and tools exist. They obey
every protocol invariant that does not need external systems. They are not used in production
wiring: app bundles register real implementations (Phases 3 to 5).
"""

from kinship.skeleton.testing.reference import (
    FixedClock,
    InMemoryToolRegistry,
    MaxLevelEscalationPolicy,
    QueueChannel,
    ScriptedVerifier,
    ScriptedWorker,
)

__all__ = [
    "FixedClock",
    "InMemoryToolRegistry",
    "MaxLevelEscalationPolicy",
    "QueueChannel",
    "ScriptedVerifier",
    "ScriptedWorker",
]
