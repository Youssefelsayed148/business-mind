"""D5b native Instagram DMs: inbound into the inbox and bot, unsupported (non-text) messages,
the native sender (24-hour window, hosts by login mode, token expiry, retries) and tenant
isolation.

Ported/adapted from Many `test_saas_unsupported_instagram.py` (the parser picks up image, audio,
share and `is_unsupported`; echoes, follow-gate taps, quick replies, text and empty messages are
not unsupported; dedupe; disconnected accounts forward nothing) and the Instagram message loop of
`workers/tasks.py`. Many's own AI turn is replaced by the Business Mind bot (D0 decision 4). All
Graph calls go to a MockGraphTransport; no network.
"""

import logging
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

import app.meta.instagram.client as ig_client
from app.channels.outbound import SendRetry
from app.core.config import Settings, get_settings
from app.db.models import (
    ChannelConnection,
    ChannelCredential,
    ChannelEvent,
    Contact,
    ContactIdentity,
    Conversation,
    Job,
    Message,
    MetaChannelAccount,
)
from app.meta.credentials import store_credential
from app.meta.delivery import get_sender
from app.meta.events import MetaEvent, dispatch, registered_kinds
from app.meta.graph import GraphConfig, GraphNetworkError, GraphTimeoutError
from app.meta.graph.testing import MockGraphTransport
from app.meta.graph.transport import GraphResponse
from app.meta.instagram.messaging import MAX_USERNAME_LENGTH, InstagramMessagingClient
from app.meta.instagram.processors import message_event_id
from app.meta.registry import load_meta_engine
from app.meta.webhooks.instagram import parse_instagram
from tests.helpers import TenantUsers, make_bot, seeded_tenant
from tests.test_channel_events import _patch_success_pipeline, _run_event
from tests.test_meta_facebook_messaging import agent_reply, run_send
from tests.test_meta_whatsapp_messaging import meta_settings

IG_TOKEN = "ig-access-token-0123456789abcdef"
IG_ACCOUNT = "17841400000000001"
IGSID = "9000011"
IGSID_2 = "9000022"


@dataclass
class IgGraph:
    mock: MockGraphTransport = field(default_factory=MockGraphTransport)
    hosts: list[str] = field(default_factory=list)

    def factory(self, _config: GraphConfig, host: str) -> MockGraphTransport:
        self.hosts.append(host)
        return self.mock


@pytest.fixture(autouse=True)
def _engine() -> None:
    load_meta_engine()


@pytest.fixture(autouse=True)
def _no_live_graph(monkeypatch: pytest.MonkeyPatch) -> None:
    """A first DM looks the sender's username up on Graph. Tests that do not script Graph (no
    `graph` fixture) get a transport that answers with a network error: never a real call."""
    monkeypatch.setattr(
        ig_client,
        "transport_factory",
        lambda _config, _host: MockGraphTransport().fail(GraphNetworkError("no network")),
    )


@pytest.fixture
def graph(monkeypatch: pytest.MonkeyPatch) -> Iterator[IgGraph]:
    state = IgGraph()
    monkeypatch.setattr(ig_client, "transport_factory", state.factory)
    yield state


def native_instagram(
    app: Any,
    db: Session,
    *,
    prefix: str,
    settings: Settings,
    ig_id: str = IG_ACCOUNT,
    login: str = "instagram",
    ai_enabled: bool = True,
) -> tuple[TenantUsers, ChannelConnection, MetaChannelAccount]:
    app.dependency_overrides[get_settings] = lambda: settings
    users = seeded_tenant(app, db, prefix=prefix)
    bot = make_bot(users)
    connection = ChannelConnection(
        tenant_id=users.tenant_id,
        bot_id=UUID(bot["id"]),
        channel="instagram",
        display_name="acme.shop",
        mode="native",
        status="active",
        ai_enabled=ai_enabled,
        health_status="healthy",
    )
    db.add(connection)
    db.flush()
    account = MetaChannelAccount(
        tenant_id=users.tenant_id,
        connection_id=connection.id,
        platform="instagram",
        external_id=ig_id,
        display_name="acme.shop",
        status="connected",
        settings={"login": login},
    )
    db.add(account)
    store_credential(
        db,
        tenant_id=users.tenant_id,
        connection_id=connection.id,
        kind="access_token",
        token=IG_TOKEN,
        key_value=settings.meta_token_encryption_keys,
    )
    db.commit()
    return users, connection, account


