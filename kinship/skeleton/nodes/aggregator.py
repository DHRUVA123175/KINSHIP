"""Merge verified worker claims into one cited response candidate.

Spec: .kiro/specs/outer-graph/requirements.md, section 5, aggregator responsibility.
"""

from __future__ import annotations

from kinship.skeleton.contracts import Claim, Verdict
from kinship.skeleton.nodes.common import GraphConfig, KinshipState, execute_node


async def aggregator(state: KinshipState, config: GraphConfig) -> dict[str, object]:
    """Collect claims only from PASS verifications and preserve citation objects."""

    async def work() -> dict[str, object]:
        results = state.get("worker_results", {})
        verifications = state.get("verifications", [])
        passed_steps = {
            verification.step_id
            for verification in verifications
            if verification.verdict is Verdict.PASS
        }
        claims: list[Claim] = [
            claim
            for step_id, result in results.items()
            if step_id in passed_steps
            for claim in result.claims
        ]
        prior = state.get("aggregated_output") or ()
        claims.extend(prior)
        unique: dict[str, Claim] = {str(claim.claim_id): claim for claim in claims}
        ordered = tuple(unique.values())
        return {
            "aggregated_output": ordered,
            "citations": [citation for claim in ordered for citation in claim.citations],
        }

    return await execute_node("aggregator", state, config.clock, work, tracer=config.tracer)
