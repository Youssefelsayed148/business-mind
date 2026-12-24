"""WhatsApp Cloud API sends, management calls and WA ids (DB-free, mock transport).

Ported from Many ``test_whatsapp_cloud_client.py``, ``test_whatsapp_management_client.py``
and ``test_whatsapp_ids.py``.
"""

import logging
from collections.abc import Iterator

import pytest

from app.meta.graph.config import GraphConfig
from app.meta.graph.errors import GraphNetworkError, GraphTimeoutError, GraphTransportError
from app.meta.graph.results import GraphSendResult
from app.meta.graph.testing import MockGraphTransport
from app.meta.graph.whatsapp_client import WhatsappCloudClient
from app.meta.graph.whatsapp_ids import mask_wa_id, normalize_wa_id
from app.meta.graph.whatsapp_management_client import (
    WhatsappManagementClient,
    WhatsappPhoneNumberHealth,
)

PHONE = "16315551234"


@pytest.fixture(autouse=True)
def clean_tables() -> Iterator[None]:
    """Override the DB-backed autouse fixture: these tests are DB-free."""
    yield


def _cloud(mock: MockGraphTransport, *, mock_sends: bool = False) -> WhatsappCloudClient:
    return WhatsappCloudClient(mock, GraphConfig(api_version="v99.0", mock_sends=mock_sends))


def _send_template(
    client: WhatsappCloudClient, token: str = "secret-test-token"
) -> GraphSendResult:
    return client.send_template_message(
        token, "phone-number-id", PHONE, "welcome_customer", "en_US", []
    )


# --- whatsapp_ids --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("16315551234", "16315551234"),
        ("+1 (631) 555-1234", "16315551234"),
        ("123", None),
        ("", None),
        ("1" * 21, None),
        (None, None),
    ],
)
def test_normalize_wa_id(raw: object, expected: str | None) -> None:
    assert normalize_wa_id(raw) == expected


def test_mask_wa_id_never_returns_full_number() -> None:
    assert mask_wa_id("+1 (631) 555-1234") == "***1234"
    assert mask_wa_id("bad") == "<invalid>"


# --- Cloud API sends ----------------------------------------------------------------------


def test_send_template_message_uses_confirmed_shape() -> None:
    mock = MockGraphTransport().reply(
        {
            "messaging_product": "whatsapp",
            "contacts": [{"input": PHONE, "wa_id": PHONE}],
            "messages": [{"id": "wamid.template-1"}],
        }
    )
    components = [{"type": "body", "parameters": [{"type": "text", "text": "Ada"}]}]
    result = _cloud(mock).send_template_message(
        access_token="test-access-token",
        phone_number_id="phone-number-id",
        to=PHONE,
        template_name="welcome_customer",
        language="en_US",
        components=components,
    )

    assert result.success is True
    assert result.provider_message_id == "wamid.template-1"
    call = mock.last
    assert (call.method, call.path) == ("POST", "/phone-number-id/messages")
    assert (call.token, call.token_location) == ("test-access-token", "header")
    assert call.json == {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": PHONE,
        "type": "template",
        "template": {
            "name": "welcome_customer",
            "language": {"code": "en_US"},
            "components": components,
        },
    }


def test_send_template_message_keeps_numeric_meta_error_without_sensitive_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    mock = MockGraphTransport().reply(
        {
            "error": {
                "message": "Template parameter mismatch for secret-test-token",
                "code": 132000,
                "error_subcode": 2494073,
                "error_data": {"details": "private fixture details"},
            }
        },
        status_code=400,
    )
    with caplog.at_level(logging.DEBUG):
        result = _send_template(_cloud(mock))

    assert result.success is False
    assert result.meta_error_code == 132000
    assert result.meta_error_subcode == 2494073
    assert result.error_code == "unclassified"
    assert result.retryable is True
    assert result.error_message is not None
    assert "secret-test-token" not in result.error_message
    assert any(getattr(r, "recipient_wa_id", None) == "***1234" for r in caplog.records)
    rendered = " ".join(f"{r.getMessage()} {sorted(vars(r).items())!r}" for r in caplog.records)
    assert "secret-test-token" not in rendered
    assert PHONE not in rendered
    assert "private fixture details" not in rendered
    assert "Template parameter mismatch" not in rendered


def test_send_template_message_mock_mode_is_hermetic() -> None:
    mock = MockGraphTransport()
    result = _cloud(mock, mock_sends=True).send_template_message(
        "unused-token", "phone-number-id", PHONE, "welcome_customer", "en_US", []
    )
    assert mock.calls == []
    assert result.success is True
    assert result.provider_message_id == "mock_wa_template_message"
    assert result.meta_error_code is None
    assert PHONE not in str(result.raw_response)


@pytest.mark.parametrize(
    ("error", "code"),
    [(GraphTransportError("x"), "http_error"), (GraphNetworkError("x"), "network_error")],
)
def test_send_template_message_transport_errors(error: Exception, code: str) -> None:
    result = _cloud(MockGraphTransport().fail(error)).send_template_message(
        "t", "phone-number-id", PHONE, "welcome_customer", "en_US", []
    )
    assert result.success is False
    assert result.error_code == code
    assert result.retryable is False


