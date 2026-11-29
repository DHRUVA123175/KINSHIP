"""A ToolRegistry decorator that opens a Langfuse ``tool`` span around every call.

Spec: .kiro/specs/observability/requirements.md, section 1. The span records the tool name,
status, duration, tool-call id, and whether the call was an idempotent replay. Arguments and
outputs are never attached (they can hold health information).
"""

from __future__ import annotations

from collections.abc import Sequence

from kinship.skeleton.contracts import (
    JsonObject,
    MCPServer,
    SubjectId,
    Tool,
    ToolCallRecord,
    ToolRegistry,
    ToolSpec,
)
from kinship.skeleton.observability.langfuse import GraphTracer
from kinship.skeleton.types import RunId, ToolCallId


class TracedToolRegistry:
    """Delegates to ``inner`` and traces each ``call``; scoping keeps the tracing."""

    def __init__(self, inner: ToolRegistry, tracer: GraphTracer) -> None:
        self._inner = inner
        self._tracer = tracer

    async def get_tool(self, name: str) -> Tool:
        return await self._inner.get_tool(name)

    async def list_tools(self) -> list[ToolSpec]:
        return list(await self._inner.list_tools())

    def scoped(self, allowed: Sequence[str]) -> ToolRegistry:
        return TracedToolRegistry(self._inner.scoped(allowed), self._tracer)

    async def call(
        self,
        name: str,
        arguments: JsonObject,
        *,
        run_id: RunId,
        subject_id: SubjectId,
        idempotency_key: str,
        hitl_request_id: str | None = None,
    ) -> ToolCallRecord:
        with self._tracer.span(
            f"tool.{name}",
            kind="tool",
            metadata={"tool": name, "run_id": str(run_id), "subject_id": str(subject_id)},
        ) as span:
            record = await self._inner.call(
                name,
                arguments,
                run_id=run_id,
                subject_id=subject_id,
                idempotency_key=idempotency_key,
                hitl_request_id=hitl_request_id,
            )
            span.set(
                tool_call_id=str(record.tool_call_id),
                status=record.status.value,
                replayed=record.run_id != run_id,
                duration_ms=round(
                    (record.finished_at - record.started_at).total_seconds() * 1000, 3
                ),
            )
            return record

    async def get_record(self, tool_call_id: ToolCallId) -> ToolCallRecord | None:
        return await self._inner.get_record(tool_call_id)

    async def as_mcp_server(self) -> MCPServer:
        return await self._inner.as_mcp_server()
