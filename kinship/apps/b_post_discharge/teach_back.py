"""Teach-back protocol: lessons built from the discharge plan, reply scoring, and sessions.

Spec: .kiro/specs/app-b-post-discharge/requirements.md, section 5; escalation-policy.md,
trigger 4. Properties: .kiro/pbt/teach-back-properties.py.

A session has at most three scored attempts: the first teach and two re-teaches. Each failed
attempt drops the literacy level by one (floor L1). Passing ends the session; a third failure
escalates (``TeachBackFailure``). The reported comprehension is the best score so far, so it never
goes down while the session runs.

Lessons are built only from facts in the cited discharge plan (medicine names and their written
schedules, named danger signs) plus the rubric's process guidance (ask your health worker). The
question is one open question (persona-chw: one question per message); every term a reply is
scored on appears in the explanation, so a patient who repeats the explanation passes. No
clinical content is generated here.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, cast

from kinship.skeleton.knowledge.matching import contains_phrase, normalize_text
from kinship.skeleton.knowledge.models import TeachBackRubric
from kinship.skeleton.types import JsonObject

MAX_ATTEMPTS = 3
CONTACT_TERMS = ("health worker",)
URGENCY_TERMS = ("now", "today")
Outcome = Literal["asked", "in_progress", "passed", "escalated"]
FacetSource = Literal["medications", "schedule", "contact", "danger_signs", "urgency"]


@dataclass(frozen=True, slots=True)
class PlanFacts:
    """What the discharge plan says, as plain strings taken from the cited note."""

    medications: tuple[str, ...] = ()
    schedules: tuple[str, ...] = ()
    danger_signs: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Facet:
    key: str
    weight: float
    terms: tuple[str, ...]  # any one of these in a reply satisfies the facet


@dataclass(frozen=True, slots=True)
class Lesson:
    topic: str
    literacy_level: int
    explanation: str
    question: str
    facets: tuple[Facet, ...]


@dataclass(frozen=True, slots=True)
class Session:
    topic: str
    scores: tuple[float, ...] = ()
    levels: tuple[int, ...] = ()
    start_level: int = 3
    outcome: Outcome = "asked"

    @property
    def level(self) -> int:
        """The literacy level for the next lesson."""
        if not self.scores:
            return self.start_level
        return max(1, self.levels[-1] - 1)

    @property
    def comprehension(self) -> float:
        return max(self.scores, default=0.0)

    @property
    def finished(self) -> bool:
        return self.outcome in {"passed", "escalated"}


# Which plan facts answer each rubric key point. Structural only; the rubric text is in the KB.
FACET_SOURCES: Mapping[str, FacetSource] = {
    "name_the_medicine": "medications",
    "explain_timing": "schedule",
    "ask_for_help_when_unsure": "contact",
    "name_danger_sign": "danger_signs",
    "name_contact": "contact",
    "state_urgency": "urgency",
}


def _terms(source: FacetSource, facts: PlanFacts) -> tuple[str, ...]:
    if source == "medications":
        return facts.medications
    if source == "schedule":
        return facts.schedules
    if source == "danger_signs":
        return facts.danger_signs
    if source == "urgency":
        return URGENCY_TERMS
    return CONTACT_TERMS


def facets_for(rubric: TeachBackRubric, facts: PlanFacts) -> tuple[Facet, ...]:
    """One facet per rubric scoring rule that the plan can answer; empty when it cannot."""
    facets: list[Facet] = []
    for key, weight in rubric.scoring_rules.items():
        source = FACET_SOURCES.get(key)
        terms = tuple(t for t in _terms(source, facts) if normalize_text(t)) if source else ()
        if not terms:
            return ()
        facets.append(Facet(key=key, weight=weight, terms=terms))
    return tuple(facets)


def _join(items: Sequence[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + f" and {items[-1]}"


def _pad(schedules: Sequence[str], medications: Sequence[str]) -> list[str]:
    out = list(schedules[: len(medications)])
    return out + [""] * (len(medications) - len(out))


def build_lesson(rubric: TeachBackRubric, facts: PlanFacts, level: int) -> Lesson | None:
    """A lesson at a literacy level (3 highest, 1 simplest), or None when the plan lacks facts."""
    facets = facets_for(rubric, facts)
    if not facets:
        return None
    if rubric.topic == "danger_sign_recognition":
        signs = _join(facts.danger_signs)
        lines = {
            3: [
                f"Your discharge note lists these danger signs: {signs}.",
                "If you see one, contact your health worker now. Do not wait for the next visit.",
            ],
            2: [f"Danger signs: {signs}.", "If you see one, call your health worker now."],
            1: [f"Danger: {signs}.", "Call your health worker now."],
        }[level]
        question = {
            3: "Please tell me in your own words: what will you do if you see a danger sign?",
            2: "In your own words: what will you do if you see a danger sign?",
            1: "What do you do if you see a danger sign?",
        }[level]
    else:
        medicine_lines = [
            f"{name}: {schedule}" if schedule else name
            for name, schedule in zip(
                facts.medications, _pad(facts.schedules, facts.medications), strict=True
            )
        ]
        lines = {
            3: [
                f"Your discharge note lists your medicine: {'; '.join(medicine_lines)}.",
                "Take it as written on the note. If you are not sure, ask your health worker.",
            ],
            2: [
                f"Your medicine: {'; '.join(medicine_lines)}.",
                "Not sure? Ask your health worker.",
            ],
            1: [*medicine_lines, "Not sure? Ask your health worker."],
        }[level]
        question = {
            3: "Please tell me in your own words: how will you take your medicine?",
            2: "In your own words: how will you take your medicine?",
            1: "How do you take your medicine?",
        }[level]
    return Lesson(
        topic=rubric.topic,
        literacy_level=level,
        explanation="\n".join(lines),
        question=question,
        facets=facets,
    )


_MED_LINE = re.compile(
    r"^\s*(?:[-*\u2022]\s*|\d+[.)]\s*)?(?P<name>[A-Za-z][A-Za-z\- ]{1,60}?)\s+"
    r"(?P<dose>\d[\d,.]*\s*(?:mg|g|mcg|\u00b5g|\u03bcg|ml|tablets?|tabs?|capsules?))\b"
    r"(?P<schedule>.*)$",
    re.IGNORECASE,
)


def parse_medication_lines(text: str) -> tuple[JsonObject, ...]:
    """``{"name", "dose", "schedule"}`` for each note line of the form "<name> <dose> <when>".

    Lines are taken as written; nothing is inferred. "Amoxicillin 500 mg twice a day" gives
    name "Amoxicillin", dose "500 mg", schedule "twice a day".
    """
    found: list[JsonObject] = []
    for line in text.splitlines():
        match = _MED_LINE.match(line)
        if match is None:
            continue
        schedule = match.group("schedule").strip(" ,.;:-")
        found.append(
            {
                "name": match.group("name").strip(),
                "dose": " ".join(match.group("dose").split()),
                "schedule": " ".join(schedule.split()),
            }
        )
    return tuple(found)


def score_reply(reply: str, facets: Sequence[Facet]) -> float:
    """Weighted share of facets the reply covers, in [0, 1]."""
    total = sum(f.weight for f in facets)
    if total <= 0:
        return 0.0
    covered = sum(f.weight for f in facets if any(contains_phrase(reply, t) for t in f.terms))
    return min(1.0, round(covered / total, 6))


def advance(session: Session, score: float, threshold: float) -> Session:
    """Record one scored attempt and decide whether the session passed, continues, or escalates."""
    if session.finished:
        return session
    scores = (*session.scores, score)
    levels = (*session.levels, session.level)
    if score >= threshold:
        outcome: Outcome = "passed"
    elif len(scores) >= MAX_ATTEMPTS:
        outcome = "escalated"
    else:
        outcome = "in_progress"
    return Session(
        topic=session.topic,
        scores=scores,
        levels=levels,
        start_level=session.start_level,
        outcome=outcome,
    )


def session_to_json(session: Session) -> JsonObject:
    return {
        "topic": session.topic,
        "scores": list(session.scores),
        "levels": list(session.levels),
        "start_level": session.start_level,
        "outcome": session.outcome,
    }


def session_from_json(value: object) -> Session | None:
    if not isinstance(value, Mapping):
        return None
    data = cast("Mapping[str, object]", value)
    topic, outcome = data.get("topic"), data.get("outcome")
    scores, levels, start = data.get("scores"), data.get("levels"), data.get("start_level")
    if not (
        isinstance(topic, str)
        and outcome in {"asked", "in_progress", "passed", "escalated"}
        and isinstance(scores, list)
        and isinstance(levels, list)
        and isinstance(start, int)
    ):
        return None
    return Session(
        topic=topic,
        scores=tuple(float(s) for s in cast("list[float]", scores)),
        levels=tuple(int(level) for level in cast("list[int]", levels)),
        start_level=start,
        outcome=cast("Outcome", outcome),
    )
