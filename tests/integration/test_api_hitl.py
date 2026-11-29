"""Phase 6 API: HITL pause over SSE, listing, validated resolution, resume, and audit events."""

from __future__ import annotations

import asyncio
from pathlib import Path

from tests.integration.api_harness import api_harness, bearer


async def test_hitl_pause_resolve_and_resume(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path, require_hitl=True) as api:
        subject_id = await api.create_subject("user-a")
        turn_id = (await api.start_turn(subject_id)).json()["turn_id"]

        first_segment = await api.stream(turn_id)
        assert [e.event for e in first_segment][-2:] == ["hitl_pause", "done"]
        assert first_segment[-1].data["status"] == "paused"
        pause = first_segment[-2].data
        decision_id = pause["decision_id"]
        assert pause["options"] == ["approve", "reject"]

        pending = await api.client.get(f"/v1/turns/{turn_id}/hitl", headers=bearer())
        assert pending.status_code == 200
        body = pending.json()
        assert body["status"] == "paused"
        assert [d["decision_id"] for d in body["pending"]] == [decision_id]
        assert body["pending"][0]["kind"] == "PlanApproval"

        url = f"/v1/turns/{turn_id}/hitl/{decision_id}/resolve"
        stranger = await api.client.post(url, headers=bearer("user-b"), json={"option": "approve"})
        assert stranger.status_code == 404
        invalid = await api.client.post(url, headers=bearer(), json={"option": "maybe"})
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "invalid_option"
        wrong = await api.client.post(
            f"/v1/turns/{turn_id}/hitl/not-the-decision/resolve",
            headers=bearer(),
            json={"option": "approve"},
        )
        assert wrong.status_code == 404

        resolved = await api.client.post(url, headers=bearer(), json={"option": "approve"})
        assert resolved.status_code == 202, resolved.text
        again = await api.client.post(url, headers=bearer(), json={"option": "approve"})
        assert again.status_code == 409

        second_segment = await api.stream(turn_id, last_event_id=first_segment[-1].id)
        kinds = [e.event for e in second_segment]
        assert kinds[0] == "hitl_resume"
        assert second_segment[0].data["decided_by"] == "user-a"
        assert kinds[-1] == "done"
        assert second_segment[-1].data["status"] == "completed"
        assert "channel_adapter" in {
            e.data.get("node") for e in second_segment if e.event == "audit"
        }

        turn = await api.wait_turn(turn_id, statuses=("completed",))
        assert turn.pending_decision_id is None
        audit = await api.client.get(f"/v1/turns/{turn_id}/audit", headers=bearer())
        types = [event["event_type"] for event in audit.json()["events"]]
        assert types.index("hitl_requested") < types.index("hitl_resolved")
        resolved_event = next(
            e for e in audit.json()["events"] if e["event_type"] == "hitl_resolved"
        )
        assert resolved_event["payload"]["option"] == "approve"
        assert resolved_event["payload"]["decided_by"] == "user-a"


async def test_rejected_decision_is_not_delivered(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path, require_hitl=True) as api:
        subject_id = await api.create_subject("user-a")
        turn_id = (await api.start_turn(subject_id)).json()["turn_id"]
        segment = await api.stream(turn_id)
        decision_id = segment[-2].data["decision_id"]
        response = await api.client.post(
            f"/v1/turns/{turn_id}/hitl/{decision_id}/resolve",
            headers=bearer(),
            json={"option": "reject", "reason": "Synthetic reviewer rejected the draft."},
        )
        assert response.status_code == 202
        rest = await api.stream(turn_id, last_event_id=segment[-1].id)
        nodes = {e.data.get("node") for e in rest if e.event == "audit"}
        assert "pause" in nodes
        assert "channel_adapter" not in nodes
        assert not any(e.event == "token" for e in rest)


async def test_concurrent_resolutions_have_one_winner(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path, require_hitl=True) as api:
        subject_id = await api.create_subject("user-a")
        turn_id = (await api.start_turn(subject_id)).json()["turn_id"]
        segment = await api.stream(turn_id)
        url = f"/v1/turns/{turn_id}/hitl/{segment[-2].data['decision_id']}/resolve"
        responses = await asyncio.gather(
            *(api.client.post(url, headers=bearer(), json={"option": "approve"}) for _ in range(4))
        )
        assert sorted(r.status_code for r in responses) == [202, 409, 409, 409]
        await api.wait_turn(turn_id, statuses=("completed",))


async def test_hitl_listing_for_completed_turn_is_empty(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path) as api:
        subject_id = await api.create_subject("user-a")
        turn_id = (await api.start_turn(subject_id)).json()["turn_id"]
        await api.wait_turn(turn_id)
        response = await api.client.get(f"/v1/turns/{turn_id}/hitl", headers=bearer())
        assert response.json()["pending"] == []
        resolve = await api.client.post(
            f"/v1/turns/{turn_id}/hitl/anything/resolve",
            headers=bearer(),
            json={"option": "approve"},
        )
        assert resolve.status_code == 409
