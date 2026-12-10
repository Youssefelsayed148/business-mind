"""Parsers and the object split (ported from Many `test_whatsapp_webhook_parser.py`,
`test_facebook_webhook_parser.py` and `test_webhook_object_dispatch.py`)."""

from typing import Any

import pytest

from app.meta.webhooks.common import parse_time
from app.meta.webhooks.facebook import parse_facebook
from app.meta.webhooks.instagram import parse_instagram
from app.meta.webhooks.split import split_delivery
from app.meta.webhooks.whatsapp import parse_whatsapp


@pytest.fixture
def wa_messages() -> dict[str, Any]:
    referral = {
        "source_url": "https://example.test/ad",
        "source_id": "ad-7",
        "source_type": "ad",
        "headline": "Offer",
        "body": "Body",
        "media_type": "image",
        "image_url": "https://example.test/a.jpg",
        "ctwa_clid": "not-stored",
    }
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "waba-1",
                "time": 1700000100,
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "metadata": {
                                "phone_number_id": "phone-1",
                                "display_phone_number": "+1",
                            },
                            "contacts": [{"wa_id": "16315551234", "profile": {"name": "Ada"}}],
                            "messages": [
                                {
                                    "from": "16315551234",
                                    "id": "wamid.text",
                                    "timestamp": "1700000000",
                                    "type": "text",
                                    "text": {"body": "Hello"},
                                    "referral": referral,
                                },
                                {
                                    "from": "16315551234",
                                    "id": "wamid.button",
                                    "type": "button",
                                    "button": {"payload": "YES", "text": "Yes"},
                                },
                                {
                                    "from": "16315551234",
                                    "id": "wamid.interactive",
                                    "type": "interactive",
                                    "interactive": {
                                        "type": "button_reply",
                                        "button_reply": {"id": "BUY", "title": "Buy"},
                                    },
                                },
                                {
                                    "from": "16315551234",
                                    "id": "wamid.list",
                                    "type": "interactive",
                                    "interactive": {
                                        "type": "list_reply",
                                        "list_reply": {"title": "Plan A"},
                                    },
                                },
                                {
                                    "from": "16315551234",
                                    "id": "wamid.image",
                                    "type": "image",
                                    "image": {"id": "media-1"},
                                },
                                {
                                    "from": "16315551234",
                                    "id": "wamid.empty",
                                    "type": "text",
                                    "text": {"body": ""},
                                },
                            ],
                        },
                    }
                ],
            }
        ],
    }


def test_whatsapp_messages_text_buttons_interactive_referral_and_unsupported(
    wa_messages: dict[str, Any],
) -> None:
    events = parse_whatsapp(wa_messages)
    assert [(e.payload["message_type"], e.payload["text"]) for e in events] == [
        ("text", "Hello"),
        ("button", "YES"),
        ("interactive_button_reply", "BUY"),
        ("interactive_list_reply", "Plan A"),
        ("image", ""),
        ("unsupported", ""),
    ]
    first = events[0]
    assert (first.platform, first.kind, first.external_account_id) == (
        "whatsapp",
        "message",
        "phone-1",
    )
    assert first.event_key == "whatsapp_message:wamid.text"
    assert first.payload["sender_profile_name"] == "Ada"
    assert first.payload["referral"] == {
        "source_url": "https://example.test/ad",
        "source_id": "ad-7",
        "source_type": "ad",
        "headline": "Offer",
        "body": "Body",
        "media_type": "image",
        "image_url": "https://example.test/a.jpg",
    }
    assert first.occurred_at is not None and first.occurred_at.year == 2023


def test_whatsapp_message_without_id_gets_deterministic_fallback_key() -> None:
    payload = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "metadata": {"phone_number_id": "p"},
                            "messages": [
                                {
                                    "from": "1",
                                    "type": "text",
                                    "text": {"body": "hi"},
                                    "timestamp": "5",
                                }
                            ],
                        },
                    }
                ]
            }
        ],
    }
    one, two = parse_whatsapp(payload)[0], parse_whatsapp(payload)[0]
    assert one.event_key == two.event_key
    assert one.event_key.startswith("whatsapp_message_fallback:")
    assert "hi" not in one.event_key


