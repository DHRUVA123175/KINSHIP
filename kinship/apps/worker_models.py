"""Typed domain outputs for the ten Phase 3 workers.

These models stay separate from the skeleton ``WorkerResult`` envelope. The envelope carries
claims, audit, retry metadata, and this JSON-serializable domain payload.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from kinship.skeleton.contracts import Citation
from kinship.skeleton.types import Frozen, JsonObject


class MedSafetyResult(Frozen):
    severity: Literal["info", "warning", "danger"]
    interactions: tuple[str, ...]
    interaction_findings: tuple[JsonObject, ...] = ()
    duplicate_therapies: tuple[str, ...] = ()
    dose_warnings: tuple[JsonObject, ...] = ()
    recommended_actions: tuple[str, ...]
    citations: tuple[Citation, ...] = Field(min_length=1)


class TriageResult(Frozen):
    classification: Literal["red_flag", "urgent", "watchful_waiting", "routine"]
    reasoning: str
    recommended_action: str
    citations: tuple[Citation, ...] = Field(min_length=1)


class BenefitsResult(Frozen):
    eligibility_matrix: dict[str, str]
    deadlines: tuple[str, ...]
    recommended_next_actions: tuple[str, ...]
    citations: tuple[Citation, ...] = Field(min_length=1)


class CommsResult(Frozen):
    drafted_messages: tuple[str, ...]
    recipients: tuple[str, ...]
    suggested_channel: Literal["web", "whatsapp", "sms"]
    citations: tuple[Citation, ...] = Field(min_length=1)


class ReflectionResult(Frozen):
    drift_summary: str
    watch_items: tuple[str, ...]
    visit_prep_questions: tuple[str, ...]
    citations: tuple[Citation, ...] = Field(min_length=1)


class DischargePlan(Frozen):
    conditions: tuple[str, ...]
    medications: tuple[str, ...]
    medication_lines: tuple[JsonObject, ...] = ()
    follow_ups: tuple[str, ...]
    danger_signs: tuple[str, ...]
    education_points: tuple[str, ...]
    source_snippets: tuple[str, ...]
    confidence_scores: dict[str, float]
    citations: tuple[Citation, ...] = Field(min_length=1)


class EducationResult(Frozen):
    topic: str = "medication_adherence"
    explanation: str
    audio_script: str
    teach_back_question: str
    expected_answer_key: tuple[str, ...]
    answer_terms: tuple[str, ...] = ()
    language: str
    translation_needed: bool = False
    literacy_level: Literal["L1", "L2", "L3"]
    comprehension_score: float = Field(ge=0.0, le=1.0)
    attempts_count: int = Field(ge=0)
    outcome: Literal["asked", "in_progress", "passed", "escalated", "insufficient_data"] = "asked"
    session: JsonObject | None = None
    citations: tuple[Citation, ...] = Field(min_length=1)


class AdherenceResult(Frozen):
    scheduled_checkins: tuple[int, ...]
    adherence_trend: Literal["unknown", "stable", "improving", "declining"]
    flags: tuple[str, ...]
    citations: tuple[Citation, ...] = Field(min_length=1)


class DangerSignResult(Frozen):
    classification: Literal["ESCALATE_CHW", "ESCALATE_CLINIC", "WATCH", "ROUTINE"]
    recommended_action: str
    urgency: Literal["now", "same_day", "next_visit", "monitor"]
    citations: tuple[Citation, ...] = Field(min_length=1)


class BriefingResult(Frozen):
    prioritized_concerns: tuple[str, ...]
    suggested_questions: tuple[str, ...]
    drift_summary: str
    citations: tuple[Citation, ...] = Field(min_length=1)
