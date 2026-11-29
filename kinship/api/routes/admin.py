"""Admin routes: fire a scheduler hook now and list scheduler jobs. Requires the ``admin`` role.

Spec: .kiro/specs/api-backend/requirements.md, section 3.9. Fired hooks go through the same
``Scheduler.fire_hook`` path as cron, so every wake is a normal graph turn.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, status

from kinship.api.deps import RuntimeDep, require_role
from kinship.api.errors import ApiError, not_found, unavailable
from kinship.api.runtime import APP_IDS
from kinship.api.schemas import SchedulerJobOut, SchedulerJobsOut, SchedulerRunIn, SchedulerRunOut
from kinship.api.security import Principal
from kinship.log import get_logger
from kinship.skeleton.errors import SubjectNotFoundError
from kinship.skeleton.scheduler import Scheduler
from kinship.skeleton.types import SubjectId

log = get_logger(__name__)
router = APIRouter(prefix="/v1/admin", tags=["admin"])
AdminPrincipal = Annotated[Principal, Depends(require_role("admin", "admin"))]
RUNNABLE_APPS = frozenset(APP_IDS.values())
RUNNABLE_TRIGGERS = frozenset({"cron", "relative"})  # webhook and lifecycle hooks need an event
HookNamePath = Annotated[str, Path(pattern=r"^[a-z0-9_-]{1,100}$")]


def _scheduler(runtime: RuntimeDep) -> Scheduler:
    if runtime.scheduler is None:
        raise unavailable("scheduler_disabled", "The scheduler is disabled.")
    return runtime.scheduler


@router.post(
    "/scheduler/run/{hook_name}",
    response_model=SchedulerRunOut,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Fire a scheduler hook now",
)
async def run_hook(
    hook_name: HookNamePath,
    principal: AdminPrincipal,
    runtime: RuntimeDep,
    body: SchedulerRunIn | None = None,
) -> SchedulerRunOut:
    scheduler = _scheduler(runtime)
    hook = scheduler.hook(hook_name)
    if hook is None:
        raise not_found("hook_not_found", "Scheduler hook not found.")
    subject = None if body is None or body.subject_id is None else SubjectId(body.subject_id)
    if hook.target.app not in RUNNABLE_APPS or hook.trigger.type not in RUNNABLE_TRIGGERS:
        raise ApiError(422, "hook_not_runnable", "This hook cannot be fired manually.")
    if subject is not None:
        try:
            record = await runtime.memory.derived.get_subject(subject)
        except SubjectNotFoundError as exc:
            raise not_found("subject_not_found", "Subject not found.") from exc
        if record.app_id != hook.target.app:
            raise ApiError(422, "hook_app_mismatch", "The hook targets a different app.")
    wakes = await scheduler.run_now(hook_name, subject)
    turn_ids: list[UUID] = []
    for wake in wakes:
        turn = await runtime.store.turn_by_idempotency(wake.subject_id, wake.idempotency_key)
        if turn is not None:
            turn_ids.append(turn.turn_id)
    log.info("admin_hook_fired", hook=hook_name, user_sub=principal.sub, wakes=len(wakes))
    return SchedulerRunOut(
        hook=hook_name,
        enqueued=len(turn_ids),
        turn_ids=turn_ids,
        deferred=len(wakes) - len(turn_ids),
    )


@router.get("/scheduler/jobs", response_model=SchedulerJobsOut, summary="Scheduler hooks and jobs")
async def list_jobs(principal: AdminPrincipal, runtime: RuntimeDep) -> SchedulerJobsOut:
    scheduler = _scheduler(runtime)
    registered = set(scheduler.registered_hooks)
    jobs = [
        SchedulerJobOut(
            hook=hook.name,
            enabled=hook.enabled,
            trigger=hook.trigger.type,
            cron=hook.trigger.cron,
            target_app=hook.target.app,
            registered=hook.name in registered,
            next_run_at=scheduler.next_run_at(hook.name),
        )
        for hook in scheduler.hooks
    ]
    log.info("admin_jobs_listed", user_sub=principal.sub, count=len(jobs))
    return SchedulerJobsOut(running=scheduler.running, jobs=jobs)
