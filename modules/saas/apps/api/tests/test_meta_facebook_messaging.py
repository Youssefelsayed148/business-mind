"""D3a native Messenger: inbound into the inbox, PSID identity, the bot's answer and agent
replies sent natively, the 24-hour window, token expiry and error mapping.

Ported/adapted from Many `test_facebook_message_dispatch.py`, `test_facebook_psid_identity.py`,
`test_facebook_send_recipient.py`, `test_facebook_ai_conversation_turn.py` and the Messenger
parts of `test_facebook_webhook_parser.py` not already covered by the webhooks lane. Many's
own AI turn is replaced by the Business Mind bot (D0 decision 4). All Meta calls go to a
MockGraphTransport; no network.
"""

import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

import app.meta.facebook.client as fb_client
from app.channels.outbound import SendRetry, enqueue_message, run_channel_send
from app.chat.conversations import append_message
from app.core.config import Settings, get_settings
from app.db.models import (
    ChannelConnection,
    ChannelEvent,
    ContactIdentity,
    Conversation,
    Job,
    Message,
    MetaChannelAccount,
)
from app.meta.credentials import store_credential
from app.meta.delivery import get_sender
from app.meta.events import MetaEvent, dispatch, registered_kinds
from app.meta.facebook.errors import map_meta_error
from app.meta.facebook.processors import event_time, message_event_id
from app.meta.graph import GraphTimeoutError
from app.meta.graph.testing import MockGraphTransport
from app.meta.registry import load_meta_engine
from app.meta.webhooks.facebook import parse_facebook
from tests.helpers import TenantUsers, make_bot, seeded_tenant
from tests.test_channel_events import _patch_success_pipeline, _run_event
from tests.test_meta_whatsapp_messaging import meta_settings

PAGE_TOKEN = "fb-page-token-0123456789abcdef"
PAGE = "556677889900"
PSID = "24681357902468"
PSID_2 = "13579246801357"


@pytest.fixture
def graph(monkeypatch: pytest.MonkeyPatch) -> Iterator[MockGraphTransport]:
    mock = MockGraphTransport()
    monkeypatch.setattr(fb_client, "transport_factory", lambda _config: mock)
    yield mock


def native_page(
    app: Any, db: Session, *, prefix: str, page_id: str = PAGE, settings: Settings
) -> tuple[TenantUsers, ChannelConnection, MetaChannelAccount]:
    app.dependency_overrides[get_settings] = lambda: settings
    users = seeded_tenant(app, db, prefix=prefix)
    bot = make_bot(users)
    connection = ChannelConnection(
        tenant_id=users.tenant_id,
        bot_id=UUID(bot["id"]),
        channel="messenger",
        display_name="Acme Page",
        mode="native",
        status="active",
        ai_enabled=True,
        health_status="healthy",
    )
    db.add(connection)
    db.flush()
    account = MetaChannelAccount(
        tenant_id=users.tenant_id,
        connection_id=connection.id,
        platform="facebook",
        external_id=page_id,
        display_name="Acme Page",
        status="connected",
        settings={},
    )
    db.add(account)
    store_credential(
        db,
        tenant_id=users.tenant_id,
        connection_id=connection.id,
        kind="page_token",
        token=PAGE_TOKEN,
        key_value=settings.meta_token_encryption_keys,
    )
    db.commit()
    return users, connection, account


def fb_message(mid: str, *, text: str = "Hello", sender: str = PSID) -> dict[str, Any]:
    return {
        "sender_id": sender,
        "text": text,
        "message_type": "text",
        "postback_payload": None,
        "mid": mid,
        "timestamp": int(time.time() * 1000),
    }


def deliver(
    db: Session, settings: Settings, page_id: str, payload: dict[str, Any], kind: str = "message"
) -> str:
    outcome = dispatch(
        db,
        settings,
        MetaEvent(
            platform="facebook",
            kind=kind,
            external_account_id=page_id,
            event_key=str(payload),
            payload=payload,
        ),
    )
    db.commit()
    return outcome


