"""Phase 4 scheduler hook loading and graph-entry wake test."""

from __future__ import annotations

from pathlib import Path

from kinship.skeleton.contracts import ScheduledWake
from kinship.skeleton.hooks.loader import load_hooks
from kinship.skeleton.scheduler import Scheduler
from kinship.skeleton.types import new_subject_id


async def test_scheduler_loads_all_hooks_and_enqueues_typed_wake(tmp_path: Path) -> None:
    wakes: list[ScheduledWake] = []

    async def enqueue(wake: ScheduledWake) -> None:
        wakes.append(wake)

    hooks = load_hooks(Path("kinship/config/hooks"))
    scheduler = Scheduler(
        enqueue,
        hooks_dir=Path("kinship/config/hooks"),
        jobstore_url=f"sqlite:///{tmp_path / 'jobs.sqlite'}",
    )
    assert len(hooks) == 8
    assert scheduler.register() == 8
    wake = await scheduler.fire_hook("weekly-reflection", new_subject_id())
    assert wake.event_type == "scheduled_wake"
    assert len(wakes) == 1
