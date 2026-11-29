"""Execute Plan steps in parallel and run each configured per-worker verifier.

Spec: .kiro/specs/outer-graph/requirements.md and verifier-policies/requirements.md. Each worker
attempt gets a defect list from its verifier. A failed attempt retries up to the verifier's
configured limit; an exhausted verifier raises so the outer HITL branch can own escalation in a
later phase.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from datetime import timedelta
from typing import Protocol, runtime_checkable

from kinship.skeleton.contracts import (
    Defect,
    PlanStep,
    ToolRegistry,
    Verdict,
    Verification,
    WorkerContext,
    WorkerResult,
)
from kinship.skeleton.knowledge.loader import KBLoader
from kinship.skeleton.nodes.common import (
    REQUIRES_HITL,
    GraphConfig,
    KinshipState,
    emit_progress,
    execute_node,
)


@runtime_checkable
class RuntimeBindable(Protocol):
    def bind_runtime(self, *, tools: ToolRegistry, kb: KBLoader) -> None: ...


@runtime_checkable
class PriorDefectBindable(Protocol):
    def bind_prior_defects(self, defects: Sequence[Defect]) -> None: ...


async def run_worker_step(
    step: PlanStep,
    state: KinshipState,
    config: GraphConfig,
) -> tuple[WorkerResult, Verification]:
    plan = state.get("plan")
    subject = state.get("subject")
    run_id = state.get("run_id")
    if plan is None or subject is None or run_id is None:
        raise ValueError("planner and subject_loader must run before executor")
    worker = config.workers.get(step.worker)
    if worker is None:
        raise ValueError(f"plan references unregistered worker {step.worker!r}")
    verifier = config.verifiers.get(worker.name)
    max_attempts = 1 if verifier is None else verifier.max_retries + 1
    prior_defects = ()
    for attempt in range(1, max_attempts + 1):
        context = WorkerContext(
            run_id=run_id,
            app_id=config.app_id,
            subject_id=subject.subject.subject_id,
            plan_id=plan.plan_id,
            step=step,
            attempt=attempt,
            prior_defects=prior_defects,
            tools=config.tools.scoped(worker.required_tools),
            llm=config.llm,
            clock=config.clock,
            token_budget=config.token_budget,
            deadline=config.clock.now() + timedelta(seconds=config.worker_timeout_seconds),
        )
        progress = {"worker": worker.name, "step_id": step.step_id, "attempt": attempt}
        await emit_progress("worker_start", progress)
        result = await asyncio.wait_for(
            worker.run(context, subject), timeout=config.worker_timeout_seconds
        )
        if verifier is None:
            verification = Verification(
                verifier="phase2_stub_verifier",
                target_worker=result.worker,
                step_id=result.step_id,
                attempt=result.attempt,
                verdict=Verdict.PASS,
                defects=(),
                evidence=tuple(citation for claim in result.claims for citation in claim.citations),
                checked_at=config.clock.now(),
            )
        else:
            if isinstance(verifier, RuntimeBindable):
                verifier.bind_runtime(tools=config.tools, kb=config.knowledge or KBLoader())
            if isinstance(verifier, PriorDefectBindable):
                verifier.bind_prior_defects(prior_defects)
            verification = await verifier.verify(result, subject)
        await emit_progress(
            "worker_end",
            {
                **progress,
                "status": result.status.value,
                "claim_count": len(result.claims),
                "tool_calls": [
                    {
                        "tool_call_id": str(call.tool_call_id),
                        "tool": call.tool,
                        "status": call.status.value,
                        "duration_ms": call.duration_ms,
                    }
                    for call in result.audit.tool_calls
                ],
            },
        )
        await emit_progress(
            "verification",
            {
                **progress,
                "verifier": verification.verifier,
                "verdict": verification.verdict.value,
                "defect_codes": [defect.code for defect in verification.defects],
            },
        )
        if verification.verdict is Verdict.PASS:
            return result, verification
        if verification.verdict is Verdict.ESCALATE or attempt == max_attempts:
            raise RuntimeError(
                f"verifier exhausted for {worker.name}: {verification.verdict.value}"
            )
        prior_defects = verification.defects
    raise RuntimeError(f"unreachable verifier loop for {worker.name}")


def _with_upstream(step: PlanStep, results: Mapping[str, WorkerResult]) -> PlanStep:
    """The step with each dependency's structured output under its worker name in ``inputs``."""
    if not step.depends_on:
        return step
    inputs = dict(step.inputs)
    for dep in step.depends_on:
        upstream = results.get(dep)
        if upstream is not None and upstream.output is not None:
            inputs[upstream.worker] = upstream.output
    return step.model_copy(update={"inputs": inputs})


async def executor(state: KinshipState, config: GraphConfig) -> dict[str, object]:
    """Run the plan wave by wave; steps within a wave run concurrently under one TaskGroup.

    Later waves receive their dependencies' outputs in ``PlanStep.inputs``.
    """
    plan = state.get("plan")
    if plan is None:
        raise ValueError("planner must run before executor")

    async def work() -> dict[str, object]:
        results: dict[str, WorkerResult] = {}
        verifications: list[Verification] = []
        completed: set[str] = set()
        while ready := plan.ready_steps(completed):
            tasks: dict[str, asyncio.Task[tuple[WorkerResult, Verification]]] = {}
            async with asyncio.TaskGroup() as group:
                for step in ready:
                    tasks[step.step_id] = group.create_task(
                        run_worker_step(_with_upstream(step, results), state, config)
                    )
            for step_id, task in tasks.items():
                result, verification = task.result()
                results[step_id] = result
                verifications.append(verification)
                completed.add(step_id)
        claims = [claim for result in results.values() for claim in result.claims]
        citations = [citation for claim in claims for citation in claim.citations]
        escalation_signals = [
            signal for result in results.values() for signal in result.escalation_signals
        ]
        update: dict[str, object] = {
            "worker_results": results,
            "verifications": verifications,
            "citations": citations,
            "escalation_signals": escalation_signals,
        }
        if any((r.output or {}).get(REQUIRES_HITL) is True for r in results.values()):
            update["hitl_required"] = True
        return update

    return await execute_node("executor", state, config.clock, work, tracer=config.tracer)
