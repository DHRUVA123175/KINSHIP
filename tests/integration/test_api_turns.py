"""Phase 6 API: starting App A and App B turns, idempotency, app routing, and audit."""

from __future__ import annotations

from pathlib import Path

from tests.integration.api_harness import api_harness, bearer


async def test_app_a_turn_runs_to_completion(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path) as api:
        subject_id = await api.create_subject("user-a")
        response = await api.start_turn(subject_id, app="a")
        assert response.status_code == 202, response.text
        body = response.json()
        turn_id = body["turn_id"]
        assert body["stream_url"] == f"/v1/turns/{turn_id}/stream"
        assert body["status"] == "queued"

        turn = await api.wait_turn(turn_id)
        assert turn.status == "completed", turn.error_code

        audit = await api.client.get(f"/v1/turns/{turn_id}/audit", headers=bearer())
        assert audit.status_code == 200
        types = [event["event_type"] for event in audit.json()["events"]]
        assert "user_turn" in types
        assert "run_completed" in types
        assert audit.json()["turn"]["origin"] == "api"
        assert all(event["correlation_id"] == turn_id for event in audit.json()["events"])


async def test_app_b_turn_runs_on_app_b_route_only(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path) as api:
        subject_id = await api.create_subject("user-a", app_id="b_post_discharge")
        wrong_app = await api.start_turn(subject_id, app="a")
        assert wrong_app.status_code == 404
        response = await api.start_turn(subject_id, app="b", text="Synthetic discharge follow-up.")
        assert response.status_code == 202
        turn = await api.wait_turn(response.json()["turn_id"])
        assert turn.status == "completed", turn.error_code
        assert turn.app_id == "b_post_discharge"


async def test_idempotency_key_returns_the_original_turn(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path) as api:
        subject_id = await api.create_subject("user-a")
        headers = {**bearer(), "Idempotency-Key": "synthetic-key-1"}
        url = f"/v1/apps/a/subjects/{subject_id}/turns"
        first = await api.client.post(url, headers=headers, json={"text": "Synthetic turn."})
        await api.wait_turn(first.json()["turn_id"])
        second = await api.client.post(url, headers=headers, json={"text": "Synthetic turn."})
        assert first.status_code == 202
        assert second.status_code == 200
        assert second.json()["turn_id"] == first.json()["turn_id"]


async def test_turn_requires_access_and_valid_body(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path) as api:
        subject_id = await api.create_subject("user-a")
        stranger = await api.start_turn(subject_id, sub="user-b")
        assert stranger.status_code == 404
        empty = await api.client.post(
            f"/v1/apps/a/subjects/{subject_id}/turns", headers=bearer(), json={"text": ""}
        )
        assert empty.status_code == 422
        unauthenticated = await api.client.post(
            f"/v1/apps/a/subjects/{subject_id}/turns", json={"text": "Synthetic."}
        )
        assert unauthenticated.status_code == 401


async def test_second_turn_while_paused_is_rejected(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path, require_hitl=True) as api:
        subject_id = await api.create_subject("user-a")
        first = await api.start_turn(subject_id)
        await api.wait_turn(first.json()["turn_id"], statuses=("paused",))
        second = await api.start_turn(subject_id)
        assert second.status_code == 409
        assert second.json()["error"]["code"] == "turn_in_progress"