def deliver_webhook(db: Session, settings: Settings, body: dict[str, Any]) -> list[str]:
    """The receiver's path: Meta's raw Page webhook -> parser -> dispatch."""
    outcomes = []
    for change in parse_facebook(body):
        outcomes.append(
            dispatch(
                db,
                settings,
                MetaEvent(
                    platform=change.platform,
                    kind=change.kind,
                    external_account_id=change.external_account_id,
                    event_key=change.event_key,
                    occurred_at=change.occurred_at,
                    payload=change.payload,
                ),
            )
        )
    db.commit()
    return outcomes


def events(db: Session, connection: ChannelConnection) -> list[ChannelEvent]:
    return list(
        db.scalars(
            select(ChannelEvent)
            .where(ChannelEvent.connection_id == connection.id)
            .order_by(ChannelEvent.received_at)
        )
    )


def run_send(db: Session, settings: Settings, message: Message) -> str | None:
    job = db.scalar(
        select(Job).where(
            Job.type == "channel_send", Job.payload["message_id"].astext == str(message.id)
        )
    )
    assert job is not None
    job.attempts += 1
    job.status = "running"
    result = run_channel_send(db, job, settings)
    db.commit()
    db.refresh(message)
    return result


def agent_reply(db: Session, settings: Settings, conversation: Conversation, text: str) -> Message:
    conversation.mode = "human"
    message = append_message(db, conversation, sender_type="agent", text=text)
    enqueue_message(db, conversation, message, settings)
    db.commit()
    return message


def inbound(
    db: Session, settings: Settings, account: MetaChannelAccount, mid: str, **kw: Any
) -> Conversation:
    assert deliver(db, settings, account.external_id, fb_message(mid, **kw)) == "processed"
    _run_event(db, f"messenger:{mid}", settings=settings)
    sender = kw.get("sender", PSID)
    conversation = db.scalar(
        select(Conversation).where(
            Conversation.connection_id == account.connection_id,
            Conversation.external_conversation_id == sender,
        )
    )
    assert conversation is not None
    return conversation


def quiet_page(
    app: Any, db: Session, prefix: str
) -> tuple[Settings, ChannelConnection, MetaChannelAccount]:
    """A Page whose bot is off, so only agent replies are sent."""
    settings = meta_settings()
    _users, connection, account = native_page(app, db, prefix=prefix, settings=settings)
    connection.ai_enabled = False
    db.commit()
    return settings, connection, account


def test_lane_registers_processor_and_sender() -> None:
    load_meta_engine()
    assert ("facebook", "message") in registered_kinds()
    assert ("facebook", "postback") not in registered_kinds()
    assert get_sender("messenger") is not None


