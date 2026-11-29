"""Phase 7 read routes the frontend uses: turn listing, audit tail, citation resolution."""

from __future__ import annotations

from pathlib import Path

from tests.integration.api_harness import api_harness, bearer


async def test_turn_list_is_newest_first_and_scoped(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path) as api:
        subject_id = await api.create_subject("user-a")
        first = (await api.start_turn(subject_id)).json()["turn_id"]
        await api.wait_turn(first)
        second = (await api.start_turn(subject_id, text="Second synthetic turn.")).json()["turn_id"]
        await api.wait_turn(second)
        listing = await api.client.get(f"/v1/subjects/{subject_id}/turns", headers=bearer())
        assert listing.status_code == 200
        assert [t["turn_id"] for t in listing.json()["items"]] == [second, first]
        stranger = await api.client.get(f"/v1/subjects/{subject_id}/turns", headers=bearer("u-b"))
        assert stranger.status_code == 404


async def test_audit_tail_returns_the_latest_events(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path) as api:
        subject_id = await api.create_subject("user-a")
        turn_id = (await api.start_turn(subject_id)).json()["turn_id"]
        await api.wait_turn(turn_id)
        full = await api.client.get(f"/v1/subjects/{subject_id}/audit", headers=bearer())
        tail = await api.client.get(
            f"/v1/subjects/{subject_id}/audit", headers=bearer(), params={"tail": 2}
        )
        assert [e["seq"] for e in tail.json()["events"]] == [
            e["seq"] for e in full.json()["events"][-2:]
        ]
        assert tail.json()["next_after_seq"] is None


async def test_citations_resolve_within_the_subject_only(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path) as api:
        subject_id = await api.create_subject("user-a")
        other_id = await api.create_subject("user-a")
        # A benefits question routes to the benefits worker, which cites KB documents.
        started = await api.start_turn(subject_id, text="What does Medicare cover for her?")
        turn_id = started.json()["turn_id"]
        events = await api.stream(turn_id)
        citations = [e.data for e in events if e.event == "citation"]
        by_source = {c["source"]: c["ref"] for c in citations}
        assert {"event", "tool_call", "document"} <= set(by_source)
        url = f"/v1/subjects/{subject_id}/citations/resolve"

        event = (
            await api.client.get(
                url, headers=bearer(), params={"source": "event", "ref": by_source["event"]}
            )
        ).json()
        assert event["found"] is True
        assert event["event"]["event_id"] == by_source["event"]

        tool = (
            await api.client.get(
                url, headers=bearer(), params={"source": "tool_call", "ref": by_source["tool_call"]}
            )
        ).json()
        assert tool["found"] is True
        assert tool["tool_call"]["tool_call_id"] == by_source["tool_call"]

        document = (
            await api.client.get(
                url, headers=bearer(), params={"source": "document", "ref": by_source["document"]}
            )
        ).json()
        assert document["found"] is True
        assert document["document"]["content"]
        assert document["document"]["app_id"] == "a_family_caregiver"

        cross = await api.client.get(
            f"/v1/subjects/{other_id}/citations/resolve",
            headers=bearer(),
            params={"source": "event", "ref": by_source["event"]},
        )
        assert cross.json()["found"] is False
        cross_tool = await api.client.get(
            f"/v1/subjects/{other_id}/citations/resolve",
            headers=bearer(),
            params={"source": "tool_call", "ref": by_source["tool_call"]},
        )
        assert cross_tool.json()["found"] is False
        bogus = await api.client.get(
            url, headers=bearer(), params={"source": "event", "ref": "nope"}
        )
        assert bogus.json()["found"] is False
        foreign_doc = await api.client.get(
            url,
            headers=bearer(),
            params={"source": "document", "ref": "kb://b_post_discharge/danger_signs@1#x"},
        )
        assert foreign_doc.json()["found"] is False
