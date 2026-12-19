"""Make one API call inside this process as a given person."""

from typing import Any
from uuid import UUID

import httpx
from fastapi import FastAPI
from starlette.types import Receive, Scope, Send

from app.auth.cookies import MCP_USER_SCOPE_KEY
from app.mcp_access.actions.base import Request

# Internal storage details and provider settings are not for an assistant.
_HIDDEN_FIELDS = frozenset(
    {
        "widget_locator",
        "storage_key",
        "sha256",
        "row_errors",
        "settings",
        "account_external_id",
        "access_token",
        "token",
        "secret",
    }
)


class ToolFailed(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def clean(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items() if k not in _HIDDEN_FIELDS}
    if isinstance(value, list):
        return [clean(item) for item in value]
    return value


async def perform(app: FastAPI, user_id: UUID, request: Request) -> Any:
    """The route's JSON answer (``None`` for an empty one), or ``ToolFailed``."""

    async def inner(scope: Scope, receive: Receive, send: Send) -> None:
        marker = (user_id, request.method)
        await app({**scope, MCP_USER_SCOPE_KEY: marker}, receive, send)

    transport = httpx.ASGITransport(app=inner, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://mcp.internal") as client:
        response = await client.request(
            request.method,
            request.path,
            params=request.query or None,
            json=request.json,
            files=request.files,
        )
    if 200 <= response.status_code < 300:
        if not response.content:
            return None
        try:
            return clean(response.json())
        except ValueError:
            return None
    try:
        error = response.json()["error"]
        raise ToolFailed(error["code"], error["message"])
    except (KeyError, TypeError, ValueError):
        if response.status_code == 404:
            raise ToolFailed("NOT_AVAILABLE", "This feature is not turned on.") from None
        if response.status_code == 422:
            raise ToolFailed("VALIDATION_ERROR", "The request was not accepted.") from None
        raise ToolFailed("INTERNAL_ERROR", "The request failed.") from None
