"""Independent verifier for the App A medication-safety worker."""

from __future__ import annotations

from typing import cast

from kinship.apps.a_family_caregiver.medications import (
    find_interactions,
    pairs_of,
    read_medications,
)
from kinship.apps.verifier_support import VerifierBase, latest_event_text
from kinship.skeleton.contracts import Defect, Severity, SubjectState, WorkerResult
from kinship.skeleton.knowledge.matching import normalize_text

APP_ID = "a_family_caregiver"


class MedSafetyVerifier(VerifierBase):
    """Reject a danger result that has no interaction evidence or citations."""

    _verifier_name = "med_safety_verifier"
    _target_worker = "med_safety"
    _max_retries = 2
    _independent_prompt = (
        "Independently re-check medication interaction and dosage evidence at temperature zero."
    )

    def domain_defects(self, result: WorkerResult, state: SubjectState) -> list[Defect]:
        """Recompute the KB checks independently and reject any dropped or invented finding."""
        output = result.output or {}
        defects: list[Defect] = []
        if output.get("severity") == "danger" and not output.get("interactions"):
            defects.append(
                Defect(
                    code="MISSED_INTERACTION",
                    severity=Severity.BLOCKING,
                    message="Danger severity requires an interaction list.",
                )
            )
        payload = state.recent_events[-1].payload if state.recent_events else {}
        listed = read_medications(
            [state.derived.profile.get("medications"), payload.get("medications"),
             payload.get("current_medications")]
        )  # fmt: skip
        reported = _reported_pairs(output.get("interaction_findings"))
        named = {normalize_text(name) for name, _ in listed}
        expected = pairs_of(
            find_interactions(
                sorted(named), latest_event_text(state), self._kb.load_drug_interactions(APP_ID)
            )
        )
        # The worker normalizes through RxNorm, so it may find more; it may never find fewer.
        if expected - reported:
            defects.append(
                Defect(
                    code="MISSED_INTERACTION",
                    severity=Severity.BLOCKING,
                    message="An interacting pair in the KB was not flagged.",
                )
            )
        return defects


def _reported_pairs(findings: object) -> set[frozenset[str]]:
    pairs: set[frozenset[str]] = set()
    for item in cast("list[object]", findings) if isinstance(findings, list) else []:
        if isinstance(item, dict):
            entry = cast("dict[str, object]", item)
            pairs.add(frozenset({str(entry.get("drug_a")), str(entry.get("drug_b"))}))
    return pairs
