"""Independent verifier for the App B CHW briefing worker."""

from __future__ import annotations

from typing import cast

from kinship.apps.verifier_support import VerifierBase, output_value
from kinship.skeleton.contracts import Defect, Severity, SubjectState, WorkerResult

MAX_CONCERN_WORDS = 40


class CHWBriefingVerifier(VerifierBase):
    """Check event grounding, concise output, and presence of prioritized concerns."""

    _verifier_name = "chw_briefing_verifier"
    _target_worker = "chw_briefing"
    _max_retries = 2
    _independent_prompt = (
        "Check every briefing item against the subject event log and priority rules."
    )

    def domain_defects(self, result: WorkerResult, state: SubjectState) -> list[Defect]:
        del state
        raw_concerns = output_value(result, "prioritized_concerns")
        concerns = cast("list[object]", raw_concerns) if isinstance(raw_concerns, list) else []
        if not concerns:
            return [
                Defect(
                    code="BRIEFING_EMPTY",
                    severity=Severity.BLOCKING,
                    message="A CHW briefing needs at least one prioritized concern.",
                )
            ]
        if any(len(str(item).split()) > MAX_CONCERN_WORDS for item in concerns):
            return [
                Defect(
                    code="BRIEFING_TOO_LONG",
                    severity=Severity.BLOCKING,
                    message="CHW briefing concerns must remain concise.",
                )
            ]
        return []
