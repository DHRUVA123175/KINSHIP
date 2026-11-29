"""Frozen Pydantic models for reviewed KINSHIP knowledge-base entries.

Every record requires a source and reviewer metadata. The loader rejects uncited records before
workers can see them.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import Field

from kinship.skeleton.types import Frozen

KBLevel = Literal["emergency", "urgent", "routine", "monitor"]
InteractionSeverity = Literal["info", "warning", "danger"]


class RedFlagEntry(Frozen):
    code: str = Field(min_length=1)
    synonyms: tuple[str, ...] = Field(min_length=1)
    level: KBLevel
    source: str = Field(min_length=1)
    reviewer: str = Field(min_length=1)
    last_reviewed: date


class DrugInteractionEntry(Frozen):
    drug_a: str = Field(min_length=1)
    drug_b: str = Field(min_length=1)
    severity: InteractionSeverity
    mechanism: str = Field(min_length=1)
    source: str = Field(min_length=1)
    reviewer: str = Field(min_length=1)
    last_reviewed: date


class DoseRangeEntry(Frozen):
    """Per-administration dose range for one ingredient, in milligrams."""

    drug: str = Field(min_length=1)
    min_mg: float = Field(gt=0.0)
    max_mg: float = Field(gt=0.0)
    source: str = Field(min_length=1)
    reviewer: str = Field(min_length=1)
    last_reviewed: date


class BenefitsRule(Frozen):
    program: str = Field(min_length=1)
    eligibility_criteria: str = Field(min_length=1)
    statute_citation: str = Field(min_length=1)
    cms_manual_citation: str = Field(min_length=1)
    effective_date: date
    reviewer: str = Field(min_length=1)


class DangerSignEntry(Frozen):
    code: str = Field(min_length=1)
    synonyms: tuple[str, ...] = Field(min_length=1)
    level: Literal["emergency", "urgent"]
    source: str = Field(min_length=1)
    reviewer: str = Field(min_length=1)


class TeachBackRubric(Frozen):
    topic: str = Field(min_length=1)
    key_points: tuple[str, ...] = Field(min_length=1)
    scoring_rules: dict[str, float] = Field(min_length=1)
    pass_threshold: float = Field(ge=0.0, le=1.0)
    source: str = Field(min_length=1)
    reviewer: str = Field(min_length=1)


class CheckinCadenceEntry(Frozen):
    day: int = Field(gt=0)
    rationale: str = Field(min_length=1)
    source: str = Field(min_length=1)
    reviewer: str = Field(min_length=1)
