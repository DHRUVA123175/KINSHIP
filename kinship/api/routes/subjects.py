"""Subject routes: list, create, read, and patch subjects the caller can access.

Spec: .kiro/specs/api-backend/requirements.md, section 3.2. Creating a subject grants the caller
the ``owner`` role. Profile changes go through ``MemoryBackend.update_derived_state`` so they are
journaled in the event log with optimistic concurrency. Contact addresses are stored only as keyed
hashes and are never returned; responses list the channels that have a contact on file.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from kinship.api.deps import (
    RuntimeDep,
    SubjectIdPath,
    accessible_subject,
    user_rate_limit,
)
from kinship.api.errors import ApiError, conflict, unavailable
from kinship.api.schemas import (
    AppIdIn,
    ContactIn,
    FlagOut,
    SubjectCreateIn,
    SubjectListOut,
    SubjectOut,
    SubjectPatchIn,
    SubjectSummaryOut,
)
from kinship.api.security import Principal, contact_hash
from kinship.api.store import ContactConflictError
from kinship.log import get_logger
from kinship.skeleton.contracts import (
    AuditTrail,
    DerivedState,
    EventSource,
    EventSourceKind,
    MergeSection,
    StateMutation,
    Subject,
)
from kinship.skeleton.errors import InvalidMutationError, VersionConflictError
from kinship.skeleton.types import SubjectId, new_subject_id

log = get_logger(__name__)
router = APIRouter(prefix="/v1/subjects", tags=["subjects"])
SubjectsPrincipal = Annotated[Principal, Depends(user_rate_limit("subjects"))]


def subject_out(subject: Subject, derived: DerivedState, channels: list[str]) -> SubjectOut:
    return SubjectOut(
        subject_id=subject.subject_id,
        app_id=subject.app_id,
        timezone=subject.timezone,
        locale=subject.locale,
        created_at=subject.created_at,
        profile=derived.profile,
        baseline=derived.baseline,
        current_plan=derived.current_plan,
        open_flags=[
            FlagOut(
                flag_id=flag.flag_id,
                code=flag.code,
                level=flag.level.value,
                opened_at=flag.opened_at,
                review_by=flag.review_by,
                evidence=list(flag.evidence),
            )
            for flag in derived.open_flags
        ],
        last_reflected_at=derived.last_reflected_at,
        version=derived.version,
        contact_channels=channels,
    )


async def _check_contacts(
    runtime: RuntimeDep, contacts: list[ContactIn], owner: SubjectId | None
) -> list[tuple[str, str]]:
    """Hash contacts and reject any already registered to a different subject."""
    if not contacts:
        return []
    key = runtime.settings.contact_hash_key
    if key is None:
        raise unavailable("contacts_not_configured", "Contact registration is not configured.")
    hashed = [(c.channel, contact_hash(key.get_secret_value(), c.address)) for c in contacts]
    for channel, digest in hashed:
        found = await runtime.store.resolve_contact(channel, digest)
        if found is not None and found[0] != owner:
            raise conflict("contact_in_use", "A contact is already registered to another subject.")
    return hashed


async def _register(runtime: RuntimeDep, subject: Subject, hashed: list[tuple[str, str]]) -> None:
    for channel, digest in hashed:
        try:
            await runtime.store.register_contact(
                subject_id=subject.subject_id, app_id=subject.app_id, channel=channel, digest=digest
            )
        except ContactConflictError as exc:
            raise conflict(
                "contact_in_use", "A contact is already registered to another subject."
            ) from exc


@router.get("", response_model=SubjectListOut, summary="Subjects the caller can access")
async def list_subjects(
    principal: SubjectsPrincipal,
    runtime: RuntimeDep,
    app_id: Annotated[AppIdIn | None, Query()] = None,
    cursor: Annotated[UUID | None, Query(description="next_cursor from the previous page")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> SubjectListOut:
    rows = await runtime.store.list_subjects(
        principal.sub, app_id=app_id, after=cursor, limit=limit
    )
    items = [
        SubjectSummaryOut(
            subject_id=row.subject.subject_id,
            app_id=row.subject.app_id,
            timezone=row.subject.timezone,
            locale=row.subject.locale,
            created_at=row.subject.created_at,
            version=row.version,
            open_flag_count=row.open_flag_count,
            access_role=row.role,
        )
        for row in rows
    ]
    next_cursor = items[-1].subject_id if len(items) == limit else None
    return SubjectListOut(items=items, next_cursor=next_cursor)


@router.post(
    "",
    response_model=SubjectOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a subject owned by the caller",
)
async def create_subject(
    body: SubjectCreateIn, principal: SubjectsPrincipal, runtime: RuntimeDep
) -> SubjectOut:
    hashed = await _check_contacts(runtime, body.contacts, None)
    now = runtime.clock.now()
    subject = Subject(
        subject_id=new_subject_id(),
        app_id=body.app_id,
        timezone=body.timezone,
        locale=body.locale,
        created_at=now,
        profile=body.profile,
    )
    derived = await runtime.memory.create_subject(
        subject,
        source=EventSource(kind=EventSourceKind.USER, name=principal.sub),
        audit=AuditTrail.instant(now, node="api.subjects.create"),
    )
    await runtime.store.grant_access(subject.subject_id, principal.sub, "owner")
    await _register(runtime, subject, hashed)
    log.info("subject_created", subject_id=str(subject.subject_id), app_id=subject.app_id)
    channels = await runtime.store.contact_channels(subject.subject_id)
    return subject_out(subject, derived, channels)


@router.get("/{subject_id}", response_model=SubjectOut, summary="Read one subject")
async def get_subject(
    subject_id: SubjectIdPath, principal: SubjectsPrincipal, runtime: RuntimeDep
) -> SubjectOut:
    subject = await accessible_subject(runtime, principal, subject_id)
    derived = await runtime.memory.get_derived_state(subject.subject_id)
    channels = await runtime.store.contact_channels(subject.subject_id)
    return subject_out(subject, derived, channels)


@router.patch(
    "/{subject_id}",
    response_model=SubjectOut,
    summary="Merge profile keys and add contacts (journaled, optimistic concurrency)",
)
async def patch_subject(
    subject_id: SubjectIdPath,
    body: SubjectPatchIn,
    principal: SubjectsPrincipal,
    runtime: RuntimeDep,
) -> SubjectOut:
    subject = await accessible_subject(runtime, principal, subject_id)
    hashed = await _check_contacts(runtime, body.contacts or [], subject.subject_id)
    derived = await runtime.memory.get_derived_state(subject.subject_id)
    if body.profile:
        now = runtime.clock.now()
        try:
            derived = await runtime.memory.update_derived_state(
                subject.subject_id,
                StateMutation(
                    expected_version=(
                        body.expected_version
                        if body.expected_version is not None
                        else derived.version
                    ),
                    changes=(MergeSection(section="profile", value=body.profile),),
                    reason="profile updated through the API",
                    timestamp=now,
                    source=EventSource(kind=EventSourceKind.USER, name=principal.sub),
                    audit=AuditTrail.instant(now, node="api.subjects.patch"),
                ),
            )
        except VersionConflictError as exc:
            raise conflict("version_conflict", "The subject changed; reload and retry.") from exc
        except InvalidMutationError as exc:
            raise ApiError(422, "invalid_mutation", "The profile change is not valid.") from exc
    await _register(runtime, subject, hashed)
    log.info("subject_updated", subject_id=str(subject.subject_id), version=derived.version)
    channels = await runtime.store.contact_channels(subject.subject_id)
    return subject_out(subject, derived, channels)
