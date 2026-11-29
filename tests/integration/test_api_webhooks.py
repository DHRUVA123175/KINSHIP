"""Phase 6 API: webhook signature enforcement, contact routing, USSD replies, and admin routes."""

from __future__ import annotations

import asyncio
from pathlib import Path

from twilio.request_validator import RequestValidator

from kinship.api.routes.webhooks import fit_ussd
from tests.integration.api_harness import (
    TEST_AT_SECRET,
    TEST_BASE_URL,
    TEST_TWILIO_TOKEN,
    ApiHarness,
    api_harness,
    bearer,
)

SMS_PATH = "/v1/webhooks/twilio/sms"
WHATSAPP_PATH = "/v1/webhooks/twilio/whatsapp"
USSD_PATH = "/v1/webhooks/africas-talking/ussd"
SYNTHETIC_PHONE = "+15555550142"
EMPTY_TWIML = '<?xml version="1.0" encoding="UTF-8"?><Response></Response>'


def _sign(path: str, form: dict[str, str]) -> str:
    validator = RequestValidator(TEST_TWILIO_TOKEN)
    signature: object = validator.compute_signature(f"{TEST_BASE_URL}{path}", form)  # pyright: ignore[reportUnknownMemberType]  # twilio ships no type hints
    assert isinstance(signature, str)
    return signature


def _sms_form(message_sid: str, sender: str = SYNTHETIC_PHONE) -> dict[str, str]:
    return {"MessageSid": message_sid, "From": sender, "To": "+15555550100", "Body": "Synthetic."}


async def _channel_events(api: ApiHarness, subject_id: str) -> list[dict[str, object]]:
    response = await api.client.get(
        f"/v1/subjects/{subject_id}/audit", headers=bearer(), params={"event_type": "channel_event"}
    )
    return list(response.json()["events"])


async def test_unsigned_and_badly_signed_twilio_webhooks_are_rejected(
    db_url: str, tmp_path: Path
) -> None:
    async with api_harness(db_url, tmp_path) as api:
        form = _sms_form("SM-synthetic-unsigned")
        unsigned = await api.client.post(SMS_PATH, data=form)
        assert unsigned.status_code == 403
        assert unsigned.json()["error"]["code"] == "invalid_signature"
        bad = await api.client.post(SMS_PATH, data=form, headers={"X-Twilio-Signature": "AAAA"})
        assert bad.status_code == 403
        tampered_signature = _sign(SMS_PATH, form)
        tampered = {**form, "Body": "Tampered synthetic body."}
        changed = await api.client.post(
            SMS_PATH, data=tampered, headers={"X-Twilio-Signature": tampered_signature}
        )
        assert changed.status_code == 403
        wa = await api.client.post(WHATSAPP_PATH, data=form)
        assert wa.status_code == 403


async def test_webhooks_fail_closed_when_unconfigured(db_url: str, tmp_path: Path) -> None:
    async with api_harness(
        db_url, tmp_path, twilio_auth_token=None, africas_talking_webhook_secret=None
    ) as api:
        form = _sms_form("SM-synthetic-unconfigured")
        response = await api.client.post(
            SMS_PATH, data=form, headers={"X-Twilio-Signature": _sign(SMS_PATH, form)}
        )
        assert response.status_code == 503
        ussd = await api.client.post(USSD_PATH, data={"sessionId": "s"}, params={"token": "x"})
        assert ussd.status_code == 503


async def test_signed_sms_from_unknown_sender_is_acknowledged_without_a_turn(
    db_url: str, tmp_path: Path
) -> None:
    async with api_harness(db_url, tmp_path) as api:
        form = _sms_form("SM-synthetic-unknown", sender="+15555550199")
        response = await api.client.post(
            SMS_PATH, data=form, headers={"X-Twilio-Signature": _sign(SMS_PATH, form)}
        )
        assert response.status_code == 200
        assert response.text == EMPTY_TWIML
        assert response.headers["content-type"].startswith("application/xml")
        assert api.runtime.turns.running == 0


async def test_signed_sms_starts_one_turn_per_message(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path) as api:
        subject_id = await api.create_subject(
            "user-a", contacts=[{"channel": "sms", "address": SYNTHETIC_PHONE}]
        )
        form = _sms_form("SM-synthetic-0001")
        headers = {"X-Twilio-Signature": _sign(SMS_PATH, form)}
        first = await api.client.post(SMS_PATH, data=form, headers=headers)
        assert first.status_code == 200
        assert first.text == EMPTY_TWIML
        retry = await api.client.post(SMS_PATH, data=form, headers=headers)
        assert retry.status_code == 200

        for _ in range(200):
            if api.runtime.turns.running == 0:
                break
            await asyncio.sleep(0.05)
        events = await _channel_events(api, subject_id)
        assert len(events) == 1
        payload = events[0]["payload"]
        assert isinstance(payload, dict)
        assert payload["provider_message_id"] == "SM-synthetic-0001"
        turn_id = events[0]["correlation_id"]
        turn = await api.client.get(f"/v1/turns/{turn_id}/audit", headers=bearer())
        assert turn.json()["turn"]["origin"] == "webhook"
        assert turn.json()["turn"]["channel"] == "sms"
        assert turn.json()["turn"]["status"] == "completed"


