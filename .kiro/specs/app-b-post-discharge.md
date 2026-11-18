# Spec: App B, Post-Discharge Continuity Navigator

Status: Accepted (Phase 0). Implemented in `kinship/apps/b_post_discharge/`.
Source: KINSHIP Master Architecture, sections 1 (App B) and 4.2.6.
Skeleton contract: `skeleton-contract.md`. Persona: `.kiro/steering/persona-chw.md`.

## 1. Users and job

Two humans, one subject:

- The patient (subject), recently discharged from a facility in a low- or middle-income
  country, often with a handwritten discharge note in clinical language that may not be their
  language, and a basic feature phone.
- The community health worker (CHW) assigned to follow up, managing 100 to 300 households,
  usually with no pre-visit briefing.

Job to be done: turn the discharge note into structured, cited facts; educate the patient in
their language at their literacy level with teach-back verification; run scheduled SMS
check-ins; triage replies against discharge-specific danger signs; brief the CHW before each
visit; and carry memory across CHW rotations so drift is caught even when the CHW changes.

Out of scope: diagnosis, changing treatment, replacing facility referral pathways. KINSHIP
supports the CHW's referral decision; it does not make it.

## 2. Worker roster

| Worker | Goal | Required tools | Verifier |
|---|---|---|---|
| `discharge_parser` | OCR (Tesseract) or pasted text to a structured `DischargeSummary`: diagnoses, meds with dose and duration, follow-ups, danger signs, with a span citation into the source document for every field. | `ocr_document`, `who_clinical_guidelines` | `DischargeParserVerifier` |
| `health_educator` | Deliver education in the patient's language and literacy level, then run teach-back: ask the patient to explain back, score comprehension against the key-point rubric. | `who_clinical_guidelines`, `twilio_send`, `ussd_session` | `TeachBackVerifier` |
| `adherence_monitor` | Scheduled check-ins, missed-dose detection, adherence trend. | `twilio_send`, `vec_recall` | `AdherenceVerifier` |
| `danger_sign_triage` | Match inbound replies against the danger signs extracted from this patient's discharge plus the KB general list. | `who_clinical_guidelines`, `vec_recall` | `TriageVerifier` |
| `chw_briefing` | Prioritized pre-visit synthesis: what changed, what to check, what to ask, each item cited to events. | `vec_recall` | `CHWBriefingVerifier` |

## 3. Persona

Patient-facing: short sentences, local language, concrete actions, no jargon, one idea per SMS.
CHW-facing: clinical but warm, prioritized, scannable on a small screen, every item cited.
Full rules: `.kiro/steering/persona-chw.md`.

## 4. Channels

| Channel | Audience | Notes |
|---|---|---|
| `sms` | Patient check-ins and replies | Twilio (or Africa's Talking SMS). 160-char GSM-7 segments; Unicode languages cost 70-char segments, so the renderer budgets per locale. |
| `ussd` | Patient self-report menus, teach-back quizzes | Africa's Talking. Session-based, about 180 s timeout, menu depth at most 4, state kept in `ussd_session`. |
| `web` | CHW briefing and supervisor dashboard | SSE; works on low-end Android browsers. |

WhatsApp is not enabled for App B by default; a deployment may enable it per country.

## 5. Teach-back protocol

1. Educate one topic (e.g. "how to take your medicine", "danger signs to watch").
2. Ask an open teach-back question. Score the reply against the topic's key-point rubric, 0.0 to 1.0.
3. Pass at score of at least 0.8. On fail, re-teach the missed key points one literacy level lower.
4. After two failed re-teaches on the same topic, raise the `TeachBackFailure` HITL interrupt to the CHW.
5. Invariant (property-tested): every session ends in a pass at or above threshold, or in an escalation.
   No session ends silently below threshold, and no session exceeds 3 attempts without escalation.

## 6. Escalation policy (`PostDischargeEscalationPolicy`)

| Level | Examples | Who | Respond by | HITL |
|---|---|---|---|---|
| `EMERGENCY` | Discharge-listed danger sign marked emergency in the KB (e.g. breathing difficulty, convulsions) | Patient immediately: go to the facility or call the local emergency line (number from deployment config). CHW and supervisor after confirmation. | now | Patient message no; CHW notice yes |
| `URGENT` | Other discharge danger signs; no reply to two consecutive check-ins for a high-risk discharge | CHW | same day | yes |
| `ROUTINE` | Missed doses below adherence threshold; teach-back failure | CHW at next visit, flagged in briefing | next visit, at most 3 days | yes for teach-back |
| `MONITOR` | Single missed check-in, low-risk discharge | Recorded for briefing | next briefing | no |

Danger-sign lists and emergency instructions are per-country deployment data with citations to
national or WHO guidance, reviewed by a local clinical lead.

## 7. Knowledge base

`kinship/apps/b_post_discharge/knowledge/`:

- `danger_signs/<condition>.yaml`: codes, local-language synonyms, level, source, reviewer.
- `education/<locale>/<topic>.md`: education scripts per literacy level (L1 to L3), with key-point rubric.
- `guidelines/`: excerpts from WHO and national guidance, versioned, with retrieval dates.
- `deployment/<country>.yaml`: emergency numbers, facility list, supported locales.

## 8. Scheduled behaviour

Check-ins anchored on the `discharge_recorded` event: day 7, day 14, day 30 via
`day-{7,14,30}-checkin.hook.yml`, at 10:00 subject-local. Inbound replies arrive through
`inbound-sms.hook.yml`. CHW pre-visit briefs are generated when a visit is scheduled.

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
