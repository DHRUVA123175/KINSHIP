"""App A benefits-navigation worker with information-only, cited output.

Spec: .kiro/specs/app-a-family-caregiver/requirements.md, section 2; safety-rules.md UPL rule.
"""

from __future__ import annotations

from kinship.apps.worker_models import BenefitsResult
from kinship.apps.worker_support import WorkerBase
from kinship.skeleton.contracts import Citation, SubjectState, WorkerContext, WorkerResult


class BenefitsNavWorker(WorkerBase):
    """Return an eligibility information matrix without legal advice."""

    _worker_name = "benefits_nav"
    _app_id = "a_family_caregiver"
    _description = "Find cited benefits information and track supplied deadlines."
    _required_tools = ("medicare_eligibility", "vec_recall")

    async def run(self, ctx: WorkerContext, state: SubjectState) -> WorkerResult:
        self._begin(ctx)
        event_citation = self._event_citation(state, ctx)
        _, eligibility_citation = await self._call_tool(
            "medicare_eligibility", {"program": "unknown", "facts": {}}, ctx
        )
        _, recall_citation = await self._call_tool(
            "vec_recall", {"subject_id": str(ctx.subject_id), "query": "benefits deadline"}, ctx
        )
        rules = self.kb.load_benefits_rules(self._app_id)
        anchors = {
            "Medicare Part A": "part-a",
            "Medicare Part B": "part-b",
            "Medicare Part D": "part-d",
            "Medicaid": "medicaid",
            "VA Health Care": "va",
        }
        statute_citations = tuple(
            Citation.to_document(
                f"kb://a_family_caregiver/benefits/phase3@1#{anchors.get(rule.program, 'part-a')}",
                at=ctx.clock.now(),
            )
            for rule in rules
        )
        output = BenefitsResult(
            eligibility_matrix={rule.program: "unknown" for rule in rules},
            deadlines=(),
            recommended_next_actions=(
                "Provide the missing eligibility facts to a reviewed benefits navigator.",
            ),
            citations=(event_citation, eligibility_citation, recall_citation, *statute_citations),
        )
        return self._envelope(
            ctx,
            "The benefits worker returned information with a reviewed-source placeholder "
            "and no legal advice.",
            output.citations,
            output.model_dump(mode="json"),
        )
