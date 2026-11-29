"""NLM RxNorm REST tool."""

from __future__ import annotations

from typing import cast

from kinship.skeleton.contracts import JsonObject, SideEffect, Tool
from kinship.skeleton.tools.base import RealToolBase


class RxNormTool(RealToolBase):
    """Normalize medicines through the public NLM RxNav API."""

    base_url = "https://rxnav.nlm.nih.gov/REST"

    async def get_drug_info(self, rxcui: str) -> JsonObject:
        data = await self.request_json("GET", f"{self.base_url}/rxcui/{rxcui}/allProperties.json")
        return cast(
            "JsonObject",
            {
                "rxcui": rxcui,
                "properties": data,
                "source_url": f"{self.base_url}/rxcui/{rxcui}/allProperties.json",
            },
        )

    async def check_interactions(self, drug_list: list[str]) -> JsonObject:
        # RxNav's historical interaction endpoint is retired. Fail closed with a citable status
        # rather than inventing interaction data; the reviewed App A KB remains the fallback.
        return cast(
            "JsonObject",
            {
                "available": False,
                "drugs": drug_list,
                "interactions": [],
                "source_url": f"{self.base_url}/interaction/list.json",
                "reason": "interaction endpoint unavailable; use reviewed InteractionSource",
            },
        )

    async def verify_dosage(self, drug: str, age: int | None, weight: float | None) -> JsonObject:
        return {
            "drug": drug,
            "age": age,
            "weight": weight,
            "status": "unknown_without_label_context",
            "source_url": "https://rxnav.nlm.nih.gov/REST/",
        }

    async def lookup(self, arguments: JsonObject) -> JsonObject:
        query = str(arguments.get("query", ""))
        matches = await self.request_json(
            "GET", f"{self.base_url}/rxcui.json", params={"name": query}
        )
        return cast(
            "JsonObject",
            {
                "query": query,
                "matches": matches,
                "source_url": f"{self.base_url}/rxcui.json?name={query}",
            },
        )

    def as_tool(self) -> Tool:
        return self.wrap(
            name="rxnorm_lookup",
            description="Normalize a medication name through NLM RxNorm.",
            input_schema={"type": "object", "required": ["query"]},
            output_schema={"type": "object"},
            side_effect=SideEffect.READ,
            handler=self.lookup,
            apps=("a_family_caregiver", "b_post_discharge"),
        )
