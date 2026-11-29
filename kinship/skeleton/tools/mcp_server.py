"""MCP v2 stdio server exposing the Phase 5 audited ToolRegistry."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, cast

from mcp.server.mcpserver import MCPServer

from kinship.skeleton.contracts import JsonObject, Tool
from kinship.skeleton.tools.factory import make_real_registry
from kinship.skeleton.tools.registry import ToolRegistry
from kinship.skeleton.types import new_run_id, new_subject_id


def _handler_for(registry: ToolRegistry, tool: Tool) -> Callable[..., Awaitable[JsonObject]]:
    async def handler(**arguments: object) -> JsonObject:
        record = await registry.call(
            tool.spec.name,
            cast("JsonObject", dict(arguments)),
            run_id=new_run_id(),
            subject_id=new_subject_id(),
            idempotency_key=f"mcp:{tool.spec.name}:{new_run_id()}",
        )
        return {
            "tool_call_id": str(record.tool_call_id),
            "status": record.status.value,
            "output": record.output,
        }

    return handler


async def build_server() -> MCPServer[Any]:
    """Build an MCP server with all registry tools and audited call dispatch."""
    registry = make_real_registry()
    server = MCPServer(name="kinship-tools", version="0.5.0", instructions="Audited KINSHIP tools.")
    for spec in await registry.list_tools():
        tool = await registry.get_tool(spec.name)
        server.add_tool(
            _handler_for(registry, tool),
            name=spec.name,
            description=spec.description,
            structured_output=True,
        )
    return server


async def _run() -> None:
    await (await build_server()).run_stdio_async()


if __name__ == "__main__":
    asyncio.run(_run())
