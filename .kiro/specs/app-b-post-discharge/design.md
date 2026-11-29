# Design: app-b-post-discharge

# Spec: App B, Post-Discharge Continuity Navigator

Status: Accepted (Phase 0). Implemented in `kinship/apps/b_post_discharge/`.
Source: KINSHIP Master Architecture, sections 1 (App B) and 4.2.6.
Skeleton contract: `skeleton-contract/requirements.md`. Persona: `.kiro/steering/persona-chw.md`.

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