def test_whatsapp_statuses_and_keys() -> None:
    payload = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "waba-1",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "metadata": {"phone_number_id": "phone-1"},
                            "statuses": [
                                {
                                    "id": "wamid.1",
                                    "status": "read",
                                    "timestamp": "300",
                                    "recipient_id": "1631",
                                    "conversation": {"id": "c", "origin": {"type": "marketing"}},
                                    "pricing": {"category": "marketing"},
                                },
                                {"id": "wamid.1", "status": "delivered", "timestamp": "200"},
                                {
                                    "id": "wamid.2",
                                    "status": "failed",
                                    "timestamp": "400",
                                    "errors": [{"code": 131048}],
                                },
                                {"id": "wamid.3", "status": "sent", "timestamp": "100"},
                                {"id": "wamid.4", "status": "deleted", "timestamp": "500"},
                                {"id": "wamid.5", "status": "unknown", "timestamp": "600"},
                            ],
                        },
                    }
                ],
            }
        ],
    }
    events = parse_whatsapp(payload)
    assert [e.payload["status"] for e in events] == [
        "read",
        "delivered",
        "failed",
        "sent",
        "deleted",
    ]
    assert {e.kind for e in events} == {"status"}
    assert events[0].payload["conversation"]["origin"]["type"] == "marketing"
    assert events[2].payload["errors"][0]["code"] == 131048
    assert events[0].event_key == "whatsapp_status:wamid.1:read:300"


def test_whatsapp_template_quality_and_raw_only_families() -> None:
    payload = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "waba-1",
                "time": 1700000200,
                "changes": [
                    {
                        "field": "message_template_status_update",
                        "value": {
                            "event": "APPROVED",
                            "message_template_id": "tpl-1",
                            "message_template_name": "welcome",
                            "message_template_language": "en_US",
                        },
                    },
                    {
                        "field": "phone_number_quality_update",
                        "value": {
                            "display_phone_number": "+1 (631) 555-1234",
                            "event": "FLAGGED",
                            "current_limit": "TIER_1K",
                        },
                    },
                    {
                        "field": "message_template_quality_update",
                        "value": {"message_template_id": "tpl-1", "event": "FLAGGED"},
                    },
                    {"field": "account_update", "value": {"event": "DISABLED"}},
                    {"field": "unknown_field", "value": {"x": 1}},
                ],
            }
        ],
    }
    events = parse_whatsapp(payload)
    assert [e.kind for e in events] == [
        "template_status",
        "phone_quality",
        "template_quality",
        "account_update",
    ]
    assert {e.external_account_id for e in events} == {"waba-1"}
    assert events[0].event_key == "whatsapp_template_status:tpl-1:APPROVED:1700000200"
    assert events[1].event_key.endswith(":FLAGGED:TIER_1K:1700000200")
    # The phone number is hashed in the key.
    assert "555" not in events[1].event_key


@pytest.mark.parametrize(
    "payload",
    [{}, None, {"entry": [{}]}, {"entry": [{"changes": [{"field": "messages", "value": {}}]}]}],
)
def test_parsers_tolerate_missing_keys(payload: Any) -> None:
    assert parse_whatsapp(payload) == []
    assert parse_facebook(payload) == []
    assert parse_instagram(payload) == []


FB_COMMENT = {
    "object": "page",
    "entry": [
        {
            "id": "page_123",
            "changes": [
                {
                    "field": "feed",
                    "value": {
                        "item": "comment",
                        "verb": "add",
                        "post_id": "page_123_post_456",
                        "comment_id": "comment_789",
                        "from": {"id": "user_111", "name": "Jane Doe"},
                        "message": "I want the promo",
                        "created_time": "2026-09-06T00:00:00+0000",
                    },
                }
            ],
        }
    ],
}


def test_facebook_comment() -> None:
    (event,) = parse_facebook(FB_COMMENT)
    assert (event.platform, event.kind, event.external_account_id) == (
        "facebook",
        "comment",
        "page_123",
    )
    assert event.event_key == "fb_comment:comment_789"
    assert event.payload["commenter_id"] == "user_111"
    assert event.payload["commenter_name"] == "Jane Doe"
    assert event.payload["comment_text"] == "I want the promo"
    assert event.occurred_at is not None and event.occurred_at.year == 2026


@pytest.mark.parametrize("verb", ["edited", "remove"])
def test_facebook_edited_and_removed_comments_are_ignored(verb: str) -> None:
    payload = {
        "object": "page",
        "entry": [
            {
                "id": "p",
                "changes": [
                    {
                        "field": "feed",
                        "value": {
                            "item": "comment",
                            "verb": verb,
                            "post_id": "p_1",
                            "comment_id": "c",
                        },
                    }
                ],
            }
        ],
    }
    assert parse_facebook(payload) == []


