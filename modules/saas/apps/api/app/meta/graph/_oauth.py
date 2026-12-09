"""Shared response handling for the OAuth/onboarding calls (Many ``_raise_meta_error``)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from app.meta.graph.config import GraphConfig
from app.meta.graph.errors import GraphOAuthError, error_object, redact
from app.meta.graph.transport import GraphResponse

INVALID_JSON = "Invalid JSON response from Meta"


def require_app_credentials(config: GraphConfig) -> None:
    if not config.has_app_credentials:
        raise ValueError("GraphConfig needs app_id and app_secret for OAuth calls")


def expect_ok(
    response: GraphResponse,
    fallback: str,
    *,
    secrets: Iterable[str] = (),
    invalid_json_message: str = INVALID_JSON,
    keep_status_on_invalid_json: bool = True,
) -> dict[str, Any]:
    """Return the JSON object, or raise ``GraphOAuthError`` with Meta's message or ``fallback``."""
    status = response.status_code
    if not response.is_json or not isinstance(response.body, Mapping):
        raise GraphOAuthError(
            invalid_json_message, status_code=status if keep_status_on_invalid_json else None
        )
    data = dict(response.body)
    if response.is_error:
        raw_message = error_object(data).get("message")
        message = (
            redact(raw_message, secrets)
            if isinstance(raw_message, str) and raw_message
            else fallback
        )
        raise GraphOAuthError(message, status_code=status, response_body=data)
    return data


def require_access_token(response: GraphResponse, data: dict[str, Any], message: str) -> None:
    if "access_token" not in data:
        raise GraphOAuthError(message, status_code=response.status_code, response_body=data)
