"""Shared channel adapter base classes.

Spec: skeleton-contract/requirements.md, Channel protocol. BaseChannel owns the verified inbound
queue, structured send/receive logs, and common retry-friendly delivery helpers.
"""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from datetime import UTC, datetime

from kinship.log import get_logger
from kinship.skeleton.contracts import (
    ChannelName,
    DeliveryReceipt,
    InboundEvent,
    Recipient,
    Token,
)

log = get_logger(__name__)


class BaseChannel(ABC):
    """Async channel base with an inbound queue and structured audit logging."""

    def __init__(self, channel_id: ChannelName, *, supports_streaming: bool) -> None:
        self._channel_id: ChannelName = channel_id
        self._supports_streaming = supports_streaming
        self._inbound: asyncio.Queue[InboundEvent] = asyncio.Queue()

    @property
    def channel_id(self) -> ChannelName:
        return self._channel_id

    @property
    def supports_streaming(self) -> bool:
        return self._supports_streaming

    async def enqueue(self, event: InboundEvent) -> None:
        await self._inbound.put(event)
        log.info("channel_received", channel=self.channel_id, subject_id=str(event.subject_id))

    async def receive(self) -> InboundEvent:
        event = await self._inbound.get()
        log.info("channel_receive", channel=self.channel_id, subject_id=str(event.subject_id))
        return event

    @abstractmethod
    async def send(self, stream: AsyncIterator[Token], *, recipient: Recipient) -> DeliveryReceipt:
        """Deliver a token stream and return an auditable receipt."""
        ...

    @staticmethod
    def receipt(*, channel: ChannelName, message_id: str, segments: int = 1) -> DeliveryReceipt:
        return DeliveryReceipt(
            channel=channel,
            provider_message_ids=(message_id,),
            delivered_at=datetime.now(UTC),
            segments=segments,
            citations_rendered=0,
        )
