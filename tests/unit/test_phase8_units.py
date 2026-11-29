"""Unit tests for Phase 8 modules: matching, medications, teach-back parsing, routing, scheduler
windows, document resolution, metrics, Sentry scrubbing, and logging."""

from __future__ import annotations

import io
import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast

import pytest
import structlog

from kinship.apps.a_family_caregiver.config import AppConfigA
from kinship.apps.a_family_caregiver.medications import parse_dose_mg
from kinship.apps.b_post_discharge.config import AppConfigB
from kinship.apps.b_post_discharge.teach_back import parse_medication_lines
from kinship.config import Settings
from kinship.skeleton.contracts import EventSource, EventSourceKind, ScheduledWake, UserTurn
from kinship.skeleton.knowledge.loader import KBLoader
from kinship.skeleton.knowledge.matching import contains_phrase, normalize_text
from kinship.skeleton.observability.langfuse import NoopTracer
from kinship.skeleton.observability.logging import configure_logging
from kinship.skeleton.observability.metrics import KinshipMetrics
from kinship.skeleton.observability.sentry import _scrub  # pyright: ignore[reportPrivateUsage]
from kinship.skeleton.scheduler import Scheduler
from kinship.skeleton.testing.pbt import T0, subject_state


# ---------------------------------------------------------------------------- matching
@pytest.mark.parametrize(
    ("text", "phrase", "expected"),
    [
        ("Chest\n  PAIN since lunch", "chest pain", True),
        ("her benefits letter", "fit", False),
        ("she had a fit today", "fit", True),
        ("two convulsions overnight", "convulsion", True),
        ("\u60a3\u8005\u5927\u91cf\u51fa\u8840\u4e86", "\u5927\u91cf\u51fa\u8840", True),
        ("outfit", "fit", False),
    ],
)
def test_contains_phrase(text: str, phrase: str, expected: bool) -> None:
    assert contains_phrase(text, phrase) is expected


def test_normalize_text_collapses_whitespace_and_case() -> None:
    assert normalize_text("  A\tB \n C ") == "a b c"


# ---------------------------------------------------------------------------- medications
@pytest.mark.parametrize(
    ("dose", "mg"),
    [
        ("10 mg", 10.0),
        ("10MG", 10.0),
        ("1,000 mg", 1000.0),
        ("0.5 g", 500.0),
        ("250 mcg", 0.25),
        ("250 \u00b5g", 0.25),
        ("one tablet", None),
        ("5 mgx", None),
    ],
)
def test_parse_dose_mg(dose: str, mg: float | None) -> None:
    parsed = parse_dose_mg(dose)
    if mg is None:
        assert parsed is None
    else:
        assert parsed == pytest.approx(mg)


def test_parse_medication_lines_keeps_text_as_written() -> None:
    text = "Amoxicillin 500 mg twice a day\n- Synmed 1 tablet at night\nRest"
    assert parse_medication_lines(text) == (
        {"name": "Amoxicillin", "dose": "500 mg", "schedule": "twice a day"},
        {"name": "Synmed", "dose": "1 tablet", "schedule": "at night"},
    )


# ---------------------------------------------------------------------------- routing
def _turn(app_id: str, text: str, kind: Literal["discharge_note"] | None = None) -> UserTurn:
    state = subject_state(app_id=app_id)
    return UserTurn(
        app_id=app_id,
        subject_id=state.subject.subject_id,
        received_at=T0,
        idempotency_key="unit",
        actor=EventSource(kind=EventSourceKind.USER, name="unit"),
        channel="web",
        text=text,
        attachment_kind=kind,
    )


@pytest.mark.parametrize(
    ("text", "workers"),
    [
        ("She started a new prescription today", ["med_safety"]),
        ("Does Medicare cover her?", ["benefits_nav"]),
        ("Help me draft an update for my brother", ["family_comms"]),
        ("She felt dizzy after lunch", ["symptom_triage"]),
        ("Hello", ["care_plan_reflector"]),
    ],
)
def test_app_a_routing(text: str, workers: list[str]) -> None:
    config = AppConfigA()
    route = config.router(_turn("a_family_caregiver", text), subject_state(), config.worker_map)
    assert route is not None
    assert [step.worker for step in route.steps] == workers


