"""WhatsApp Embedded Signup and Facebook Login server calls (DB-free, no network).

Ports the client-level parts of Many ``test_facebook_token_verification.py``,
``test_meta_graph_version.py`` (OAuth calls) and ``test_connect_whatsapp_test_number.py``
(the WABA grant read).
"""

from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from app.meta.graph.config import GraphConfig
from app.meta.graph.errors import GraphError, GraphOAuthError, GraphTimeoutError
from app.meta.graph.facebook_oauth import FacebookOAuthClient
from app.meta.graph.testing import MockGraphTransport
from app.meta.graph.transport import HttpxGraphTransport
from app.meta.graph.whatsapp_oauth import WhatsappOAuthClient

APP_ID = "fb_app_123"
APP_SECRET = "fb_secret"


@pytest.fixture(autouse=True)
def clean_tables() -> Iterator[None]:
    """Override the DB-backed autouse fixture: these tests are DB-free."""
    yield


def _config(version: str = "v26.0") -> GraphConfig:
    return GraphConfig(api_version=version, app_id=APP_ID, app_secret=SecretStr(APP_SECRET))


def _fb(mock: MockGraphTransport) -> FacebookOAuthClient:
    return FacebookOAuthClient(mock, _config())


def _wa(mock: MockGraphTransport) -> WhatsappOAuthClient:
    return WhatsappOAuthClient(mock, _config())


def test_oauth_clients_require_app_credentials() -> None:
    with pytest.raises(ValueError):
        FacebookOAuthClient(MockGraphTransport(), GraphConfig(api_version="v26.0"))
    with pytest.raises(ValueError):
        WhatsappOAuthClient(MockGraphTransport(), GraphConfig(api_version="v26.0", app_id="x"))


# --- Facebook: debug_token verification ------------------------------------------------


def test_verify_accepts_valid_token_for_our_app() -> None:
    mock = MockGraphTransport().reply({"data": {"is_valid": True, "app_id": APP_ID}})
    assert _fb(mock).verify_user_access_token("user_token") == {"is_valid": True, "app_id": APP_ID}
    call = mock.last
    assert (call.method, call.path) == ("GET", "/debug_token")
    assert call.params == {"input_token": "user_token"}
    assert (call.token, call.token_location) == (f"{APP_ID}|{APP_SECRET}", "query")


@pytest.mark.parametrize(
    "body",
    [
        {"data": {"is_valid": False, "app_id": APP_ID}},
        {"data": {"is_valid": True, "app_id": "some_other_app"}},
        {},
    ],
)
def test_verify_rejects_invalid_foreign_or_missing_data(body: dict[str, Any]) -> None:
    with pytest.raises(GraphOAuthError, match="not issued to this app"):
        _fb(MockGraphTransport().reply(body)).verify_user_access_token("user_token")


def test_verify_accepts_numeric_app_id() -> None:
    config = GraphConfig(api_version="v26.0", app_id="123", app_secret=SecretStr("s"))
    mock = MockGraphTransport().reply({"data": {"is_valid": True, "app_id": 123}})
    assert FacebookOAuthClient(mock, config).verify_user_access_token("u")["app_id"] == 123


@pytest.mark.parametrize(
    ("status", "body", "match"),
    [
        (400, {"error": {"message": "Invalid OAuth access token.", "code": 190}}, "Invalid OAuth"),
        (200, {"error": {"message": "boom"}}, "boom"),
        (400, {"error": "not-an-object"}, "Facebook token verification failed"),
    ],
)
def test_verify_raises_on_error_bodies(status: int, body: dict[str, Any], match: str) -> None:
    mock = MockGraphTransport().reply(body, status_code=status)
    with pytest.raises(GraphOAuthError, match=match) as info:
        _fb(mock).verify_user_access_token("user_token")
    assert info.value.status_code == status


def test_verify_raises_on_non_json_response() -> None:
    mock = MockGraphTransport().reply_not_json(status_code=502)
    with pytest.raises(GraphOAuthError, match="Invalid JSON response from Meta") as info:
        _fb(mock).verify_user_access_token("user_token")
    assert info.value.status_code == 502


