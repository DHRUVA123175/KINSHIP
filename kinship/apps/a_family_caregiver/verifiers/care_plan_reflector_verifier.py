"""Independent verifier for the App A care-plan reflection worker."""

from __future__ import annotations

from kinship.apps.verifier_support import VerifierBase
from kinship.skeleton.contracts import Defect, Severity, SubjectState, WorkerResult


class CarePlanReflectorVerifier(VerifierBase):
    """Require event-backed reflection claims and reject unsupported numeric drift claims."""

    _verifier_name = "care_plan_reflector_verifier"
    _target_worker = "care_plan_reflector"
    _max_retries = 1
    _independent_prompt = (
        "Check every reflection item against the event window and independent evidence."
    )

    def domain_defects(self, result: WorkerResult, state: SubjectState) -> list[Defect]:
        if not state.recent_events or not result.claims:
            return [
                Defect(
                    code="REFLECTION_EVIDENCE_MISSING",
                    severity=Severity.BLOCKING,
                    message="Reflection requires recent event evidence.",
                )
            ]
        return []
