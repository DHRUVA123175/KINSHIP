"""Create and persist the Phase 2 plan-and-execute DAG.

Spec: .kiro/specs/outer-graph/requirements.md, sections 4 and 5. The app's router
(``GraphConfig.router``) chooses the steps and their dependencies from the inbound event and the
subject state; without one, the first registered worker runs alone.
"""

from __future__ import annotations

from kinship.skeleton.contracts import (
    AuditTrail,
    Event,
    EventSource,
    EventSourceKind,
    Plan,
    PlanStep,
)
from kinship.skeleton.nodes.common import GraphConfig, KinshipState, PlanRoute, execute_node
from kinship.skeleton.types import new_plan_id


async def planner(state: KinshipState, config: GraphConfig) -> dict[str, object]:
    """Build one validated stub-worker step and append its replayable plan event."""
    run_id = state.get("run_id")
    subject_id = state.get("subject_id")
    if run_id is None or subject_id is None:
        raise ValueError("inbound_event_router must run before planner")
    if not config.workers:
        raise ValueError("GraphConfig requires at least one worker")

    async def work() -> dict[str, object]:
        inbound = state.get("inbound")
        subject = state.get("subject")
        route = (
            config.router(inbound, subject, config.workers)
            if config.router is not None and inbound is not None and subject is not None
            else None
        )
        if route is None or not route.steps:
            worker_name = sorted(config.workers)[0]
            route = PlanRoute(
                steps=(
                    PlanStep(
                        step_id="stub_worker",
                        worker=worker_name,
                        goal="Execute the default worker and return a cited result.",
                        expected_output="WorkerResult with a cited observation",
                    ),
                ),
                rationale="No app router matched; the default worker runs.",
            )
        plan = Plan(
            plan_id=new_plan_id(),
            run_id=run_id,
            subject_id=subject_id,
            steps=route.steps,
            rationale=route.rationale,
            created_at=config.clock.now(),
        )
        await config.memory.append_event(
            Event(
                subject_id=subject_id,
                event_type="plan_created",
                timestamp=config.clock.now(),
                payload={"plan": plan.model_dump(mode="json")},
                source=EventSource(kind=EventSourceKind.SYSTEM, name="planner"),
                audit=AuditTrail.instant(config.clock.now(), node="planner", run_id=run_id),
                correlation_id=run_id,
            )
        )
        return {"plan": plan}

    return await execute_node("planner", state, config.clock, work, tracer=config.tracer)
