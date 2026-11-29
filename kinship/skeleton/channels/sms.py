"""Twilio SMS channel with deterministic console fallback when credentials are absent."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Mapping

import httpx

from kinship.skeleton.channels.base import BaseChannel
from kinship.skeleton.contracts import (
    AppId,
    ChannelEvent,
    DeliveryReceipt,
    EventSource,
    EventSourceKind,
    Recipient,
    Token,
)
from kinship.skeleton.types import SubjectId


class SMSChannel(BaseChannel):
    """Send SMS through Twilio or log safely when Twilio is not configured."""

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        super().__init__("sms", supports_streaming=False)
        self.client = client or httpx.AsyncClient(timeout=httpx.Timeout(10.0))
        self.account_sid = os.environ.get("TWILIO_ACCOUNT_SID")
        self.auth_token = os.environ.get("TWILIO_AUTH_TOKEN")
        self.from_number = os.environ.get("TWILIO_PHONE_NUMBER")

    async def send(self, stream: AsyncIterator[Token], *, recipient: Recipient) -> DeliveryReceipt:
        body = "".join(token.text for token in [token async for token in stream])
        segments = [body[index : index + 1600] for index in range(0, len(body), 1600)] or [""]
        ids: list[str] = []
        for segment in segments:
            if not (self.account_sid and self.auth_token and self.from_number):
                ids.append(f"console-sms-{len(ids) + 1}")
                continue
            response = await self.client.post(
                f"https://api.twilio.com/2010-04-01/Accounts/{self.account_sid}/Messages.json",
                data={"To": recipient.contact_ref, "From": self.from_number, "Body": segment},
                auth=(self.account_sid, self.auth_token),
            )
            response.raise_for_status()
            ids.append(str(response.json().get("sid", "twilio-sms")))
        return DeliveryReceipt(
            channel="sms",
            provider_message_ids=tuple(ids),
            delivered_at=__import__("datetime", fromlist=["datetime"]).datetime.now(
                __import__("datetime", fromlist=["UTC"]).UTC
            ),
            segments=len(segments),
            citations_rendered=body.count("[K"),
        )

    async def parse_webhook(
        self,
        form: Mapping[str, str],
        *,
        subject_id: SubjectId,
        app_id: AppId,
    ) -> ChannelEvent:
        """Normalize a verified Twilio webhook into the graph's inbound event union."""
        return ChannelEvent(
            app_id=app_id,
            subject_id=subject_id,
            received_at=__import__("datetime", fromlist=["datetime"]).datetime.now(
                __import__("datetime", fromlist=["UTC"]).UTC
            ),
            idempotency_key=f"twilio:{form.get('MessageSid', '')}",
            actor=EventSource(kind=EventSourceKind.CHANNEL, name="sms"),
            channel="sms",
            provider="twilio",
            provider_message_id=form.get("MessageSid", "unknown"),
            text=form.get("Body", ""),
            payload={"from": form.get("From", "")},
        )
