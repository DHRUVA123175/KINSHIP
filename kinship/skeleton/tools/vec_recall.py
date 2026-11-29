"""Episodic-memory recall tool."""

from __future__ import annotations

from kinship.skeleton.contracts import JsonObject, SideEffect, Tool
from kinship.skeleton.memory.backend import KinshipMemory
from kinship.skeleton.tools.base import RealToolBase
from kinship.skeleton.types import SubjectId


class VecRecallTool(RealToolBase):
    """Expose subject-filtered episodic recall through the ToolRegistry."""

    def __init__(self, memory: KinshipMemory | None = None) -> None:
        super().__init__(None)
        self.memory = memory

    async def recall(self, query: str, subject_id: SubjectId, k: int = 8) -> JsonObject:
        if self.memory is None:
            return {"memories": [], "scores": [], "available": False}
        memories = await self.memory.recall_episodic(query, subject_id, k)
        return {
            "memories": [memory.model_dump(mode="json") for memory in memories],
            "scores": [memory.score for memory in memories],
        }

    async def invoke(self, arguments: JsonObject) -> JsonObject:
        raw_k = arguments.get("k", 8)
        k = int(raw_k) if isinstance(raw_k, (int, str)) else 8
        return await self.recall(
            str(arguments.get("query", "")),
            SubjectId(__import__("uuid", fromlist=["UUID"]).UUID(str(arguments["subject_id"]))),
            k,
        )

    def as_tool(self) -> Tool:
        return self.wrap(
            name="vec_recall",
            description="Recall one subject's episodic memories with similarity scores.",
            input_schema={"type": "object", "required": ["subject_id", "query"]},
            output_schema={"type": "object"},
            side_effect=SideEffect.READ,
            handler=self.invoke,
            apps=("a_family_caregiver", "b_post_discharge"),
        )
