"""Phase 8 flows through the API: App B discharge-to-briefing, teach-back replies, red flags,
benefits routing, and HITL for family drafts."""

from __future__ import annotations

from pathlib import Path

from tests.integration.api_harness import ApiHarness, api_harness, bearer

# Synthetic discharge note; the medicine name and schedule are invented.
NOTE = (
    "Discharge summary (synthetic)\n"
    "Synmedol 1 tablet every morning\n"
    "Follow up at the clinic in 7 days.\n"
    "Danger signs: difficulty breathing."
)


async def _audit(api: ApiHarness, turn_id: str) -> list[dict[str, object]]:
    response = await api.client.get(f"/v1/turns/{turn_id}/audit", headers=bearer())
    return list(response.json()["events"])


async def _outputs(api: ApiHarness, turn_id: str) -> dict[str, dict[str, object]]:
    return {
        e["payload"]["result"]["worker"]: e["payload"]["result"]["output"]  # type: ignore[index]
        for e in await _audit(api, turn_id)
        if e["event_type"] == "worker_result_accepted"
    }


async def test_discharge_note_runs_parse_teach_brief_in_waves(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path) as api:
        subject_id = await api.create_subject("user-a", app_id="b_post_discharge")
        # The note lists a danger sign as an instruction; as a document it is parsed and taught
        # from, not screened as a symptom report.
        started = await api.client.post(
            f"/v1/apps/b/subjects/{subject_id}/turns",
            headers=bearer(),
            json={"text": NOTE, "attachment_kind": "discharge_note"},
        )
        turn_id = started.json()["turn_id"]
        events = await api.stream(turn_id)
        assert events[-1].data["status"] == "completed", events[-1].data
        order = [e.data["worker"] for e in events if e.event == "worker_start"]
        assert order == ["discharge_parser", "health_educator", "chw_briefing"]

        outputs = await _outputs(api, turn_id)
        assert outputs["discharge_parser"]["danger_signs"] == ["difficulty breathing"]
        assert not [
            e for e in await _audit(api, turn_id) if e["event_type"] == "escalation_decided"
        ]
        lesson = outputs["health_educator"]
        assert "Synmedol" in str(lesson["explanation"])
        assert str(lesson["teach_back_question"]).endswith("?")
        assert lesson["outcome"] == "asked"
        concerns = [str(c) for c in outputs["chw_briefing"]["prioritized_concerns"]]  # type: ignore[union-attr]
        assert any("Synmedol" in c for c in concerns)
        assert any("Teach-back" in c for c in concerns)

        # The patient's reply goes back to the educator and is scored.
        reply = "I take Synmedol every morning and ask my health worker if unsure"
        second = (await api.start_turn(subject_id, app="b", text=reply)).json()["turn_id"]
        assert (await api.stream(second))[-1].data["status"] == "completed"
        result = (await _outputs(api, second))["health_educator"]
        assert list(await _outputs(api, second)) == ["health_educator"]
        assert result["outcome"] == "passed"
        assert float(result["comprehension_score"]) >= 0.8  # type: ignore[arg-type]


async def test_red_flag_on_the_web_escalates_without_hitl(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path, require_hitl=True) as api:
        subject_id = await api.create_subject("user-a")
        started = await api.start_turn(subject_id, text="Mom has chest\npain since lunch")
        events = await api.stream(started.json()["turn_id"])
        done = events[-1]
        # EMERGENCY safety messages are never held behind HITL (escalation-policy.md, section 3).
        assert done.data["status"] == "completed"
        assert "emergency" in done.data["response_text"].casefold()
        assert not any(e.event == "hitl_pause" for e in events)
        decided = [
            e
            for e in await _audit(api, started.json()["turn_id"])
            if e["event_type"] == "escalation_decided"
        ]
        assert decided
        assert decided[0]["payload"]["decision"]["level"] == "emergency"  # type: ignore[index]


async def test_benefits_question_routes_to_benefits_worker(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path) as api:
        subject_id = await api.create_subject("user-a")
        turn_id = (await api.start_turn(subject_id, text="Does Medicare cover her?")).json()[
            "turn_id"
        ]
        await api.stream(turn_id)
        assert list(await _outputs(api, turn_id)) == ["benefits_nav"]


async def test_family_draft_pauses_for_caregiver_approval(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path) as api:
        subject_id = await api.create_subject("user-a")
        started = await api.start_turn(subject_id, text="Help me draft an update for my brother.")
        turn_id = started.json()["turn_id"]
        events = await api.stream(turn_id)
        assert events[-1].data["status"] == "paused"
        assert await _outputs(api, turn_id) == {}  # nothing is written before approval
        decision_id = events[-2].data["decision_id"]
        resolved = await api.client.post(
            f"/v1/turns/{turn_id}/hitl/{decision_id}/resolve",
            headers=bearer(),
            json={"option": "approve"},
        )
        assert resolved.status_code == 202
        rest = await api.stream(turn_id, last_event_id=events[-1].id)
        assert rest[-1].data["status"] == "completed"
        assert list(await _outputs(api, turn_id)) == ["family_comms"]
