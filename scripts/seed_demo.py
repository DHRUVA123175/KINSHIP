"""Seed synthetic demo users and subjects for both apps (``make seed-demo``).

Everything here is invented (``.kiro/steering/safety-rules.md``, rule 7): the people, their
histories, and the discharge notes. Medicine names are real so the reviewed interaction table and
the discharge parser have something to work on; no dose or schedule is a recommendation.

How it works:

- History facts (medication changes, caregiver symptom logs, dose reports, appointments) are
  appended with ``KinshipMemory.append_event`` at their historical timestamps.
- Reflections, teach-back lessons, and CHW briefings are not written by hand. The seeder runs the
  production graph through ``TurnManager`` with a clock pinned to each historical moment, so every
  seeded reflection and briefing is what the real reflector and workers produce, with citations.
- Patient replies are replayed on the web channel, so seeding never sends an SMS or WhatsApp
  message. Seeded subjects have no contact numbers.

Idempotent: subject, event, and inbound ids are UUIDv7s derived from a fixed seed, turns use
fixed idempotency keys, and the history is anchored to the subject's original ``created_at``.
Running the seeder again changes nothing.

Usage: ``uv run python scripts/seed_demo.py [--caregiver-github-id ID] [--chw-github-id ID]
[--share-with-github-id ID ...]``. Seeded people are visible to those GitHub accounts.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import os
import sys
from collections.abc import Sequence
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import UUID

from pydantic import SecretStr

from kinship.api.config import ApiSettings
from kinship.api.runtime import TurnBroker, TurnManager, make_llm
from kinship.api.store import ApiStore
from kinship.config import Settings
from kinship.log import get_logger
from kinship.skeleton.checkpoint import open_checkpointer
from kinship.skeleton.contracts import (
    AuditTrail,
    ChannelName,
    Event,
    EventSource,
    EventSourceKind,
    InboundEvent,
    JsonObject,
    JsonValue,
    MergeSection,
    ScheduledWake,
    StateMutation,
    Subject,
    ToolRegistry,
    UserTurn,
)
from kinship.skeleton.errors import SubjectNotFoundError
from kinship.skeleton.memory.backend import KinshipMemory
from kinship.skeleton.memory.database import Database
from kinship.skeleton.memory.episodic import Embedder
from kinship.skeleton.memory.factory import make_memory_backend
from kinship.skeleton.observability.langfuse import NoopTracer
from kinship.skeleton.observability.logging import configure_logging
from kinship.skeleton.observability.metrics import KinshipMetrics
from kinship.skeleton.tools.factory import make_real_registry
from kinship.skeleton.types import EventId, RunId, SubjectId

log = get_logger(__name__)

SEED = "kinship-demo-v1"
SEED_EPOCH_MS = 1_767_225_600_000  # 2026-01-01T00:00:00Z; the time field of every seeded id
APP_A = "a_family_caregiver"
APP_B = "b_post_discharge"
TURN_TIMEOUT_SECONDS = 180.0
REVIEW_DELAY = timedelta(minutes=12)  # the demo user reviews shortly after the pause
DEFAULT_CAREGIVER_GITHUB_ID = "990101"  # synthetic ids; pass real ones for a deployment
DEFAULT_CHW_GITHUB_ID = "990102"
DAY_3, DAY_7, DAY_14 = 3, 7, 14  # check-in days from the reviewed cadence in the App B KB
FAMILY_DRAFT_TEXT = "Help me draft an update for my sister about his medicines."


class SeedError(RuntimeError):
    """A seeded turn did not finish the way the demo story needs."""


def stable_uuid7(*parts: str) -> UUID:
    """A valid UUIDv7 whose random bits come from the seed, so reruns produce the same id."""
    digest = hashlib.sha256(":".join((SEED, *parts)).encode()).digest()
    raw = bytearray(SEED_EPOCH_MS.to_bytes(6, "big") + digest[:10])
    raw[6] = (raw[6] & 0x0F) | 0x70
    raw[8] = (raw[8] & 0x3F) | 0x80
    return UUID(bytes=bytes(raw))


class SeedClock:
    """A clock the seeder moves to each historical moment before acting."""

    def __init__(self) -> None:
        self._now = datetime.now(UTC)

    def now(self) -> datetime:
        return self._now

    def set(self, value: datetime) -> None:
        self._now = value


# ---------------------------------------------------------------------- the demo story
@dataclass(frozen=True, slots=True)
class Fact:
    """A history fact appended directly to the event log."""

    day: float  # days relative to the subject's "now"; negative is the past
    event_type: str
    payload: JsonObject
    profile: JsonObject | None = None  # profile merge applied after the fact, if any


@dataclass(frozen=True, slots=True)
class Turn:
    """A graph turn the seeder runs at a historical moment."""

    day: float
    key: str
    text: str | None = None  # None means a scheduled wake
    wake_kind: str = "weekly_reflection"
    attachment_kind: str | None = None
    expect: str = "completed"
    # How the demo user answers a review the turn pauses for (same path as POST /v1/hitl).
    decide: str | None = "approve"


@dataclass(frozen=True, slots=True)
class Person:
    key: str
    app_id: str
    timezone: str
    locale: str
    history_days: int
    profile: JsonObject
    facts: tuple[Fact, ...]
    turns: tuple[Turn, ...] = field(default=())


def _med(name: str, dose: str, schedule: str) -> JsonValue:
    return {"name": name, "dose": dose, "schedule": schedule}


RUTH_MEDS: list[JsonValue] = [
    _med("donepezil", "10 mg", "every evening"),
    _med("memantine", "10 mg", "twice a day"),
    _med("sertraline", "50 mg", "every morning"),
    _med("lisinopril", "10 mg", "every morning"),
    _med("atorvastatin", "20 mg", "every evening"),
    _med("metformin", "500 mg", "twice a day"),
    _med("levothyroxine", "50 mcg", "before breakfast"),
    _med("vitamin d3", "1000 IU", "every morning"),
    _med("calcium carbonate", "600 mg", "with lunch"),
]
# Caregiver-logged evening confusion episodes per day, from day -49 to day -1 (synthetic).
CONFUSION_PER_DAY = (
    *(0, 1, 2, 1, 3, 1, 0, 2, 1, 1, 0, 2, 1, 1, 2, 0, 1, 1, 2, 1, 0, 1, 1, 2, 1, 0, 2, 1),
    *(3, 4, 4, 5, 4, 4, 5),
    *(5, 6, 6, 7, 6, 6, 7),
    *(8, 9, 9, 10, 9, 9, 10),
)
SLEEP_HOURS = [7.0, 6.5, 7.5, 7.0, 6.0, 7.0, 7.5]


def _ruth() -> Person:
    confusion = tuple(
        Fact(
            day=-49 + index + 0.5,
            event_type="symptom_reported",
            payload={
                "metric": "confusion_episodes",
                "value": count,
                "unit": "episodes per day",
                "text": f"Caregiver log: {count} evening confusion episodes.",
            },
        )
        for index, count in enumerate(CONFUSION_PER_DAY)
    )
    sleep = tuple(
        Fact(
            day=-49 + index + 0.4,
            event_type="vital_recorded",
            payload={"metric": "sleep_hours", "value": SLEEP_HOURS[index % 7], "unit": "hours"},
        )
        for index in range(49)
    )
    visit = Fact(
        day=-3,
        event_type="appointment_scheduled",
        payload={
            "provider_ref": "dr-lindqvist-neurology",
            "specialty": "neurology",
            "starts_at_offset_days": 4,
            "text": "Neurology follow-up with Dr. Lindqvist booked for next week.",
        },
    )
    return Person(
        key="ruth",
        app_id=APP_A,
        timezone="America/Chicago",
        locale="en-US",
        history_days=56,
        profile={
            "preferred_name": "Ruth Alvarez",
            "relationship": "Mother",
            "medications": RUTH_MEDS,
        },
        facts=(*confusion, *sleep, visit),
        turns=(
            Turn(day=-14 + 0.75, key="reflection-1"),
            Turn(day=-7 + 0.75, key="reflection-2"),
            Turn(day=0, key="reflection-3"),
        ),
    )


def _harold() -> Person:
    start: list[JsonValue] = [
        _med("warfarin", "5 mg", "every evening"),
        _med("lisinopril", "20 mg", "every morning"),
    ]
    later = [*start, _med("spironolactone", "25 mg", "every morning")]
    latest = [*later, _med("ibuprofen", "400 mg", "as needed for knee pain")]
    added = "medication_added"
    changes = (
        Fact(-40, added, {"text": "Cardiology added spironolactone."}, {"medications": later}),
        Fact(-18, "symptom_reported", {"text": "Knee pain after gardening, no fall."}),
        Fact(-17, added, {"text": "Urgent care suggested ibuprofen."}, {"medications": latest}),
    )
    return Person(
        key="harold",
        app_id=APP_A,
        timezone="America/New_York",
        locale="en-US",
        history_days=42,
        profile={"preferred_name": "Harold Chen", "relationship": "Father", "medications": start},
        facts=changes,
        turns=(
            Turn(-16.9, "med-check", "He started ibuprofen today. Is that OK with his warfarin?"),
            Turn(-13.25, "reflection-1"),
            Turn(-6.25, "reflection-2"),
            Turn(-0.2, "family-draft", FAMILY_DRAFT_TEXT, expect="paused"),
        ),
    )


def _dolores() -> Person:
    facts = (
        Fact(
            -30, "note_recorded", {"text": "Dolores turns 65 next month; a Medicare letter came."}
        ),
        Fact(
            -9,
            "benefits_deadline_noted",
            {
                "program": "Medicare Part D",
                "deadline_offset_days": 10,
                "text": "Caregiver noted the Part D enrollment window closes in 10 days.",
            },
        ),
    )
    return Person(
        key="dolores",
        app_id=APP_A,
        timezone="America/Denver",
        locale="en-US",
        history_days=35,
        profile={
            "preferred_name": "Dolores Brennan",
            "relationship": "Mother",
            "medications": [_med("amlodipine", "5 mg", "every morning")],
        },
        facts=facts,
        turns=(
            Turn(-8.9, "benefits", "What should I know about Medicare Part D enrollment?"),
            Turn(-6.25, "reflection-1"),
            Turn(0, "reflection-2"),
        ),
    )


def _note(name: str, facility: str) -> str:
    return "\n".join(
        (
            f"Discharge summary (synthetic) for {name}, {facility}",
            "Amlodipine 5 mg every morning",
            "Furosemide 40 mg every morning",
            "Follow up at the clinic in 7 days.",
            "Danger signs: difficulty breathing, swelling of the legs.",
        )
    )


def _doses(days: Sequence[int], missed: frozenset[int]) -> tuple[Fact, ...]:
    return tuple(
        Fact(
            day=day + 0.3,
            event_type="dose_reported",
            payload={"medicine": "furosemide", "taken": day not in missed, "channel": "sms"},
        )
        for day in days
    )


def _patient(key: str, name: str, discharged_day: int, missed: frozenset[int]) -> Person:
    facility = "Kisumu County Referral Hospital"
    day = discharged_day
    reply = (
        "I take amlodipine and furosemide every morning. If I am not sure, I ask my health worker."
    )
    turns = [
        Turn(day + 0.1, "discharge-note", _note(name, facility), attachment_kind="discharge_note")
    ]
    if day <= -DAY_3:
        turns.append(Turn(day + DAY_3, "checkin-day-3", wake_kind="post_discharge_checkin"))
        turns.append(Turn(day + DAY_3 + 0.1, "teach-back-reply", reply))
    if day <= -DAY_7:
        turns.append(Turn(day + DAY_7, "checkin-day-7", wake_kind="post_discharge_checkin"))
    if day <= -DAY_14:
        turns.append(Turn(day + DAY_14, "checkin-day-14", wake_kind="post_discharge_checkin"))
        turns.append(Turn(day + DAY_14 + 0.2, "briefing-day-14", "Prepare the CHW visit briefing."))
    if missed:
        turns.append(Turn(-0.5, "dose-report", "I missed my furosemide dose yesterday evening."))
    if day < 0:
        turns.append(Turn(-0.1, "briefing-now", "Prepare the CHW visit briefing for tomorrow."))
    dose_days = list(range(day + 1, 0))
    return Person(
        key=key,
        app_id=APP_B,
        timezone="Africa/Nairobi",
        locale="en-KE",
        history_days=max(1, -day + 1),
        profile={
            "preferred_name": name,
            "discharge": {"date_offset_days": day, "facility": facility},
        },
        facts=_doses(dose_days, missed),
        turns=tuple(turns),
    )


def demo_people() -> tuple[Person, ...]:
    return (
        _ruth(),
        _harold(),
        _dolores(),
        _patient("grace", "Grace Wanjiru", 0, frozenset()),
        _patient("james", "James Otieno", -7, frozenset({-2})),
        _patient("peter", "Peter Kamau", -30, frozenset({-12, -8, -5, -3, -2})),
    )


# ---------------------------------------------------------------------- seeding
@dataclass(slots=True)
class Totals:
    users: int = 0
    subjects: int = 0
    events: int = 0


class Seeder:
    def __init__(
        self, *, memory: KinshipMemory, store: ApiStore, turns: TurnManager, clock: SeedClock
    ) -> None:
        self.memory = memory
        self.store = store
        self.turns = turns
        self.clock = clock

    async def seed_person(self, person: Person, owners: Sequence[str]) -> int:
        subject_id = SubjectId(stable_uuid7("subject", person.key))
        anchor = await self._ensure_subject(person, subject_id)
        for sub in owners:
            await self.store.grant_access(subject_id, sub, "owner")
        steps: list[Fact | Turn] = sorted((*person.facts, *person.turns), key=lambda s: s.day)
        for index, step in enumerate(steps):
            at = anchor + timedelta(days=step.day)
            self.clock.set(at)
            if isinstance(step, Fact):
                await self._append_fact(person, subject_id, step, index, at)
            else:
                await self._run_turn(person, subject_id, step, owners[0], at)
        events = await self.memory.get_events(subject_id, limit=100_000)
        return len(events)

    async def _ensure_subject(self, person: Person, subject_id: SubjectId) -> datetime:
        """Create the subject once; return the moment its story treats as "now"."""
        try:
            existing = await self.memory.derived.get_subject(subject_id)
        except SubjectNotFoundError:
            anchor = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
            created = anchor - timedelta(days=person.history_days)
            self.clock.set(created)
            subject = Subject(
                subject_id=subject_id,
                app_id=person.app_id,
                timezone=person.timezone,
                locale=person.locale,
                created_at=created,
                profile=_dated_profile(person.profile, anchor),
            )
            await self.memory.create_subject(
                subject,
                source=EventSource(kind=EventSourceKind.SYSTEM, name="seed_demo"),
                audit=AuditTrail.instant(created, node="scripts.seed_demo"),
            )
            log.info("seed_subject_created", subject_id=str(subject_id), app_id=person.app_id)
            return anchor
        return existing.created_at + timedelta(days=person.history_days)

    async def _append_fact(
        self, person: Person, subject_id: SubjectId, fact: Fact, index: int, at: datetime
    ) -> None:
        event_id = EventId(stable_uuid7("event", person.key, str(index), fact.event_type))
        if await self.memory.get_event(event_id) is not None:
            return
        source = EventSource(kind=EventSourceKind.USER, name="seed_demo")
        await self.memory.append_event(
            Event(
                event_id=event_id,
                subject_id=subject_id,
                event_type=fact.event_type,
                timestamp=at,
                payload=_dated_payload(fact.payload, at),
                source=source,
                audit=AuditTrail.instant(at, node="scripts.seed_demo"),
            )
        )
        if fact.profile is not None:
            derived = await self.memory.get_derived_state(subject_id)
            await self.memory.update_derived_state(
                subject_id,
                StateMutation(
                    expected_version=derived.version,
                    changes=(MergeSection(section="profile", value=fact.profile),),
                    reason="medication list updated by the caregiver",
                    timestamp=at,
                    source=source,
                    audit=AuditTrail.instant(at, node="scripts.seed_demo"),
                    caused_by=event_id,
                ),
            )

    async def _run_turn(
        self, person: Person, subject_id: SubjectId, turn: Turn, owner: str, at: datetime
    ) -> None:
        key = f"seed:{SEED}:{person.key}:{turn.key}"
        actor = EventSource(kind=EventSourceKind.USER, name=owner)
        inbound: InboundEvent
        if turn.text is None:
            inbound = ScheduledWake(
                inbound_id=stable_uuid7("inbound", person.key, turn.key),
                app_id=person.app_id,
                subject_id=subject_id,
                received_at=at,
                idempotency_key=key,
                actor=EventSource(kind=EventSourceKind.HOOK, name=turn.wake_kind),
                hook=turn.wake_kind.replace("_", "-"),
                wake_kind=turn.wake_kind,
            )
        else:
            inbound = UserTurn(
                inbound_id=stable_uuid7("inbound", person.key, turn.key),
                app_id=person.app_id,
                subject_id=subject_id,
                received_at=at,
                idempotency_key=key,
                actor=actor,
                channel="web",
                text=turn.text,
                attachment_kind="discharge_note" if turn.attachment_kind else None,
            )
        started = await self.turns.start(
            inbound=inbound,
            channel=cast("ChannelName", "web"),
            origin="scheduler" if turn.text is None else "api",
            user_sub=None if turn.text is None else owner,
            idempotency_key=key,
            defer_if_busy=False,
        )
        if started.turn is None or not started.created:
            return
        record = started.turn
        status = await self._wait(record.turn_id)
        while status == "paused" and turn.expect != "paused" and turn.decide is not None:
            await self._decide(record.turn_id, turn.decide, owner, at)
            status = await self._wait(record.turn_id)
        log.info("seed_turn_finished", subject=person.key, turn=turn.key, status=status)
        if status != turn.expect:
            msg = f"{person.key}/{turn.key}: expected {turn.expect}, got {status}"
            raise SeedError(msg)

    async def _wait(self, turn_id: UUID) -> str:
        outcome = await self.turns.wait(RunId(turn_id), TURN_TIMEOUT_SECONDS)
        return "timeout" if outcome is None else outcome.status

    async def _decide(self, turn_id: UUID, option: str, owner: str, at: datetime) -> None:
        record = await self.store.get_turn(turn_id)
        pending = [] if record is None else await self.turns.pending_decisions(record)
        if record is None or not pending:
            msg = f"turn {turn_id} is paused with no pending decision"
            raise SeedError(msg)
        decision = pending[0]
        options = decision.payload.get("options")
        if not isinstance(options, list) or option not in options:
            msg = f"turn {turn_id}: option {option!r} not offered ({options!r})"
            raise SeedError(msg)
        self.clock.set(at + REVIEW_DELAY)
        if not await self.store.claim_decision(record.turn_id, decision.decision_id):
            msg = f"turn {turn_id}: decision already claimed"
            raise SeedError(msg)
        await self.turns.resume(record, decision, option=option, decided_by=owner, reason=None)


def _dated_payload(payload: JsonObject, at: datetime) -> JsonObject:
    """Replace relative fields with real dates: ``starts_at_offset_days`` becomes ``starts_at``
    (the pre-appointment-brief hook anchors on it) and ``deadline_offset_days`` becomes
    ``deadline``."""
    out = dict(payload)
    starts = out.pop("starts_at_offset_days", None)
    if isinstance(starts, int):
        out["starts_at"] = (at + timedelta(days=starts)).isoformat()
    deadline = out.pop("deadline_offset_days", None)
    if isinstance(deadline, int):
        out["deadline"] = (at + timedelta(days=deadline)).date().isoformat()
    return out


def _dated_profile(profile: JsonObject, anchor: datetime) -> JsonObject:
    """Turn relative discharge offsets into the dates the web app shows."""
    discharge = profile.get("discharge")
    if not isinstance(discharge, dict):
        return profile
    offset = discharge.get("date_offset_days")
    days = offset if isinstance(offset, int) else 0
    when = (anchor + timedelta(days=days)).date().isoformat()
    return {**profile, "discharge": {"date": when, "facility": discharge.get("facility", "")}}


async def seed(
    caregiver: str,
    chw: str,
    share_with: Sequence[str],
    *,
    tools: ToolRegistry | None = None,
    embedder: Embedder | None = None,
) -> Totals:
    """Seed every demo person. ``tools`` and ``embedder`` are injectable for offline tests."""
    settings = ApiSettings()
    core = Settings()
    clock = SeedClock()
    totals = Totals()
    async with AsyncExitStack() as stack:
        memory = make_memory_backend(core, clock=clock, embedder=embedder)
        stack.push_async_callback(memory.close)
        api_db = Database(core.database_url, echo=core.database_echo)
        stack.push_async_callback(api_db.dispose)
        store = ApiStore(api_db, clock)
        saver = await stack.enter_async_context(open_checkpointer(core))
        turns = TurnManager(
            store=store,
            memory=memory,
            tools=tools or make_real_registry(memory),
            llm=make_llm(
                env=settings.kinship_env,
                anthropic_key=_secret(settings.anthropic_api_key),
                anthropic_model=settings.anthropic_model,
                openai_key=_secret(settings.openai_api_key),
                openai_model=settings.openai_model,
            ),
            clock=clock,
            checkpointer=saver,
            broker=TurnBroker(
                max_events=settings.turn_event_buffer,
                retention_seconds=settings.turn_retention_seconds,
            ),
            require_hitl=settings.hitl_all_deliveries,
            tracer=NoopTracer(),
            metrics=KinshipMetrics(),
        )
        stack.push_async_callback(turns.shutdown, TURN_TIMEOUT_SECONDS)
        caregiver_sub, chw_sub = f"github:{caregiver}", f"github:{chw}"
        shared = [f"github:{value}" for value in share_with]
        await store.upsert_user(caregiver_sub, ["caregiver"])
        await store.upsert_user(chw_sub, ["caregiver", "chw"])
        totals.users = 2
        seeder = Seeder(memory=memory, store=store, turns=turns, clock=clock)
        for person in demo_people():
            owner = caregiver_sub if person.app_id == APP_A else chw_sub
            totals.events += await seeder.seed_person(person, [owner, *shared])
            totals.subjects += 1
    return totals


def _secret(value: SecretStr | None) -> str | None:
    return None if value is None else value.get_secret_value()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed synthetic KINSHIP demo data.")
    parser.add_argument(
        "--caregiver-github-id",
        default=os.environ.get("KINSHIP_DEMO_CAREGIVER_GITHUB_ID", DEFAULT_CAREGIVER_GITHUB_ID),
    )
    parser.add_argument(
        "--chw-github-id",
        default=os.environ.get("KINSHIP_DEMO_CHW_GITHUB_ID", DEFAULT_CHW_GITHUB_ID),
    )
    parser.add_argument(
        "--share-with-github-id",
        action="append",
        default=[],
        help="Also give this GitHub account access to every demo person (repeatable).",
    )
    args = parser.parse_args(argv)
    configure_logging(Settings())
    ids = [args.caregiver_github_id, args.chw_github_id, *args.share_with_github_id]
    if not all(str(value).isdigit() for value in ids):
        sys.stderr.write("seed_demo: GitHub ids are numeric\n")
        return 2
    totals = asyncio.run(
        seed(args.caregiver_github_id, args.chw_github_id, args.share_with_github_id)
    )
    sys.stdout.write(
        f"Seeded {totals.users} users, {totals.subjects} subjects, {totals.events} events.\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
