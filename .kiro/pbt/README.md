# Property-Based Testing in KINSHIP

KINSHIP makes claims about safety that example-based tests cannot back up on their own. "A red
flag always escalates" is a statement about every possible combination of signals, not the five
we thought to write down. Property-based testing (PBT) with Hypothesis checks such statements
against thousands of generated inputs and, when one fails, shrinks it to the smallest input that
still breaks the rule. This directory holds the property suites for the four invariants that
are release-blocking.

## What is tested

| File | Invariants | Spec |
|---|---|---|
| `triage-invariants.py` | P1 a red flag escalates at or above its KB level; P2 adding a signal never lowers the level; P3 an LLM cannot lower a rule-set level; P4 signal order is irrelevant; P5 EMERGENCY carries an ungated safety message | `specs/skeleton-contract.md` section 9, `steering/escalation-policy.md` |
| `teach-back-properties.py` | T1 every session ends passed or escalated; T2 at most 3 attempts; T3 a passing session ends at its best score; T4 literacy steps down one level per re-teach; T5 escalation happens exactly when the second re-teach fails | `specs/app-b-post-discharge.md` section 5 |
| `med-safety-properties.py` | M1 every interacting pair at moderate or higher is flagged; M2 list order is irrelevant; M3 adding a drug never removes a flag; M4 unresolved drugs mean INSUFFICIENT_DATA; M5 the verifier catches a dropped flag | `specs/app-a-family-caregiver.md`, `specs/verifier-policies.md` |
| `citation-properties.py` | C1 every rendered claim has a resolvable citation; C2 no cross-subject citations; C3 unresolvable claims are dropped; C4 no channel renderer removes a citation; C5 the aggregator never invents claims | `steering/citation-policy.md`, `specs/outer-graph.md` |

## How the suites are structured

Each file has three parts:

1. **Strategies.** Hypothesis generators for the domain: signal sets with random rule and LLM
   levels, patient score streams that can go up or down, synthetic medication lists with random
   interaction tables, claim sets with random citations across several subjects.
2. **A reference model.** A small, executable restatement of the spec rule (`reference_decide`,
   `reference_run_session`, `reference_check`, `reference_aggregate`). The properties are first
   proven against this model, which pins down exactly what the spec means before any production
   code exists.
3. **A production binding.** `test_production_*` uses `pytest.importorskip` on the production
   module. Until that module exists the binding skips with a reason. The moment the module lands,
   the binding fails on purpose, telling the implementer to wire the same strategies to the real
   code. A missing binding cannot go unnoticed.

The production-backed suites move to `tests/pbt/` in Phase 8 and import the real policy, worker,
verifier, and aggregator classes with fake tools injected through the protocols.

## Data rules

All identifiers are synthetic (`SYN_FLAG_ABC`, `syn-0001`, `subj-a`). No real drug pairs,
danger signs, or thresholds appear here, because clinical content must come from the reviewed
knowledge base with citations (`steering/safety-rules.md`, rule 9).

## How to run

```bash
make pbt                                   # all suites, dev profile (200 examples each)
HYPOTHESIS_PROFILE=ci make pbt             # 1000 examples, derandomized (what CI runs)
uv run pytest ".kiro/pbt/triage-invariants.py" -v
```

The file names contain hyphens and do not match pytest's `test_*.py` pattern, so they are always
passed to pytest explicitly; the Makefile and CI do this. Profiles are registered in `conftest.py`.

## When a property fails

Hypothesis prints the shrunk counterexample and stores it in `.hypothesis/` so the next run
replays it first. Decide which of three things is wrong (the code, the property, or the spec),
fix that one, and add the counterexample as an `@example(...)` so it is pinned forever. A
property is never weakened to make a failure go away without a spec change reviewed by a human.
