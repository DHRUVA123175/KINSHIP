"""Seed synthetic demo subjects for both apps through ``MemoryBackend.append``.

Phase 0 stub. The seeder needs the event log and derived-state reducers from Phase 1, so it
exits non-zero with a clear message instead of pretending to succeed. All seed data will be
synthetic (``.kiro/steering/safety-rules.md``, rule 7).
"""

import sys

if __name__ == "__main__":
    sys.exit("seed_demo: not available until the Phase 1 memory backend exists")
