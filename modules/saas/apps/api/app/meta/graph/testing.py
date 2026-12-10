"""In-memory Graph transport for tests and local mock mode (no network)."""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from app.meta.graph.transport import (
    GraphResponse,
    HttpMethod,
    QueryParams,
    TokenLocation,
    validate_graph_path,
)


@dataclass(frozen=True)
class RecordedCall:
    method: HttpMethod
    path: str
    params: dict[str, str | int]
    json: Any
    data: dict[str, str] | None
    token: str | None
    token_location: TokenLocation


@dataclass
class MockGraphTransport:
    """Records every call and answers with queued responses, in order.

    Queue a ``GraphResponse`` (or use ``reply``) or an exception instance, which is raised
    instead (for example ``GraphTimeoutError``). An empty queue fails the test loudly.
    """

    calls: list[RecordedCall] = field(default_factory=list)
    _queue: deque[GraphResponse | Exception] = field(default_factory=deque)

    def reply(self, body: Any = None, *, status_code: int = 200) -> MockGraphTransport:
        self._queue.append(GraphResponse(status_code=status_code, body=body))
        return self

    def reply_not_json(self, *, status_code: int = 502) -> MockGraphTransport:
        self._queue.append(GraphResponse(status_code=status_code, body=None, is_json=False))
        return self

    def fail(self, error: Exception) -> MockGraphTransport:
        self._queue.append(error)
        return self

    @property
    def pending(self) -> int:
        return len(self._queue)

    @property
    def last(self) -> RecordedCall:
        return self.calls[-1]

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
        self.calls.append(
            RecordedCall(
                method=method,
                path=path,
                params=dict(params or {}),
                json=json,
                data=dict(data) if data is not None else None,
                token=token,
                token_location=token_location,
            )
        )
        if not self._queue:
            raise AssertionError(f"MockGraphTransport: no queued response for {method} {path}")
        item = self._queue.popleft()
        if isinstance(item, Exception):
            raise item
        return item