def test_error_messages_never_echo_tokens_or_secret() -> None:
    mock = MockGraphTransport().reply(
        {"error": {"message": f"bad user_token and {APP_SECRET}", "code": 190}}, status_code=400
    )
    with pytest.raises(GraphOAuthError) as info:
        _fb(mock).verify_user_access_token("user_token")
    assert "user_token" not in str(info.value)
    assert APP_SECRET not in str(info.value)
    assert info.value.is_auth_expired is True


# --- Facebook: token exchange, pages, subscription ----------------------------------------


def test_facebook_long_lived_exchange_params() -> None:
    mock = MockGraphTransport().reply({"access_token": "long", "expires_in": 5184000})
    assert _fb(mock).exchange_for_long_lived_token("short")["access_token"] == "long"
    assert mock.last.path == "/oauth/access_token"
    assert mock.last.token is None
    assert mock.last.params == {
        "grant_type": "fb_exchange_token",
        "client_id": APP_ID,
        "client_secret": APP_SECRET,
        "fb_exchange_token": "short",
    }


def test_facebook_long_lived_exchange_requires_access_token() -> None:
    with pytest.raises(GraphOAuthError, match="No access_token"):
        _fb(MockGraphTransport().reply({"token_type": "bearer"})).exchange_for_long_lived_token(
            "short"
        )


def test_list_granted_pages() -> None:
    pages = [{"id": "777", "name": "P", "access_token": "pt"}]
    mock = MockGraphTransport().reply({"data": [*pages, "junk"]})
    assert _fb(mock).list_granted_pages("user") == pages
    assert mock.last.path == "/me/accounts"
    assert mock.last.params == {"fields": "id,name,access_token"}
    assert (mock.last.token, mock.last.token_location) == ("user", "query")


def test_subscribe_app_to_page() -> None:
    mock = MockGraphTransport().reply({"success": True})
    _fb(mock).subscribe_app_to_page("page-token", "777")
    assert (mock.last.method, mock.last.path) == ("POST", "/777/subscribed_apps")
    assert mock.last.params == {"subscribed_fields": "feed,messages,messaging_postbacks"}
    assert (mock.last.token, mock.last.token_location) == ("page-token", "query")


def test_subscribe_app_to_page_failure_uses_fallback_message() -> None:
    mock = MockGraphTransport().reply({"error": {}}, status_code=403)
    with pytest.raises(GraphOAuthError, match="Failed to subscribe app to Facebook Page"):
        _fb(mock).subscribe_app_to_page("page-token", "777")


# --- WhatsApp Embedded Signup -------------------------------------------------------------


def test_exchange_code_for_token() -> None:
    mock = MockGraphTransport().reply({"access_token": "customer-token"})
    assert _wa(mock).exchange_code_for_token("the-code") == {"access_token": "customer-token"}
    assert mock.last.path == "/oauth/access_token"
    assert mock.last.params == {
        "client_id": APP_ID,
        "client_secret": APP_SECRET,
        "code": "the-code",
    }


def test_exchange_code_for_token_errors() -> None:
    mock = (
        MockGraphTransport()
        .reply({"error": {"message": "Code expired"}}, status_code=400)
        .reply({"token_type": "bearer"})
        .reply_not_json(status_code=500)
    )
    client = _wa(mock)
    with pytest.raises(GraphOAuthError, match="Code expired"):
        client.exchange_code_for_token("c")
    with pytest.raises(GraphOAuthError, match="No access_token in WhatsApp token response"):
        client.exchange_code_for_token("c")
    with pytest.raises(GraphOAuthError, match="Invalid JSON response from Meta"):
        client.exchange_code_for_token("c")


def test_whatsapp_long_lived_exchange() -> None:
    mock = MockGraphTransport().reply({"access_token": "long"})
    _wa(mock).exchange_for_long_lived_token("short")
    assert mock.last.params["grant_type"] == "fb_exchange_token"
    assert mock.last.params["fb_exchange_token"] == "short"


