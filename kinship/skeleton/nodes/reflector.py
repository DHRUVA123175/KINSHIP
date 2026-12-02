"""Longitudinal reflector and deterministic drift engine.

Spec: .kiro/specs/reflector-drift-detection/requirements.md. The node reads the event log,
derived state, current working state, and episodic recall; computes robust week-over-week changes;
then asks an LLM for context that may upgrade but never downgrade the deterministic result.
"""

from __future__ import annotations

import statistics
from datetime import datetime, timedelta
from typing import Literal

from langchain_core.messages import HumanMessage
from pydantic import Field

from kinship.log import get_logger
from kinship.skeleton.contracts import (
    AuditTrail,
    Citation,
    Claim,
    ClaimKind,
    EscalationLevel,
    EscalationSignal,
    Event,
    EventSource,
    EventSourceKind,
    MarkReflected,
    MergeSection,
    StateMutation,
)
from kinship.skeleton.nodes.common import GraphConfig, KinshipState, execute_node
from kinship.skeleton.types import EventId, Frozen

log = get_logger(__name__)

Classification = Literal["SIGNAL", "WATCH", "NOISE", "RULE_BREACH", "INSUFFICIENT_DATA"]
Route = Literal["surface", "act", "escalate"]
CURRENT_WINDOW_DAYS = 7
BASELINE_WINDOW_DAYS = 35
MIN_BASELINE_EVENTS = 7
MIN_CURRENT_EVENTS = 3
SIGNAL_Z = 2.5
WATCH_Z = 2.0
SIGNAL_RATE_RATIO = 1.5


class DriftFinding(Frozen):
    metric: str
    classification: Classification
    z: float | None
    slope_per_week: float | None
    rate_ratio: float | None
    explanation: Claim | None
    evidence: tuple[Citation, ...] = Field(min_length=1)


class DriftReport(Frozen):
    window_start: datetime
    window_end: datetime
    findings: tuple[DriftFinding, ...]
    route: Route
    prior_reflection_ids: tuple[str, ...]


