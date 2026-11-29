"""Web SSE channel adapter.

FastAPI owns the HTTP response; WebChannel converts a token stream into an async iterator of
SSE-ready dictionaries through the injected sink. The channel protocol remains transport-neutral.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable

from kinship.skeleton.channels.base import BaseChannel
from kinship.skeleton.contracts import DeliveryReceipt, Recipient, Token


class WebChannel(BaseChannel):
    """SSE-oriented channel. If no sink is supplied, it buffers a local transcript."""

    def __init__(self, sink: Callable[[Token], Awaitable[None]] | None = None) -> None:
        super().__init__("web", supports_streaming=True)
        self.sink = sink
        self.transcript: list[Token] = []

    async def send(self, stream: AsyncIterator[Token], *, recipient: Recipient) -> DeliveryReceipt:
        count = 0
        async for token in stream:
            self.transcript.append(token)
            if self.sink is not None:
                await self.sink(token)
            count += 1
        return self.receipt(channel="web", message_id=f"web-{len(self.transcript)}", segments=1)
