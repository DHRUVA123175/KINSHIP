"""App B health-education and teach-back worker.

Spec: .kiro/specs/app-b-post-discharge/requirements.md, sections 2, 3, and 5; persona-chw.md;
escalation-policy.md trigger 4. Protocol and lesson rules:
kinship/apps/b_post_discharge/teach_back.py. Properties: .kiro/pbt/teach-back-properties.py.

Each run either starts a lesson (when this turn parsed a discharge note) or scores the patient's
latest reply against the open lesson and re-teaches one literacy level lower. The session is
rebuilt from this worker's own accepted results in the event log, so the log stays the only
source of truth. A third failed attempt raises ``TEACH_BACK_FAILURE`` at ROUTINE for the CHW.

The worker drafts messages only. Delivery goes through the channel adapter after the HITL gate;
it never calls a send tool itself.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal, cast

from kinship.apps.b_post_discharge.teach_back import (
    Lesson,
    PlanFacts,
    Session,
    advance,
    build_lesson,
    score_reply,
    session_from_json,
    session_to_json,
)
from kinship.apps.worker_models import EducationResult
from kinship.apps.worker_support import WorkerBase
from kinship.skeleton.contracts import (
    Citation,
    EscalationLevel,
    EscalationSignal,
    StoredEvent,
    SubjectState,
    WorkerContext,
    WorkerResult,
)
from kinship.skeleton.types import JsonObject

TOPIC = "medication_adherence"
REPLY_EVENT_TYPES = frozenset({"user_turn", "channel_event"})
SUPPORTED_LANGUAGES = frozenset({"en"})
LEVEL_NAMES: dict[int, Literal["L1", "L2", "L3"]] = {1: "L1", 2: "L2", 3: "L3"}


def _result_output(event: StoredEvent, worker: str) -> Mapping[str, object] | None:
    if event.event_type != "worker_result_accepted":
        return None
    result = event.payload.get("result")
    if not isinstance(result, dict) or result.get("worker") != worker:
        return None
    output = result.get("output")
    return cast("Mapping[str, object]", output) if isinstance(output, dict) else None


def plan_facts(plan: Mapping[str, object] | None) -> PlanFacts:
    """Medicine names and written schedules from a discharge plan output."""
    if plan is None:
        return PlanFacts()
    lines = plan.get("medication_lines")
    names: list[str] = []
    schedules: list[str] = []
    for line in cast("list[object]", lines) if isinstance(lines, list) else []:
        if isinstance(line, dict):
            entry = cast("dict[str, object]", line)
            name, schedule = entry.get("name"), entry.get("schedule")
            if isinstance(name, str) and name and isinstance(schedule, str) and schedule:
                names.append(name)
                schedules.append(schedule)
    signs = plan.get("danger_signs")
    danger = tuple(str(s) for s in cast("list[object]", signs)) if isinstance(signs, list) else ()
    return PlanFacts(medications=tuple(names), schedules=tuple(schedules), danger_signs=danger)


class HealthEducatorWorker(WorkerBase):
    """Teach from the cited discharge plan and run the teach-back protocol."""

    _worker_name = "health_educator"
    _app_id = "b_post_discharge"
    _description = "Explain the discharge medicines in plain language and run teach-back."
    _required_tools = ("who_clinical_guidelines",)

    def _latest_plan(self, ctx: WorkerContext, state: SubjectState) -> Mapping[str, object] | None:
        upstream = ctx.step.inputs.get("discharge_parser")
        if isinstance(upstream, dict):
            return cast("Mapping[str, object]", upstream)
        for event in reversed(state.recent_events):
            output = _result_output(event, "discharge_parser")
            if output is not None:
                return output
        return None

    def _open_session(
        self, state: SubjectState
    ) -> tuple[Session | None, int | None, PlanFacts | None]:
        """The latest session for the topic, the seq that recorded it, and what it taught.

        The taught facts are stored with the session so a reply is scored against exactly the
        lesson that was sent, even when the discharge note has left the loaded event window
        (found by .kiro/pbt/teach-back-properties.py, T1).
        """
        for event in reversed(state.recent_events):
            output = _result_output(event, self.name)
            if output is not None and output.get("topic") == TOPIC:
                taught = output.get("taught")
                facts = (
                    plan_facts(cast("Mapping[str, object]", taught))
                    if isinstance(taught, dict)
                    else None
                )
                return session_from_json(output.get("session")), event.seq, facts
        return None, None, None

    def _reply_after(self, state: SubjectState, seq: int | None) -> str | None:
        latest = state.recent_events[-1] if state.recent_events else None
        if latest is None or seq is None or latest.seq <= seq:
            return None
        if latest.event_type not in REPLY_EVENT_TYPES:
            return None
        text = latest.payload.get("text")
        return text if isinstance(text, str) and text.strip() else None

    async def run(self, ctx: WorkerContext, state: SubjectState) -> WorkerResult:
        self._begin(ctx)
        event_citation = self._event_citation(state, ctx)
        _, guideline_citation = await self._call_tool(
            "who_clinical_guidelines", {"query": "patient education"}, ctx
        )
        citations = (event_citation, guideline_citation)
        rubric = self.kb.load_teach_back_rubric(self._app_id, TOPIC)
        latest_facts = plan_facts(self._latest_plan(ctx, state))
        language = state.subject.locale.split("-")[0].casefold()
        if language not in SUPPORTED_LANGUAGES:
            return self._unavailable(
                ctx, citations, rubric.key_points, state.subject.locale, translation=True
            )

        new_note = isinstance(ctx.step.inputs.get("discharge_parser"), dict)
        session, recorded_seq, taught = (
            (None, None, None) if new_note else self._open_session(state)
        )
        facts = (
            taught
            if taught is not None and session is not None and not session.finished
            else latest_facts
        )
        if session is None or session.finished:
            session = Session(topic=TOPIC)
            reply = None
        else:
            reply = self._reply_after(state, recorded_seq)

        signals: tuple[EscalationSignal, ...] = ()
        if reply is not None:
            asked = build_lesson(rubric, facts, session.level)
            if asked is not None:
                session = advance(session, score_reply(reply, asked.facets), rubric.pass_threshold)
            if session.outcome == "escalated":
                signals = (
                    EscalationSignal(
                        code="TEACH_BACK_FAILURE",
                        observed_at=ctx.clock.now(),
                        evidence=(event_citation,),
                        rule_level=EscalationLevel.ROUTINE,
                        assessed_level=EscalationLevel.ROUTINE,
                        raised_by=self.name,
                    ),
                )

        lesson = build_lesson(rubric, facts, session.level)
        if lesson is None:
            return self._unavailable(ctx, citations, rubric.key_points, "en", translation=False)
        return self._lesson_result(
            ctx,
            citations,
            rubric.key_points,
            lesson=lesson,
            session=session,
            signals=signals,
            taught=facts,
        )

    def _lesson_result(
        self,
        ctx: WorkerContext,
        citations: tuple[Citation, ...],
        key_points: tuple[str, ...],
        *,
        lesson: Lesson,
        session: Session,
        signals: tuple[EscalationSignal, ...],
        taught: PlanFacts,
    ) -> WorkerResult:
        finished = session.finished
        if session.outcome == "passed":
            claim = "The teach-back reply covered the discharge medicine instructions."
        elif session.outcome == "escalated":
            claim = (
                "Teach-back did not pass after two re-teaches. The health worker should teach "
                "in person."
            )
        elif session.scores:
            claim = "The teach-back reply missed part of the instructions, so they were re-taught."
        else:
            claim = "The health educator prepared a teach-back lesson from the discharge note."
        output = EducationResult(
            topic=lesson.topic,
            explanation="" if finished else lesson.explanation,
            audio_script="" if finished else lesson.explanation,
            teach_back_question="" if finished else lesson.question,
            expected_answer_key=key_points,
            answer_terms=tuple(term for facet in lesson.facets for term in facet.terms),
            language="en",
            literacy_level=LEVEL_NAMES[session.levels[-1] if finished else lesson.literacy_level],
            comprehension_score=session.comprehension,
            attempts_count=len(session.scores),
            outcome=session.outcome,
            session=session_to_json(session),
            citations=citations,
        ).model_dump(mode="json")
        output["taught"] = {
            "medication_lines": [
                {"name": name, "schedule": schedule}
                for name, schedule in zip(taught.medications, taught.schedules, strict=True)
            ],
            "danger_signs": list(taught.danger_signs),
        }
        return self._envelope(ctx, claim, citations, output, escalation_signals=signals)

    def _unavailable(
        self,
        ctx: WorkerContext,
        citations: tuple[Citation, ...],
        key_points: tuple[str, ...],
        language: str,
        *,
        translation: bool,
    ) -> WorkerResult:
        claim = (
            f"No reviewed lesson exists for locale {language}; the health worker should teach in "
            "person."
            if translation
            else "The discharge note does not list medicine schedules, so no lesson was prepared."
        )
        output: JsonObject = EducationResult(
            topic=TOPIC,
            explanation="",
            audio_script="",
            teach_back_question="",
            expected_answer_key=key_points,
            language=language,
            translation_needed=translation,
            literacy_level="L3",
            comprehension_score=0.0,
            attempts_count=0,
            outcome="insufficient_data",
            citations=citations,
        ).model_dump(mode="json")
        return self._envelope(ctx, claim, citations, output)