async def test_signed_whatsapp_routes_by_normalized_sender(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path) as api:
        subject_id = await api.create_subject(
            "user-a", contacts=[{"channel": "whatsapp", "address": SYNTHETIC_PHONE}]
        )
        form = {
            **_sms_form("SM-synthetic-wa-1", sender=f"whatsapp:{SYNTHETIC_PHONE}"),
            "NumMedia": "0",
        }
        response = await api.client.post(
            WHATSAPP_PATH, data=form, headers={"X-Twilio-Signature": _sign(WHATSAPP_PATH, form)}
        )
        assert response.status_code == 200
        for _ in range(200):
            if api.runtime.turns.running == 0:
                break
            await asyncio.sleep(0.05)
        events = await _channel_events(api, subject_id)
        assert [e["source_name"] for e in events] == ["whatsapp"]


async def test_ussd_requires_the_shared_secret_and_replies_with_cited_text(
    db_url: str, tmp_path: Path
) -> None:
    async with api_harness(db_url, tmp_path) as api:
        await api.create_subject(
            "user-a",
            app_id="b_post_discharge",
            contacts=[{"channel": "ussd", "address": SYNTHETIC_PHONE}],
        )
        form = {
            "sessionId": "ATUid_synthetic_1",
            "serviceCode": "*384*1#",
            "phoneNumber": SYNTHETIC_PHONE,
            "text": "1",
        }
        missing = await api.client.post(USSD_PATH, data=form)
        assert missing.status_code == 403
        wrong = await api.client.post(USSD_PATH, data=form, params={"token": "not-the-secret"})
        assert wrong.status_code == 403

        reply = await api.client.post(
            USSD_PATH, data=form, headers={"X-Kinship-Webhook-Token": TEST_AT_SECRET}
        )
        assert reply.status_code == 200
        assert reply.headers["content-type"].startswith("text/plain")
        assert reply.text.startswith("END ")
        assert len(reply.text) <= 182
        assert "[K" in reply.text

        unknown = await api.client.post(
            USSD_PATH,
            data={**form, "phoneNumber": "+15555550198", "sessionId": "ATUid_synthetic_2"},
            params={"token": TEST_AT_SECRET},
        )
        assert unknown.status_code == 200
        assert unknown.text == "END Your message was received."


def test_fit_ussd_shortens_text_but_keeps_citation_codes() -> None:
    long_claim = "Synthetic claim text " * 20 + "[K1A2][K3B4]"
    fitted = fit_ussd(f"{long_claim}\nSecond synthetic claim [K5C6]")
    assert len(fitted) <= 178
    assert fitted.endswith("[K1A2][K3B4]")
    assert "..." in fitted
    short = fit_ussd("Short synthetic claim [K0A1]\nAnother [K0B2]")
    assert short == "Short synthetic claim [K0A1]\nAnother [K0B2]"


async def test_admin_routes_require_the_admin_role(db_url: str, tmp_path: Path) -> None:
    jobstore = f"sqlite:///{tmp_path / 'jobs.sqlite'}"
    async with api_harness(
        db_url, tmp_path, scheduler_enabled=True, scheduler_jobstore_url=jobstore
    ) as api:
        caregiver = await api.client.get("/v1/admin/scheduler/jobs", headers=bearer())
        assert caregiver.status_code == 403
        assert caregiver.json()["error"]["code"] == "role_required"

        admin = bearer("admin-1", ["admin"])
        jobs = await api.client.get("/v1/admin/scheduler/jobs", headers=admin)
        assert jobs.status_code == 200
        hooks = {job["hook"]: job for job in jobs.json()["jobs"]}
        assert len(hooks) == 8

        subject_id = await api.create_subject("user-a")
        runnable = "weekly-reflection"
        assert hooks[runnable]["trigger"] == "cron"
        webhook_hook = await api.client.post(
            "/v1/admin/scheduler/run/inbound-whatsapp", headers=admin, json={}
        )
        assert webhook_hook.status_code == 422
        fired = await api.client.post(
            f"/v1/admin/scheduler/run/{runnable}", headers=admin, json={"subject_id": subject_id}
        )
        assert fired.status_code == 202, fired.text
        assert fired.json()["enqueued"] == 1
        turn_id = fired.json()["turn_ids"][0]
        turn = await api.wait_turn(turn_id)
        assert turn.origin == "scheduler"

        unknown = await api.client.post("/v1/admin/scheduler/run/no-such-hook", headers=admin)
        assert unknown.status_code == 404
