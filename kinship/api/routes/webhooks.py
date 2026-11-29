"""Inbound channel webhooks: Twilio SMS, Twilio WhatsApp, Africa's Talking USSD.

Spec: .kiro/specs/api-backend/requirements.md, section 3.8.

* Unsigned or wrongly signed requests are rejected with 403 before the body is used. When the
  provider secret or the public base URL is not configured the route returns 503 and never accepts
  the request unverified.
* The sender address is hashed with ``CONTACT_HASH_KEY`` and looked up in ``channel_contacts``.
  An unknown sender gets an empty acknowledgement so the provider does not retry; nothing about the
  subject is revealed.
* A known sender starts a turn on that channel. Provider retries carry the same message id and map
  to the same turn. If the subject is busy the message is still written to the event log so the next
  turn sees it.
* Twilio replies are sent by the SMS or WhatsApp channel from the turn, so the webhook answers
  with empty TwiML immediately. USSD must answer in the same HTTP response, so the route waits up to
  ``USSD_REPLY_TIMEOUT_SECONDS`` for the turn and replies with its cited text, shortened without
  dropping citation codes.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, Response

from kinship.api.deps import ApiRuntime, RuntimeDep, ip_rate_limit
from kinship.api.errors import forbidden, unavailable
from kinship.api.runtime import ChannelName, TurnStart
from kinship.api.security import (
    ContactChannel,
    contact_hash,
    public_webhook_url,
    shared_secret_valid,
    twilio_signature_valid,
)
from kinship.log import get_logger
from kinship.skeleton.channels.sms import SMSChannel
from kinship.skeleton.channels.ussd import USSDChannel
from kinship.skeleton.channels.whatsapp import WhatsAppChannel
from kinship.skeleton.contracts import ChannelEvent
from kinship.skeleton.types import SubjectId

log = get_logger(__name__)
router = APIRouter(
    prefix="/v1/webhooks", tags=["webhooks"], dependencies=[Depends(ip_rate_limit("webhooks"))]
)

EMPTY_TWIML = '<?xml version="1.0" encoding="UTF-8"?><Response></Response>'
USSD_MAX_CHARS = 182
USSD_END = "END "
MAX_FORM_FIELDS = 200
CLAIM_LINE = re.compile(r"^(?P<body>.*?)\s*(?P<refs>(?:\[K[0-9A-F]{3}\])+)\s*$")


async def _form(request: Request) -> dict[str, str]:
    form = await request.form(max_files=0, max_fields=MAX_FORM_FIELDS)
    return {key: value for key, value in form.items() if isinstance(value, str)}


def _twiml() -> Response:
    return Response(content=EMPTY_TWIML, media_type="application/xml")


def _ussd(text: str) -> Response:
    return Response(content=f"{USSD_END}{text}", media_type="text/plain")


async def _subject_for(
    runtime: ApiRuntime, channel: ContactChannel, address: str
) -> tuple[SubjectId, str] | None:
    key = runtime.settings.contact_hash_key
    if key is None or not address:
        return None
    return await runtime.store.resolve_contact(
        channel, contact_hash(key.get_secret_value(), address)
    )


async def _verify_twilio(
    request: Request, runtime: ApiRuntime, form: Mapping[str, str], signature: str | None
) -> None:
    token = runtime.settings.twilio_auth_token
    url = public_webhook_url(runtime.settings, request.url.path, request.url.query)
    if token is None or url is None or runtime.settings.contact_hash_key is None:
        raise unavailable("webhook_not_configured", "This webhook is not configured.")
    if not twilio_signature_valid(token.get_secret_value(), url, form, signature):
        log.warning("webhook_signature_invalid", provider="twilio", route=request.url.path)
        raise forbidden("invalid_signature", "The webhook signature is invalid.")


async def _start_channel_turn(
    runtime: ApiRuntime, event: ChannelEvent, channel: ChannelName
) -> TurnStart:
    started = await runtime.turns.start(
        inbound=event,
        channel=channel,
        origin="webhook",
        user_sub=None,
        idempotency_key=event.idempotency_key,
        defer_if_busy=True,
    )
    turn_id = None if started.turn is None else str(started.turn.turn_id)
    log.info(
        "webhook_accepted",
        channel=channel,
        subject_id=str(event.subject_id),
        run_id=turn_id,
        deferred=started.deferred,
        duplicate=started.turn is not None and not started.created,
    )
    return started


async def _twilio(
    request: Request,
    runtime: ApiRuntime,
    signature: str | None,
    channel: ContactChannel,
) -> Response:
    form = await _form(request)
    await _verify_twilio(request, runtime, form, signature)
    found = await _subject_for(runtime, channel, form.get("From", ""))
    if found is None:
        log.info("webhook_unknown_contact", channel=channel)
        return _twiml()
    subject_id, app_id = found
    adapter = SMSChannel() if channel == "sms" else WhatsAppChannel()
    event = await adapter.parse_webhook(form, subject_id=subject_id, app_id=app_id)
    await _start_channel_turn(runtime, event, channel)
    return _twiml()


@router.post("/twilio/sms", summary="Twilio inbound SMS (signature verified)")
async def twilio_sms(
    request: Request,
    runtime: RuntimeDep,
    signature: Annotated[str | None, Header(alias="X-Twilio-Signature")] = None,
) -> Response:
    return await _twilio(request, runtime, signature, "sms")


@router.post("/twilio/whatsapp", summary="Twilio inbound WhatsApp (signature verified)")
async def twilio_whatsapp(
    request: Request,
    runtime: RuntimeDep,
    signature: Annotated[str | None, Header(alias="X-Twilio-Signature")] = None,
) -> Response:
    return await _twilio(request, runtime, signature, "whatsapp")


def fit_ussd(text: str, limit: int = USSD_MAX_CHARS - len(USSD_END)) -> str:
    """Shorten cited text to the USSD limit, trimming claim text but never citation codes."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    out: list[str] = []
    used = 0
    for line in lines:
        sep = 1 if out else 0
        if used + sep + len(line) <= limit:
            out.append(line)
            used += sep + len(line)
            continue
        match = CLAIM_LINE.match(line)
        if match is None or out:
            break
        refs = match.group("refs")
        room = limit - len(refs) - 4  # space, ellipsis
        if room > 0:
            out.append(f"{match.group('body')[:room].rstrip()}... {refs}")
        break
    return "\n".join(out)


