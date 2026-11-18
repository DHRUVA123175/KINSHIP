# Spec: App A, Family Caregiver Copilot

Status: Accepted (Phase 0). Implemented in `kinship/apps/a_family_caregiver/`.
Source: KINSHIP Master Architecture, sections 1 (App A) and 4.2.6.
Skeleton contract: `skeleton-contract.md`. Persona: `.kiro/steering/persona-family-caregiver.md`.

## 1. User and job

Primary user: an unpaid family caregiver, typically an adult daughter aged 45 to 60, working,
often raising children, remotely managing a parent with two to four chronic conditions, three to
seven specialists, and five to ten medications that change at most visits.

The subject (care recipient) is the parent. One caregiver account may hold several subjects;
several caregivers (siblings) may share one subject with role-based access.

Job to be done: hold a persistent, cited model of the parent across months, so the caregiver
does not have to. KINSHIP acts on med changes, symptom reports, upcoming deadlines and
appointments, and produces a weekly reflection brief.

Out of scope: diagnosing, prescribing, changing doses, legal advice on benefits appeals,
replacing emergency services. See `.kiro/steering/safety-rules.md`.

## 2. Worker roster

| Worker | Goal | Required tools | Verifier |
|---|---|---|---|
| `med_safety` | On any med add/change: normalize the drug, check interactions and duplicate therapy against the current list, check dose plausibility against labeled ranges, explain in plain language, propose plan update and sibling flag. | `rxnorm_lookup`, `medlineplus_search`, `vec_recall` | `MedSafetyVerifier` |
| `symptom_triage` | Classify a reported symptom against the subject's conditions and the red-flag table; compare with longitudinal baseline; emit escalation signals. | `medlineplus_search`, `vec_recall` | `TriageVerifier` |
| `benefits_nav` | Reason about Medicare, Medicaid, and VA eligibility and track deadlines, always citing statute or agency text. Information only, never legal advice. | `medicare_eligibility`, `vec_recall` | `BenefitsNavVerifier` |
| `family_comms` | Draft sibling updates in the family's preferred tone and channel. Never sends; sending is a HITL-gated `twilio_send`. | `vec_recall`, `twilio_send` | `FamilyCommsVerifier` |
| `care_plan_reflector` | Weekly drift brief: what changed, what is trending, what needs a decision. Runs inside the Reflector path. | `vec_recall`, `medlineplus_search` | `ReflectionVerifier` |

Data source risk (verified 2026-11-18): the NLM RxNav drug-interaction API was retired and its
endpoints return 404. `rxnorm_lookup` remains valid for normalization (RxCUI, ingredients, dose
forms). Interaction data comes from a pluggable `InteractionSource` whose provider choice is an
open decision (candidates: licensed DrugBank, openFDA label `drug_interactions` sections, the
ONC high-priority DDI list). Until a source is chosen, `med_safety` returns
`INSUFFICIENT_DATA` for interaction questions rather than guessing.

## 3. Persona

Warm, direct, plain language at about an 8th-grade reading level. Acknowledges load without
pity. Leads with what she needs to do, then why, then sources. Never alarmist; never minimizing.
Full rules and examples: `.kiro/steering/persona-family-caregiver.md`.

## 4. Channels

| Channel | Use | Notes |
|---|---|---|
| `web` | Primary. Dashboard, chat, live agent trace, reflection archive. | SSE streaming, rich citations. |
| `whatsapp` | Quick check-ins, med photos, weekly brief summary with link. | Twilio WhatsApp; 24-hour session rules respected; templates for outbound outside the window. |

SMS and USSD are not enabled for App A.

## 5. Escalation policy (`FamilyCaregiverEscalationPolicy`)

| Level | Examples (codes resolved from the knowledge base) | Who | Respond by | HITL |
|---|---|---|---|---|
| `EMERGENCY` | Any code in the KB red-flag table marked emergency (e.g. stroke signs, chest pain with shortness of breath) | Caregiver immediately: call the local emergency number. Siblings after confirmation. | now | Safety message no; third-party notices yes |
| `URGENT` | KB urgent codes; drift signal crossing an urgent threshold; critical interaction | Caregiver; draft message to the prescriber's office | same day | yes |
| `ROUTINE` | Moderate interaction, persistent mild drift, benefit deadline within 14 days | Caregiver; optional sibling update | 3 days | for any external send |
| `MONITOR` | Single noisy reading, mild symptom within baseline | Recorded; appears in weekly brief | next reflection | no |

All clinical thresholds live in `knowledge/red_flags.yaml`, each entry with a source citation, a
clinical reviewer, and a review date. No threshold is hard-coded in Python.

## 6. Knowledge base

`kinship/apps/a_family_caregiver/knowledge/`, versioned, every document addressable as
`kb://a_family_caregiver/<collection>/<doc>@<version>#<anchor>`:

- `red_flags.yaml`: symptom codes, synonyms, level, source, reviewer.
- `interaction_source/`: adapter config for the chosen interaction provider.
- `benefits/`: Medicare, Medicaid (per state), VA eligibility text excerpts with statute or CMS
  manual citations and effective dates.
- `education/`: MedlinePlus-derived condition summaries cached with retrieval date.

A document without `source`, `retrieved_at`, and `version` fails the KB loader at startup.

## 7. Scheduled behaviour

- `weekly-reflection.hook.yml`: Sunday 18:00 subject-local.
- `pre-appointment-brief.hook.yml`: 24 hours before each `appointment_scheduled`.
- Benefit deadline reminders: produced by `benefits_nav` as flags with SLAs; surfaced by the reflector.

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
