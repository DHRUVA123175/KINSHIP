"""Phase 5 channel protocol and fallback tests."""

from __future__ import annotations

from collections.abc import AsyncIterator

from kinship.skeleton.channels import SMSChannel, USSDChannel, WebChannel, WhatsAppChannel
from kinship.skeleton.contracts import Channel, Recipient, Token, TokenKind
from kinship.skeleton.types import new_subject_id


async def _tokens() -> AsyncIterator[Token]:
    yield Token(kind=TokenKind.TEXT, text="synthetic")
    yield Token(kind=TokenKind.END)


async def test_all_channels_implement_protocol_and_send_without_credentials() -> None:
    channels: list[Channel] = [WebChannel(), WhatsAppChannel(), SMSChannel(), USSDChannel()]
    recipient = Recipient(
        subject_id=new_subject_id(), contact_ref="synthetic-contact", locale="en-US"
    )
    for channel in channels:
        assert isinstance(channel, Channel)
        receipt = await channel.send(_tokens(), recipient=recipient)
        assert receipt.provider_message_ids
