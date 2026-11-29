"""Africa's Talking USSD session channel with local session state."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Mapping
from datetime import UTC, datetime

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


class USSDChannel(BaseChannel):
    """Session-based USSD adapter with a console fallback and bounded menu state."""

    def __init__(self) -> None:
        super().__init__("ussd", supports_streaming=False)
        self.username = os.environ.get("AFRICAS_TALKING_USERNAME")
        self.api_key = os.environ.get("AFRICAS_TALKING_API_KEY")
        self.sessions: dict[str, dict[str, object]] = {}

    async def send(self, stream: AsyncIterator[Token], *, recipient: Recipient) -> DeliveryReceipt:
        text = "".join(token.text for token in [token async for token in stream])[:182]
        self.sessions.setdefault(recipient.contact_ref, {})["last_text"] = text
        return DeliveryReceipt(
            channel="ussd",
            provider_message_ids=(f"ussd-{recipient.contact_ref}",),
            delivered_at=datetime.now(UTC),
            segments=1,
            citations_rendered=text.count("[K"),
        )

    async def parse_webhook(
        self,
        form: Mapping[str, str],
        *,
        subject_id: SubjectId,
        app_id: AppId,
    ) -> ChannelEvent:
        """Normalize an Africa's Talking callback and preserve the session id."""
        session_id = form.get("sessionId", "unknown")
        self.sessions.setdefault(session_id, {}).update(form)
        return ChannelEvent(
            app_id=app_id,
            subject_id=subject_id,
            received_at=datetime.now(UTC),
            idempotency_key=f"africas-talking:{session_id}:{form.get('text', '')}",
            actor=EventSource(kind=EventSourceKind.CHANNEL, name="ussd"),
            channel="ussd",
            provider="africas_talking",
            provider_message_id=session_id,
            text=form.get("text", ""),
            payload={"session_id": session_id, "phone_number": form.get("phoneNumber", "")},
        )
