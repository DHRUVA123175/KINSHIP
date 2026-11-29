"""Phase 6 API: SSE turn streams end to end, Last-Event-ID resume, and durable replay."""

from __future__ import annotations

from pathlib import Path

from tests.integration.api_harness import api_harness, bearer

ALLOWED = {
    "token",
    "tool_call",
    "worker_start",
    "worker_end",
    "verification",
    "citation",
    "hitl_pause",
    "hitl_resume",
    "audit",
    "done",
}


async def test_sse_stream_carries_turn_progress_and_ends_with_done(
    db_url: str, tmp_path: Path
) -> None:
    async with api_harness(db_url, tmp_path) as api:
        subject_id = await api.create_subject("user-a")
        turn_id = (await api.start_turn(subject_id)).json()["turn_id"]
        events = await api.stream(turn_id)

        kinds = [event.event for event in events]
        assert set(kinds) <= ALLOWED
        assert kinds[-1] == "done"
        assert events[-1].data["status"] == "completed"
        ids = [event.id for event in events]
        assert ids == sorted(ids)
        assert len(set(ids)) == len(ids)
        for required in (
            "worker_start",
            "worker_end",
            "verification",
            "audit",
            "citation",
            "token",
        ):
            assert required in kinds, required

        audited_nodes = {event.data["node"] for event in events if event.event == "audit"}
        assert {"inbound_event_router", "citation_builder", "memory_writer"} <= audited_nodes
        citations = [event.data for event in events if event.event == "citation"]
        assert all(c["code"].startswith("K") and c["ref"] for c in citations)
        response_text = events[-1].data["response_text"]
        assert all(f"[{c['code']}]" in response_text for c in citations)


async def test_last_event_id_resumes_after_the_given_event(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path) as api:
        subject_id = await api.create_subject("user-a")
        turn_id = (await api.start_turn(subject_id)).json()["turn_id"]
        full = await api.stream(turn_id)
        cut = full[len(full) // 2].id
        resumed = await api.stream(turn_id, last_event_id=cut)
        assert [e.id for e in resumed] == [e.id for e in full if e.id > cut]


async def test_stream_replays_from_durable_state_after_buffer_expiry(
    db_url: str, tmp_path: Path
) -> None:
    async with api_harness(db_url, tmp_path, turn_retention_seconds=0.0) as api:
        subject_id = await api.create_subject("user-a")
        turn_id = (await api.start_turn(subject_id)).json()["turn_id"]
        await api.wait_turn(turn_id)
        events = await api.stream(turn_id)
        assert events[-1].event == "done"
        assert events[-1].data == {
            "status": "completed",
            "response_text": events[-1].data["response_text"],
            "replayed": True,
        }
        assert any(e.event == "audit" and e.data["event_type"] == "run_completed" for e in events)


async def test_stream_is_scoped_to_the_subject_owner(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path) as api:
        subject_id = await api.create_subject("user-a")
        turn_id = (await api.start_turn(subject_id)).json()["turn_id"]
        response = await api.client.get(f"/v1/turns/{turn_id}/stream", headers=bearer("user-b"))
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "turn_not_found"
        await api.wait_turn(turn_id)
