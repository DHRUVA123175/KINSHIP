"""Independent verifier for the App B discharge parser."""

from __future__ import annotations

from typing import cast

from kinship.apps.verifier_support import VerifierBase, output_value
from kinship.skeleton.contracts import Defect, Severity, SubjectState, WorkerResult


class DischargeParserVerifier(VerifierBase):
    """Require source snippets and bounded confidence for extracted fields."""

    _verifier_name = "discharge_parser_verifier"
    _target_worker = "discharge_parser"
    _max_retries = 2
    _independent_prompt = (
        "Re-check each extracted discharge field against its source span and confidence."
    )

    def domain_defects(self, result: WorkerResult, state: SubjectState) -> list[Defect]:
        del state
        snippets = output_value(result, "source_snippets")
        scores = output_value(result, "confidence_scores")
        score_map = cast("dict[str, object]", scores) if isinstance(scores, dict) else {}
        if (
            not snippets
            or not score_map
            or any(
                not isinstance(value, (int, float)) or not 0 <= value <= 1
                for value in score_map.values()
            )
        ):
            return [
                Defect(
                    code="PARSER_GROUNDING_MISSING",
                    severity=Severity.BLOCKING,
                    message="Parsed fields require source snippets and bounded confidence.",
                )
            ]
        return []
