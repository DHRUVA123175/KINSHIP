"""MedlinePlus Connect/search tool."""

from __future__ import annotations

from kinship.skeleton.contracts import JsonObject, SideEffect, Tool
from kinship.skeleton.tools.base import RealToolBase


class MedlinePlusTool(RealToolBase):
    """Retrieve MedlinePlus Connect JSON responses with source URLs."""

    base_url = "https://connect.medlineplus.gov/service"

    async def search(self, query: str) -> JsonObject:
        data = await self.request_json(
            "GET",
            self.base_url,
            params={"mainSearchCriteria.v.dn": query, "knowledgeResponseType": "application/json"},
        )
        return {"query": query, "results": data, "source_url": f"{self.base_url}?query={query}"}

    async def get_topic(self, topic_uri: str) -> JsonObject:
        data = await self.request_json("GET", topic_uri)
        return {"topic_uri": topic_uri, "content": data, "source_url": topic_uri}

    async def invoke(self, arguments: JsonObject) -> JsonObject:
        return await self.search(str(arguments.get("term", arguments.get("query", ""))))

    def as_tool(self) -> Tool:
        return self.wrap(
            name="medlineplus_search",
            description="Search MedlinePlus Connect for patient education.",
            input_schema={"type": "object", "required": ["term"]},
            output_schema={"type": "object"},
            side_effect=SideEffect.READ,
            handler=self.invoke,
            apps=("a_family_caregiver", "b_post_discharge"),
        )
