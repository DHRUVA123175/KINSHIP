"""MCP v2 server listing and local tool-call smoke tests."""

from __future__ import annotations

from kinship.skeleton.tools.mcp_server import build_server


async def test_mcp_server_lists_all_registered_tools() -> None:
    server = await build_server()
    tools = await server.list_tools()
    names = {tool.name for tool in tools}
    assert {
        "rxnorm_lookup",
        "medlineplus_search",
        "who_clinical_guidelines",
        "medicare_eligibility",
        "twilio_send",
        "ussd_session",
        "ocr_document",
        "vec_recall",
    } <= names
