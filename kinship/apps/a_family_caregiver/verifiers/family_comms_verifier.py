"""Independent verifier for the App A family-communications worker."""

from __future__ import annotations

from typing import cast

from kinship.apps.verifier_support import VerifierBase
from kinship.skeleton.contracts import Defect, Severity, SubjectState, WorkerResult


class FamilyCommsVerifier(VerifierBase):
    """Reject unsafe medication advice or alarmist wording in family drafts."""

    _verifier_name = "family_comms_verifier"
    _target_worker = "family_comms"
    _max_retries = 2
    _independent_prompt = (
        "Check the draft tone, recipient boundary, and safety language independently."
    )

    def domain_defects(self, result: WorkerResult, state: SubjectState) -> list[Defect]:
        del state
        raw_messages = result.output.get("drafted_messages", ()) if result.output else ()
        messages = cast("list[object] | tuple[object, ...]", raw_messages)
        text = " ".join(str(message) for message in messages).casefold()
        unsafe = ("stop your medication", "skip your dose", "double your dose", "you should appeal")
        if any(term in text for term in unsafe):
            return [
                Defect(
                    code="UNSAFE_DRAFT",
                    severity=Severity.BLOCKING,
                    message="Family draft contains prohibited advice.",
                )
            ]
        return []
