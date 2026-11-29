"""Prometheus metrics for turns, workers, HITL, and citations.

Spec: .kiro/specs/observability/requirements.md, section 3.

Metrics live in a ``CollectorRegistry`` owned by one ``KinshipMetrics`` instance (injected, never
the global default registry), so tests get isolated counters. Labels are bounded enums only
(app, origin, channel, status, worker name, verdict, kind); ids never become labels.

Derived rates for dashboards:
- worker error rate: ``kinship_worker_runs_total{outcome!="ok"} / kinship_worker_runs_total``
- HITL pause rate: ``kinship_hitl_pauses_total / kinship_turns_started_total``
- citation coverage: ``kinship_claims_total{outcome="rendered"} / kinship_claims_total``
"""

from __future__ import annotations

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest
from prometheus_client.exposition import CONTENT_TYPE_LATEST

TURN_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60, 120, 300)
CONTENT_TYPE = CONTENT_TYPE_LATEST


class KinshipMetrics:
    """All KINSHIP metrics in one isolated registry."""

    def __init__(self) -> None:
        self.registry = CollectorRegistry(auto_describe=True)
        self.turns_started = Counter(
            "kinship_turns_started_total",
            "Turns started.",
            ["app", "origin", "channel"],
            registry=self.registry,
        )
        self.turns_finished = Counter(
            "kinship_turns_finished_total",
            "Turn run segments that ended, by status (completed, paused, failed).",
            ["app", "status"],
            registry=self.registry,
        )
        self.turn_duration = Histogram(
            "kinship_turn_duration_seconds",
            "Wall time of one turn run segment (start or resume to done or pause).",
            ["app", "status"],
            buckets=TURN_BUCKETS,
            registry=self.registry,
        )
        self.worker_runs = Counter(
            "kinship_worker_runs_total",
            "Worker attempts by result status.",
            ["app", "worker", "outcome"],
            registry=self.registry,
        )
        self.verifications = Counter(
            "kinship_verifications_total",
            "Verifier verdicts.",
            ["app", "worker", "verdict"],
            registry=self.registry,
        )
        self.hitl_pauses = Counter(
            "kinship_hitl_pauses_total",
            "Turns paused for human review.",
            ["app", "kind"],
            registry=self.registry,
        )
        self.claims = Counter(
            "kinship_claims_total",
            "Claims reaching the citation builder, by whether they were rendered.",
            ["app", "outcome"],
            registry=self.registry,
        )
        self.citation_coverage = Gauge(
            "kinship_citation_coverage_ratio",
            "Share of claims rendered (all citations resolved) in the most recent turn.",
            ["app"],
            registry=self.registry,
        )
        self.turns_running = Gauge(
            "kinship_turns_running",
            "Turn tasks running in this process.",
            registry=self.registry,
        )

    def turn_started(self, app: str, origin: str, channel: str) -> None:
        self.turns_started.labels(app, origin, channel).inc()

    def turn_segment_ended(self, app: str, status: str, seconds: float) -> None:
        self.turns_finished.labels(app, status).inc()
        self.turn_duration.labels(app, status).observe(max(0.0, seconds))

    def worker_ended(self, app: str, worker: str, status: str) -> None:
        self.worker_runs.labels(app, worker, status).inc()

    def verified(self, app: str, worker: str, verdict: str) -> None:
        self.verifications.labels(app, worker, verdict).inc()

    def hitl_paused(self, app: str, kind: str) -> None:
        self.hitl_pauses.labels(app, kind or "unknown").inc()

    def citations_checked(self, app: str, claims: int, rendered: int) -> None:
        rendered = max(0, min(rendered, claims))
        self.claims.labels(app, "rendered").inc(rendered)
        self.claims.labels(app, "dropped").inc(claims - rendered)
        if claims:
            self.citation_coverage.labels(app).set(rendered / claims)

    def render(self) -> bytes:
        return generate_latest(self.registry)
