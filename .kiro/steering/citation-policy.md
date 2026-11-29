---
inclusion: always
---

# Citation Policy

> Examples in this file are illustrative. Names, facilities, phone numbers, and clinical
> content are synthetic and are not knowledge-base sources.

Every user-facing claim KINSHIP makes must link to a source. No exceptions. This applies to
runtime output (worker results, reflection briefs, CHW briefings, SMS text, escalation
messages) and to anything Kiro writes that will be shown to a user (prompt templates, fixture
responses, knowledge-base entries, UI copy that states a fact).

## 1. What counts as a source

There are exactly three citation sources, matching `CitationSource` in
`.kiro/specs/skeleton-contract/requirements.md`:

1. **Event.** A row in the subject's event log, referenced by `event_id`, optionally with a JSON
   pointer `locator` into the payload. Use for anything the user or the system observed:
   "Mom reported dizziness on Tuesday" cites the `symptom_reported` event.
2. **Tool call.** A recorded `ToolCallRecord`, referenced by `tool_call_id`. Use for facts that
   came from an external system during this run: an RxNorm normalization, a MedlinePlus article,
   an eligibility rule lookup.
3. **Document.** A versioned knowledge-base document, `kb://<app>/<collection>/<doc>@<version>#<anchor>`.
   Use for curated clinical, statutory, or educational content: a red-flag definition, a WHO
   danger-sign list, a Medicare rule excerpt.

Model knowledge is not a source. If the only basis for a statement is "the model knows this",
the statement is not made. The worker returns `INSUFFICIENT_DATA` or asks a question instead.

## 2. Rules

1. **One claim, at least one citation.** `Claim.citations` has `min_length=1`; the type system
   enforces it, and verifiers re-check it.
2. **Citations must resolve.** The aggregator resolves every citation before rendering. An event
   must exist for this subject; a tool call must exist for this run or a prior run on this subject;
   a document must exist at that exact version. Unresolvable means the claim is dropped and a
   `CITATION_UNRESOLVED` defect is logged.
3. **Citations must support the claim.** A citation to an unrelated event is worse than none.
   When a `quote` is given, it must appear verbatim at the locator (`CITATION_MISMATCH` otherwise).
4. **No cross-subject citations.** A claim about one person can never cite another person's data,
   even if the facts are similar.
5. **Numbers cite the computation.** "Weight is up 2.1 kg over three weeks" cites the drift
   report event and the underlying `vital_recorded` events, not a paraphrase.
6. **Recommendations cite their trigger and their basis.** "Ask the cardiologist about this on
   Thursday" cites the observation that prompted it and the appointment event.
7. **Questions cite what prompted them.** "Has she had any swelling?" cites the guideline or the
   prior report that makes the question relevant.
8. **Citations survive every channel.** Web shows inline footnotes linking to the audit view.
   WhatsApp shows numbered references. SMS and USSD append a short reference code (e.g. `[K7F2]`)
   that resolves in the CHW or caregiver web view. A renderer may shorten a citation; it may never
   remove one.
9. **Episodic recall is not a source by itself.** A vector-store hit is cited through its
   `source_event_id`.
10. **Persona text is exempt only when it states nothing.** Greetings, empathy, and transitions
    ("That sounds like a hard week.") need no citation. The moment a sentence states a fact,
    cite it.

## 3. Examples

Good:

> Lisinopril and spironolactone together can raise potassium levels [1]. Her last potassium
> result was 5.1 on Oct 28 [2]. It is worth asking Dr. Patel whether a recheck is due [3].
>
> [1] tool_call: interaction_source lookup, run 01J... [2] event: lab_result_recorded 01J...
> [3] event: appointment_scheduled 01J... (Thursday)

Bad (uncited fact from model memory):

> Lisinopril and spironolactone are a dangerous combination and she should stop one of them.

This fails three ways: no citation, overstated, and it gives a medication instruction
(`UNSAFE_LANGUAGE`). Correct behaviour is the good example above, or `INSUFFICIENT_DATA` if
the interaction source is unavailable.

Bad (citation that does not support the claim):

> She has been sleeping more this month [event: medication_added 01J...].

The cited event is a medication change, not a sleep report. The claim is dropped.

Good, SMS for App B:

> Your next clinic visit is Mon 24 Nov at Kisumu Health Centre. Reply 1 if you can go. [K7F2]

## 4. When writing code or content in this repository

- Prompt templates must instruct the model to emit claims with citation references drawn only
  from the provided context ids, and the output parser must reject unknown ids.
- Test fixtures that contain user-facing text must contain valid citations, so tests exercise
  the real rule.
- Knowledge-base entries require `source`, `retrieved_at`, `version`, and for clinical or
  statutory content a `reviewed_by` and `reviewed_at`.
- If you, Kiro, are asked to add a medical, legal, or benefits fact to a prompt, KB file, or UI
  copy and no source is given, stop and ask for one. Do not supply one from memory.

## 5. Enforcement

- Type level: `Claim` cannot be constructed without a citation.
- Verifier level: base checks `CLAIM_UNCITED`, `CITATION_UNRESOLVED`, `CITATION_MISMATCH`,
  `CROSS_SUBJECT_REFERENCE` (see `.kiro/specs/verifier-policies/requirements.md`).
- Aggregator level: unresolved claims are dropped before rendering.
- Test level: `.kiro/pbt/citation-properties.py` asserts that for any generated result set, every
  rendered claim carries a resolvable citation and that no rendering step removes one.
- Release level: citation coverage below 100% on the evaluation sets blocks release.
