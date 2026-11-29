"""Independent verifier for the App A symptom-triage worker."""

from __future__ import annotations

from kinship.apps.verifier_support import VerifierBase, latest_event_text, output_value
from kinship.skeleton.contracts import (
    Defect,
    EscalationLevel,
    Severity,
    SubjectState,
    WorkerResult,
)
from kinship.skeleton.knowledge.red_flags import highest_red_flag


class SymptomTriageVerifier(VerifierBase):
    """Enforce deterministic red-flag confirmation before a routine classification."""

    _verifier_name = "symptom_triage_verifier"
    _target_worker = "symptom_triage"
    _max_retries = 1
    _independent_prompt = (
        "Run a separate temperature-zero red-flag classification over the source event."
    )

    def domain_defects(self, result: WorkerResult, state: SubjectState) -> list[Defect]:
        # Same KB table and same source event as the worker: the verifier must not keep its own
        # phrase list (they drifted; see .kiro/pbt/triage-invariants.py P3).
        matched = highest_red_flag(self._kb, "a_family_caregiver", latest_event_text(state))
        classification = output_value(result, "classification")
        if matched is None:
            return []
        expected = "red_flag" if matched.level is EscalationLevel.EMERGENCY else "urgent"
        if classification != expected or not result.escalation_signals:
            return [
                Defect(
                    code="RED_FLAG_MISSED",
                    severity=Severity.BLOCKING,
                    message=f"KB red flag {matched.code} requires {expected} with a signal.",
                )
            ]
        return []
