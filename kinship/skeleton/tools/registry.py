"""MCP-shaped ToolRegistry implementation with audit records and side-effect gating.

Spec: skeleton-contract/requirements.md, ToolRegistry. Real tool classes expose ``Tool`` objects
through ``register``; the registry owns idempotency, scoped access, HITL gating, and records used
by citation resolution.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Sequence
from datetime import UTC, datetime

import jsonschema
from pydantic import JsonValue

from kinship.log import get_logger
from kinship.skeleton.contracts import (
    JsonObject,
    MCPServer,
    SideEffect,
    SubjectId,
    Tool,
    ToolCallRecord,
    ToolCallStatus,
    ToolSpec,
)
from kinship.skeleton.contracts import (
    ToolRegistry as ToolRegistryProtocol,
)
from kinship.skeleton.errors import (
    HitlApprovalMissingError,
    ToolNotFoundError,
    ToolNotPermittedError,
)
from kinship.skeleton.types import RunId, ToolCallId, new_tool_call_id

log = get_logger(__name__)


class ToolRegistry:
    """Concrete async registry implementing the skeleton ToolRegistry protocol."""

    def __init__(
        self,
        tools: Sequence[Tool] = (),
        *,
        allowed: frozenset[str] | None = None,
        approved_hitl: set[str] | None = None,
        records: dict[ToolCallId, ToolCallRecord] | None = None,
        by_key: dict[str, ToolCallId] | None = None,
    ) -> None:
        self._tools = {tool.spec.name: tool for tool in tools}
        self._allowed = allowed
        self._approved_hitl: set[str] = set(approved_hitl or set())
        self._records = records if records is not None else {}
        self._by_key = by_key if by_key is not None else {}
        self._lock = asyncio.Lock()

    def register(self, tool: Tool) -> None:
        """Register or replace a tool before the registry is exposed to workers."""
        self._tools[tool.spec.name] = tool

    def _visible(self, name: str) -> bool:
        return self._allowed is None or name in self._allowed

    def approve_hitl(self, request_id: str) -> None:
        """Register an explicit approval for a controlled integration test or demo fallback."""
        self._approved_hitl.add(request_id)

    async def get_tool(self, name: str) -> Tool:
        tool = self._tools.get(name)
        if tool is None:
            raise ToolNotFoundError(name)
        if not self._visible(name):
            raise ToolNotPermittedError(name)
        return tool

    async def list_tools(self) -> list[ToolSpec]:
        return [tool.spec for name, tool in sorted(self._tools.items()) if self._visible(name)]

    def scoped(self, allowed: Sequence[str]) -> ToolRegistryProtocol:
        narrowed = frozenset(allowed) if self._allowed is None else self._allowed & set(allowed)
        return ToolRegistry(
            list(self._tools.values()),
            allowed=narrowed,
            approved_hitl=self._approved_hitl,
            records=self._records,
            by_key=self._by_key,
        )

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
        tool = await self.get_tool(name)
        async with self._lock:
            existing = self._by_key.get(idempotency_key)
            if existing is not None:
                return self._records[existing]
        if (
            tool.spec.side_effect is SideEffect.EXTERNAL_SEND
            and hitl_request_id not in self._approved_hitl
        ):
            raise HitlApprovalMissingError(name)
        started = datetime.now(UTC)
        start_clock = time.perf_counter()
        output: JsonValue | None = None
        status = ToolCallStatus.OK
        error: str | None = None
        try:
            jsonschema.validate(arguments, tool.spec.input_schema)
            output = await asyncio.wait_for(
                tool.handler(arguments), timeout=tool.spec.timeout_seconds
            )
            if output is not None:
                jsonschema.validate(output, tool.spec.output_schema)

        except TimeoutError:
            status, error = ToolCallStatus.TIMEOUT, "tool timeout"
        except Exception as exc:  # noqa: BLE001 - tool boundary records failures
            status, error = ToolCallStatus.ERROR, f"{type(exc).__name__}: {exc}"
        record = ToolCallRecord(
            tool_call_id=new_tool_call_id(),
            tool=name,
            run_id=run_id,
            subject_id=subject_id,
            idempotency_key=idempotency_key,
            input=arguments,
            output=output,
            status=status,
            error=error,
            started_at=started,
            finished_at=datetime.now(UTC),
        )
        async with self._lock:
            self._records[record.tool_call_id] = record
            self._by_key[idempotency_key] = record.tool_call_id
        log.info(
            "tool_call_finished",
            tool=name,
            status=status.value,
            duration_ms=round((time.perf_counter() - start_clock) * 1000, 3),
            subject_id=str(subject_id),
        )
        return record

    async def get_record(self, tool_call_id: ToolCallId) -> ToolCallRecord | None:
        return self._records.get(tool_call_id)

    async def as_mcp_server(self) -> MCPServer:
        return MCPServer(
            name="kinship-tools",
            version="0.5.0",
            transport="stdio",
            tools=tuple(await self.list_tools()),
            instructions="All tool calls are recorded and citation-bearing.",
        )
