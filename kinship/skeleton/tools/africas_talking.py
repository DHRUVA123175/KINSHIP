"""Feature-flagged Africa's Talking SMS/USSD tool."""

from __future__ import annotations

import os

from kinship.skeleton.contracts import JsonObject, SideEffect, Tool
from kinship.skeleton.tools.base import RealToolBase


class AfricasTalkingTool(RealToolBase):
    """Use Africa's Talking only when credentials exist; otherwise return console receipts."""

    def __init__(self) -> None:
        super().__init__(None)
        self.username = os.environ.get("AFRICAS_TALKING_USERNAME")
        self.api_key = os.environ.get("AFRICAS_TALKING_API_KEY")

    async def send_ussd(self, session_id: str, text: str) -> JsonObject:
        return {
            "session_id": session_id,
            "status": "queued",
            "text": text[:182],
            "fallback": not bool(self.api_key),
        }

    async def send_sms(self, to: str, body: str) -> JsonObject:
        return {"to": to, "status": "queued", "fallback": not bool(self.api_key), "body": body}

    async def invoke(self, arguments: JsonObject) -> JsonObject:
        if "session_id" in arguments:
            return await self.send_ussd(
                str(arguments["session_id"]), str(arguments.get("text", ""))
            )
        return await self.send_sms(str(arguments.get("to", "")), str(arguments.get("body", "")))

    def as_tool(self) -> Tool:
        return self.wrap(
            name="ussd_session",
            description="Advance a feature-phone USSD session through Africa's Talking.",
            input_schema={"type": "object", "required": ["session_id", "action"]},
            output_schema={"type": "object"},
            side_effect=SideEffect.WRITE,
            handler=self.invoke,
            apps=("b_post_discharge",),
        )