def test_fetch_waba_grant_reads_waba_then_phone_numbers() -> None:
    mock = MockGraphTransport().reply({"id": "789"}).reply({"data": [{"id": "456"}, 7]})
    waba, phones = _wa(mock).fetch_waba_grant("secret-token", "789")
    assert waba == {"id": "789"}
    assert phones == [{"id": "456"}]
    assert [(c.path, c.params, c.token, c.token_location) for c in mock.calls] == [
        ("/789", {"fields": "id"}, "secret-token", "query"),
        ("/789/phone_numbers", {"fields": "id"}, "secret-token", "query"),
    ]


def test_fetch_waba_grant_failures() -> None:
    mock = (
        MockGraphTransport()
        .reply({"error": {"code": 100}}, status_code=400)
        .reply({"id": "789"})
        .reply_not_json(status_code=200)
    )
    client = _wa(mock)
    with pytest.raises(GraphOAuthError, match="Provider WABA grant verification failed"):
        client.fetch_waba_grant("t", "789")
    with pytest.raises(GraphOAuthError, match="Invalid provider grant response") as info:
        client.fetch_waba_grant("t", "789")
    assert info.value.status_code is None


def test_fetch_phone_number_metadata_and_subscribe_waba() -> None:
    mock = (
        MockGraphTransport()
        .reply({"id": "456", "display_phone_number": "+1 555 000 1111"})
        .reply({"success": True})
    )
    client = _wa(mock)
    assert client.fetch_phone_number_metadata("t", "456")["id"] == "456"
    client.subscribe_app_to_waba("t", "789")
    assert [(c.method, c.path, c.params) for c in mock.calls] == [
        ("GET", "/456", {"fields": "display_phone_number,verified_name"}),
        ("POST", "/789/subscribed_apps", {}),
    ]
    assert all(c.token_location == "query" for c in mock.calls)


def test_transport_errors_propagate_as_graph_errors() -> None:
    mock = MockGraphTransport().fail(GraphTimeoutError("Request timed out"))
    with pytest.raises(GraphError) as info:
        _wa(mock).subscribe_app_to_waba("t", "789")
    assert info.value.retryable is True


# --- Version routing through the real httpx transport (Many test_meta_graph_version) ------

Call = Callable[[FacebookOAuthClient, WhatsappOAuthClient], object]
CASES: list[tuple[str, Call, str]] = [
    ("fb.verify", lambda fb, wa: fb.verify_user_access_token("synthetic"), "/debug_token"),
    (
        "fb.long_lived",
        lambda fb, wa: fb.exchange_for_long_lived_token("synthetic"),
        "/oauth/access_token",
    ),
    ("fb.pages", lambda fb, wa: fb.list_granted_pages("synthetic"), "/me/accounts"),
    (
        "fb.subscribe",
        lambda fb, wa: fb.subscribe_app_to_page("synthetic", "123"),
        "/123/subscribed_apps",
    ),
    ("wa.code", lambda fb, wa: wa.exchange_code_for_token("synthetic"), "/oauth/access_token"),
    (
        "wa.long_lived",
        lambda fb, wa: wa.exchange_for_long_lived_token("synthetic"),
        "/oauth/access_token",
    ),
    ("wa.metadata", lambda fb, wa: wa.fetch_phone_number_metadata("synthetic", "123"), "/123"),
    (
        "wa.subscribe",
        lambda fb, wa: wa.subscribe_app_to_waba("synthetic", "123"),
        "/123/subscribed_apps",
    ),
]


@pytest.mark.parametrize("version", ["v26.0", "v99.0"])
@pytest.mark.parametrize(("name", "call", "path"), CASES, ids=[c[0] for c in CASES])
def test_oauth_requests_use_configured_version(
    version: str, name: str, call: Call, path: str
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/debug_token"):
            return httpx.Response(200, json={"data": {"is_valid": True, "app_id": APP_ID}})
        if request.url.path.endswith("/me/accounts"):
            return httpx.Response(200, json={"data": []})
        return httpx.Response(200, json={"access_token": "synthetic-token", "success": True})

    config = _config(version)
    with HttpxGraphTransport(config, http_transport=httpx.MockTransport(handler)) as transport:
        call(FacebookOAuthClient(transport, config), WhatsappOAuthClient(transport, config))

    assert len(seen) == 1, name
    assert seen[0].url.host == "graph.facebook.com"
    assert seen[0].url.path == f"/{version}{path}"
