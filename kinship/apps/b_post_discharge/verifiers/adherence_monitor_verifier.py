"""Independent verifier for the App B adherence monitor."""

from __future__ import annotations

from typing import cast

from kinship.apps.verifier_support import VerifierBase, output_value
from kinship.skeleton.contracts import Defect, Severity, SubjectState, WorkerResult


class AdherenceMonitorVerifier(VerifierBase):
    """Enforce the day 3/7/14/30 cadence and reject duplicate check-ins."""

    _verifier_name = "adherence_monitor_verifier"
    _target_worker = "adherence_monitor"
    _max_retries = 1
    _independent_prompt = "Recompute the check-in cadence from the discharge anchor independently."

    def domain_defects(self, result: WorkerResult, state: SubjectState) -> list[Defect]:
        del state
        raw_schedule = output_value(result, "scheduled_checkins")
        schedule = (
            tuple(value for value in cast("list[object]", raw_schedule) if isinstance(value, int))
            if isinstance(raw_schedule, list)
            else ()
        )
        if schedule != (3, 7, 14, 30):
            return [
                Defect(
                    code="CHECKIN_CADENCE_INVALID",
                    severity=Severity.BLOCKING,
                    message="Check-ins must use the configured post-discharge cadence.",
                )
            ]
        if len(set(schedule)) != len(schedule):
            return [
                Defect(
                    code="DUPLICATE_CHECKIN",
                    severity=Severity.BLOCKING,
                    message="Scheduled check-ins must be unique.",
                )
            ]
        return []
