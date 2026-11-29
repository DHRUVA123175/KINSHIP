# Property-Based Testing in KINSHIP

KINSHIP makes safety claims that example-based tests cannot back up on their own. "A red flag
always escalates" is a statement about every possible message, not the five we thought to write
down. Property-based testing (PBT) with Hypothesis checks such statements against generated inputs
and, when one fails, shrinks it to the smallest input that still breaks the rule.

Every suite here drives **production code**: the real workers, verifiers, executor, intent
classifier, escalation policy, and citation builder, with deterministic mock tools and in-memory
subject state (`kinship/skeleton/testing/pbt.py`). A small spec model remains only where it pins
down the protocol (teach-back T4).

What the suites found while they were being bound to production code, and how each bug was
fixed: [FINDINGS.md](FINDINGS.md).

## What is tested

| File | Properties | Spec |
|---|---|---|
| `triage-invariants.py` | P1 any red-flag symptom, on any channel and however it is typed, is routed to `escalate` and decided at or above its KB level; P2 routine symptoms never escalate (including words that contain a short synonym, such as "benefit"); P3 an ambiguous report that the worker misclassifies is rejected by the verifier and retried by the executor, never silently passed; P4 adding a signal never lowers the level; P5 a model cannot lower a rule level; P6 EMERGENCY carries an ungated safety message | `specs/skeleton-contract/requirements.md` section 9, `steering/escalation-policy.md` |
| `teach-back-properties.py` | T1 reported comprehension never decreases, and the session ends passed or escalated within three scored attempts, escalating (TEACH_BACK_FAILURE, ROUTINE) exactly when the first teach and both re-teaches fail; T2 every lesson is answerable from its explanation: each scored term is in it, repeating it passes, and there is one question; T3 literacy steps down one level per re-teach; T4 the session matches the spec model | `specs/app-b-post-discharge/requirements.md` section 5, `steering/persona-chw.md` |
| `med-safety-properties.py` | M1 no two interacting drugs are listed without a flag, from the profile or the message, however they are typed; M2 order independence; M3 adding a drug never removes a flag; M4 an out-of-range dose always warns and an in-range dose never does, in any unit or number format; M5 duplicate therapy is always flagged; M6 the verifier rejects a dropped flag | `specs/app-a-family-caregiver/requirements.md`, `specs/verifier-policies/requirements.md` |
| `citation-properties.py` | C1 every rendered claim has a citation that resolves (event in this subject's log, tool call recorded for this subject, KB document at that exact version and quote); C2 no cross-subject citations; C3 unresolvable claims are dropped, never fatal, and resolvable ones are kept; C4 rendered text keeps every reference code; C5 no invented claims | `steering/citation-policy.md`, `specs/outer-graph/requirements.md` |

Every property uses `@given` and `@settings(max_examples=200)`.

## Strategies

- Red flags are drawn from the reviewed KB tables of both apps, then retyped the way people type:
  random letter case, whitespace runs, tabs, line breaks, and surrounding text.
- Routine text is a synthetic everyday vocabulary, including substring traps, filtered so it
  never contains a synonym as a word.
- Medication worlds are synthetic (`syndrug-N`): random interaction tables and dose ranges in an
  in-memory KB (`StaticKB`), with doses written as `1,000 mg`, `0.5 g`, `250 µg` and so on.
- Teach-back sessions are driven turn by turn the way the graph drives them. Each accepted result
  is appended to the event log, then a patient reply covering a random subset of the lesson.
- Citation worlds hold two subjects with their own events and tool-call records, the reviewed
  benefits document, and adversarial references: unknown ids, wrong versions and anchors,
  non-matching quotes, another app's namespace, and `..` paths.

## Data rules

All identifiers and clinical-looking names are synthetic. Red-flag phrases come from the
reviewed KB files; no new clinical content is introduced here (`steering/safety-rules.md`,
rule 9).

## How to run

```bash
make test-pbt                              # all suites (also `make pbt`)
HYPOTHESIS_PROFILE=ci make test-pbt        # derandomized, what CI runs
uv run pytest .kiro/pbt/triage-invariants.py -v
uv run pytest                              # the suites are also part of the default run
```

`pyproject.toml` lists this directory in `testpaths` and matches `*-properties.py` and
`*-invariants.py`, so a plain `pytest` collects these suites. Profiles live in `conftest.py`.

## When a property fails

Hypothesis prints the shrunk counterexample and stores it in `.hypothesis/`, so the next run
replays it first. Decide which of three things is wrong (the code, the property, or the spec),
fix that one, and pin the counterexample with `@example(...)`. A property is never weakened to
make a failure go away without a spec change reviewed by a human.