def test_send_template_message_timeout_is_not_retryable_because_outcome_is_unknown() -> None:
    result = _cloud(MockGraphTransport().fail(GraphTimeoutError("t"))).send_template_message(
        "t", "phone-number-id", PHONE, "welcome_customer", "en_US", []
    )
    assert result.success is False
    assert result.error_code == "timeout"
    assert result.retryable is False
    assert result.error_message is not None and "outcome unknown" in result.error_message


def test_send_text_message_shape_and_message_id() -> None:
    mock = MockGraphTransport().reply({"messages": [{"id": "wamid.text-1"}]})
    result = _cloud(mock).send_text_message("tok", "pnid", PHONE, "Hello")
    assert result.success is True
    assert result.provider_message_id == "wamid.text-1"
    assert mock.last.path == "/pnid/messages"
    assert mock.last.json == {
        "messaging_product": "whatsapp",
        "to": PHONE,
        "type": "text",
        "text": {"body": "Hello"},
    }


def test_send_text_message_classifies_errors_and_bad_bodies() -> None:
    mock = (
        MockGraphTransport()
        .reply({"error": {"message": "Invalid OAuth access token.", "code": 190}}, status_code=401)
        .reply_not_json(status_code=502)
        .reply(["not", "an", "object"])
        .fail(GraphTimeoutError("t"))
    )
    client = _cloud(mock)
    token_error = client.send_text_message("tok", "pnid", PHONE, "Hi")
    assert (token_error.error_code, token_error.retryable) == ("token_error", False)
    assert token_error.meta_error_code == 190
    invalid = client.send_text_message("tok", "pnid", PHONE, "Hi")
    assert invalid.error_code == "invalid_json"
    assert invalid.raw_response == {"status_code": 502}
    shape = client.send_text_message("tok", "pnid", PHONE, "Hi")
    assert shape.error_code == "invalid_response"
    timeout = client.send_text_message("tok", "pnid", PHONE, "Hi")
    assert (timeout.error_code, timeout.error_message) == ("timeout", "Request timed out")


def test_send_text_message_mock_mode() -> None:
    mock = MockGraphTransport()
    result = _cloud(mock, mock_sends=True).send_text_message("tok", "pnid", PHONE, "Hi")
    assert mock.calls == []
    assert result.provider_message_id == f"mock_wa_{PHONE}"


# --- Management ---------------------------------------------------------------------------


def test_create_template_uses_confirmed_request_and_response_shape() -> None:
    body = {"id": "template-id", "status": "PENDING", "category": "UTILITY"}
    mock = MockGraphTransport().reply(body)
    components = [{"type": "BODY", "text": "Your order is ready"}]
    result = WhatsappManagementClient(mock).create_template(
        "test-access-token", "waba-id", "order_ready", "en_US", "UTILITY", components
    )
    call = mock.last
    assert (call.method, call.path) == ("POST", "/waba-id/message_templates")
    assert (call.token, call.token_location) == ("test-access-token", "header")
    assert call.json == {
        "name": "order_ready",
        "language": "en_US",
        "category": "UTILITY",
        "components": components,
    }
    assert result.success is True
    assert result.data == body


def test_list_templates_follows_cursor_pages_and_requests_only_confirmed_fields() -> None:
    mock = (
        MockGraphTransport()
        .reply(
            {
                "data": [{"id": "one", "name": "first"}],
                "paging": {"cursors": {"after": "cursor-1"}, "next": "https://graph.test/next"},
            }
        )
        .reply({"data": [{"id": "two", "name": "second"}]})
    )
    result = WhatsappManagementClient(mock).list_templates("test-access-token", "waba-id", limit=25)
    assert result.success is True
    assert [row["id"] for row in result.data] == ["one", "two"]
    assert len(mock.calls) == 2
    assert mock.calls[0].params == {
        "fields": "name,language,status,category,components,id",
        "limit": 25,
    }
    assert mock.calls[1].params["after"] == "cursor-1"


def test_list_templates_stops_on_a_repeated_cursor() -> None:
    page = {"data": [{"id": "x"}], "paging": {"cursors": {"after": "same"}, "next": "n"}}
    mock = MockGraphTransport().reply(page).reply(page)
    result = WhatsappManagementClient(mock).list_templates("t", "waba-id")
    assert len(mock.calls) == 2
    assert [row["id"] for row in result.data] == ["x", "x"]


def test_delete_template_by_name() -> None:
    mock = MockGraphTransport().reply({"success": True})
    result = WhatsappManagementClient(mock).delete_template_by_name(
        "test-access-token", "waba-id", "order_ready"
    )
    assert result.success is True
    assert result.data == {"success": True}
    assert (mock.last.method, mock.last.params) == ("DELETE", {"name": "order_ready"})


