"""App A E2E against a deployed environment: login, create a person, start a turn, watch the
live viewer, resolve the HITL review, see a weekly reflection. No mocks."""

from __future__ import annotations

import time
from typing import Any

import pytest

pytest.importorskip("pytest_playwright")

from playwright.sync_api import Page, expect

from tests.e2e.flows import create_person, expect_github_oauth_handshake, sign_in

pytestmark = pytest.mark.e2e


def test_app_a_full_flow(page: Page, web_url: str, session_cookie: dict[str, Any]) -> None:
    expect_github_oauth_handshake(page, web_url)
    sign_in(page, session_cookie)
    name = f"E2E Rosa {int(time.time())}"
    subject_url = create_person(page, web_url, name)

    page.get_by_label(f"Ask about {name}").fill("Help me draft an update for my brother.")
    page.get_by_role("button", name="Start", exact=True).click()
    page.wait_for_url("**/turns/**")
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_role("heading", name="Approve before it is sent")).to_be_visible(
        timeout=60_000
    )
    dialog.get_by_role("button", name="Approve and send").click()
    expect(page.get_by_text("Every statement links to its source.")).to_be_visible(timeout=60_000)
    expect(page.get_by_role("navigation", name="Turn progress")).to_be_visible()
    expect(page.get_by_role("heading", name="Family comms", exact=True)).to_be_visible()
    expect(page.get_by_role("heading", name="Family comms verifier")).to_be_visible()

    subject_id = subject_url.rstrip("/").split("/")[-1]
    status = page.evaluate(
        """async (id) => (await fetch('/api/proxy/v1/admin/scheduler/run/weekly-reflection', {
            method: 'POST', headers: {'content-type': 'application/json'},
            body: JSON.stringify({subject_id: id})})).status""",
        subject_id,
    )
    assert status == 202
    for _ in range(30):
        page.goto(f"{subject_url}/reflections")
        if page.locator("[aria-labelledby^='reflection-']").count():
            break
        page.wait_for_timeout(2_000)
    expect(page.locator("[aria-labelledby^='reflection-']").first).to_be_visible()
