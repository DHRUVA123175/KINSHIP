"""Independent verifier for the App B health educator."""

from __future__ import annotations

from typing import cast

from kinship.apps.verifier_support import VerifierBase
from kinship.skeleton.contracts import Defect, Severity, SubjectState, WorkerResult
from kinship.skeleton.knowledge.matching import contains_phrase


class HealthEducatorVerifier(VerifierBase):
    """Check locale matching and answerability of the teach-back prompt."""

    _verifier_name = "health_educator_verifier"
    _target_worker = "health_educator"
    _max_retries = 2
    _independent_prompt = (
        "Independently check language, literacy register, and teach-back answerability."
    )

    def domain_defects(self, result: WorkerResult, state: SubjectState) -> list[Defect]:
        output = result.output or {}
        expected = state.subject.locale.split("-")[0].casefold()
        language = str(output.get("language", "")).split("-")[0].casefold()
        if language != expected and not (
            output.get("translation_needed") is True
            and output.get("outcome") == "insufficient_data"
        ):
            return [_defect("LANGUAGE_MISMATCH", "Education language does not match the locale.")]
        if output.get("outcome") in {"insufficient_data", "passed", "escalated"}:
            return []
        explanation = output.get("explanation")
        question = output.get("teach_back_question")
        terms = output.get("answer_terms")
        if not isinstance(explanation, str) or not explanation or not question:
            return [
                _defect("TEACH_BACK_UNANSWERABLE", "A lesson needs an explanation and question.")
            ]
        missing = [
            term
            for term in (cast("list[object]", terms) if isinstance(terms, list) else [])
            if not contains_phrase(explanation, str(term))
        ]
        if missing or not terms:
            return [
                _defect(
                    "TEACH_BACK_UNANSWERABLE",
                    "Every scored answer term must appear in the explanation.",
                )
            ]
        return []


def _defect(code: str, message: str) -> Defect:
    return Defect(code=code, severity=Severity.BLOCKING, message=message)
