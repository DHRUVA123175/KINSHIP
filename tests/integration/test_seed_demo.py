"""``scripts/seed_demo.py``: the demo story is produced by the real graph, and reruns are no-ops.

Runs offline: mock tools and the hashing embedder replace the network tools and MiniLM.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import text

from kinship.apps.worker_support import make_mock_tool_registry
from kinship.skeleton.memory.database import Database
from scripts.seed_demo import DEFAULT_CAREGIVER_GITHUB_ID, DEFAULT_CHW_GITHUB_ID, seed
from tests.support import HashingEmbedder


async def _scalar(db: Database, sql: str, **params: object) -> object:
    async with db.read() as session:
        return (await session.execute(text(sql), params)).scalar_one()


async def test_seed_demo_story_and_idempotency(
    db_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("CHECKPOINT_URL", f"sqlite:///{tmp_path / 'checkpoints.sqlite'}")
    monkeypatch.setenv("CHROMA_PATH", str(tmp_path / "chroma"))
    monkeypatch.setenv("KINSHIP_ENV", "test")
    # Never reach a real model from a developer's .env: placeholders count as unset.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "replace-me")
    monkeypatch.setenv("OPENAI_API_KEY", "replace-me")

    first = await seed(
        DEFAULT_CAREGIVER_GITHUB_ID,
        DEFAULT_CHW_GITHUB_ID,
        [],
        tools=make_mock_tool_registry(),
        embedder=HashingEmbedder(),
    )
    second = await seed(
        DEFAULT_CAREGIVER_GITHUB_ID,
        DEFAULT_CHW_GITHUB_ID,
        [],
        tools=make_mock_tool_registry(),
        embedder=HashingEmbedder(),
    )

    assert (first.users, first.subjects) == (2, 6)
    assert second.events == first.events
    db = Database(db_url)
    try:
        assert await _scalar(db, "select count(*) from subjects") == 6
        assert await _scalar(db, "select count(*) from api_turns where status = 'failed'") == 0
        # Ruth: three weekly reflections from the production reflector, each a confusion SIGNAL.
        signals = await _scalar(
            db,
            "select count(*) from events where event_type = 'reflection_recorded' "
            "and payload like '%confusion_episodes%' and payload like '%SIGNAL%'",
        )
        assert signals == 3
        # Harold: the family draft waits for the caregiver's approval.
        assert await _scalar(db, "select count(*) from api_turns where status = 'paused'") == 1
        # James and Peter: the adherence monitor flagged the reported missed doses.
        flagged = await _scalar(
            db,
            "select count(*) from events where event_type = 'worker_result_accepted' "
            "and payload like '%adherence_monitor%' and payload like '%missed_dose:%'",
        )
        assert flagged == 2
        owners = await _scalar(db, "select count(distinct user_sub) from subject_access")
        assert owners == 2
    finally:
        await db.dispose()
