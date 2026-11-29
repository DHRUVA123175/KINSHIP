"""Independent verifier for the App A benefits-navigation worker."""

from __future__ import annotations

from kinship.apps.verifier_support import VerifierBase
from kinship.skeleton.contracts import CitationSource, Defect, Severity, SubjectState, WorkerResult


class BenefitsNavVerifier(VerifierBase):
    """Require a versioned document citation for benefits eligibility output."""

    _verifier_name = "benefits_nav_verifier"
    _target_worker = "benefits_nav"
    _max_retries = 2
    _independent_prompt = (
        "Check every eligibility statement against independently supplied statute or agency text."
    )

    def domain_defects(self, result: WorkerResult, state: SubjectState) -> list[Defect]:
        del state
        has_document = any(
            citation.source is CitationSource.DOCUMENT
            for claim in result.claims
            for citation in claim.citations
        )
        return (
            []
            if has_document
            else [
                Defect(
                    code="STATUTE_CITATION_MISSING",
                    severity=Severity.BLOCKING,
                    message="Eligibility output needs a statute or agency document citation.",
                )
            ]
        )
