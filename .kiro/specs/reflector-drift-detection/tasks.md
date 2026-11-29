# Tasks: reflector-drift-detection

# Spec: Reflector and Drift Detection

Status: Accepted (Phase 0). Implemented in `kinship/skeleton/nodes/reflector.py`.
Source: KINSHIP Master Architecture, section 4.2.8 (the signature capability).
Custom agent persona: `.kiro/agents/care-plan-reflector.md`.

## 8. Acceptance criteria

1. Synthetic trajectories with an injected step change of 3 MAD are classified `SIGNAL` within 2 reflections in at least 90% of seeds.
2. Stationary trajectories produce `SIGNAL` in at most 5% of reflections.
3. Property test: the LLM step cannot lower any classification.
4. Every non-`NOISE` finding has an explanation whose citations resolve to events inside the window.
