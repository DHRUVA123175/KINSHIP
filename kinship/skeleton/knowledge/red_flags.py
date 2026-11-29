"""One red-flag screen for every caller: intent routing, triage workers, and their verifiers.

Spec: .kiro/steering/escalation-policy.md, section 2.1. App A reads ``red_flags.yaml`` and App B
reads its ``danger_signs/`` tables. Callers used to keep their own phrase lists, which drifted
from the reviewed knowledge base (found by .kiro/pbt/triage-invariants.py, properties P1 to P3).
"""

from __future__ import annotations

from dataclasses import dataclass

from kinship.skeleton.contracts import EscalationLevel
from kinship.skeleton.knowledge.loader import KBLoader
from kinship.skeleton.knowledge.matching import contains_phrase

APP_A = "a_family_caregiver"
APP_B = "b_post_discharge"
KB_LEVELS: dict[str, EscalationLevel] = {
    "emergency": EscalationLevel.EMERGENCY,
    "urgent": EscalationLevel.URGENT,
    "routine": EscalationLevel.ROUTINE,
    "monitor": EscalationLevel.MONITOR,
}


@dataclass(frozen=True, slots=True)
class RedFlagMatch:
    code: str
    level: EscalationLevel
    source: str


def red_flag_table(kb: KBLoader, app_id: str) -> tuple[tuple[str, tuple[str, ...], str, str], ...]:
    """(code, synonyms, kb level, source) rows for an app; empty for unknown apps."""
    if app_id == APP_A:
        return tuple((e.code, e.synonyms, e.level, e.source) for e in kb.load_red_flags(app_id))
    if app_id == APP_B:
        return tuple((e.code, e.synonyms, e.level, e.source) for e in kb.load_danger_signs(app_id))
    return ()


def match_red_flags(kb: KBLoader, app_id: str, text: str) -> tuple[RedFlagMatch, ...]:
    """Every KB entry with a synonym in ``text``, highest level first."""
    matches = [
        RedFlagMatch(code=code, level=KB_LEVELS[level], source=source)
        for code, synonyms, level, source in red_flag_table(kb, app_id)
        if any(contains_phrase(text, synonym) for synonym in synonyms)
    ]
    return tuple(sorted(matches, key=lambda m: -m.level.rank))


def highest_red_flag(kb: KBLoader, app_id: str, text: str) -> RedFlagMatch | None:
    matches = match_red_flags(kb, app_id, text)
    return matches[0] if matches else None


def matched_phrases(kb: KBLoader, app_id: str, text: str) -> tuple[str, ...]:
    """The KB synonyms (as written in the KB) that occur in ``text``, in table order."""
    return tuple(
        synonym
        for _, synonyms, _, _ in red_flag_table(kb, app_id)
        for synonym in synonyms
        if contains_phrase(text, synonym)
    )
