"""App B plan router: discharge notes, teach-back replies, adherence reports, CHW briefings.

Spec: .kiro/specs/app-b-post-discharge/requirements.md, sections 2 to 5. Danger signs never reach
the planner (the intent classifier escalates them first).

A discharge note runs a three-wave plan: parse the note, teach from the parsed plan, then brief
the CHW with both results. A reply to an open teach-back lesson goes back to the educator.
"""

from __future__ import annotations

from collections.abc import Mapping

from kinship.apps.b_post_discharge.teach_back import parse_medication_lines
from kinship.skeleton.contracts import InboundEvent, PlanStep, SubjectState, UserTurn, Worker
from kinship.skeleton.knowledge.matching import contains_phrase
from kinship.skeleton.nodes.common import PlanRoute, text_from_event

NOTE_CUES = ("discharge", "discharged", "discharge summary", "follow-up", "follow up")
ADHERENCE_CUES = ("took", "missed", "forgot", "dose", "doses", "tablets", "pills")
BRIEFING_CUES = ("briefing", "visit", "brief me", "prepare")
OPEN_LESSON = frozenset({"asked", "in_progress"})


def _step(name: str, goal: str, depends_on: tuple[str, ...] = ()) -> PlanStep:
    return PlanStep(step_id=name, worker=name, goal=goal, depends_on=depends_on)


def _open_lesson(state: SubjectState) -> bool:
    for event in reversed(state.recent_events):
        result = (
            event.payload.get("result") if event.event_type == "worker_result_accepted" else None
        )
        if isinstance(result, dict) and result.get("worker") == "health_educator":
            output = result.get("output")
            return isinstance(output, dict) and output.get("outcome") in OPEN_LESSON
    return False


def route(
    event: InboundEvent, state: SubjectState, workers: Mapping[str, Worker]
) -> PlanRoute | None:
    text = text_from_event(event)
    is_note = isinstance(event, UserTurn) and event.attachment_kind == "discharge_note"
    if is_note or parse_medication_lines(text) or any(contains_phrase(text, c) for c in NOTE_CUES):
        steps = (
            _step("discharge_parser", "Extract the cited discharge plan from the note."),
            _step(
                "health_educator",
                "Teach the parsed medicines and ask one teach-back question.",
                ("discharge_parser",),
            ),
            _step(
                "chw_briefing",
                "Brief the CHW on the new discharge and the teach-back status.",
                ("discharge_parser", "health_educator"),
            ),
        )
        rationale = "Discharge note: parse, teach, then brief the CHW."
    elif _open_lesson(state):
        steps = (_step("health_educator", "Score the teach-back reply and re-teach if needed."),)
        rationale = "Reply to an open teach-back lesson."
    elif any(contains_phrase(text, cue) for cue in ADHERENCE_CUES):
        steps = (_step("adherence_monitor", "Review reported doses against the check-in plan."),)
        rationale = "Dose report."
    elif any(contains_phrase(text, cue) for cue in BRIEFING_CUES):
        steps = (_step("chw_briefing", "Prepare the CHW visit briefing."),)
        rationale = "Briefing request."
    else:
        steps = (_step("danger_sign_triage", "Check the reply against the KB danger signs."),)
        rationale = "General reply: danger-sign check."
    available = tuple(step for step in steps if step.worker in workers)
    if len(available) != len(steps):
        return None
    return PlanRoute(steps=available, rationale=rationale)
