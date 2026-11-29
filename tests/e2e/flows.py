"""Shared Playwright steps for the E2E flows."""

from __future__ import annotations

import re
from typing import Any

from playwright.sync_api import Page, Route, expect


def expect_github_oauth_handshake(page: Page, web_url: str) -> None:
    """The login page starts a real GitHub OAuth authorize redirect for this deployment."""
    seen: list[str] = []

    def stop(route: Route) -> None:
        seen.append(route.request.url)
        route.abort()

    page.route("https://github.com/**", stop)
    page.goto(f"{web_url}/login")
    expect(page.get_by_role("heading", name="Sign in to your care workspace")).to_be_visible()
    page.get_by_role("button", name="Continue with GitHub").click()
    page.wait_for_timeout(500)
    for _ in range(30):
        if seen:
            break
        page.wait_for_timeout(500)
    assert seen, "no GitHub authorize redirect"
    assert "/login/oauth/authorize" in seen[0]
    assert re.search(r"redirect_uri=[^&]*%2Fapi%2Fauth%2Fcallback%2Fgithub", seen[0])
    page.unroute("https://github.com/**")


def sign_in(page: Page, cookie: dict[str, Any]) -> None:
    page.context.add_cookies([cookie])  # type: ignore[list-item]  # Playwright SetCookieParam


def create_person(page: Page, web_url: str, name: str, *, app_b: bool = False) -> str:
    page.goto(f"{web_url}/subjects/new")
    if app_b:
        page.get_by_text("Post-discharge navigator").click()
    page.get_by_label("What do you call them?").fill(name)
    if not app_b:
        page.get_by_label("Your relationship").fill("Mother")
    page.get_by_role("button", name="Add person").click()
    expect(page.get_by_role("heading", level=1, name=name)).to_be_visible(timeout=30_000)
    return page.url
