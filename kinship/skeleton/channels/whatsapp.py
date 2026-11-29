"""Twilio WhatsApp channel with media-aware webhook normalization."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Mapping
from datetime import UTC, datetime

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


class WhatsAppChannel(BaseChannel):
    """Send WhatsApp messages through Twilio or use a console fallback."""

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        super().__init__("whatsapp", supports_streaming=False)
        self.client = client or httpx.AsyncClient(timeout=httpx.Timeout(10.0))
        self.account_sid = os.environ.get("TWILIO_ACCOUNT_SID")
        self.auth_token = os.environ.get("TWILIO_AUTH_TOKEN")
        self.from_number = os.environ.get("TWILIO_WHATSAPP_NUMBER", "")

    async def send(self, stream: AsyncIterator[Token], *, recipient: Recipient) -> DeliveryReceipt:
        body = "".join(token.text for token in [token async for token in stream])
        if not (self.account_sid and self.auth_token and self.from_number):
            sid = "console-whatsapp"
        else:
            response = await self.client.post(
                f"https://api.twilio.com/2010-04-01/Accounts/{self.account_sid}/Messages.json",
                data={"To": recipient.contact_ref, "From": self.from_number, "Body": body},
                auth=(self.account_sid, self.auth_token),
            )
            response.raise_for_status()
            sid = str(response.json().get("sid", "twilio-whatsapp"))
        return DeliveryReceipt(
            channel="whatsapp",
            provider_message_ids=(sid,),
            delivered_at=datetime.now(UTC),
            segments=1,
            citations_rendered=body.count("[K"),
        )

    async def parse_webhook(
        self,
        form: Mapping[str, str],
        *,
        subject_id: SubjectId,
        app_id: AppId,
    ) -> ChannelEvent:
        """Normalize text and media references from a verified WhatsApp webhook."""
        media_count = int(form.get("NumMedia", "0") or 0)
        media = tuple(form.get(f"MediaUrl{index}", "") for index in range(media_count))
        return ChannelEvent(
            app_id=app_id,
            subject_id=subject_id,
            received_at=datetime.now(UTC),
            idempotency_key=f"twilio-whatsapp:{form.get('MessageSid', '')}",
            actor=EventSource(kind=EventSourceKind.CHANNEL, name="whatsapp"),
            channel="whatsapp",
            provider="twilio",
            provider_message_id=form.get("MessageSid", "unknown"),
            text=form.get("Body", ""),
            payload={"from": form.get("From", ""), "media_urls": list(media)},
        )
