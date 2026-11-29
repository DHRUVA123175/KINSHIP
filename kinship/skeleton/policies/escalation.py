"""Deterministic escalation policy for Phase 4.

Spec: .kiro/steering/escalation-policy.md. Rule levels come from worker/KB evidence; the policy
only combines signals monotonically and supplies app-appropriate human targets.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from kinship.skeleton.contracts import (
    Claim,
    ClaimKind,
    EscalationAction,
    EscalationDecision,
    EscalationLevel,
    EscalationTarget,
    Incident,
    SubjectState,
)
from kinship.skeleton.contracts import (
    EscalationPolicy as EscalationPolicyProtocol,
)


class EscalationPolicy(EscalationPolicyProtocol):
    """Pure, monotonic policy implementation shared by both apps."""

    def __init__(self, app_id: str, *, version: str = "phase4-1") -> None:
        self._app_id = app_id
        self._version = version
        self.policy_path = Path(".kiro/steering/escalation-policy.md")

    @property
    def app_id(self) -> str:
        return self._app_id

    @property
    def version(self) -> str:
        return self._version

    def decide(self, incident: Incident, state: SubjectState) -> EscalationDecision:
        level = EscalationLevel.highest([signal.floor for signal in incident.signals])
        evidence = tuple(citation for signal in incident.signals for citation in signal.evidence)
        rationale = Claim(
            kind=ClaimKind.OBSERVATION,
            text=f"Escalation level is {level.value} based on cited signals.",
            citations=evidence,
            confidence=1.0,
        )
        target_role = "caregiver" if self._app_id == "a_family_caregiver" else "chw"
        target = EscalationTarget(
            role=target_role, contact_ref=f"{target_role}:on-file", channel="web"
        )
        if level is EscalationLevel.EMERGENCY:
            action = EscalationAction.ESCALATE_EMERGENCY
            safety = Claim(
                kind=ClaimKind.RECOMMENDATION,
                text=(
                    "Use the deployment emergency pathway now and wait for human "
                    "confirmation before notifying third parties."
                ),
                citations=evidence,
                confidence=1.0,
            )
            return EscalationDecision(
                incident_id=incident.incident_id,
                action=action,
                level=level,
                targets=(target,),
                respond_by=incident.opened_at + timedelta(minutes=5),
                requires_hitl=True,
                user_safety_message=safety,
                rationale=(rationale,),
                policy_version=self._version,
                decided_at=incident.opened_at,
            )
        if level in {EscalationLevel.URGENT, EscalationLevel.ROUTINE}:
            return EscalationDecision(
                incident_id=incident.incident_id,
                action=EscalationAction.ESCALATE_HUMAN,
                level=level,
                targets=(target,),
                respond_by=incident.opened_at + timedelta(hours=24),
                requires_hitl=True,
                rationale=(rationale,),
                policy_version=self._version,
                decided_at=incident.opened_at,
            )
        action = (
            EscalationAction.WATCH_AND_WAIT
            if level is EscalationLevel.MONITOR
            else EscalationAction.INFORM_USER
        )
        return EscalationDecision(
            incident_id=incident.incident_id,
            action=action,
            level=level,
            requires_hitl=False,
            rationale=(rationale,),
            policy_version=self._version,
            decided_at=incident.opened_at,
        )