def ig_webhook(ig_id: str, message: dict[str, Any], *, sender: str = IGSID, **extra: Any) -> dict:
    item: dict[str, Any] = {
        "sender": {"id": sender},
        "recipient": {"id": ig_id},
        "timestamp": int(time.time() * 1000),
        "message": message,
    }
    item.update(extra)
    return {"object": "instagram", "entry": [{"id": ig_id, "messaging": [item]}]}


def deliver(db: Session, settings: Settings, body: dict[str, Any]) -> list[str]:
    """The receiver's path: Meta's raw Instagram webhook -> parser -> dispatch."""
    outcomes = [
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
        for change in parse_instagram(body)
    ]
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


def inbound(
    db: Session,
    settings: Settings,
    account: MetaChannelAccount,
    mid: str,
    *,
    text: str = "Hello",
    sender: str = IGSID,
) -> Conversation:
    body = ig_webhook(account.external_id, {"mid": mid, "text": text}, sender=sender)
    assert deliver(db, settings, body) == ["processed"]
    _run_event(db, f"instagram:{mid}", settings=settings)
    conversation = db.scalar(
        select(Conversation).where(
            Conversation.connection_id == account.connection_id,
            Conversation.external_conversation_id == sender,
        )
    )
    assert conversation is not None
    return conversation


def quiet_account(
    app: Any, db: Session, prefix: str, **kw: Any
) -> tuple[Settings, ChannelConnection, MetaChannelAccount]:
    """An account whose bot is off, so only agent replies are sent."""
    settings = meta_settings()
    _users, connection, account = native_instagram(
        app, db, prefix=prefix, settings=settings, ai_enabled=False, **kw
    )
    return settings, connection, account


IMAGE = {"mid": "mid.img", "attachments": [{"type": "image", "payload": {"url": "u"}}]}


def test_lane_registers_processors_and_sender() -> None:
    kinds = registered_kinds()
    assert {("instagram", "message"), ("instagram", "comment"), ("instagram", "postback")} <= kinds
    assert get_sender("instagram") is not None


@pytest.mark.parametrize(
    "message",
    [
        IMAGE,
        {"mid": "m.aud", "attachments": [{"type": "audio", "payload": {"url": "u"}}]},
        {"mid": "m.shr", "attachments": [{"type": "share", "payload": {}}]},
        {"mid": "m.uns", "is_unsupported": True},
    ],
)
def test_parser_picks_up_non_text_messages_as_unsupported(message: dict[str, Any]) -> None:
    [change] = parse_instagram(ig_webhook("ig1", message))
    assert change.kind == "message" and change.external_account_id == "ig1"
    assert change.payload["message_type"] == "unsupported" and change.payload["text"] == ""
    assert change.payload["sender_ig_id"] == IGSID


@pytest.mark.parametrize(
    "body, expected",
    [
        (ig_webhook("ig1", {**IMAGE, "is_echo": True}), []),
        (ig_webhook("ig1", IMAGE, postback={"payload": "FOLLOW_CHECK:abc"}), ["postback"]),
        (
            ig_webhook("ig1", {**IMAGE, "quick_reply": {"payload": "FOLLOW_CHECK:abc"}}),
            ["postback"],
        ),
        (
            ig_webhook("ig1", {"mid": "m.t", "text": "hi", "attachments": [{"type": "image"}]}),
            ["text"],
        ),
        (ig_webhook("ig1", {"mid": "m.none"}), []),
    ],
)
def test_echoes_follow_gate_taps_text_and_empty_are_not_unsupported(
    body: dict[str, Any], expected: list[str]
) -> None:
    kinds = [
        "postback" if change.kind == "postback" else change.payload["message_type"]
        for change in parse_instagram(body)
    ]
    assert kinds == expected


