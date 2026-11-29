"""Auth routes: exchange an Auth.js-minted JWT for a session, read the principal, log out.

Spec: .kiro/specs/api-backend/requirements.md, section 3.1.

``POST /v1/auth/callback`` verifies the JWT, records the principal, and sets two cookies: the
HttpOnly session cookie holding the JWT and a readable CSRF cookie for the double-submit check.
Logout revokes the token id until the token's own expiry and clears both cookies.
"""

from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from kinship.api.deps import RuntimeDep, ip_rate_limit, user_rate_limit
from kinship.api.errors import forbidden
from kinship.api.schemas import AuthCallbackIn, AuthSessionOut, MeOut
from kinship.api.security import Principal, origin_allowed
from kinship.log import get_logger

log = get_logger(__name__)
router = APIRouter(prefix="/v1/auth", tags=["auth"])


def _me(principal: Principal) -> MeOut:
    return MeOut(
        sub=principal.sub,
        roles=sorted(principal.roles),
        auth_method=principal.auth_method,
        expires_at=principal.expires_at,
    )


@router.post(
    "/callback",
    response_model=AuthSessionOut,
    dependencies=[Depends(ip_rate_limit("auth"))],
    summary="Start a browser session from an Auth.js-issued API token",
)
async def auth_callback(
    body: AuthCallbackIn, request: Request, response: Response, runtime: RuntimeDep
) -> AuthSessionOut:
    settings = runtime.settings
    origin = request.headers.get("origin")
    if origin is not None and not origin_allowed(origin, None, settings.cors_origins):
        raise forbidden("origin_not_allowed", "The request origin is not allowed.")
    principal = runtime.jwt.verify(body.token, auth_method="cookie")
    if await runtime.store.is_revoked(principal.token_id):
        raise forbidden("token_revoked", "The session has ended.")
    await runtime.store.upsert_user(principal.sub, sorted(principal.roles))
    max_age = max(0, int((principal.expires_at - runtime.clock.now()).total_seconds()))
    csrf_token = secrets.token_urlsafe(32)
    response.set_cookie(
        settings.session_cookie_name,
        body.token,
        max_age=max_age,
        httponly=True,
        secure=True,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        settings.csrf_cookie_name,
        csrf_token,
        max_age=max_age,
        httponly=False,
        secure=True,
        samesite="lax",
        path="/",
    )
    log.info("auth_session_started", user_sub=principal.sub)
    return AuthSessionOut(user=_me(principal), csrf_token=csrf_token)


@router.get("/me", response_model=MeOut, summary="The authenticated principal")
async def auth_me(principal: Annotated[Principal, Depends(user_rate_limit("auth"))]) -> MeOut:
    return _me(principal)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Revoke the current token and clear session cookies",
)
async def auth_logout(
    principal: Annotated[Principal, Depends(user_rate_limit("auth"))],
    runtime: RuntimeDep,
) -> Response:
    await runtime.store.revoke_token(principal.token_id, principal.expires_at)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    for name in (runtime.settings.session_cookie_name, runtime.settings.csrf_cookie_name):
        response.delete_cookie(name, path="/", secure=True, samesite="lax")
    log.info("auth_session_ended", user_sub=principal.sub)
    return response
