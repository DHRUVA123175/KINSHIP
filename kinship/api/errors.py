"""Typed API errors and the structured error envelope.

Spec: .kiro/specs/api-backend/requirements.md, section 4. Every non-2xx response body is
``{"error": {"code": str, "message": str, "request_id": str}}``. Messages are fixed, client-safe
strings; exception text, stack traces, and request values are never returned.
"""

from __future__ import annotations

from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict


class ErrorBody(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    message: str
    request_id: str


class ErrorEnvelope(BaseModel):
    """The only error shape the API returns."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    error: ErrorBody


class ApiError(Exception):
    """An expected failure with an HTTP status, a stable code, and a client-safe message."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.headers = dict(headers or {})


def not_found(code: str = "not_found", message: str = "Resource not found.") -> ApiError:
    return ApiError(404, code, message)


def unauthorized(code: str, message: str) -> ApiError:
    return ApiError(401, code, message, headers={"WWW-Authenticate": "Bearer"})


def forbidden(code: str, message: str) -> ApiError:
    return ApiError(403, code, message)


def conflict(code: str, message: str) -> ApiError:
    return ApiError(409, code, message)


def unavailable(code: str, message: str) -> ApiError:
    return ApiError(503, code, message)


def envelope(code: str, message: str, request_id: str) -> dict[str, dict[str, str]]:
    return ErrorEnvelope(
        error=ErrorBody(code=code, message=message, request_id=request_id)
    ).model_dump()


STATUS_CODES: Mapping[int, tuple[str, str]] = {
    400: ("bad_request", "The request is malformed."),
    401: ("not_authenticated", "Authentication is required."),
    403: ("forbidden", "This action is not allowed."),
    404: ("not_found", "Resource not found."),
    405: ("method_not_allowed", "Method not allowed."),
    409: ("conflict", "The request conflicts with the current state."),
    413: ("payload_too_large", "The request body is too large."),
    415: ("unsupported_media_type", "Unsupported media type."),
    422: ("validation_error", "The request failed validation."),
    429: ("rate_limited", "Too many requests."),
    500: ("internal_error", "An internal error occurred."),
    503: ("unavailable", "The service is unavailable."),
}


def code_for_status(status_code: int) -> tuple[str, str]:
    """The stable code and message used when a framework error carries only a status."""
    return STATUS_CODES.get(status_code, ("http_error", "The request could not be completed."))
