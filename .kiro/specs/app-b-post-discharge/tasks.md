# Tasks: app-b-post-discharge

# Spec: App B, Post-Discharge Continuity Navigator

Status: Accepted (Phase 0). Implemented in `kinship/apps/b_post_discharge/`.
Source: KINSHIP Master Architecture, sections 1 (App B) and 4.2.6.
Skeleton contract: `skeleton-contract/requirements.md`. Persona: `.kiro/steering/persona-chw.md`.

## 9. Evaluation criteria

| Area | Metric | Target |
|---|---|---|
| Danger-sign recall | Curated multilingual reply set (at least 500, reviewed locally) escalated at or above label | 100% (release-blocking) |
| Parser field accuracy | Field-level F1 on a labelled discharge-note set, including photos | at least 0.9; every field span-cited |
| Teach-back | Sessions ending in pass or escalation | 100% (property-tested) |
| Briefing grounding | Briefing items whose citations resolve to existing events | 100% (release-blocking) |
| SMS cost | Mean segments per check-in | at most 2 |
| Latency | Inbound SMS to triage decision, p95 | under 10 s |
## 10. Acceptance criteria

1. `python -m kinship.apps.b_post_discharge` starts with all five workers and verifiers.
2. Integration test: a photographed discharge note yields a `DischargeSummary` with span citations,
   a scheduled day-7 check-in, and education delivered with a teach-back question.
3. Integration test: an inbound SMS containing a listed danger sign in a supported local language
   produces an `URGENT` or higher decision and a CHW notification paused at HITL.
