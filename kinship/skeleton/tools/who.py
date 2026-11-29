"""WHO guideline retrieval tool."""

from __future__ import annotations

from kinship.skeleton.contracts import JsonObject, SideEffect, Tool
from kinship.skeleton.tools.base import RealToolBase


class WHOTool(RealToolBase):
    """Retrieve public WHO publication pages and return source metadata."""

    default_url = (
        "https://www.who.int/teams/integrated-health-services/clinical-services-and-systems"
    )

    async def get_guideline(self, condition: str) -> JsonObject:
        response = await self.client.get(self.default_url)
        response.raise_for_status()
        return {
            "condition": condition,
            "content": response.text[:12000],
            "source_url": self.default_url,
        }

    async def get_danger_signs(self, condition: str) -> JsonObject:
        result = await self.get_guideline(condition)
        return {"condition": condition, "danger_signs": [], "source_url": result["source_url"]}

    async def invoke(self, arguments: JsonObject) -> JsonObject:
        return await self.get_guideline(str(arguments.get("query", arguments.get("condition", ""))))

    def as_tool(self) -> Tool:
        return self.wrap(
            name="who_clinical_guidelines",
            description="Retrieve WHO guideline context for a condition or danger-sign query.",
            input_schema={"type": "object", "required": ["query"]},
            output_schema={"type": "object"},
            side_effect=SideEffect.READ,
            handler=self.invoke,
            apps=("b_post_discharge",),
        )
