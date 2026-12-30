"""Shared HTTP plumbing for store connectors: bounded, no redirects, one error mapping.

* 5 s timeout, response body capped at 256 KB, redirects never followed.
* Reads: a timeout or transport failure is ``StoreError`` (the agent hands over).
* Writes: once the request may have reached the store (read/write timeout, broken
  connection, 5xx, unreadable 2xx body) the outcome is ``StoreOutcomeUnknown``: the caller
  re-reads the store and never retries blindly. A connect timeout means nothing was sent.
* 401/403 -> ``AUTH``; 429 -> ``RATE_LIMITED``; 3xx -> ``BAD_RESPONSE``.

The request and response bodies are never logged (they can hold the customer's data).
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from app.agent.connectors.base import StoreError, StoreOutcomeUnknown

TIMEOUT_SECONDS = 5.0
MAX_RESPONSE_BYTES = 256 * 1024


def make_client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    return httpx.Client(
        timeout=httpx.Timeout(TIMEOUT_SECONDS),
        follow_redirects=False,
        transport=transport,
        trust_env=False,
    )


def _not_sent(exc: httpx.HTTPError) -> bool:
    return isinstance(exc, httpx.ConnectTimeout | httpx.ConnectError | httpx.PoolTimeout)


def _read_capped(response: httpx.Response) -> bytes | None:
    """The body, or None when it is larger than MAX_RESPONSE_BYTES."""
    declared = response.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > MAX_RESPONSE_BYTES:
        return None
    chunks: list[bytes] = []
    size = 0
    for chunk in response.iter_bytes():
        size += len(chunk)
        if size > MAX_RESPONSE_BYTES:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def send(client: httpx.Client, request: httpx.Request, *, write: bool) -> tuple[int, bytes]:
    """Send and return (status, body). Raises StoreError/StoreOutcomeUnknown as documented."""
    try:
        response = client.send(request, stream=True, follow_redirects=False)
        try:
            status = response.status_code
            body = _read_capped(response)
        finally:
            response.close()
    except httpx.TimeoutException as exc:
        if write and not _not_sent(exc):
            raise StoreOutcomeUnknown("timeout after send") from None
        raise StoreError("TIMEOUT") from None
    except httpx.HTTPError as exc:
        if write and not _not_sent(exc):
            raise StoreOutcomeUnknown("connection lost after send") from None
        raise StoreError("UNAVAILABLE") from None
    if status in (401, 403):
        raise StoreError("AUTH")
    if status == 429:
        raise StoreError("RATE_LIMITED")
    if 300 <= status < 400:
        raise StoreError("BAD_RESPONSE", "redirect refused")
    if status >= 500:
        if write:
            raise StoreOutcomeUnknown(f"store error {status} after send")
        raise StoreError("UNAVAILABLE")
    if body is None:
        if write and 200 <= status < 300:
            raise StoreOutcomeUnknown("oversize response after write")
        raise StoreError("BAD_RESPONSE", "response too large")
    return status, body


def parse_json(body: bytes, *, write: bool) -> Any:
    try:
        return json.loads(body)
    except (ValueError, UnicodeDecodeError):
        if write:
            raise StoreOutcomeUnknown("unreadable response after write") from None
        raise StoreError("BAD_RESPONSE") from None


def bad_response(*, write: bool, why: str = "") -> StoreError:
    """The error to raise for a malformed 2xx answer."""
    if write:
        return StoreOutcomeUnknown(why or "malformed response after write")
    return StoreError("BAD_RESPONSE", why)