@router.post("/africas-talking/ussd", summary="Africa's Talking USSD (shared secret verified)")
async def africas_talking_ussd(
    request: Request,
    runtime: RuntimeDep,
    header_token: Annotated[str | None, Header(alias="X-Kinship-Webhook-Token")] = None,
    query_token: Annotated[str | None, Query(alias="token", max_length=256)] = None,
) -> Response:
    settings = runtime.settings
    secret = settings.africas_talking_webhook_secret
    if secret is None or settings.contact_hash_key is None:
        raise unavailable("webhook_not_configured", "This webhook is not configured.")
    if not shared_secret_valid(secret.get_secret_value(), header_token or query_token):
        log.warning("webhook_signature_invalid", provider="africas_talking", route=request.url.path)
        raise forbidden("invalid_signature", "The webhook token is invalid.")
    form = await _form(request)
    found = await _subject_for(runtime, "ussd", form.get("phoneNumber", ""))
    if found is None:
        log.info("webhook_unknown_contact", channel="ussd")
        return _ussd(settings.ussd_received_message)
    subject_id, app_id = found
    event = await USSDChannel().parse_webhook(form, subject_id=subject_id, app_id=app_id)
    started = await _start_channel_turn(runtime, event, "ussd")
    if started.turn is None or not started.created:
        return _ussd(settings.ussd_received_message)
    outcome = await runtime.turns.wait(started.turn.turn_id, settings.ussd_reply_timeout_seconds)
    if outcome is None or outcome.status != "completed" or not outcome.response_text.strip():
        return _ussd(settings.ussd_received_message)
    return _ussd(fit_ussd(outcome.response_text))
