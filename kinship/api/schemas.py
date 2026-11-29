"""Request and response models for the /v1 API.

Spec: .kiro/specs/api-backend/requirements.md, section 7. All models are frozen Pydantic v2 with
``extra="forbid"`` so unknown request fields are rejected rather than silently ignored.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from kinship.skeleton.contracts import Bcp47Locale, Citation, IanaTimezone
from kinship.skeleton.types import JsonObject, JsonValue

MAX_PROFILE_BYTES = 16_384
AppIdIn = Literal["a_family_caregiver", "b_post_discharge"]
ContactChannelIn = Literal["sms", "whatsapp", "ussd"]
IDEMPOTENCY_PATTERN = r"^[A-Za-z0-9._:-]{1,200}$"


class ApiModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _bounded_profile(profile: JsonObject | None) -> None:
    if profile is not None and len(json.dumps(profile)) > MAX_PROFILE_BYTES:
        msg = f"profile exceeds {MAX_PROFILE_BYTES} bytes"
        raise ValueError(msg)


# ---------------------------------------------------------------------- auth
class AuthCallbackIn(ApiModel):
    token: str = Field(min_length=16, max_length=8192, description="API JWT minted by Auth.js.")


class MeOut(ApiModel):
    sub: str
    roles: list[str]
    auth_method: Literal["bearer", "cookie"]
    expires_at: datetime


class AuthSessionOut(ApiModel):
    user: MeOut
    csrf_token: str


# ---------------------------------------------------------------------- subjects
class ContactIn(ApiModel):
    channel: ContactChannelIn
    address: str = Field(min_length=4, max_length=64, pattern=r"^(whatsapp:)?\+?[0-9 ()\-.]{4,32}$")


class SubjectCreateIn(ApiModel):
    app_id: AppIdIn
    timezone: IanaTimezone
    locale: Bcp47Locale
    profile: JsonObject = Field(default_factory=dict)
    contacts: list[ContactIn] = Field(default_factory=list[ContactIn], max_length=10)

    @model_validator(mode="after")
    def _profile_size(self) -> Self:
        _bounded_profile(self.profile)
        return self


class SubjectPatchIn(ApiModel):
    profile: JsonObject | None = Field(
        default=None, description="Keys shallow-merged into the profile section."
    )
    contacts: list[ContactIn] | None = Field(default=None, max_length=10)
    expected_version: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _not_empty(self) -> Self:
        if not self.profile and not self.contacts:
            msg = "provide profile or contacts"
            raise ValueError(msg)
        _bounded_profile(self.profile)
        return self


class SubjectSummaryOut(ApiModel):
    subject_id: UUID
    app_id: str
    timezone: str
    locale: str
    created_at: datetime
    version: int
    open_flag_count: int
    access_role: str


class FlagOut(ApiModel):
    flag_id: str
    code: str
    level: str
    opened_at: datetime
    review_by: datetime | None
    evidence: list[Citation]


class SubjectOut(ApiModel):
    subject_id: UUID
    app_id: str
    timezone: str
    locale: str
    created_at: datetime
    profile: JsonObject
    baseline: JsonObject
    current_plan: JsonObject
    open_flags: list[FlagOut]
    last_reflected_at: datetime | None
    version: int
    contact_channels: list[str]


class SubjectListOut(ApiModel):
    items: list[SubjectSummaryOut]
    next_cursor: UUID | None


# ---------------------------------------------------------------------- turns
class TurnIn(ApiModel):
    text: str = Field(min_length=1, max_length=8000)
    attachment_kind: Literal["discharge_note"] | None = Field(
        default=None, description="Set when the text is a pasted or uploaded discharge note."
    )


class TurnAcceptedOut(ApiModel):
    turn_id: UUID
    subject_id: UUID
    app_id: str
    status: str
    stream_url: str
    hitl_url: str
    audit_url: str


class TurnOut(ApiModel):
    turn_id: UUID
    subject_id: UUID
    app_id: str
    channel: str
    origin: str
    status: str
    error_code: str | None
    created_at: datetime
    updated_at: datetime


class TurnListOut(ApiModel):
    items: list[TurnOut]


# ---------------------------------------------------------------------- hitl
class HitlDecisionOut(ApiModel):
    decision_id: str
    request_id: str
    kind: str
    summary: str
    options: list[str]
    evidence: list[Citation]


class HitlPendingOut(ApiModel):
    turn_id: UUID
    status: str
    pending: list[HitlDecisionOut]


class HitlResolveIn(ApiModel):
    option: str = Field(min_length=1, max_length=64)
    reason: str | None = Field(default=None, max_length=500)


class HitlResolvedOut(ApiModel):
    turn_id: UUID
    decision_id: str
    option: str
    status: str
    stream_url: str


# ---------------------------------------------------------------------- events, audit, reflections
class EventOut(ApiModel):
    event_id: UUID
    seq: int
    event_type: str
    timestamp: datetime
    recorded_at: datetime
    source_kind: str
    source_name: str
    correlation_id: UUID | None
    causation_id: UUID | None
    citations: list[Citation]
    payload: JsonObject
    hash: str
    prev_hash: str


class ChainOut(ApiModel):
    ok: bool
    checked: int
    first_bad_seq: int | None


class SubjectAuditOut(ApiModel):
    subject_id: UUID
    events: list[EventOut]
    next_after_seq: int | None
    chain: ChainOut | None


class TurnAuditOut(ApiModel):
    turn: TurnOut
    events: list[EventOut]


class ToolCallOut(ApiModel):
    tool_call_id: UUID
    tool: str
    run_id: UUID
    status: str
    error: str | None
    input: JsonObject
    output: JsonValue | None
    started_at: datetime
    finished_at: datetime


class DocumentOut(ApiModel):
    uri: str
    app_id: str
    path: str
    version: str
    anchor: str | None
    content: str
    truncated: bool


class CitationResolvedOut(ApiModel):
    source: Literal["event", "tool_call", "document"]
    ref: str
    found: bool
    event: EventOut | None = None
    tool_call: ToolCallOut | None = None
    document: DocumentOut | None = None


class ReflectionOut(ApiModel):
    reflection_id: UUID
    subject_id: UUID
    recorded_at: datetime
    run_id: UUID | None
    report: JsonObject
    citations: list[Citation]


class ReflectionListOut(ApiModel):
    items: list[ReflectionOut]


# ---------------------------------------------------------------------- admin
class SchedulerRunIn(ApiModel):
    subject_id: UUID | None = Field(
        default=None, description="Fire for one subject; omit to fire for every targeted subject."
    )


class SchedulerRunOut(ApiModel):
    hook: str
    enqueued: int
    turn_ids: list[UUID]
    deferred: int


class SchedulerJobOut(ApiModel):
    hook: str
    enabled: bool
    trigger: str
    cron: str | None
    target_app: str
    registered: bool
    next_run_at: datetime | None


class SchedulerJobsOut(ApiModel):
    running: bool
    jobs: list[SchedulerJobOut]


class HealthOut(ApiModel):
    status: Literal["ok"]
    env: str
