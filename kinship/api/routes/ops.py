"""Operations routes: Prometheus scrape endpoint and the Sentry diagnostic.

Spec: .kiro/specs/observability/requirements.md, sections 2 and 3.

``GET /metrics`` needs ``Authorization: Bearer <METRICS_TOKEN>``; without a configured token the
route answers 404, so metrics are never public by accident. Metrics carry no ids or PHI.

``POST /v1/admin/diagnostics/sentry`` (admin role) raises a deliberate, unhandled
``SentryDiagnosticError`` so an operator can confirm the whole path: middleware capture, the
turn and user tags, scrubbing, and delivery to the Sentry project. The client gets the normal
500 envelope with the request id to search for in Sentry.
"""

from __future__ import annotations

import hmac
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from kinship.api.deps import RuntimeDep, require_role
from kinship.api.errors import not_found
from kinship.api.security import Principal
from kinship.skeleton.errors import KinshipError
from kinship.skeleton.observability.metrics import CONTENT_TYPE

router = APIRouter(tags=["operations"])


class SentryDiagnosticError(KinshipError):
    """Raised on purpose by the diagnostic route."""


@router.get("/metrics", include_in_schema=False)
async def metrics(request: Request, runtime: RuntimeDep) -> Response:
    token = runtime.settings.metrics_token
    supplied = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if token is None or not hmac.compare_digest(
        supplied.encode(), token.get_secret_value().encode()
    ):
        raise not_found()
    return Response(content=runtime.metrics.render(), media_type=CONTENT_TYPE)


@router.post(
    "/v1/admin/diagnostics/sentry",
    summary="Raise a deliberate unhandled exception to verify Sentry capture",
)
async def sentry_diagnostic(
    principal: Annotated[Principal, Depends(require_role("admin", "admin"))],
) -> None:
    msg = f"deliberate Sentry diagnostic requested by {principal.sub}"
    raise SentryDiagnosticError(msg)