class ReflectorNode:
    """Compute a reflection report and persist it as a first-class event."""

    async def run(self, state: KinshipState, config: GraphConfig) -> dict[str, object]:
        return await self._execute(state, config)

    async def _execute(self, state: KinshipState, config: GraphConfig) -> dict[str, object]:  # noqa: PLR0915
        subject_id = state.get("subject_id")
        subject = state.get("subject")
        if subject_id is None or subject is None:
            raise ValueError("subject_loader must run before reflector")
        now = config.clock.now()
        # Spec section 3.1: events since the last reflection plus the baseline window (days 8
        # to 35). Reading only since the last reflection left weekly runs with no baseline.
        baseline_start = now - timedelta(days=BASELINE_WINDOW_DAYS)
        last = subject.derived.last_reflected_at
        since = baseline_start if last is None else min(last, baseline_start)

        async def work() -> dict[str, object]:
            events = await config.memory.get_events(subject_id, since=since, limit=5000)
            recalled = await config.memory.recall_episodic("longitudinal change", subject_id, k=8)
            metrics: dict[str, list[tuple[datetime, float, EventId]]] = {}
            for event in events:
                payload = event.payload
                metric = payload.get("metric")
                value = payload.get("value")
                if isinstance(metric, str) and isinstance(value, (int, float)):
                    metrics.setdefault(metric, []).append(
                        (event.timestamp, float(value), event.event_id)
                    )
            findings: list[DriftFinding] = []
            for metric, observations in metrics.items():
                baseline = [
                    value
                    for timestamp, value, _ in observations
                    if timestamp < now - timedelta(days=CURRENT_WINDOW_DAYS)
                ]
                current = [
                    value
                    for timestamp, value, _ in observations
                    if timestamp >= now - timedelta(days=CURRENT_WINDOW_DAYS)
                ]
                evidence = tuple(
                    Citation.to_event(event_id, at=now) for _, _, event_id in observations
                )
                if len(baseline) < MIN_BASELINE_EVENTS or len(current) < MIN_CURRENT_EVENTS:
                    classification: Classification = "INSUFFICIENT_DATA"
                    z_value = None
                    slope = None
                    rate_ratio = None
                else:
                    median_baseline = statistics.median(baseline)
                    mad = statistics.median(abs(value - median_baseline) for value in baseline)
                    z_value = (statistics.median(current) - median_baseline) / (1.4826 * mad + 1e-6)
                    slope = (current[-1] - baseline[0]) / max(1.0, len(observations) / 7)
                    rate_ratio = len(current) / max(1, len(baseline))
                    classification = (
                        "SIGNAL"
                        if abs(z_value) >= SIGNAL_Z or rate_ratio > SIGNAL_RATE_RATIO
                        else "WATCH"
                        if abs(z_value) >= WATCH_Z
                        else "NOISE"
                    )
                explanation = Claim(
                    kind=ClaimKind.OBSERVATION,
                    text=f"The longitudinal engine classified {metric} as {classification}.",
                    citations=evidence,
                    confidence=0.9,
                )
                findings.append(
                    DriftFinding(
                        metric=metric,
                        classification=classification,
                        z=z_value,
                        slope_per_week=slope,
                        rate_ratio=rate_ratio,
                        explanation=explanation,
                        evidence=evidence,
                    )
                )
            if not findings:
                event_ids = tuple(event.event_id for event in events[-3:])
                evidence = tuple(Citation.to_event(event_id, at=now) for event_id in event_ids)
                if not evidence and subject.recent_events:
                    evidence = (Citation.to_event(subject.recent_events[-1].event_id, at=now),)
                findings.append(
                    DriftFinding(
                        metric="event_window",
                        classification="INSUFFICIENT_DATA",
                        z=None,
                        slope_per_week=None,
                        rate_ratio=None,
                        explanation=Claim(
                            kind=ClaimKind.OBSERVATION,
                            text="There is not enough longitudinal data for a metric comparison.",
                            citations=evidence,
                            confidence=1.0,
                        ),
                        evidence=evidence,
                    )
                )
            # The model provides context only. Deterministic classifications are never downgraded.
            try:
                response = await config.llm.ainvoke(
                    [
                        HumanMessage(
                            content=(
                                f"Explain these drift findings without downgrading them: {findings}"
                            )
                        )
                    ]
                )
                judgment = str(response.content).casefold()
                if "signal" in judgment:
                    findings = [
                        finding.model_copy(update={"classification": "SIGNAL"})
                        if finding.classification in {"NOISE", "WATCH"}
                        else finding
                        for finding in findings
                    ]
            except Exception as exc:  # noqa: BLE001 - reflection judgment fallback
                log.warning("reflector_llm_fallback", error=type(exc).__name__)
            route: Route = (
                "escalate"
                if any(f.classification in {"SIGNAL", "RULE_BREACH"} for f in findings)
                else "surface"
            )
            report = DriftReport(
                window_start=since,
                window_end=now,
                findings=tuple(findings),
                route=route,
                prior_reflection_ids=(),
            )
            all_citations = tuple(citation for finding in findings for citation in finding.evidence)
            await config.memory.append_event(
                Event(
                    subject_id=subject_id,
                    event_type="reflection_recorded",
                    timestamp=now,
                    payload={
                        "report": report.model_dump(mode="json"),
                        "episodic_count": len(recalled),
                    },
                    source=EventSource(kind=EventSourceKind.SYSTEM, name="reflector"),
                    audit=AuditTrail.instant(now, node="reflector", run_id=state.get("run_id")),
                    citations=all_citations,
                    correlation_id=state.get("run_id"),
                )
            )
            mutation = StateMutation(
                expected_version=subject.derived.version,
                changes=(
                    MergeSection(
                        section="baseline", value={"drift_profile": report.model_dump(mode="json")}
                    ),
                    MarkReflected(at=now),
                ),
                reason="persist reflector drift profile",
                timestamp=now,
                source=EventSource(kind=EventSourceKind.SYSTEM, name="reflector"),
                audit=AuditTrail.instant(now, node="reflector", run_id=state.get("run_id")),
                correlation_id=state.get("run_id"),
            )
            await config.memory.update_derived_state(subject_id, mutation)
            claims = tuple(
                finding.explanation for finding in findings if finding.explanation is not None
            )
            signals = [
                EscalationSignal(
                    code=f"DRIFT_{finding.metric.upper()}",
                    observed_at=now,
                    evidence=finding.evidence,
                    assessed_level=EscalationLevel.URGENT,
                    raised_by="reflector",
                )
                for finding in findings
                if finding.classification in {"SIGNAL", "RULE_BREACH"}
            ]
            return {
                "drift_report": report,
                "drift_route": route,
                "aggregated_output": claims,
                "citations": list(all_citations),
                "escalation_signals": signals,
            }

        return await execute_node("reflector", state, config.clock, work, tracer=config.tracer)


async def reflector_node(state: KinshipState, config: GraphConfig) -> dict[str, object]:
    """Graph-compatible function wrapper."""
    return await ReflectorNode().run(state, config)
