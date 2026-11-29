# Design: verifier-policies

# Spec: Verifier Policies

Status: Accepted (Phase 0). Implemented in `kinship/skeleton/policies/verification.py` and
`kinship/apps/*/verifiers/`.
Source: KINSHIP Master Architecture, section 4.2.7. Contract: `Verifier` in `skeleton-contract/requirements.md`.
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
