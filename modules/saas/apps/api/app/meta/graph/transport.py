"""The single HTTP seam of the Graph clients (replaces Many ``client.py``).

Every client talks to Meta through a ``GraphTransport``. Production uses
``HttpxGraphTransport`` (host fixed to ``graph.facebook.com/{version}``, no redirects, no
proxy environment, explicit timeout); tests use ``MockGraphTransport`` from ``testing.py``.

The token is passed separately from ``params`` so the transport alone decides where it goes
(Bearer header for WhatsApp Cloud API, ``access_token`` query parameter for Pages and OAuth,
as in Many) and nothing else ever has to handle or log it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal, Protocol

import httpx

from app.meta.graph.config import GraphConfig
from app.meta.graph.errors import (
    GraphNetworkError,
    GraphTimeoutError,
    GraphTransportError,
    UnsafeGraphPath,
)

HttpMethod = Literal["GET", "POST", "DELETE"]
TokenLocation = Literal["header", "query"]
QueryParams = Mapping[str, str | int]

_SEGMENT = re.compile(r"[A-Za-z0-9_.\-]+")


@dataclass(frozen=True)
class GraphResponse:
    """A Graph answer: HTTP status and the decoded JSON body (``None`` when not JSON)."""

    status_code: int
    body: Any = None
    is_json: bool = True

    @property
    def is_error(self) -> bool:
        return (
            self.status_code >= 400
            or not self.is_json
            or (isinstance(self.body, Mapping) and "error" in self.body)
        )


class GraphTransport(Protocol):
    def request(
        self,
        method: HttpMethod,
        path: str,
        *,
        params: QueryParams | None = None,
        json: Any = None,
        data: Mapping[str, str] | None = None,
        token: str | None = None,
        token_location: TokenLocation = "header",
    ) -> GraphResponse: ...


def validate_graph_path(path: str) -> str:
    """Allow only ``/segment/segment`` paths of safe characters (ids come from callers)."""
    if not path.startswith("/"):
        raise UnsafeGraphPath("Graph path must start with '/'")
    segments = path[1:].split("/")
    for segment in segments:
        if segment in ("", ".", "..") or not _SEGMENT.fullmatch(segment):
            raise UnsafeGraphPath("Graph path contains an unsafe segment")
    return path


def auth_parts(
    params: QueryParams | None, token: str | None, token_location: TokenLocation
) -> tuple[dict[str, str | int], dict[str, str]]:
    """Query parameters and headers for one call, with the token placed as requested."""
    query: dict[str, str | int] = dict(params or {})
    headers: dict[str, str] = {}
    if token is not None:
        if token_location == "header":
            headers["Authorization"] = f"Bearer {token}"
        else:
            query["access_token"] = token
    return query, headers


class HttpxGraphTransport:
    """Synchronous httpx transport pinned to ``https://graph.facebook.com/{version}``.

    ``http_transport`` exists for tests (``httpx.MockTransport``); the client settings
    (no redirects, no proxy environment, timeout) stay fixed either way.
    """

    def __init__(
        self, config: GraphConfig, *, http_transport: httpx.BaseTransport | None = None
    ) -> None:
        self._base_url = config.base_url
        self._client = httpx.Client(
            transport=http_transport,
            follow_redirects=False,
            trust_env=False,
            timeout=httpx.Timeout(config.timeout_seconds, connect=min(5.0, config.timeout_seconds)),
        )

    @property
    def base_url(self) -> str:
        return self._base_url

    def request(
        self,
        method: HttpMethod,
        path: str,
        *,
        params: QueryParams | None = None,
        json: Any = None,
        data: Mapping[str, str] | None = None,
        token: str | None = None,
        token_location: TokenLocation = "header",
    ) -> GraphResponse:
        validate_graph_path(path)
        query, headers = auth_parts(params, token, token_location)
        try:
            response = self._client.request(
                method,
                f"{self._base_url}{path}",
                params=query or None,
                json=json,
                data=data,
                headers=headers,
            )
        # ``from None``: the httpx exception holds the request (and a query token) in context.
        except httpx.TimeoutException:
            raise GraphTimeoutError("Request timed out") from None
        except httpx.NetworkError:
            raise GraphNetworkError("Network error") from None
        except httpx.HTTPError:
            raise GraphTransportError("HTTP client error") from None
        try:
            body = response.json()
        except ValueError:
            return GraphResponse(status_code=response.status_code, body=None, is_json=False)
        return GraphResponse(status_code=response.status_code, body=body)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> HttpxGraphTransport:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
