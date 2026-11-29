"""Feature-flagged Twilio tool with console fallback."""

from __future__ import annotations

import os

from kinship.skeleton.contracts import JsonObject, SideEffect, Tool
from kinship.skeleton.tools.base import RealToolBase


class TwilioTool(RealToolBase):
    """Send SMS/WhatsApp only when Twilio credentials are configured."""

    def __init__(self) -> None:
        super().__init__(None)
        self.account_sid = os.environ.get("TWILIO_ACCOUNT_SID")
        self.auth_token = os.environ.get("TWILIO_AUTH_TOKEN")
        self.from_number = os.environ.get("TWILIO_PHONE_NUMBER")
        self.whatsapp_number = os.environ.get("TWILIO_WHATSAPP_NUMBER")

    async def send_sms(self, to: str, body: str) -> JsonObject:
        if not (self.account_sid and self.auth_token and self.from_number):
            return {"message_sid": "console-sms", "status": "queued", "fallback": True}
        data = await self.request_json(
            "POST",
            f"https://api.twilio.com/2010-04-01/Accounts/{self.account_sid}/Messages.json",
            auth=(self.account_sid, self.auth_token),
            data={"To": to, "From": self.from_number, "Body": body},
        )
        return {"message_sid": str(data.get("sid", "twilio-sms")), "status": "queued"}

    async def send_whatsapp(self, to: str, body: str, media_url: str | None = None) -> JsonObject:
        if not (self.account_sid and self.auth_token and self.whatsapp_number):
            return {"message_sid": "console-whatsapp", "status": "queued", "fallback": True}
        form = {"To": to, "From": self.whatsapp_number, "Body": body}
        if media_url:
            form["MediaUrl"] = media_url
        data = await self.request_json(
            "POST",
            f"https://api.twilio.com/2010-04-01/Accounts/{self.account_sid}/Messages.json",
            auth=(self.account_sid, self.auth_token),
            data=form,
        )
        return {"message_sid": str(data.get("sid", "twilio-whatsapp")), "status": "queued"}

    async def invoke(self, arguments: JsonObject) -> JsonObject:
        channel = str(arguments.get("channel", "sms"))
        raw_media = arguments.get("media_url")
        media_url = raw_media if isinstance(raw_media, str) else None
        if channel == "whatsapp":
            return await self.send_whatsapp(
                str(arguments.get("recipient_ref", "")),
                str(arguments.get("body", "")),
                media_url,
            )
        return await self.send_sms(
            str(arguments.get("recipient_ref", "")), str(arguments.get("body", ""))
        )

    def as_tool(self) -> Tool:
        return self.wrap(
            name="twilio_send",
            description="Send a gated Twilio SMS or WhatsApp message.",
            input_schema={"type": "object", "required": ["channel", "recipient_ref", "body"]},
            output_schema={"type": "object"},
            side_effect=SideEffect.EXTERNAL_SEND,
            handler=self.invoke,
            apps=("a_family_caregiver", "b_post_discharge"),
        )
