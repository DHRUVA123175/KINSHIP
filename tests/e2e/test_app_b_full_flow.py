"""App B E2E against a deployed environment: login, create a patient, add a discharge note, see
the education and teach-back lesson, see the CHW briefing. No mocks."""

from __future__ import annotations

import time
from typing import Any

import pytest

pytest.importorskip("pytest_playwright")

from playwright.sync_api import Page, expect

from tests.e2e.flows import create_person, expect_github_oauth_handshake, sign_in

pytestmark = pytest.mark.e2e

# Synthetic note; the medicine name and schedule are invented.
NOTE = "\n".join(
    [
        "Discharge summary (synthetic)",
        "Synmedol 1 tablet every morning",
        "Follow up at the clinic in 7 days.",
        "Danger signs: difficulty breathing.",
    ]
)


def test_app_b_full_flow(page: Page, web_url: str, session_cookie: dict[str, Any]) -> None:
    expect_github_oauth_handshake(page, web_url)
    sign_in(page, session_cookie)
    create_person(page, web_url, f"E2E Amina {int(time.time())}", app_b=True)

    page.get_by_role("textbox", name="Discharge note").fill(NOTE)
    page.get_by_role("button", name="Add note").click()
    page.wait_for_url("**/turns/**")
    expect(page.get_by_text("Every statement links to its source.")).to_be_visible(timeout=90_000)
    for worker in ("Discharge parser", "Health educator", "Chw briefing"):
        expect(page.get_by_role("heading", name=worker, exact=True)).to_be_visible()

    teach_back = page.get_by_role("region", name="Teach-back")
    expect(teach_back).to_contain_text("Synmedol")
    expect(teach_back).to_contain_text("?")
    briefing = page.get_by_role("region", name="CHW briefing")
    expect(briefing).to_contain_text("New discharge note")
    expect(briefing).to_contain_text("Teach-back")