def test_facebook_non_comment_feed_item_is_ignored() -> None:
    payload = {
        "object": "page",
        "entry": [
            {
                "id": "p",
                "changes": [{"field": "feed", "value": {"item": "status", "post_id": "p1"}}],
            }
        ],
    }
    assert parse_facebook(payload) == []


def _messaging(*items: dict[str, Any], obj: str = "page") -> dict[str, Any]:
    return {"object": obj, "entry": [{"id": "acct_1", "messaging": list(items)}]}


def test_facebook_messages_postbacks_unsupported_and_echoes() -> None:
    payload = _messaging(
        {
            "sender": {"id": "u1"},
            "timestamp": 1700000000000,
            "message": {"mid": "m.1", "text": "hello"},
        },
        {"sender": {"id": "acct_1"}, "message": {"mid": "m.echo", "text": "ours", "is_echo": True}},
        {"sender": {"id": "u1"}, "postback": {"payload": "GET_STARTED", "mid": "m.pb"}},
        {
            "sender": {"id": "u1"},
            "message": {"mid": "m.qr", "text": "Yes", "quick_reply": {"payload": "YES"}},
        },
        {"sender": {"id": "u1"}, "message": {"mid": "m.img", "attachments": [{"type": "image"}]}},
        {"sender": {"id": "u1"}, "read": {"watermark": 1}},
        {"sender": {"id": "u1"}, "message": {"mid": "m.unsent"}},
    )
    events = parse_facebook(payload)
    assert [(e.kind, e.payload["message_type"], e.event_key) for e in events] == [
        ("message", "text", "facebook_message:u1:m.1"),
        ("postback", "text", "facebook_postback:u1:m.pb"),
        ("postback", "text", "facebook_postback:u1:m.qr"),
        ("message", "unsupported", "facebook_message:u1:m.img"),
    ]
    assert events[0].payload["text"] == "hello"
    assert events[1].payload["postback_payload"] == "GET_STARTED"
    assert events[0].occurred_at is not None and events[0].occurred_at.year == 2023


def test_instagram_comments_and_messaging() -> None:
    comment = {
        "object": "instagram",
        "entry": [
            {
                "id": "ig_1",
                "changes": [
                    {
                        "field": "comments",
                        "value": {
                            "id": "c1",
                            "media": {"id": "media_1"},
                            "from": {"id": "u2", "username": "neo"},
                            "text": "price?",
                        },
                    }
                ],
            }
        ],
    }
    (event,) = parse_instagram(comment)
    assert (event.kind, event.external_account_id, event.event_key) == (
        "comment",
        "ig_1",
        "ig_comment:c1",
    )
    assert event.payload["media_id"] == "media_1"
    assert event.payload["username"] == "neo"
    messages = parse_instagram(
        _messaging(
            {"sender": {"id": "u2"}, "message": {"mid": "m.1", "text": "hi"}}, obj="instagram"
        )
    )
    assert [(e.kind, e.event_key) for e in messages] == [("message", "ig_message:u2:m.1")]


@pytest.mark.parametrize(
    ("payload", "platform"),
    [
        ({"entry": []}, None),
        (None, None),
        ({"object": "something_else", "entry": []}, None),
        ({"object": "page", "entry": []}, "facebook"),
        ({"object": "instagram", "entry": []}, "instagram"),
        ({"object": "whatsapp_business_account", "entry": []}, "whatsapp"),
    ],
)
def test_split_by_object(payload: Any, platform: str | None) -> None:
    assert split_delivery(payload) == (platform, [])


def test_split_routes_each_object_to_its_parser_only() -> None:
    platform, events = split_delivery(FB_COMMENT)
    assert platform == "facebook" and [e.platform for e in events] == ["facebook"]
    # A Page-shaped body announced as WhatsApp yields no Facebook events.
    assert split_delivery({**FB_COMMENT, "object": "whatsapp_business_account"}) == ("whatsapp", [])


def test_parse_time_formats() -> None:
    assert parse_time("1700000000") == parse_time(1700000000000)
    assert parse_time("2026-09-06T00:00:00+0000") is not None
    assert parse_time("not a time") is None
    assert parse_time(True) is None
    assert parse_time(None) is None
