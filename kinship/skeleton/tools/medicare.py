"""Reviewed-KB Medicare eligibility tool."""

from __future__ import annotations

from kinship.skeleton.contracts import JsonObject, SideEffect, Tool
from kinship.skeleton.knowledge.loader import KBLoader
from kinship.skeleton.tools.base import RealToolBase


class MedicareEligibilityTool(RealToolBase):
    """Return rule-grounded information from the reviewed benefits KB."""

    def __init__(self, kb: KBLoader | None = None) -> None:
        super().__init__(None)
        self.kb = kb or KBLoader()

    async def check_eligibility(self, subject_profile: JsonObject) -> JsonObject:
        rules = self.kb.load_benefits_rules("a_family_caregiver")
        return {
            "profile": subject_profile,
            "outcomes": [
                {
                    "program": rule.program,
                    "eligible": None,
                    "rationale": rule.eligibility_criteria,
                    "statute_citation": rule.statute_citation,
                }
                for rule in rules
            ],
        }

    async def get_deadlines(self, profile: JsonObject) -> JsonObject:
        return {"profile": profile, "deadlines": [], "source_url": "https://www.medicare.gov/"}

    async def invoke(self, arguments: JsonObject) -> JsonObject:
        return await self.check_eligibility(arguments.get("facts", {}))  # type: ignore[arg-type]

    def as_tool(self) -> Tool:
        return self.wrap(
            name="medicare_eligibility",
            description="Evaluate benefits facts against the reviewed KINSHIP benefits KB.",
            input_schema={"type": "object", "required": ["program", "facts"]},
            output_schema={"type": "object"},
            side_effect=SideEffect.READ,
            handler=self.invoke,
            apps=("a_family_caregiver",),
        )
