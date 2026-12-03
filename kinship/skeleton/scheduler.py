"""Restartable APScheduler wrapper for KINSHIP product wake-ups.

Scheduler manifests live in ``kinship/config/hooks/``. Every fired job creates a typed
``ScheduledWake`` and sends it to the injected graph enqueue callback; there is no scheduler-only
execution path. APScheduler's SQLite job store persists cron jobs across process restarts.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any, cast

from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from kinship.log import get_logger
from kinship.skeleton.contracts import EventSource, EventSourceKind, ScheduledWake
from kinship.skeleton.hooks.loader import HookConfig, load_hooks
from kinship.skeleton.types import JsonObject, SubjectId, uuid7

log = get_logger(__name__)
GraphEnqueue = Callable[[ScheduledWake], Awaitable[None]]
CRON_ENTRYPOINT = "kinship.skeleton.scheduler:run_cron_hook"

# APScheduler persists a job as a textual function reference plus pickled arguments, so the job
# cannot hold the Scheduler (its enqueue callback is a closure over live connections). Each
# started Scheduler registers itself here under its job store URL; the persisted job carries only
# that URL and the hook name. This is the one process-level registry in the module.
_ACTIVE: dict[str, Scheduler] = {}


async def run_cron_hook(jobstore_url: str, hook_name: str) -> None:
    """APScheduler entry point: dispatch a persisted cron job to the live Scheduler."""
    scheduler = _ACTIVE.get(jobstore_url)
    if scheduler is None:
        log.warning("scheduler_not_active", hook=hook_name)
        return
    await scheduler.fire_cron(hook_name)


SubjectProvider = Callable[[HookConfig], Awaitable[Sequence[SubjectId]]]


DOW_NAMES = ("sun", "mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _dow_part(part: str) -> str:
    """One standard-cron day-of-week entry (0 or 7 is Sunday) as APScheduler day names."""
    if not any(ch.isdigit() for ch in part):
        return part
    base, _, step = part.partition("/")
    if "-" in base:
        low, high = base.split("-", 1)
        named = f"{DOW_NAMES[int(low)]}-{DOW_NAMES[int(high)]}"
    else:
        named = DOW_NAMES[int(base)]
    return f"{named}/{step}" if step else named


def cron_trigger(expression: str, timezone: tzinfo = UTC) -> Any:  # noqa: ANN401 - APScheduler trigger
    """An APScheduler trigger with standard crontab meaning.

    APScheduler 3 numbers weekdays from Monday (0 = Monday), while crontab numbers them from
    Sunday, so "0 18 * * 0" would fire on Mondays. Numeric day-of-week values are rewritten as
    day names first.
    """
    fields = expression.split()
    if len(fields) == 5:  # noqa: PLR2004 - minute hour day month day-of-week
        fields[4] = ",".join(_dow_part(part) for part in fields[4].split(","))
    factory: Callable[..., object] = CronTrigger.from_crontab  # type: ignore[reportUnknownMemberType]  # APScheduler lacks complete stubs
    return factory(" ".join(fields), timezone=timezone)


class Scheduler:
    """Register, persist, and fire product wake-up hooks."""

    def __init__(
        self,
        enqueue: GraphEnqueue,
        *,
        hooks_dir: Path | None = None,
        jobstore_url: str = "sqlite:///./var/scheduler.sqlite",
        subject_provider: SubjectProvider | None = None,
    ) -> None:
        self.enqueue = enqueue
        self.hooks_dir = hooks_dir or Path("kinship/config/hooks")
        self.hooks = load_hooks(self.hooks_dir)
        self._by_name = {hook.name: hook for hook in self.hooks}
        self.subject_provider = subject_provider
        self._scheduler: Any = AsyncIOScheduler(
            jobstores={"default": SQLAlchemyJobStore(url=jobstore_url)}
        )
        self._registered: set[str] = set()
        self._jobstore_url = jobstore_url

    @property
    def registered_hooks(self) -> tuple[str, ...]:
        return tuple(sorted(self._registered))

    def register(self) -> int:
        """Register cron hooks; event and relative hooks await their runtime anchor."""
        for hook in self.hooks:
            if not hook.enabled:
                continue
            if hook.trigger.type == "cron" and hook.trigger.cron:
                trigger = cron_trigger(hook.trigger.cron)
                self._scheduler.add_job(
                    CRON_ENTRYPOINT,
                    trigger=trigger,
                    id=hook.name,
                    replace_existing=True,
                    args=[self._jobstore_url, hook.name],
                    misfire_grace_time=hook.trigger.misfire_grace_seconds,
                    coalesce=hook.trigger.coalesce if hook.trigger.coalesce is not None else True,
                )
                self._registered.add(hook.name)
            else:
                # Relative and webhook manifests are registered as known hooks and fired by
                # ``fire_hook`` after the event receiver resolves their anchor.
                self._registered.add(hook.name)
            log.info("scheduler_hook_registered", hook=hook.name, trigger=hook.trigger.type)
        return len(self._registered)

    def start(self) -> None:
        """Start the APScheduler event loop integration."""
        _ACTIVE[self._jobstore_url] = self
        self._scheduler.start()

    def shutdown(self) -> None:
        """Persist jobs and stop scheduler execution."""
        if _ACTIVE.get(self._jobstore_url) is self:
            del _ACTIVE[self._jobstore_url]
        self._scheduler.shutdown(wait=False)

    @property
    def running(self) -> bool:
        return bool(self._scheduler.running)

    def hook(self, hook_name: str) -> HookConfig | None:
        return self._by_name.get(hook_name)

    def next_run_at(self, hook_name: str) -> datetime | None:
        """Next fire time for a registered cron hook; None for other hooks or before start.

        APScheduler computes ``next_run_time`` only once the scheduler is running.
        """
        if not self.running:
            return None
        job = self._scheduler.get_job(hook_name)
        if job is None:
            return None
        value: object = job.next_run_time
        return value if isinstance(value, datetime) else None

    async def run_now(
        self, hook_name: str, subject_id: SubjectId | None = None
    ) -> list[ScheduledWake]:
        """Fire a hook immediately for one subject, or for every subject the provider selects."""
        hook = self._by_name[hook_name]
        if subject_id is not None:
            return [await self.fire_hook(hook_name, subject_id)]
        if self.subject_provider is None:
            log.warning("scheduler_subject_provider_missing", hook=hook_name)
            return []
        return [await self.fire_hook(hook_name, sid) for sid in await self.subject_provider(hook)]

    async def fire_cron(self, hook_name: str) -> None:
        """Resolve active subjects and enqueue each wake through the normal graph router."""
        hook = self._by_name[hook_name]
        if self.subject_provider is None:
            log.warning("scheduler_subject_provider_missing", hook=hook_name)
            return
        for subject_id in await self.subject_provider(hook):
            await self.fire_hook(hook_name, subject_id)
        log.info("scheduler_cron_due", hook=hook_name)

    def due_hooks(self, since: datetime, now: datetime) -> list[tuple[str, datetime]]:
        """(hook, fire time) for every enabled cron hook with a fire time in ``(since, now]``.

        Serverless deployments call this from a periodic function instead of running
        APScheduler in a web container (see deploy/modal_app.py).
        """
        due: list[tuple[str, datetime]] = []
        for hook in self.hooks:
            if not hook.enabled or hook.trigger.type != "cron" or not hook.trigger.cron:
                continue
            trigger = cron_trigger(hook.trigger.cron)
            fire: object = trigger.get_next_fire_time(None, since)
            while isinstance(fire, datetime) and fire <= now:
                if fire > since:
                    due.append((hook.name, fire))
                fire = trigger.get_next_fire_time(fire, fire + timedelta(seconds=1))
        return due

    async def run_due(self, since: datetime, now: datetime) -> list[ScheduledWake]:
        """Fire every due cron hook for its target subjects, once per fire time."""
        wakes: list[ScheduledWake] = []
        if self.subject_provider is None:
            log.warning("scheduler_subject_provider_missing", hook="*")
            return wakes
        for hook_name, fire in self.due_hooks(since, now):
            for subject_id in await self.subject_provider(self._by_name[hook_name]):
                wakes.append(await self.fire_hook(hook_name, subject_id, occurrence=fire))
        log.info("scheduler_due_hooks_fired", count=len(wakes))
        return wakes

    async def fire_hook(
        self, hook_name: str, subject_id: SubjectId, *, occurrence: datetime | None = None
    ) -> ScheduledWake:
        """Create and enqueue a ScheduledWake through the normal graph router.

        With ``occurrence`` the idempotency key is deterministic, so a retried cron run maps to the
        same turn; manual runs get a unique key.
        """
        hook = self._by_name[hook_name]
        now = datetime.now(UTC)
        instance = occurrence.isoformat() if occurrence is not None else str(uuid7())
        wake = ScheduledWake(
            app_id=hook.target.app,
            subject_id=subject_id,
            received_at=now,
            idempotency_key=f"hook:{hook.name}:{subject_id}:{instance}",
            actor=EventSource(kind=EventSourceKind.HOOK, name=hook.name),
            hook=hook.name,
            wake_kind=str(hook.payload.get("wake_kind", hook.name)),
            payload=cast("JsonObject", hook.payload),
        )
        await self.enqueue(wake)
        log.info("scheduler_wake_enqueued", hook=hook.name, subject_id=str(subject_id))
        return wake
