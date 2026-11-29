"""Fixtures for the Playwright E2E suite (tests/e2e). Runs only against a deployed stack.

Required environment (set in the `staging` GitHub environment for the nightly job):
    E2E_WEB_URL       the deployed frontend, for example https://staging.kinship.example
    E2E_AUTH_SECRET   that deployment's Auth.js AUTH_SECRET (see frontend/e2e/support/)
    E2E_GITHUB_ID     synthetic numeric GitHub id listed in KINSHIP_ADMIN_GITHUB_IDS there
Without E2E_WEB_URL and E2E_AUTH_SECRET every test here is skipped at collection time. The skip
must happen before any fixture runs: pytest-playwright's ``page`` fixture starts an event loop on
the main thread, which would break every async test collected after it. The default pytest run
also excludes the ``e2e`` marker (``-m "not e2e"`` in pyproject); run these with ``make test-e2e``.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
MINT = ROOT / "frontend" / "e2e" / "support" / "mint-session.mjs"


CONFIGURED = bool(os.environ.get("E2E_WEB_URL") and os.environ.get("E2E_AUTH_SECRET"))


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if CONFIGURED:
        return
    skip = pytest.mark.skip(reason="E2E_WEB_URL and E2E_AUTH_SECRET are required for E2E tests")
    for item in items:
        if "tests/e2e/" in str(item.path).replace("\\", "/"):
            item.add_marker(skip)


@pytest.fixture(scope="session")
def web_url() -> str:
    return os.environ["E2E_WEB_URL"].rstrip("/")


@pytest.fixture(scope="session")
def session_cookie(web_url: str) -> dict[str, Any]:
    out = subprocess.run(  # noqa: S603 - fixed argv, no user input
        ["node", str(MINT)],  # noqa: S607 - node from PATH, as in CI
        cwd=ROOT / "frontend",
        env={**os.environ, "E2E_WEB_URL": web_url},
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    cookie: dict[str, Any] = json.loads(out)
    return {
        "name": cookie["name"],
        "value": cookie["value"],
        "url": cookie["url"],
        "httpOnly": True,
        "secure": cookie["secure"],
        "sameSite": "Lax",
    }