def test_app_b_routes_a_discharge_note_in_three_waves() -> None:
    config = AppConfigB()
    route = config.router(
        _turn("b_post_discharge", "Synmed 1 tablet every morning", "discharge_note"),
        subject_state(app_id="b_post_discharge"),
        config.worker_map,
    )
    assert route is not None
    assert [s.worker for s in route.steps] == [
        "discharge_parser",
        "health_educator",
        "chw_briefing",
    ]
    assert route.steps[2].depends_on == ("discharge_parser", "health_educator")


# ---------------------------------------------------------------------------- scheduler window
def test_due_hooks_finds_each_cron_fire_time_once(tmp_path: Path) -> None:
    async def enqueue(_wake: ScheduledWake) -> None:
        return None

    scheduler = Scheduler(enqueue, jobstore_url=f"sqlite:///{tmp_path / 'jobs.sqlite'}")
    # weekly-reflection is "0 18 * * 0": Sunday 18:00 UTC. 2026-01-04 is a Sunday.
    sunday = datetime(2026, 1, 4, 18, 0, tzinfo=UTC)
    window = scheduler.due_hooks(sunday - timedelta(minutes=15), sunday)
    assert ("weekly-reflection", sunday) in window
    assert not scheduler.due_hooks(sunday, sunday + timedelta(minutes=15))
    week = scheduler.due_hooks(sunday - timedelta(days=7), sunday)
    assert [fire for name, fire in week if name == "weekly-reflection"] == [sunday]


# ---------------------------------------------------------------------------- documents
@pytest.mark.parametrize(
    ("uri", "resolves"),
    [
        ("kb://a_family_caregiver/benefits/phase3@1#part-a", True),
        ("kb://a_family_caregiver/benefits/phase3@2#part-a", False),
        ("kb://a_family_caregiver/../../../../README@1", False),
        ("kb://a_family_caregiver/benefits/phase3@1#missing", False),
        ("https://example.test/doc@1", False),
    ],
)
def test_resolve_document_checks_version_and_path(uri: str, resolves: bool) -> None:
    assert (KBLoader().resolve_document(uri) is not None) is resolves


# ---------------------------------------------------------------------------- observability
def test_metrics_render_without_ids() -> None:
    metrics = KinshipMetrics()
    metrics.turn_started("a_family_caregiver", "api", "web")
    metrics.citations_checked("a_family_caregiver", claims=4, rendered=3)
    body = metrics.render().decode()
    assert 'kinship_citation_coverage_ratio{app="a_family_caregiver"} 0.75' in body
    assert 'kinship_claims_total{app="a_family_caregiver",outcome="dropped"} 1.0' in body


def test_sentry_scrub_drops_request_data_locals_and_messages() -> None:
    frames: list[dict[str, Any]] = [{"vars": {"a": 1}}]
    event: dict[str, Any] = {
        "request": {"data": "body", "headers": {"authorization": "x"}, "url": "/v1/x"},
        "exception": {
            "values": [{"type": "E", "value": "secret", "stacktrace": {"frames": frames}}]
        },
        "breadcrumbs": {"values": []},
        "user": {"id": "u", "email": "e"},
    }
    scrubbed = cast("dict[str, Any]", _scrub(event, {}))  # type: ignore[arg-type]  # plain dict event
    assert scrubbed["request"] == {"url": "/v1/x"}
    assert scrubbed["exception"]["values"][0]["value"] == ""
    assert "vars" not in scrubbed["exception"]["values"][0]["stacktrace"]["frames"][0]
    assert "breadcrumbs" not in scrubbed
    assert scrubbed["user"] == {"id": "u"}


def test_noop_tracer_is_inert() -> None:
    tracer = NoopTracer()
    with tracer.span("x", metadata={"a": 1}) as span:
        span.set(b=2)
    assert tracer.backend == "none"


def test_json_logging_redacts_phi_and_routes_stdlib() -> None:
    stream = io.StringIO()
    configure_logging(Settings(log_format="json", log_level="INFO"))
    handler = cast("logging.StreamHandler[io.StringIO]", logging.getLogger().handlers[0])
    handler.setStream(stream)
    structlog.get_logger("unit").info("event_logged", text="private words", subject_id="s1")
    logging.getLogger("uvicorn.access").warning("stdlib line")
    lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    structlog.reset_defaults()
    assert lines[0]["event"] == "event_logged"
    assert lines[0]["text"] == "[redacted]"
    assert lines[0]["subject_id"] == "s1"
    assert lines[1]["event"] == "stdlib line"