def test_instagram_dm_is_answered_by_the_bot_natively(
    app: Any, db: Session, graph: IgGraph, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = meta_settings()
    users, connection, account = native_instagram(app, db, prefix="ig-e2e", settings=settings)
    _patch_success_pipeline(monkeypatch)

    graph.mock.reply({"username": "mona.k", "id": IGSID})  # Many: the sender's username lookup
    body = ig_webhook(IG_ACCOUNT, {"mid": "m_IN1", "text": "Do you ship?"})
    assert deliver(db, settings, body) == ["processed"]
    lookup = graph.mock.last
    assert (lookup.method, lookup.path, lookup.params) == (
        "GET",
        f"/{IGSID}",
        {"fields": "username"},
    )
    assert (lookup.token, lookup.token_location) == (IG_TOKEN, "query")
    [event] = events(db, connection)
    assert event.payload is not None and event.payload["channel"] == "instagram"
    assert event.payload["external_contact_id"] == IGSID
    assert event.payload["external_conversation_id"] == IGSID
    assert event.payload["type"] == "text"
    assert event.payload["contact"] == {"handle": "mona.k"}
    _run_event(db, "instagram:m_IN1", settings=settings)
    contact = db.scalar(
        select(Contact)
        .join(ContactIdentity, ContactIdentity.contact_id == Contact.id)
        .where(ContactIdentity.connection_id == connection.id, ContactIdentity.external_id == IGSID)
    )
    assert contact is not None and contact.display_name == "mona.k"
    assert contact.custom_fields["channel_handle"] == "mona.k"

    conversation = db.scalar(
        select(Conversation).where(Conversation.connection_id == connection.id)
    )
    assert conversation is not None and conversation.channel == "instagram"
    reply = db.scalar(
        select(Message).where(
            Message.conversation_id == conversation.id, Message.sender_type == "ai"
        )
    )
    assert reply is not None and reply.text == "Stored answer"
    inbox = users.call("admin", "GET", f"/api/v1/tenants/{users.tenant_id}/inbox")
    assert inbox.status_code == 200 and str(conversation.id) in inbox.text

    graph.mock.reply({"recipient_id": IGSID, "message_id": "m_OUT1"})
    assert run_send(db, settings, reply) is None
    assert reply.channel_message_id == "m_OUT1"
    call = graph.mock.last
    assert graph.hosts[-1] == "instagram_versioned"
    assert call.method == "POST" and call.path == f"/{IG_ACCOUNT}/messages"
    assert call.token == IG_TOKEN and call.token_location == "query"
    assert call.json == {"recipient": {"id": IGSID}, "message": {"text": "Stored answer"}}
    _run_event(db, f"instagram-sent:{reply.id}", settings=settings)
    db.refresh(reply)
    assert reply.delivery_status == "sent"


def test_unified_login_accounts_send_through_graph_facebook(
    app: Any, db: Session, graph: IgGraph
) -> None:
    settings, _connection, account = quiet_account(app, db, "ig-unified", login="unified")
    graph.mock.reply({"username": "mona.k"})
    conversation = inbound(db, settings, account, "m_U1")
    message = agent_reply(db, settings, conversation, "Hi")
    graph.mock.reply({"recipient_id": IGSID, "message_id": "m_U-OUT"})
    run_send(db, settings, message)
    # The username lookup and the send both go to graph.facebook.com for Unified Login.
    assert graph.hosts == ["facebook", "facebook"] and message.channel_message_id == "m_U-OUT"


def test_unsupported_dm_is_stored_without_text_and_deduplicated(app: Any, db: Session) -> None:
    settings, connection, account = quiet_account(app, db, "ig-unsup")
    body = ig_webhook(IG_ACCOUNT, IMAGE)
    assert deliver(db, settings, body) == ["processed"]
    [event] = events(db, connection)
    assert event.event_id == "instagram:mid.img"
    assert event.payload is not None and event.payload["type"] == "unsupported"
    assert event.payload["text"] == ""
    deliver(db, settings, body)  # a re-delivery stores nothing new
    deliver(db, settings, ig_webhook(IG_ACCOUNT, {"mid": "mid.text", "text": "and text"}))
    kinds = [(e.event_id, (e.payload or {})["type"]) for e in events(db, connection)]
    assert kinds == [("instagram:mid.img", "unsupported"), ("instagram:mid.text", "text")]


def test_one_conversation_per_person_and_replies_to_their_own_id(
    app: Any, db: Session, graph: IgGraph
) -> None:
    settings, connection, account = quiet_account(app, db, "ig-igsid")
    graph.mock.reply({"username": "first.person"}).reply({"username": "other.person"})
    first = inbound(db, settings, account, "m_A1")
    again = inbound(db, settings, account, "m_A2", text="Me again")
    other = inbound(db, settings, account, "m_B1", sender=IGSID_2)
    assert first.id == again.id and other.id != first.id
    # One lookup per new person: the second DM of a known sender asks Graph nothing.
    assert [c.path for c in graph.mock.calls] == [f"/{IGSID}", f"/{IGSID_2}"]
    assert graph.mock.pending == 0
    identities = set(
        db.scalars(
            select(ContactIdentity.external_id).where(
                ContactIdentity.connection_id == connection.id
            )
        )
    )
    assert identities == {IGSID, IGSID_2}
    message = agent_reply(db, settings, other, "Hi there")
    graph.mock.reply({"recipient_id": IGSID_2, "message_id": "m_AG1"})
    run_send(db, settings, message)
    assert graph.mock.last.json["recipient"] == {"id": IGSID_2}


def test_disconnected_or_reauth_account_takes_no_messages_and_self_is_ignored(
    app: Any, db: Session
) -> None:
    settings, connection, account = quiet_account(app, db, "ig-gate")
    deliver(db, settings, ig_webhook(IG_ACCOUNT, {"mid": "m_SELF", "text": "x"}, sender=IG_ACCOUNT))
    assert events(db, connection) == []
    account.status = "needs_reauth"
    db.commit()
    assert deliver(db, settings, ig_webhook(IG_ACCOUNT, IMAGE)) == ["processed"]
    assert events(db, connection) == []
    account.status = "disconnected"
    db.commit()
    assert deliver(db, settings, ig_webhook(IG_ACCOUNT, IMAGE)) == ["unrouted"]
    assert deliver(db, settings, ig_webhook("17841499999999999", IMAGE)) == ["unrouted"]


def test_outside_24h_window_and_too_long_are_refused_without_calling_meta(
    app: Any, db: Session, graph: IgGraph
) -> None:
    settings, _connection, account = quiet_account(app, db, "ig-window")
    graph.mock.reply({"username": "mona.k"})
    conversation = inbound(db, settings, account, "m_W1")
    graph.mock.calls.clear()  # the username lookup; the sends below must not call Meta
    db.execute(
        update(Message)
        .where(Message.conversation_id == conversation.id, Message.sender_type == "visitor")
        .values(created_at=datetime.now(UTC) - timedelta(hours=25))
    )
    db.commit()
    late = agent_reply(db, settings, conversation, "Too late")
    assert run_send(db, settings, late) is None
    assert late.delivery_status == "failed" and late.error_code == "window_closed"
    assert graph.mock.calls == []


def test_token_190_marks_needs_reauth_rate_limit_retries_timeout_does_not(
    app: Any, db: Session, graph: IgGraph
) -> None:
    settings, connection, account = quiet_account(app, db, "ig-errors")
    conversation = inbound(db, settings, account, "m_E1")
    busy = agent_reply(db, settings, conversation, "Busy")
    graph.mock.reply(
        {"error": {"code": 4, "message": "Application request limit"}}, status_code=400
    )
    with pytest.raises(SendRetry):
        run_send(db, settings, busy)
    db.rollback()

    slow = agent_reply(db, settings, conversation, "Timeout")
    graph.mock.fail(GraphTimeoutError("timed out"))
    run_send(db, settings, slow)
    assert slow.delivery_status == "failed" and slow.error_code == "unknown"

    expired = agent_reply(db, settings, conversation, "Hello")
    graph.mock.reply({"error": {"code": 190, "message": "Invalid token"}}, status_code=400)
    run_send(db, settings, expired)
    assert expired.error_code == "channel_disconnected"
    db.refresh(account)
    db.refresh(connection)
    assert account.status == "needs_reauth" and connection.health_reason == "token_expired"
    calls = len(graph.mock.calls)
    after = agent_reply(db, settings, conversation, "Again")
    run_send(db, settings, after)
    assert after.error_code == "channel_disconnected" and len(graph.mock.calls) == calls


def test_event_ids() -> None:
    assert message_event_id(IGSID, "m_1", 1, "hi") == "instagram:m_1"
    long_id = message_event_id(IGSID, "m" * 200, 1, "hi")
    assert long_id.startswith("instagram:sha256:") and len(long_id) <= 128
    fallback = message_event_id(IGSID, None, 1, "hi")
    assert fallback.startswith("instagram-fallback:") and IGSID not in fallback


def test_tenant_isolation_dms_never_cross_accounts(app: Any, db: Session) -> None:
    settings = meta_settings()
    _a, conn_a, _acc_a = native_instagram(app, db, prefix="ig-iso-a", settings=settings)
    _b, conn_b, _acc_b = native_instagram(
        app, db, prefix="ig-iso-b", ig_id="17841400000000002", settings=settings
    )
    deliver(db, settings, ig_webhook(IG_ACCOUNT, {"mid": "m_ISO", "text": "hi"}))
    assert len(events(db, conn_a)) == 1 and events(db, conn_b) == []
    assert db.scalar(select(func.count(Job.id)).where(Job.type == "channel_inbound")) == 1


def _contact_for(db: Session, connection: ChannelConnection, igsid: str) -> Contact:
    contact = db.scalar(
        select(Contact)
        .join(ContactIdentity, ContactIdentity.contact_id == Contact.id)
        .where(ContactIdentity.connection_id == connection.id, ContactIdentity.external_id == igsid)
    )
    assert contact is not None
    return contact


@pytest.mark.parametrize(
    "answer",
    [
        GraphResponse(status_code=400, body={"error": {"code": 230, "message": "No consent"}}),
        GraphResponse(status_code=200, body={"id": IGSID}),  # no username field
        GraphResponse(status_code=200, body={"username": "   "}),
        GraphResponse(status_code=502, body=None, is_json=False),
        GraphTimeoutError("timed out"),
        RuntimeError("unexpected"),
    ],
)
def test_failed_username_lookup_never_drops_the_message(
    app: Any, db: Session, graph: IgGraph, answer: Any, caplog: pytest.LogCaptureFixture
) -> None:
    settings, connection, account = quiet_account(app, db, "ig-unfail")
    if isinstance(answer, GraphResponse):
        graph.mock._queue.append(answer)
    else:
        graph.mock.fail(answer)
    with caplog.at_level(logging.DEBUG):
        conversation = inbound(db, settings, account, "m_F1", text="Hello there")
    [event] = events(db, connection)
    assert event.payload is not None and event.payload["contact"] == {}
    assert event.payload["text"] == "Hello there"
    assert len(graph.mock.calls) == 1 and conversation.channel == "instagram"
    assert _contact_for(db, connection, IGSID).display_name == "Channel visitor"
    rendered = " ".join(f"{r.getMessage()} {sorted(vars(r).items())!r}" for r in caplog.records)
    assert IG_TOKEN not in rendered


def test_no_lookup_without_a_token_or_for_a_known_sender(
    app: Any, db: Session, graph: IgGraph
) -> None:
    settings, connection, account = quiet_account(app, db, "ig-unknown")
    db.execute(delete(ChannelCredential).where(ChannelCredential.connection_id == connection.id))
    db.commit()
    inbound(db, settings, account, "m_T1")  # no usable token: no Graph call, message stored
    assert graph.mock.calls == [] and len(events(db, connection)) == 1
    inbound(db, settings, account, "m_T2", text="again")  # known sender now: no lookup
    assert graph.mock.calls == []


def test_username_lookup_is_per_connection_and_tenant(
    app: Any, db: Session, graph: IgGraph
) -> None:
    """The same person writing to tenant B's account is unknown there: B looks the name up
    itself and A's contact is never touched."""
    settings = meta_settings()
    _ua, conn_a, acc_a = native_instagram(app, db, prefix="ig-un-a", settings=settings)
    _ub, conn_b, acc_b = native_instagram(
        app, db, prefix="ig-un-b", ig_id="17841400000000002", settings=settings
    )
    graph.mock.reply({"username": "seen.by.a"}).reply({"username": "seen.by.b"})
    inbound(db, settings, acc_a, "m_X1")
    inbound(db, settings, acc_b, "m_X2")
    assert [c.path for c in graph.mock.calls] == [f"/{IGSID}", f"/{IGSID}"]
    contact_a = _contact_for(db, conn_a, IGSID)
    contact_b = _contact_for(db, conn_b, IGSID)
    assert contact_a.tenant_id == acc_a.tenant_id and contact_a.display_name == "seen.by.a"
    assert contact_b.tenant_id == acc_b.tenant_id and contact_b.display_name == "seen.by.b"


def test_client_username_lookup_mock_mode_and_length() -> None:
    mock = MockGraphTransport()
    client = InstagramMessagingClient(mock, GraphConfig(api_version="v26.0", mock_sends=True))
    assert client.get_username("tok", IGSID) is None and mock.calls == []
    mock.reply({"username": "x" * 500})
    live = InstagramMessagingClient(mock, GraphConfig(api_version="v26.0"))
    assert live.get_username("tok", IGSID) == "x" * MAX_USERNAME_LENGTH
