"""Facebook Page messaging client (DB-free, mock transport)."""

import logging
from collections.abc import Iterator

import pytest

from app.meta.graph.config import GraphConfig
from app.meta.graph.errors import GraphNetworkError, GraphTimeoutError
from app.meta.graph.facebook_client import FacebookPageClient
from app.meta.graph.testing import MockGraphTransport


@pytest.fixture(autouse=True)
def clean_tables() -> Iterator[None]:
    """Override the DB-backed autouse fixture: these tests are DB-free."""
    yield


def _client(mock: MockGraphTransport, *, mock_sends: bool = False) -> FacebookPageClient:
    return FacebookPageClient(mock, GraphConfig(api_version="v26.0", mock_sends=mock_sends))


def test_private_reply_targets_comment_with_query_token() -> None:
    mock = MockGraphTransport().reply({"recipient_id": "psid-1", "message_id": "m_1"})
    result = _client(mock).send_private_reply("page-token", "777", "c_1", "Thanks!")
    assert result.success is True
    assert result.provider_message_id == "m_1"
    assert result.raw_response["recipient_id"] == "psid-1"
    call = mock.last
    assert (call.method, call.path) == ("POST", "/777/messages")
    assert (call.token, call.token_location) == ("page-token", "query")
    assert call.json == {"recipient": {"comment_id": "c_1"}, "message": {"text": "Thanks!"}}


def test_direct_message_targets_psid_and_prefers_id() -> None:
    mock = MockGraphTransport().reply({"id": "mid.1", "message_id": "other"})
    result = _client(mock).send_direct_message("page-token", "777", "psid-9", "Hello")
    assert result.provider_message_id == "mid.1"
    assert mock.last.json == {"recipient": {"id": "psid-9"}, "message": {"text": "Hello"}}


def test_expired_private_reply_is_permanent_and_logs_no_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    mock = MockGraphTransport().reply(
        {"error": {"message": "secret body text", "code": 10, "error_subcode": 2018278}},
        status_code=400,
    )
    with caplog.at_level(logging.DEBUG):
        result = _client(mock).send_private_reply("page-token", "777", "c_1", "private text")
    assert result.success is False
    assert result.error_code == "permission_error"  # code 10 wins first, as in Many
    assert result.retryable is False
    assert result.meta_error_subcode == 2018278
    rendered = " ".join(f"{r.getMessage()} {sorted(vars(r).items())!r}" for r in caplog.records)
    for leaked in ("page-token", "private text", "secret body text", "c_1"):
        assert leaked not in rendered


def test_rate_limit_and_server_errors_are_retryable() -> None:
    mock = (
        MockGraphTransport()
        .reply({"error": {"message": "Too many"}}, status_code=429)
        .reply({"error": {"message": "Oops"}}, status_code=500)
    )
    client = _client(mock)
    assert client.send_direct_message("t", "1", "p", "x").retryable is True
    assert client.send_direct_message("t", "1", "p", "x").retryable is True


def test_transport_failures_are_not_retryable() -> None:
    mock = MockGraphTransport().fail(GraphTimeoutError("t")).fail(GraphNetworkError("n"))
    client = _client(mock)
    timeout = client.send_private_reply("t", "1", "c", "x")
    network = client.send_private_reply("t", "1", "c", "x")
    assert (timeout.error_code, timeout.error_message, timeout.retryable) == (
        "timeout",
        "Request timed out",
        False,
    )
    assert (network.error_code, network.retryable) == ("network_error", False)


def test_mock_mode_returns_realistic_ids_without_http() -> None:
    mock = MockGraphTransport()
    client = _client(mock, mock_sends=True)
    reply = client.send_private_reply("t", "1", "c_5", "x")
    direct = client.send_direct_message("t", "1", "psid-5", "x")
    assert mock.calls == []
    assert reply.raw_response == {
        "recipient_id": "mock_psid_c_5",
        "message_id": "mock_fb_message_c_5",
    }
    assert direct.provider_message_id == "mock_fb_dm_psid-5"


def test_comment_reply_posts_under_the_comment_with_query_token() -> None:
    mock = MockGraphTransport().reply({"id": "556677889900_111_999"})
    result = _client(mock).reply_to_comment("page-token", "556677889900_111", "Sent you a DM!")
    assert (result.success, result.provider_message_id) == (True, "556677889900_111_999")
    call = mock.last
    assert (call.method, call.path) == ("POST", "/556677889900_111/comments")
    assert (call.token, call.token_location) == ("page-token", "query")
    assert call.json == {"message": "Sent you a DM!"}


def test_comment_reply_errors_and_mock_mode() -> None:
    mock = (
        MockGraphTransport()
        .reply({"error": {"message": "No permission", "code": 200}}, status_code=403)
        .fail(GraphTimeoutError("t"))
    )
    client = _client(mock)
    denied = client.reply_to_comment("t", "c_1", "x")
    assert (denied.success, denied.meta_error_code) == (False, 200)
    timeout = client.reply_to_comment("t", "c_1", "x")
    assert (timeout.error_code, timeout.retryable) == ("timeout", False)
    mocked = MockGraphTransport()
    result = _client(mocked, mock_sends=True).reply_to_comment("t", "c_7", "x")
    assert mocked.calls == [] and result.provider_message_id == "mock_fb_comment_reply_c_7"
