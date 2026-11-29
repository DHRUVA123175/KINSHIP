"""Deliver the cited response through the configured Phase 2 channel stub.

Spec: .kiro/specs/outer-graph/requirements.md, section 5. Real transport adapters land in
Phase 5; the protocol boundary and citation-preserving token stream are real now.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

from kinship.skeleton.contracts import ChannelEvent, InboundEvent, Recipient, Token, TokenKind
from kinship.skeleton.nodes.common import GraphConfig, KinshipState, execute_node

CONTACT_PAYLOAD_KEYS = ("from", "phone_number")


def _contact_ref(inbound: InboundEvent | None, subject_id: str) -> str:
    """Reply to the address a channel event came from; other stimuli use the subject stub."""
    if isinstance(inbound, ChannelEvent):
        for key in CONTACT_PAYLOAD_KEYS:
            value = inbound.payload.get(key)
            if isinstance(value, str) and value:
                return value
    return f"stub:{subject_id}"


async def channel_adapter(state: KinshipState, config: GraphConfig) -> dict[str, object]:
    """Stream claims and citation tokens to the configured channel implementation."""
    subject = state.get("subject")
    subject_id = state.get("subject_id")
    if subject is None or subject_id is None:
        raise ValueError("subject_loader must run before channel_adapter")
    claims = tuple(state.get("aggregated_output") or ())

    async def work() -> dict[str, object]:
        async def tokens() -> AsyncIterator[Token]:
            for claim in claims:
                yield Token(kind=TokenKind.TEXT, text=f"{claim.text} ")
                for citation in claim.citations:
                    yield Token(
                        kind=TokenKind.CITATION,
                        text=f"K{sum(citation.ref.encode()) % 4095:03X}",
                        claim_id=claim.claim_id,
                        citation=citation,
                    )
                yield Token(kind=TokenKind.TEXT, text="\n")
            yield Token(kind=TokenKind.END)

        receipt = await config.channel.send(
            tokens(),
            recipient=Recipient(
                subject_id=subject_id,
                contact_ref=_contact_ref(state.get("inbound"), str(subject_id)),
                locale=subject.subject.locale,
            ),
        )
        return {"deliveries": [receipt]}

    return await execute_node("channel_adapter", state, config.clock, work, tracer=config.tracer)
