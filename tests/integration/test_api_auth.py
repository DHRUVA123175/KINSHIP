"""Phase 6 API: JWT auth, browser session cookies, CSRF, revocation, rate limits, error envelope."""

from __future__ import annotations

from pathlib import Path
from typing import cast

from fastapi import FastAPI

from kinship.api.config import RateLimitRule
from tests.integration.api_harness import (
    TEST_ORIGIN,
    api_harness,
    bearer,
    mint_token,
)


def _assert_envelope(body: dict[str, object], code: str) -> None:
    assert set(body) == {"error"}
    assert isinstance(body["error"], dict)
    error = cast("dict[str, object]", body["error"])
    assert set(error) == {"code", "message", "request_id"}
    assert error["code"] == code


async def test_health_and_request_id(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path) as api:
        response = await api.client.get("/health", headers={"X-Request-ID": "req-synthetic-01"})
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "env": "test"}
        assert response.headers["x-request-id"] == "req-synthetic-01"
        assert response.headers["x-content-type-options"] == "nosniff"


async def test_valid_jwt_is_accepted(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path) as api:
        response = await api.client.get("/v1/auth/me", headers=bearer("user-a", ["caregiver"]))
        assert response.status_code == 200
        body = response.json()
        assert body["sub"] == "user-a"
        assert body["roles"] == ["caregiver"]
        assert body["auth_method"] == "bearer"


async def test_invalid_jwts_are_rejected(db_url: str, tmp_path: Path) -> None:
    cases = {
        "invalid_token": [
            mint_token(secret="synthetic-wrong-secret-0123456789abcdefgh"),  # noqa: S106
            mint_token(aud="another-audience"),
            mint_token(iss="https://evil.example.test"),
            mint_token(jti=None),
            "not-a-jwt",
        ],
        "token_expired": [mint_token(lifetime=-120)],
        "token_lifetime_exceeded": [mint_token(lifetime=90 * 86_400)],
    }
    async with api_harness(db_url, tmp_path) as api:
        for code, tokens in cases.items():
            for token in tokens:
                response = await api.client.get(
                    "/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
                )
                assert response.status_code == 401, (code, response.text)
                _assert_envelope(response.json(), code)
                assert response.headers["www-authenticate"] == "Bearer"
        missing = await api.client.get("/v1/auth/me")
        assert missing.status_code == 401
        _assert_envelope(missing.json(), "not_authenticated")
        basic = await api.client.get("/v1/auth/me", headers={"Authorization": "Basic abc"})
        assert basic.status_code == 401


async def test_alg_none_token_is_rejected(db_url: str, tmp_path: Path) -> None:
    import jwt  # noqa: PLC0415 - local to this case

    token = jwt.encode({"sub": "user-a"}, key="", algorithm="none")
    async with api_harness(db_url, tmp_path) as api:
        response = await api.client.get("/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 401


async def test_cookie_session_csrf_and_logout_revocation(db_url: str, tmp_path: Path) -> None:
    token = mint_token("user-c", ["caregiver"])
    async with api_harness(db_url, tmp_path) as api:
        callback = await api.client.post(
            "/v1/auth/callback", json={"token": token}, headers={"Origin": TEST_ORIGIN}
        )
        assert callback.status_code == 200, callback.text
        csrf = callback.json()["csrf_token"]
        set_cookie = callback.headers.get_list("set-cookie")
        session_cookie = next(c for c in set_cookie if c.startswith("kinship_session="))
        assert "HttpOnly" in session_cookie
        assert "Secure" in session_cookie
        assert "samesite=lax" in session_cookie.lower()

        me = await api.client.get("/v1/auth/me")
        assert me.status_code == 200
        assert me.json()["auth_method"] == "cookie"

        no_csrf = await api.client.post("/v1/auth/logout", headers={"Origin": TEST_ORIGIN})
        assert no_csrf.status_code == 403
        _assert_envelope(no_csrf.json(), "csrf_failed")

        bad_origin = await api.client.post(
            "/v1/auth/logout",
            headers={"Origin": "https://evil.example.test", "X-CSRF-Token": csrf},
        )
        assert bad_origin.status_code == 403
        _assert_envelope(bad_origin.json(), "origin_not_allowed")

        logout = await api.client.post(
            "/v1/auth/logout", headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf}
        )
        assert logout.status_code == 204

        api.client.cookies.clear()
        revoked = await api.client.get("/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert revoked.status_code == 401
        _assert_envelope(revoked.json(), "token_revoked")


async def test_callback_rejects_foreign_origin(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path) as api:
        response = await api.client.post(
            "/v1/auth/callback",
            json={"token": mint_token()},
            headers={"Origin": "https://evil.example.test"},
        )
        assert response.status_code == 403
        assert "set-cookie" not in response.headers


async def test_auth_fails_closed_without_a_key(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path, jwt_secret=None) as api:
        response = await api.client.get("/v1/auth/me", headers=bearer())
        assert response.status_code == 503
        _assert_envelope(response.json(), "auth_not_configured")


async def test_rate_limit_returns_429_with_retry_after(db_url: str, tmp_path: Path) -> None:
    limits = {"auth": RateLimitRule(capacity=2, per_seconds=60.0)}
    async with api_harness(db_url, tmp_path, api_rate_limits=limits) as api:
        headers = bearer("user-r")
        statuses = [
            (await api.client.get("/v1/auth/me", headers=headers)).status_code for _ in range(3)
        ]
        assert statuses == [200, 200, 429]
        limited = await api.client.get("/v1/auth/me", headers=headers)
        assert int(limited.headers["retry-after"]) >= 1
        _assert_envelope(limited.json(), "rate_limited")
        other_user = await api.client.get("/v1/auth/me", headers=bearer("user-s"))
        assert other_user.status_code == 200


async def test_error_envelope_for_unknown_route_validation_and_crash(
    db_url: str, tmp_path: Path
) -> None:
    def add_crash_route(app: FastAPI) -> None:
        @app.get("/v1/test-crash")
        async def crash() -> None:
            msg = "synthetic failure with secret-looking detail"
            raise RuntimeError(msg)

    async with api_harness(db_url, tmp_path, extra_routes=add_crash_route) as api:
        unknown = await api.client.get("/v1/does-not-exist")
        assert unknown.status_code == 404
        _assert_envelope(unknown.json(), "not_found")

        invalid = await api.client.post("/v1/subjects", headers=bearer(), json={"app_id": "zzz"})
        assert invalid.status_code == 422
        _assert_envelope(invalid.json(), "validation_error")
        assert "zzz" not in invalid.text

        crash = await api.client.get("/v1/test-crash")
        assert crash.status_code == 500
        _assert_envelope(crash.json(), "internal_error")
        assert "synthetic failure" not in crash.text
        assert "Traceback" not in crash.text
        assert crash.json()["error"]["request_id"] == crash.headers["x-request-id"]