def test_messenger_message_is_answered_by_the_bot_natively(
    app: Any, db: Session, graph: MockGraphTransport, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = meta_settings()
    users, connection, account = native_page(app, db, prefix="fb-e2e", settings=settings)
    _patch_success_pipeline(monkeypatch)

    body = {
        "object": "page",
        "entry": [
            {
                "id": PAGE,
                "time": 1,
                "messaging": [
                    {
                        "sender": {"id": PSID},
                        "recipient": {"id": PAGE},
                        "timestamp": int(time.time() * 1000),
                        "message": {"mid": "m_IN1", "text": "Do you deliver?"},
                    }
                ],
            }
        ],
    }
    assert deliver_webhook(db, settings, body) == ["processed"]
    [event] = events(db, connection)
    assert event.event_type == "message.received" and event.payload is not None
    assert event.payload["channel"] == "messenger"
    assert event.payload["external_contact_id"] == PSID
    assert event.payload["external_conversation_id"] == PSID
    _run_event(db, "messenger:m_IN1", settings=settings)

    conversation = db.scalar(
        select(Conversation).where(Conversation.connection_id == connection.id)
    )
    assert conversation is not None and conversation.channel == "messenger"
    visitor = db.scalar(select(Message).where(Message.sender_type == "visitor"))
    reply = db.scalar(select(Message).where(Message.sender_type == "ai"))
    assert visitor is not None and visitor.text == "Do you deliver?"
    assert reply is not None and reply.text == "Stored answer"
    inbox = users.call("admin", "GET", f"/api/v1/tenants/{users.tenant_id}/inbox")
    assert inbox.status_code == 200 and str(conversation.id) in inbox.text

    graph.reply({"recipient_id": PSID, "message_id": "m_OUT1"})
    assert run_send(db, settings, reply) is None
    assert reply.channel_message_id == "m_OUT1" and reply.accepted_at is not None
    call = graph.last
    assert call.method == "POST" and call.path == f"/{PAGE}/messages"
    assert call.token == PAGE_TOKEN and call.token_location == "query"
    assert call.json == {"recipient": {"id": PSID}, "message": {"text": "Stored answer"}}

    # Messenger sends no delivery webhooks we parse: `sent` comes through the pipeline.
    _run_event(db, f"messenger-sent:{reply.id}", settings=settings)
    db.refresh(reply)
    assert reply.delivery_status == "sent"


def test_psid_is_the_identity_one_conversation_per_person(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings, connection, account = quiet_page(app, db, "fb-psid")
    first = inbound(db, settings, account, "m_A1")
    again = inbound(db, settings, account, "m_A2", text="Me again")
    other = inbound(db, settings, account, "m_B1", sender=PSID_2)
    assert first.id == again.id and other.id != first.id
    identities = set(
        db.scalars(
            select(ContactIdentity.external_id).where(
                ContactIdentity.connection_id == connection.id
            )
        )
    )
    assert identities == {PSID, PSID_2}
    assert first.contact_id != other.contact_id

    # An agent reply goes to that conversation's own PSID, never another person's.
    message = agent_reply(db, settings, other, "Hi there")
    graph.reply({"recipient_id": PSID_2, "message_id": "m_AG1"})
    run_send(db, settings, message)
    assert graph.last.json["recipient"] == {"id": PSID_2}
    assert message.channel_message_id == "m_AG1"


def test_unsupported_echo_postback_duplicates_and_unknown_page(app: Any, db: Session) -> None:
    settings, connection, account = quiet_page(app, db, "fb-kinds")
    now = int(time.time() * 1000)
    body = {
        "object": "page",
        "entry": [
            {
                "id": PAGE,
                "messaging": [
                    {
                        "sender": {"id": PSID},
                        "timestamp": now,
                        "message": {"mid": "m_IMG", "attachments": [{"type": "image"}]},
                    },
                    {
                        "sender": {"id": PAGE},
                        "timestamp": now,
                        "message": {"mid": "m_ECHO", "text": "ours", "is_echo": True},
                    },
                    {
                        "sender": {"id": PSID},
                        "timestamp": now,
                        "postback": {"mid": "m_PB", "payload": "GET_STARTED"},
                    },
                ],
            }
        ],
    }
    assert deliver_webhook(db, settings, body) == ["processed", "ignored"]
    [stored] = events(db, connection)
    assert stored.payload is not None and stored.payload["type"] == "unsupported"
    assert stored.payload["text"] == ""
    # Same delivery again: stored once.
    deliver_webhook(db, settings, body)
    assert len(events(db, connection)) == 1
    assert deliver(db, settings, "999000", fb_message("m_X")) == "unrouted"
    # The Page's own id as sender is never a customer.
    deliver(db, settings, PAGE, fb_message("m_SELF", sender=PAGE))
    assert len(events(db, connection)) == 1


def test_disconnected_or_reauth_page_takes_no_messages(app: Any, db: Session) -> None:
    settings, connection, account = quiet_page(app, db, "fb-gate")
    account.status = "needs_reauth"
    db.commit()
    assert deliver(db, settings, PAGE, fb_message("m_G1")) == "processed"
    assert events(db, connection) == []
    account.status = "disconnected"
    db.commit()
    assert deliver(db, settings, PAGE, fb_message("m_G2")) == "unrouted"


def test_outside_24h_window_is_refused_without_calling_meta(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings, _connection, account = quiet_page(app, db, "fb-window")
    conversation = inbound(db, settings, account, "m_W1")
    db.execute(
        update(Message)
        .where(Message.conversation_id == conversation.id, Message.sender_type == "visitor")
        .values(created_at=datetime.now(UTC) - timedelta(hours=25))
    )
    db.commit()
    message = agent_reply(db, settings, conversation, "Too late")
    assert run_send(db, settings, message) is None
    assert message.delivery_status == "failed" and message.error_code == "window_closed"
    assert graph.calls == []

    # The customer writes again: the window is open again.
    inbound(db, settings, account, "m_W2", text="Still there?")
    answer = agent_reply(db, settings, conversation, "Yes")
    graph.reply({"recipient_id": PSID, "message_id": "m_W-OK"})
    run_send(db, settings, answer)
    assert answer.channel_message_id == "m_W-OK"


def test_token_190_marks_the_page_needs_reauth(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings, connection, account = quiet_page(app, db, "fb-190")
    conversation = inbound(db, settings, account, "m_T1")
    message = agent_reply(db, settings, conversation, "Hello")
    graph.reply(
        {"error": {"code": 190, "message": "Error validating access token"}}, status_code=400
    )
    run_send(db, settings, message)
    assert message.delivery_status == "failed" and message.error_code == "channel_disconnected"
    db.refresh(account)
    db.refresh(connection)
    assert account.status == "needs_reauth"
    assert connection.health_status == "degraded" and connection.health_reason == "token_expired"
    # Further sends stop before Meta.
    second = agent_reply(db, settings, conversation, "Again")
    calls = len(graph.calls)
    run_send(db, settings, second)
    assert second.error_code == "channel_disconnected" and len(graph.calls) == calls


def test_rate_limit_is_retried_but_timeout_is_not(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings, _connection, account = quiet_page(app, db, "fb-retry")
    conversation = inbound(db, settings, account, "m_R1")
    message = agent_reply(db, settings, conversation, "Busy")
    graph.reply({"error": {"code": 4, "message": "Application request limit"}}, status_code=400)
    with pytest.raises(SendRetry):
        run_send(db, settings, message)
    db.rollback()

    other = agent_reply(db, settings, conversation, "Timeout")
    graph.fail(GraphTimeoutError("timed out"))
    assert run_send(db, settings, other) is None
    assert other.delivery_status == "failed" and other.error_code == "unknown"


@pytest.mark.parametrize(
    "code, subcode, expected",
    [
        (10, 2534022, "window_closed"),
        (10, 2018278, "window_closed"),
        (100, 2018001, "recipient_unreachable"),
        (613, None, "rate_limited"),
        (102, None, "channel_disconnected"),
        (1, None, "unknown"),
        ("x", None, "unknown"),
    ],
)
def test_send_api_error_mapping(code: object, subcode: object, expected: str) -> None:
    assert map_meta_error(code, subcode) == expected


def test_window_error_from_meta_maps_to_window_closed(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings, _connection, account = quiet_page(app, db, "fb-meta-window")
    conversation = inbound(db, settings, account, "m_MW")
    message = agent_reply(db, settings, conversation, "Hello")
    graph.reply(
        {"error": {"code": 10, "error_subcode": 2534022, "message": "outside window"}},
        status_code=400,
    )
    run_send(db, settings, message)
    assert message.error_code == "window_closed"


def test_helpers_event_time_and_ids() -> None:
    assert event_time(1_700_000_000_000).year == 2023
    assert event_time(1_700_000_000).year == 2023
    assert event_time("bad").tzinfo is not None
    assert message_event_id(PSID, "m_1", 1, "hi") == "messenger:m_1"
    long_id = message_event_id(PSID, "m" * 200, 1, "hi")
    assert long_id.startswith("messenger:sha256:") and len(long_id) <= 128
    fallback = message_event_id(PSID, None, 1, "hi")
    assert fallback.startswith("messenger-fallback:") and PSID not in fallback


def test_tenant_isolation_events_never_cross_pages(app: Any, db: Session) -> None:
    settings = meta_settings()
    _a, conn_a, _acc_a = native_page(app, db, prefix="fb-iso-a", settings=settings)
    _b, conn_b, _acc_b = native_page(
        app, db, prefix="fb-iso-b", page_id="112233445566", settings=settings
    )
    deliver(db, settings, PAGE, fb_message("m_ISO"))
    assert len(events(db, conn_a)) == 1 and events(db, conn_b) == []
    assert db.scalar(select(func.count(Job.id)).where(Job.type == "channel_inbound")) == 1
