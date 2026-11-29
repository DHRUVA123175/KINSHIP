"""App A medication-safety worker: interactions, duplicate therapy, and dose ranges.

Spec: .kiro/specs/app-a-family-caregiver/requirements.md, section 2; safety-rules.md.
The worker never recommends starting, stopping, skipping, or changing a medication.
"""

from __future__ import annotations

from kinship.apps.a_family_caregiver.medications import (
    ListedMedication,
    as_json,
    find_dose_warnings,
    find_duplicates,
    find_interactions,
    overall_severity,
    read_medications,
)
from kinship.apps.worker_models import MedSafetyResult
from kinship.apps.worker_support import WorkerBase
from kinship.skeleton.contracts import (
    Citation,
    EscalationLevel,
    EscalationSignal,
    SubjectState,
    WorkerContext,
    WorkerResult,
)
from kinship.skeleton.knowledge.matching import normalize_text


class MedSafetyWorker(WorkerBase):
    """Check available medication evidence and fail closed when interaction data is absent."""

    _worker_name = "med_safety"
    _app_id = "a_family_caregiver"
    _description = "Review a medication change using cited normalization and education sources."
    _required_tools = ("rxnorm_lookup", "medlineplus_search", "vec_recall")

    async def run(self, ctx: WorkerContext, state: SubjectState) -> WorkerResult:
        self._begin(ctx)
        event_citation = self._event_citation(state, ctx)
        text = self._event_text(state)
        payload = state.recent_events[-1].payload if state.recent_events else {}
        # The caregiver's list lives in the profile; a message may also carry one.
        listed = read_medications(
            [
                state.derived.profile.get("medications"),
                payload.get("medications"),
                payload.get("current_medications"),
            ]
        )
        medications: list[ListedMedication] = []
        rx_citations: list[Citation] = []
        for name, dose in listed:
            rx_output, rx_citation = await self._call_tool("rxnorm_lookup", {"query": name}, ctx)
            rx_citations.append(rx_citation)
            ingredients = rx_output.get("ingredients")
            first = ingredients[0] if isinstance(ingredients, list) and ingredients else name
            medications.append(
                ListedMedication(name=name, ingredient=normalize_text(str(first)), dose=dose)
            )
        if not listed:
            _, rx_citation = await self._call_tool(
                "rxnorm_lookup", {"query": text or "unknown medication"}, ctx
            )
            rx_citations.append(rx_citation)
        _, education_citation = await self._call_tool(
            "medlineplus_search", {"term": "medication safety"}, ctx
        )
        _, recall_citation = await self._call_tool(
            "vec_recall", {"subject_id": str(ctx.subject_id), "query": "medication change"}, ctx
        )
        ingredients = [med.ingredient for med in medications]
        interactions = find_interactions(
            ingredients, text, self.kb.load_drug_interactions(self._app_id)
        )
        duplicates = find_duplicates(medications)
        dose_warnings = find_dose_warnings(medications, self.kb.load_dose_ranges(self._app_id))
        severity = overall_severity(interactions, duplicates, dose_warnings)
        output = MedSafetyResult(
            severity=severity,
            interactions=tuple(f"{f.drug_a}+{f.drug_b}: {f.mechanism}" for f in interactions),
            interaction_findings=tuple(as_json(interactions)),
            duplicate_therapies=tuple(duplicates),
            dose_warnings=tuple(as_json(dose_warnings)),
            recommended_actions=(
                "Ask the prescriber or pharmacist to review the cited medication evidence.",
            ),
            citations=(event_citation, *rx_citations, education_citation, recall_citation),
        )
        signals = ()
        if severity == "danger":
            signals = (
                EscalationSignal(
                    code="DRUG_INTERACTION_DANGER",
                    observed_at=ctx.clock.now(),
                    evidence=(event_citation,),
                    assessed_level=EscalationLevel.URGENT,
                    raised_by=self.name,
                ),
            )
        return self._envelope(
            ctx,
            "The medication-safety worker produced a cited interaction review.",
            output.citations,
            output.model_dump(mode="json"),
            escalation_signals=signals,
        )
