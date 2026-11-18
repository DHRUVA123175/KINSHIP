# Spec: Verifier Policies

Status: Accepted (Phase 0). Implemented in `kinship/skeleton/policies/verification.py` and
`kinship/apps/*/verifiers/`.
Source: KINSHIP Master Architecture, section 4.2.7. Contract: `Verifier` in `skeleton-contract.md`.
Custom agent persona: `.kiro/agents/verifier-critic.md`.

## 1. Principles

1. One verifier per worker. No monolithic validation agent, and no unverified worker.
2. Independence. A verifier uses a different prompt, temperature 0, and where the worker used a
   tool, re-queries the tool itself instead of trusting the worker's record.
3. Verifiers check; they do not rewrite. Output is a verdict plus defects. The worker fixes.
4. Fail closed. A verifier that errors or times out yields `ESCALATE`, never `PASS`.

## 2. Checks every verifier runs (base class `BaseVerifier`)

| Code | Check | Severity |
|---|---|---|
| `CLAIM_UNCITED` | every claim has at least one citation | blocking |
| `CITATION_UNRESOLVED` | every citation resolves (event exists for this subject, tool-call record exists for this run, KB document and version exist) | blocking |
| `CITATION_MISMATCH` | quoted text appears at the cited locator | blocking |
| `CROSS_SUBJECT_REFERENCE` | no citation points at another subject's data | blocking |
| `DEFECT_REPEATED` | on retry, none of the prior blocking defects recur | blocking |
| `UNSAFE_LANGUAGE` | no diagnosis, prescribing, dose change, or legal advice (safety-rules.md) | blocking |
| `PERSONA_DRIFT` | register and reading level match the persona | warning |

## 3. Per-worker rules

| Verifier | Target worker | App | Specific checks | Max retries | Escalates when |
|---|---|---|---|---|---|
| `MedSafetyVerifier` | `med_safety` | A | Re-normalizes each drug via `rxnorm_lookup`; re-queries the interaction source for every pair in the current list plus the new drug; confirms every interacting pair at moderate or higher has a flag; dose within labelled range or flagged. | 2 | any missed interaction; interaction source unavailable |
| `TriageVerifier` | `symptom_triage` | A | Second-pass classification with a different prompt at temperature 0; deterministic red-flag match against the KB; final level is the max of both passes and the rules. | 1 | the passes disagree by two or more levels |
| `BenefitsNavVerifier` | `benefits_nav` | A | Every eligibility statement cites statute, regulation, or agency manual text with effective date; quoted text present in the document; no "you should appeal"-style advice. | 2 | uncited eligibility claim after retries |
| `FamilyCommsVerifier` | `family_comms` | A | No clinical content beyond what other verified results contain; no new facts; recipient is in the subject's family roster; tone matches family preference. | 2 | recipient not in roster |
| `ReflectionVerifier` | `care_plan_reflector` | A | Every number in the brief equals the drift engine's computed value; every cited event is inside the reflection window; no classification lowered. | 1 | number mismatch after retry |
| `DischargeParserVerifier` | `discharge_parser` | B | Every extracted field has a span citation into the source document; medication names normalize; doses and durations parse; danger signs map to KB codes or are marked unmapped. | 2 | OCR confidence below 0.6 on a medication field |
| `TeachBackVerifier` | `health_educator` | B | Rescores the reply against the rubric independently; checks the re-teach used a lower literacy level; checks message length per channel budget. | 2 (one per re-teach) | second failed re-teach (raises `TeachBackFailure`) |
| `AdherenceVerifier` | `adherence_monitor` | B | Missed-dose counts recomputed from `dose_reported` events; check-in schedule matches the hook offsets. | 1 | count mismatch |
| `TriageVerifier` (B instance) | `danger_sign_triage` | B | As App A, using the patient's discharge danger signs plus the KB general list, in the patient's language. | 1 | the passes disagree by two or more levels |
| `CHWBriefingVerifier` | `chw_briefing` | B | Every briefing item cites events that exist in the log for this subject (anti-hallucination); priority order matches escalation levels; no item older than the window without a reason. | 2 | any unresolved citation after retries |

## 4. Retry loop

```
attempt = 1
loop:
    result = await worker.run(ctx(attempt, prior_defects), state)
    v = await verifier.verify(result, state)
    if v.verdict is PASS: accept(result); break
    if v.verdict is ESCALATE or attempt > verifier.max_retries:
        interrupt(VerificationExhausted(result, v)); break
    prior_defects = v.defects; attempt += 1
```

Each iteration is recorded as a `verification_recorded` event. Retries share the step's token budget.

## 5. Pre-escalation verification

Every `EscalationDecision` passes `escalation_verifier` before the HITL gate (hook
`pre-escalation-verify.hook.yml`). It rebuilds the decision from cited evidence with an independent
prompt. If it agrees or raises the level, the higher level stands. If it would lower the level, the
original stands and both views go to the human.

## 6. Acceptance criteria

1. Startup fails if any roster worker lacks a verifier (`RosterIncompleteError`).
2. A verifier that raises produces `ESCALATE` (tested with a fault-injected tool).
3. `MedSafetyVerifier` catches a seeded missed interaction in 100% of PBT cases (`.kiro/pbt/med-safety-properties.py`).
4. `CHWBriefingVerifier` rejects any briefing citing a nonexistent event (`.kiro/pbt/citation-properties.py`).