def test_phone_health_requests_confirmed_fields_and_tolerates_optional_extras() -> None:
    mock = MockGraphTransport().reply(
        {
            "data": [
                {
                    "id": "phone-id",
                    "verified_name": "Example Shop",
                    "display_phone_number": "+1 631-555-1234",
                    "quality_rating": "GREEN",
                    "messaging_limit_tier": "TIER_1K",
                    "status": "CONNECTED",
                },
                {"id": "phone-id-2", "quality_rating": "NA"},
                "junk",
            ]
        }
    )
    result = WhatsappManagementClient(mock).get_phone_number_health("tok", "waba-id")
    assert result.success is True
    assert mock.last.path == "/waba-id/phone_numbers"
    assert mock.last.params == {"fields": "id,verified_name,display_phone_number,quality_rating"}
    assert result.data == [
        WhatsappPhoneNumberHealth(
            id="phone-id",
            verified_name="Example Shop",
            display_phone_number="+1 631-555-1234",
            quality_rating="GREEN",
            messaging_limit_tier="TIER_1K",
            status="CONNECTED",
        ),
        WhatsappPhoneNumberHealth(
            id="phone-id-2", verified_name=None, display_phone_number=None, quality_rating="NA"
        ),
    ]


def test_management_error_parsing_is_tolerant_numeric_and_redacted() -> None:
    mock = MockGraphTransport().reply(
        {
            "error": {
                "message": "Bad request tok-123456",
                "code": "100",
                "error_subcode": 2388003,
                "extra": True,
            }
        },
        status_code=400,
    )
    result = WhatsappManagementClient(mock).delete_template_by_name("tok-123456", "waba-id", "n")
    assert result.success is False
    assert result.error_message == "Bad request [REDACTED]"
    assert result.meta_error_code == 100
    assert result.meta_error_subcode == 2388003


def test_management_transport_and_json_failures() -> None:
    mock = (
        MockGraphTransport()
        .fail(GraphTimeoutError("t"))
        .fail(GraphNetworkError("n"))
        .reply_not_json(status_code=500)
    )
    client = WhatsappManagementClient(mock)
    assert client.list_qr_codes("t", "pn").error_message == "Request timed out"
    assert client.list_qr_codes("t", "pn").error_message == "Network error"
    assert client.list_qr_codes("t", "pn").error_message == "Invalid JSON response (HTTP 500)"


def test_qr_code_endpoints_match_many() -> None:
    mock = MockGraphTransport()
    for _ in range(5):
        mock.reply({"data": []})
    client = WhatsappManagementClient(mock)
    client.create_qr_code("t", "pn", "Hi there")
    client.update_qr_code("t", "pn", "CODE1", "New text")
    client.list_qr_codes("t", "pn")
    client.get_qr_code("t", "pn", "CODE1", image_format="PNG")
    client.delete_qr_code("t", "pn", "CODE1")
    summary = [(c.method, c.path, c.params, c.json) for c in mock.calls]
    assert summary == [
        (
            "POST",
            "/pn/message_qrdls",
            {},
            {"prefilled_message": "Hi there", "generate_qr_image": "SVG"},
        ),
        ("POST", "/pn/message_qrdls", {}, {"code": "CODE1", "prefilled_message": "New text"}),
        ("GET", "/pn/message_qrdls", {}, None),
        (
            "GET",
            "/pn/message_qrdls/CODE1",
            {"fields": "code,prefilled_message,deep_link_url,qr_image_url.format(PNG)"},
            None,
        ),
        ("DELETE", "/pn/message_qrdls/CODE1", {}, None),
    ]
    assert all(c.token_location == "header" for c in mock.calls)


def test_send_options_message_uses_buttons_or_a_list() -> None:
    mock = MockGraphTransport().reply({"messages": [{"id": "w1"}]})
    _cloud(mock).send_options_message("tok", "pnid", PHONE, "Sure?", [("a", "Yes"), ("b", "No")])
    sent = mock.last.json
    assert sent is not None and sent["interactive"]["type"] == "button"
    assert sent["interactive"]["action"]["buttons"][0] == {
        "type": "reply",
        "reply": {"id": "a", "title": "Yes"},
    }
    long_label = "Classic Burger Box with extra cheese and fries"
    mock = MockGraphTransport().reply({"messages": [{"id": "w2"}]})
    many = [(str(n), long_label if n == 0 else f"Item {n}") for n in range(4)]
    _cloud(mock).send_options_message("tok", "pnid", PHONE, "أي واحد؟", many)
    sent = mock.last.json
    assert sent is not None and sent["interactive"]["type"] == "list"
    action = sent["interactive"]["action"]
    assert action["button"] == "اختر" and len(action["sections"][0]["rows"]) == 4
    assert action["sections"][0]["title"] == "اختر"  # required by the Cloud API
    first = action["sections"][0]["rows"][0]
    assert len(first["title"]) <= 24 and first["description"] == long_label
    assert "description" not in action["sections"][0]["rows"][1]
