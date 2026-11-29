# Tasks: verifier-policies

# Spec: Verifier Policies

Status: Accepted (Phase 0). Implemented in `kinship/skeleton/policies/verification.py` and
`kinship/apps/*/verifiers/`.
Source: KINSHIP Master Architecture, section 4.2.7. Contract: `Verifier` in `skeleton-contract/requirements.md`.
Custom agent persona: `.kiro/agents/verifier-critic.md`.

## 6. Acceptance criteria

1. Startup fails if any roster worker lacks a verifier (`RosterIncompleteError`).
2. A verifier that raises produces `ESCALATE` (tested with a fault-injected tool).
3. `MedSafetyVerifier` catches a seeded missed interaction in 100% of PBT cases (`.kiro/pbt/med-safety-properties.py`).
4. `CHWBriefingVerifier` rejects any briefing citing a nonexistent event (`.kiro/pbt/citation-properties.py`).
