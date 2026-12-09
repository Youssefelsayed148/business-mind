"""Graph transport, config and mock transport (DB-free, no network).

The httpx transport is exercised through ``httpx.MockTransport``; ports the version checks
of Many ``test_meta_graph_version.py`` for the transport.
"""

from collections.abc import Iterator

import httpx
import pytest
from pydantic import SecretStr

from app.meta.graph.config import GraphConfig
from app.meta.graph.errors import (
    GraphNetworkError,
    GraphTimeoutError,
    GraphTransportError,
    UnsafeGraphPath,
)
from app.meta.graph.testing import MockGraphTransport
from app.meta.graph.transport import GraphResponse, HttpxGraphTransport, validate_graph_path


@pytest.fixture(autouse=True)
def clean_tables() -> Iterator[None]:
    """Override the DB-backed autouse fixture: these tests are DB-free."""
    yield


def _transport(handler: httpx.MockTransport, version: str = "v26.0") -> HttpxGraphTransport:
    return HttpxGraphTransport(GraphConfig(api_version=version), http_transport=handler)


@pytest.mark.parametrize("version", ["v26.0", "v99.0"])
def test_requests_go_to_fixed_host_and_configured_version(version: str) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    with _transport(httpx.MockTransport(handler), version) as transport:
        response = transport.request("GET", "/123/phone_numbers", params={"fields": "id"})
        assert transport.base_url == f"https://graph.facebook.com/{version}"

    assert response == GraphResponse(status_code=200, body={"ok": True})
    assert seen[0].url.scheme == "https"
    assert seen[0].url.host == "graph.facebook.com"
    assert seen[0].url.path == f"/{version}/123/phone_numbers"
    assert seen[0].url.params["fields"] == "id"


def test_header_token_is_bearer_and_never_in_query() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    with _transport(httpx.MockTransport(handler)) as transport:
        transport.request("POST", "/1/messages", json={"a": 1}, token="tok-header")

    assert seen[0].headers["Authorization"] == "Bearer tok-header"
    assert "access_token" not in seen[0].url.params
    assert seen[0].read() == b'{"a":1}'


def test_query_token_goes_into_access_token_param() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    with _transport(httpx.MockTransport(handler)) as transport:
        transport.request(
            "POST", "/1/subscribed_apps", params={"x": "y"}, token="tok-q", token_location="query"
        )

    assert seen[0].url.params["access_token"] == "tok-q"
    assert seen[0].url.params["x"] == "y"
    assert "Authorization" not in seen[0].headers


def test_redirects_are_not_followed() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(302, headers={"Location": "https://evil.example/steal"})

    with _transport(httpx.MockTransport(handler)) as transport:
        response = transport.request("GET", "/me", token="t", token_location="query")

    assert len(calls) == 1
    assert response.status_code == 302
    assert response.is_json is False
    assert response.is_error is True  # a redirect is never a usable Graph answer


def test_non_json_body_is_flagged() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, content=b"<html>bad gateway</html>")

    with _transport(httpx.MockTransport(handler)) as transport:
        response = transport.request("GET", "/me")

    assert response == GraphResponse(status_code=502, body=None, is_json=False)
    assert response.is_error is True


@pytest.mark.parametrize(
    ("raised", "expected"),
    [
        (httpx.ReadTimeout("slow"), GraphTimeoutError),
        (httpx.ConnectError("down"), GraphNetworkError),
        (httpx.HTTPError("other"), GraphTransportError),
    ],
)
def test_httpx_failures_map_to_typed_errors_without_token(
    raised: httpx.HTTPError, expected: type[GraphTransportError]
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise raised

    with _transport(httpx.MockTransport(handler)) as transport:
        with pytest.raises(expected) as info:
            transport.request("GET", "/me", token="secret-token", token_location="query")

    assert type(info.value) is expected
    assert "secret-token" not in str(info.value)
    assert info.value.__cause__ is None
    assert info.value.__suppress_context__ is True


@pytest.mark.parametrize(
    "path",
    ["me", "/", "//me", "/../me", "/1/./x", "/1?x=1", "/1#f", "/a b", "/1/", "/x%2F..", "/a\\b"],
)
def test_unsafe_paths_are_refused(path: str) -> None:
    with pytest.raises(UnsafeGraphPath):
        validate_graph_path(path)
    with pytest.raises(UnsafeGraphPath):
        MockGraphTransport().request("GET", path)


def test_safe_paths_pass() -> None:
    for path in ("/me/accounts", "/oauth/access_token", "/123/message_qrdls/AB-c_1.2"):
        assert validate_graph_path(path) == path


@pytest.mark.parametrize("version", ["26.0", "v26", "v26.0/../x", "", "v1.0.0"])
def test_config_rejects_bad_versions(version: str) -> None:
    with pytest.raises(ValueError):
        GraphConfig(api_version=version)


@pytest.mark.parametrize("timeout", [0, -1, 121])
def test_config_rejects_bad_timeouts(timeout: float) -> None:
    with pytest.raises(ValueError):
        GraphConfig(api_version="v26.0", timeout_seconds=timeout)


def test_config_never_shows_the_app_secret() -> None:
    config = GraphConfig(api_version="v26.0", app_id="app", app_secret=SecretStr("s3cret"))
    assert "s3cret" not in repr(config)
    assert config.has_app_credentials is True
    assert config.app_access_token() == "app|s3cret"
    assert GraphConfig(api_version="v26.0").has_app_credentials is False


def test_mock_transport_records_calls_and_replays_queue() -> None:
    mock = MockGraphTransport().reply({"a": 1}).fail(GraphTimeoutError("t")).reply_not_json()
    assert mock.request("GET", "/me", params={"f": "id"}, token="t1") == GraphResponse(
        200, {"a": 1}
    )
    with pytest.raises(GraphTimeoutError):
        mock.request("POST", "/me", json={"b": 2})
    assert mock.request("GET", "/me").is_json is False
    assert [c.method for c in mock.calls] == ["GET", "POST", "GET"]
    assert mock.calls[0].params == {"f": "id"}
    assert mock.calls[0].token == "t1"
    assert mock.calls[1].json == {"b": 2}
    assert mock.pending == 0
    with pytest.raises(AssertionError, match="no queued response"):
        mock.request("GET", "/me")
