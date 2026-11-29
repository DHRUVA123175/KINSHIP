"""Named HITL gate facade and timeout policy for Phase 4.

The graph uses the existing ``hitl_gate`` function so Phase 2 checkpoint semantics remain stable.
This class exposes the three policy kinds and keeps timeout defaults explicit for Scheduler/API
code.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from kinship.skeleton.nodes.common import GraphConfig, KinshipState
from kinship.skeleton.nodes.hitl_gate import hitl_gate

HITLKind = Literal["EscalationConfirmation", "TeachBackFailure", "PlanApproval"]


@dataclass(frozen=True, slots=True)
class HITLTimeoutPolicy:
    """Safe timeout windows. Expiry always escalates or notifies a supervisor."""

    escalation_confirmation: timedelta = timedelta(hours=24)
    teach_back_failure: timedelta = timedelta(hours=72)
    plan_approval: timedelta = timedelta(hours=24)

    def for_kind(self, kind: HITLKind) -> timedelta:
        return {
            "EscalationConfirmation": self.escalation_confirmation,
            "TeachBackFailure": self.teach_back_failure,
            "PlanApproval": self.plan_approval,
        }[kind]


class HITLGate:
    """Human gate facade with LangGraph interrupt/resume implemented by ``hitl_gate``."""

    def __init__(self, timeout_policy: HITLTimeoutPolicy | None = None) -> None:
        self.timeout_policy = timeout_policy or HITLTimeoutPolicy()

    async def run(self, state: KinshipState, config: GraphConfig) -> dict[str, object]:
        return await hitl_gate(state, config)
