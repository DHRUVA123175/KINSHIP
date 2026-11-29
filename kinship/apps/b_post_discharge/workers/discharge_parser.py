"""App B discharge-note parser worker with OCR and guideline mocks.

Spec: .kiro/specs/app-b-post-discharge/requirements.md, section 2. Phase 3 preserves source
snippets and confidence fields; real OCR arrives in Phase 5.
"""

from __future__ import annotations

from kinship.apps.b_post_discharge.teach_back import parse_medication_lines
from kinship.apps.worker_models import DischargePlan
from kinship.apps.worker_support import WorkerBase
from kinship.skeleton.contracts import SubjectState, WorkerContext, WorkerResult
from kinship.skeleton.knowledge.red_flags import matched_phrases


class DischargeParserWorker(WorkerBase):
    """Parse available discharge text without inventing absent fields."""

    _worker_name = "discharge_parser"
    _app_id = "b_post_discharge"
    _description = "Extract a cited discharge plan from supplied text or document evidence."
    _required_tools = ("ocr_document", "who_clinical_guidelines", "vec_recall")

    async def run(self, ctx: WorkerContext, state: SubjectState) -> WorkerResult:
        self._begin(ctx)
        event_citation = self._event_citation(state, ctx)
        ocr_output, ocr_citation = await self._call_tool(
            "ocr_document", {"pasted_text": self._event_text(state)}, ctx
        )
        _, guideline_citation = await self._call_tool(
            "who_clinical_guidelines", {"query": "discharge follow-up"}, ctx
        )
        _, recall_citation = await self._call_tool(
            "vec_recall", {"subject_id": str(ctx.subject_id), "query": "discharge plan"}, ctx
        )
        text = str(ocr_output.get("text", ""))
        words = text.split()
        conditions = tuple(word for word in words if word.upper().startswith("ICD-"))
        medication_lines = parse_medication_lines(text)
        medications = tuple(str(line["name"]) for line in medication_lines)
        follow_ups = tuple(
            line.strip() for line in text.splitlines() if "follow" in line.casefold()
        )
        # Only danger signs the note names that are also in the reviewed KB table.
        danger_signs = matched_phrases(self.kb, self._app_id, text)
        education_points = tuple(
            line.strip() for line in text.splitlines() if "how" in line.casefold()
        )
        confidence_raw = ocr_output.get("confidence", 0.0)
        confidence = float(confidence_raw) if isinstance(confidence_raw, (int, float)) else 0.0
        output = DischargePlan(
            conditions=conditions,
            medications=medications,
            medication_lines=medication_lines,
            follow_ups=follow_ups,
            danger_signs=danger_signs,
            education_points=education_points,
            source_snippets=(text[:500] or "No source text supplied.",),
            confidence_scores={"overall": confidence},
            citations=(event_citation, ocr_citation, guideline_citation, recall_citation),
        )
        return self._envelope(
            ctx,
            "The discharge parser returned only source-grounded structured fields.",
            output.citations,
            output.model_dump(mode="json"),
        )
