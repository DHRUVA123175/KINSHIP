"""Serverless scheduler entry point: fire due cron hooks once, run their turns, exit.

Spec: .kiro/specs/deployment/requirements.md, section 2. Used by the Modal periodic function in
``deploy/modal_app.py`` (web containers scale to zero, so they must not own the schedule) and by
``make cron`` locally. Each fire time has a deterministic idempotency key, so overlapping or
retried windows start each turn once. Turns run to completion or a HITL pause in this process;
paused turns resume from the shared Postgres checkpoint through the web API.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta

from kinship.api.config import ApiSettings
from kinship.api.main import build_runtime, make_scheduler
from kinship.config import Settings
from kinship.log import get_logger
from kinship.skeleton.observability.logging import configure_logging

log = get_logger(__name__)
TURN_GRACE_SECONDS = 600.0


async def run_due_hooks(window: timedelta, *, now: datetime | None = None) -> int:
    """Fire hooks due in ``(now - window, now]``. Returns the number of wakes enqueued."""
    settings = ApiSettings().model_copy(update={"scheduler_enabled": False})
    current = now or datetime.now(UTC)
    async with AsyncExitStack() as stack:
        runtime = await build_runtime(settings, stack)
        scheduler = make_scheduler(settings, runtime.store, runtime.turns)
        wakes = await scheduler.run_due(current - window, current)
        await runtime.turns.shutdown(TURN_GRACE_SECONDS)
    log.info("cron_window_done", wakes=len(wakes), window_seconds=window.total_seconds())
    return len(wakes)


def main() -> int:
    parser = argparse.ArgumentParser(description="Fire KINSHIP cron hooks due in a window.")
    parser.add_argument("--window-minutes", type=int, default=15)
    args = parser.parse_args()
    configure_logging(Settings())
    count = asyncio.run(run_due_hooks(timedelta(minutes=args.window_minutes)))
    sys.stdout.write(f"fired {count} wakes\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
