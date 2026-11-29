---
inclusion: always
---

# Escalation Policy

> Examples in this file are illustrative. Names, facilities, phone numbers, and clinical
> content are synthetic and are not knowledge-base sources.

How KINSHIP decides when to escalate, to whom, and how fast. The executable form is the
`EscalationPolicy` protocol (`.kiro/specs/skeleton-contract/requirements.md`, section 9); app tables are in
each app spec. This file states the rules every implementation and prompt must respect.

## 1. Levels

| Level | Meaning | User sees | Third parties | Respond by |
|---|---|---|---|---|
| `EMERGENCY` | Possible threat to life now | Emergency instruction with the local number, immediately | Notified after HITL confirmation (5 min expiry, then auto-escalates) | now |
| `URGENT` | Needs a clinician the same day | Clear same-day action and who to call | Drafted, HITL-confirmed | same day |
| `ROUTINE` | Needs attention within days | Action and suggested timing | Optional draft, HITL-confirmed | 3 days |
| `MONITOR` | Worth tracking, not acting | Included in the next brief | none | next reflection or visit |
| `NONE` | Nothing to escalate | n/a | none | n/a |

## 2. Triggers

1. **Red-flag symptoms.** Any match against the app KB red-flag or danger-sign table, by
   deterministic matcher or by the triage worker. Level comes from the KB entry.
2. **Drift.** Reflector `RULE_BREACH` or `SIGNAL` findings mapped through the app policy.
3. **Statutory or benefit deadlines (App A).** Deadline within 14 days is `ROUTINE`, within 3 days `URGENT`.
4. **Teach-back failure (App B).** Two failed re-teaches on one topic is `ROUTINE` plus the `TeachBackFailure` HITL interrupt.
5. **Silence (App B).** Two consecutive unanswered check-ins for a high-risk discharge is `URGENT`.
6. **Verification exhausted.** Handled as HITL, not as a clinical escalation.
7. **Open-flag age.** A flag open past its SLA re-escalates one level.

## 3. Hard rules

- **Monotonic.** More evidence never lowers the level. An LLM can raise a level, never lower one set by a rule.
- **Max wins.** Final level = max(rule level, worker level, verifier level).
- **Safety message is never gated.** `EMERGENCY` user instructions go out before any HITL pause.
- **Every escalation is cited.** The rationale claims cite the triggering events and the KB entry.
- **Pre-escalation verify.** Every decision passes `escalation_verifier` (`kinship/config/hooks/pre-escalation-verify.hook.yml`).
- **No dead ends.** Every escalation names a concrete next action and a reachable target. If the
  target is unreachable (no contact on file), escalate to the next role and tell the user.
- **Deduplicate, do not suppress.** A repeat of an open flag updates the flag and its evidence; it
  does not open a new flag, and it never silences the user-facing message.

## 4. Targets

| App | Order |
|---|---|
| A | caregiver, then designated backup caregiver or sibling, then the care team contact on file |
| B | patient (safety message), then assigned CHW, then CHW supervisor, then facility |

## 5. Wording

- Good (`URGENT`, App A): "Her weight is up 2.3 kg in 5 days [1][2], which her heart-failure plan says to report the same day [3]. Please call Dr. Patel's office today: (number on file). I have drafted a note for you to send."
- Bad: "Her weight seems a bit high. Maybe mention it at her next appointment." (minimizes a rule breach)
- Bad: "This is extremely dangerous!!!" (alarmist, no action, no citation)
- Good (`EMERGENCY`, App B SMS, English locale): "Difficulty breathing is a danger sign. Go to Kisumu Health Centre now or call 1199. Your health worker is being told. [K7F2]"

## 6. When writing code

- Express levels with `EscalationLevel`, never strings or ints.
- Policy functions are pure over `(signals, state)`, deterministic, and property-tested for monotonicity.
- Thresholds load from the KB with citations; no clinical numbers in Python.
