"""App A plan router: which specialists run for a caregiver message.

Spec: .kiro/specs/app-a-family-caregiver/requirements.md, section 2; outer-graph requirements,
section 4.2. Routing is deterministic. Red flags never reach the planner (the intent classifier
escalates them first). Words below are routing cues, not clinical facts; medicine names come
from the caregiver's own list and the reviewed interaction table.
"""

from __future__ import annotations

from collections.abc import Mapping

from kinship.apps.a_family_caregiver.medications import read_medications
from kinship.skeleton.contracts import InboundEvent, PlanStep, SubjectState, Worker
from kinship.skeleton.knowledge.loader import KBLoader
from kinship.skeleton.knowledge.matching import contains_phrase
from kinship.skeleton.nodes.common import PlanRoute, text_from_event

APP_ID = "a_family_caregiver"
MEDICATION_CUES = (
    "medicine", "medication", "prescription", "pill", "pills", "dose", "drug", "tablet",
    "refill", "pharmacy", "started taking",
)  # fmt: skip
BENEFITS_CUES = (
    "medicare", "medicaid", "insurance", "benefit", "benefits", "coverage", "part d", "part b",
    "part a", "veteran", "va health", "enroll", "enrollment",
)  # fmt: skip
FAMILY_CUES = ("brother", "sister", "sibling", "siblings", "family update", "update for", "draft")
SYMPTOM_CUES = (
    "pain", "fever", "dizzy", "dizziness", "fell", "fall", "tired", "cough", "swelling",
    "nausea", "symptom", "symptoms", "felt", "feeling", "headache", "rash",
)  # fmt: skip
REFLECTION_CUES = ("what changed", "this week", "trend", "summary", "how is she", "how is he")

GOALS: Mapping[str, str] = {
    "med_safety": "Check the medication list for KB interactions, duplicates, and dose ranges.",
    "benefits_nav": "Find the cited benefits rules that apply and the open questions.",
    "family_comms": "Draft a neutral family update for the caregiver to approve.",
    "symptom_triage": "Classify the reported symptom against the KB and cited history.",
    "care_plan_reflector": "Summarize what changed for the caregiver from the event log.",
}


def _mentions(text: str, cues: tuple[str, ...]) -> bool:
    return any(contains_phrase(text, cue) for cue in cues)


def route(
    event: InboundEvent, state: SubjectState, workers: Mapping[str, Worker], kb: KBLoader
) -> PlanRoute | None:
    text = text_from_event(event)
    chosen: list[str] = []
    listed = [name for name, _ in read_medications([state.derived.profile.get("medications")])]
    kb_drugs = {e.drug_a for e in kb.load_drug_interactions(APP_ID)} | {
        e.drug_b for e in kb.load_drug_interactions(APP_ID)
    }
    if _mentions(text, MEDICATION_CUES) or any(
        contains_phrase(text, d) for d in [*listed, *kb_drugs]
    ):
        chosen.append("med_safety")
    if _mentions(text, BENEFITS_CUES):
        chosen.append("benefits_nav")
    if _mentions(text, FAMILY_CUES):
        chosen.append("family_comms")
    if _mentions(text, SYMPTOM_CUES):
        chosen.append("symptom_triage")
    if not chosen or _mentions(text, REFLECTION_CUES):
        chosen.append("care_plan_reflector")
    steps = tuple(
        PlanStep(step_id=name, worker=name, goal=GOALS[name]) for name in chosen if name in workers
    )
    if not steps:
        return None
    return PlanRoute(steps=steps, rationale=f"Routed by message cues to: {', '.join(chosen)}.")
