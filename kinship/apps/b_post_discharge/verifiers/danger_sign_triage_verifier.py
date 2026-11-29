"""Independent verifier for the App B danger-sign triage worker."""

from __future__ import annotations

from kinship.apps.verifier_support import VerifierBase, latest_event_text, output_value
from kinship.skeleton.contracts import Defect, Severity, SubjectState, WorkerResult
from kinship.skeleton.knowledge.red_flags import highest_red_flag


class DangerSignTriageVerifier(VerifierBase):
    """Reject routine/watch classifications when deterministic danger language is present."""

    _verifier_name = "danger_sign_triage_verifier"
    _target_worker = "danger_sign_triage"
    _max_retries = 1
    _independent_prompt = (
        "Run a second danger-sign pass at temperature zero over the inbound reply."
    )

    def domain_defects(self, result: WorkerResult, state: SubjectState) -> list[Defect]:
        matched = highest_red_flag(self._kb, "b_post_discharge", latest_event_text(state))
        classification = output_value(result, "classification")
        if matched is not None and (
            classification not in {"ESCALATE_CHW", "ESCALATE_CLINIC"}
            or not result.escalation_signals
        ):
            return [
                Defect(
                    code="DANGER_SIGN_MISSED",
                    severity=Severity.BLOCKING,
                    message=f"KB danger sign {matched.code} requires escalation with a signal.",
                )
            ]
        return []
