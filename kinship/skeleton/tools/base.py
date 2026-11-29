"""Shared real-tool helpers: async HTTP, retries, citations, and Tool model wrapping."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any, cast

import httpx
from pydantic import JsonValue

from kinship.log import get_logger
from kinship.skeleton.contracts import Citation, JsonObject, SideEffect, Tool, ToolSpec

log = get_logger(__name__)
REQUEST_RETRIES = 3
BACKOFF_BASE_SECONDS = 0.25
HTTP_SERVER_ERROR = 500
ToolMethod = Callable[[JsonObject], Awaitable[JsonValue]]


class RealToolBase:
    """Base for tools that call public HTTP APIs through an injected async client."""

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self.client = client or httpx.AsyncClient(timeout=httpx.Timeout(15.0))

    def as_tool(self) -> Tool:
        """Return this implementation as an MCP-shaped tool."""
        raise NotImplementedError

    async def request_json(self, method: str, url: str, **kwargs: Any) -> JsonObject:  # noqa: ANN401
        """Retry transient HTTP failures three times with exponential backoff."""
        last_error: Exception | None = None
        for attempt in range(REQUEST_RETRIES):
            try:
                response = await self.client.request(method, url, **kwargs)
                if response.status_code in {408, 429} or response.status_code >= HTTP_SERVER_ERROR:
                    response.raise_for_status()
                response.raise_for_status()
                return cast("JsonObject", response.json())
            except (httpx.TimeoutException, httpx.NetworkError, httpx.HTTPStatusError) as exc:
                last_error = exc
                if attempt == REQUEST_RETRIES - 1:
                    raise
                await asyncio.sleep(BACKOFF_BASE_SECONDS * (2**attempt))
        raise RuntimeError("unreachable HTTP retry state") from last_error

    @staticmethod
    def citation(url: str) -> Citation:
        return Citation.to_document(
            f"kb://external/tool@1#{url.replace('/', '_')}",
            at=datetime.now(UTC),
        )

    @staticmethod
    def wrap(
        *,
        name: str,
        description: str,
        input_schema: JsonObject,
        output_schema: JsonObject,
        side_effect: SideEffect,
        handler: ToolMethod,
        apps: tuple[str, ...],
        timeout_seconds: float = 15.0,
    ) -> Tool:
        """Build a protocol ``Tool`` from a real async method."""
        return Tool(
            spec=ToolSpec(
                name=name,
                description=description,
                input_schema=input_schema,
                output_schema=output_schema,
                side_effect=side_effect,
                timeout_seconds=timeout_seconds,
                apps=cast("Any", apps),
            ),
            handler=handler,
        )
