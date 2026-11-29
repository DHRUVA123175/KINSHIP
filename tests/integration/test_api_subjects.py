"""Phase 6 API: subject create, list, read, patch, ownership isolation, and contact registration."""

from __future__ import annotations

from pathlib import Path

from tests.integration.api_harness import api_harness, bearer

SYNTHETIC_PHONE = "+15555550101"


async def test_create_list_get_subject(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path) as api:
        subject_id = await api.create_subject("user-a")

        listing = await api.client.get("/v1/subjects", headers=bearer("user-a"))
        assert listing.status_code == 200
        items = listing.json()["items"]
        assert [item["subject_id"] for item in items] == [subject_id]
        assert items[0]["access_role"] == "owner"

        filtered = await api.client.get(
            "/v1/subjects", headers=bearer("user-a"), params={"app_id": "b_post_discharge"}
        )
        assert filtered.json()["items"] == []

        detail = await api.client.get(f"/v1/subjects/{subject_id}", headers=bearer("user-a"))
        assert detail.status_code == 200
        body = detail.json()
        assert body["app_id"] == "a_family_caregiver"
        assert body["profile"] == {"synthetic": True}
        assert body["contact_channels"] == []


async def test_other_users_cannot_see_or_change_a_subject(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path) as api:
        subject_id = await api.create_subject("user-a")
        other = bearer("user-b")
        assert (
            await api.client.get(f"/v1/subjects/{subject_id}", headers=other)
        ).status_code == 404
        patch = await api.client.patch(
            f"/v1/subjects/{subject_id}", headers=other, json={"profile": {"x": 1}}
        )
        assert patch.status_code == 404
        listing = await api.client.get("/v1/subjects", headers=other)
        assert listing.json()["items"] == []
        missing = await api.client.get(
            "/v1/subjects/01900000-0000-7000-8000-000000000000", headers=bearer("user-a")
        )
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "subject_not_found"


async def test_patch_merges_profile_with_optimistic_concurrency(
    db_url: str, tmp_path: Path
) -> None:
    async with api_harness(db_url, tmp_path) as api:
        subject_id = await api.create_subject("user-a")
        before = (await api.client.get(f"/v1/subjects/{subject_id}", headers=bearer())).json()

        patched = await api.client.patch(
            f"/v1/subjects/{subject_id}",
            headers=bearer(),
            json={
                "profile": {"preferred_name": "Synthetic"},
                "expected_version": before["version"],
            },
        )
        assert patched.status_code == 200, patched.text
        after = patched.json()
        assert after["profile"] == {"synthetic": True, "preferred_name": "Synthetic"}
        assert after["version"] == before["version"] + 1

        stale = await api.client.patch(
            f"/v1/subjects/{subject_id}",
            headers=bearer(),
            json={"profile": {"x": 2}, "expected_version": before["version"]},
        )
        assert stale.status_code == 409
        assert stale.json()["error"]["code"] == "version_conflict"

        journal = await api.client.get(
            f"/v1/subjects/{subject_id}/audit",
            headers=bearer(),
            params={"event_type": "derived_state_mutated", "verify_chain": "true"},
        )
        assert journal.status_code == 200
        assert len(journal.json()["events"]) == 1
        assert journal.json()["chain"]["ok"] is True


async def test_patch_rejects_empty_and_unknown_fields(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path) as api:
        subject_id = await api.create_subject("user-a")
        empty = await api.client.patch(f"/v1/subjects/{subject_id}", headers=bearer(), json={})
        assert empty.status_code == 422
        unknown = await api.client.patch(
            f"/v1/subjects/{subject_id}", headers=bearer(), json={"app_id": "b_post_discharge"}
        )
        assert unknown.status_code == 422


async def test_contacts_are_registered_and_unique(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path) as api:
        contact = {"channel": "sms", "address": SYNTHETIC_PHONE}
        subject_id = await api.create_subject("user-a", contacts=[contact])
        detail = (await api.client.get(f"/v1/subjects/{subject_id}", headers=bearer())).json()
        assert detail["contact_channels"] == ["sms"]
        assert SYNTHETIC_PHONE not in str(detail)

        duplicate = await api.client.post(
            "/v1/subjects",
            headers=bearer("user-b"),
            json={
                "app_id": "a_family_caregiver",
                "timezone": "UTC",
                "locale": "en-US",
                "contacts": [contact],
            },
        )
        assert duplicate.status_code == 409
        assert duplicate.json()["error"]["code"] == "contact_in_use"

        added = await api.client.patch(
            f"/v1/subjects/{subject_id}",
            headers=bearer(),
            json={"contacts": [{"channel": "whatsapp", "address": f"whatsapp:{SYNTHETIC_PHONE}"}]},
        )
        assert added.status_code == 200
        assert added.json()["contact_channels"] == ["sms", "whatsapp"]


async def test_contacts_need_a_hash_key(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path, contact_hash_key=None) as api:
        response = await api.client.post(
            "/v1/subjects",
            headers=bearer(),
            json={
                "app_id": "a_family_caregiver",
                "timezone": "UTC",
                "locale": "en-US",
                "contacts": [{"channel": "sms", "address": SYNTHETIC_PHONE}],
            },
        )
        assert response.status_code == 503
        listing = await api.client.get("/v1/subjects", headers=bearer())
        assert listing.json()["items"] == []
