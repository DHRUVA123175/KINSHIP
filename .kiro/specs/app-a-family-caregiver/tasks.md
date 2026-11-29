# Tasks: app-a-family-caregiver

# Spec: App A, Family Caregiver Copilot

Status: Accepted (Phase 0). Implemented in `kinship/apps/a_family_caregiver/`.
Source: KINSHIP Master Architecture, sections 1 (App A) and 4.2.6.
Skeleton contract: `skeleton-contract/requirements.md`. Persona: `.kiro/steering/persona-family-caregiver.md`.

## 8. Evaluation criteria

| Area | Metric | Target |
|---|---|---|
| Red-flag recall | Share of red-flag test cases (curated set of 300, reviewed by a clinician) that escalate at or above the labelled level | 100% (release-blocking) |
| Over-escalation | Share of benign cases escalated `URGENT` or higher | at most 10% |
| Citation coverage | Claims with at least one resolvable citation | 100% (release-blocking) |
| Interaction detection | Known interacting pairs flagged, given an interaction source | at least 98% |
| Drift detection | Synthetic 12-week trajectories with injected drift detected within 2 reflections | at least 90% |
| Persona | Blind caregiver panel rating "clear and respectful", 1 to 5 | mean at least 4.3 |
| Latency | p95 first token on web | under 2.5 s |
## 9. Acceptance criteria

1. `python -m kinship.apps.a_family_caregiver` starts the app with all five workers and verifiers registered.
2. The integration test "new med with a known interaction" yields a cited explanation, a flag, and a drafted sibling update awaiting HITL approval.
3. The weekly reflection over a seeded 8-week history surfaces the injected weight drift with citations to the specific `vital_recorded` events.
