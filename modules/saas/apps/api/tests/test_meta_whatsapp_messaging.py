"""D2a native WhatsApp messaging: inbound into the inbox, the bot's answer sent natively,
statuses, the 24-hour window and consent gate, error mapping, the opt-in welcome.

Ported/adapted from Many `test_whatsapp_message_dispatch.py`, `test_whatsapp_webhook_handlers.py`,
`test_whatsapp_opt_in_welcome.py` and `test_saas_whatsapp_replies.py` (as the native path).
All Meta calls go to a MockGraphTransport; no network.
"""

import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import app.meta.whatsapp.client as wa_client
from app.channels.outbound import SendRetry, enqueue_message, run_channel_send
from app.chat.conversations import append_message
from app.core.config import Settings, get_settings
from app.db.models import (
    ChannelConnection,
    ChannelCredential,
    ChannelEvent,
    Contact,
    Conversation,
    Job,
    Message,
    MetaChannelAccount,
)
from app.meta.credentials import store_credential
from app.meta.delivery import get_sender
from app.meta.events import MetaEvent, dispatch, registered_kinds
from app.meta.graph import GraphTimeoutError
from app.meta.graph.testing import MockGraphTransport
from app.meta.jobs import run_meta_job
from app.meta.registry import load_meta_engine
from app.meta.whatsapp.models import WhatsappConsent
from app.meta.whatsapp.processors import parse_message
from tests.conftest import build_test_settings
from tests.helpers import TenantUsers, make_bot, seeded_tenant
from tests.test_channel_events import _patch_success_pipeline, _run_event

TOKEN = "wa-long-lived-token-0123456789"
WA = "15550001111"
KEY = Fernet.generate_key().decode("ascii")


def meta_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "meta_native_enabled": True,
        "meta_token_encryption_keys": SecretStr(KEY),
        "meta_app_id": "app-123",
        "meta_app_secrets": SecretStr("app-secret-abcdefgh,old-secret-ijklmnop"),
        "whatsapp_embedded_signup_config_id": "cfg-456",
        "meta_graph_api_version": "v26.0",
        "meta_graph_timeout_seconds": 15.0,
        "meta_oauth_state_ttl_seconds": 600,
        "chat_stub_model": True,
    }
    values.update(overrides)
    return build_test_settings(**values)


@pytest.fixture
def graph(monkeypatch: pytest.MonkeyPatch) -> Iterator[MockGraphTransport]:
    mock = MockGraphTransport()
    monkeypatch.setattr(wa_client, "transport_factory", lambda _config: mock)
    yield mock


def native_whatsapp(
    app: Any, db: Session, *, prefix: str, phone: str = "100200300", settings: Settings
) -> tuple[TenantUsers, ChannelConnection, MetaChannelAccount]:
    app.dependency_overrides[get_settings] = lambda: settings
    users = seeded_tenant(app, db, prefix=prefix)
    bot = make_bot(users)
    connection = ChannelConnection(
        tenant_id=users.tenant_id,
        bot_id=UUID(bot["id"]),
        channel="whatsapp",
        display_name="Native WA",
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
        platform="whatsapp",
        external_id=phone,
        parent_external_id="900800",
        display_name="Native WA",
        status="connected",
        settings={},
    )
    db.add(account)
    store_credential(
        db,
        tenant_id=users.tenant_id,
        connection_id=connection.id,
        kind="access_token",
        token=TOKEN,
        key_value=settings.meta_token_encryption_keys,
    )
    db.commit()
    return users, connection, account


def wa_message(
    message_id: str, *, text: str = "Hello", sender: str = WA, **raw: Any
) -> dict[str, Any]:
    message: dict[str, Any] = {
        "from": sender,
        "id": message_id,
        "timestamp": str(int(time.time())),
        "type": "text",
        "text": {"body": text},
    }
    if raw:
        message.pop("text")
        message.update(raw)
    return {"message": message, "profile_name": "Sara"}


def deliver(
    db: Session, settings: Settings, phone: str, payload: dict[str, Any], kind: str = "message"
) -> str:
    outcome = dispatch(
        db,
        settings,
        MetaEvent(
            platform="whatsapp",
            kind=kind,
            external_account_id=phone,
            event_key=str(payload),
            payload=payload,
        ),
    )
    db.commit()
    return outcome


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


def consent_row(db: Session, connection: ChannelConnection) -> WhatsappConsent:
    row = db.scalar(select(WhatsappConsent).where(WhatsappConsent.connection_id == connection.id))
    assert row is not None
    db.refresh(row)
    return row


def test_lane_registers_processors_sender_and_job() -> None:
    load_meta_engine()
    assert {("whatsapp", "message"), ("whatsapp", "status")} <= registered_kinds()
    assert get_sender("whatsapp") is not None
    assert get_sender("whatsapp") is not get_sender("instagram")  # D5b registers its own sender


def test_inbound_message_lands_in_inbox_and_bot_reply_is_sent_natively(
    app: Any, client: Any, db: Session, graph: MockGraphTransport, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = meta_settings()
    users, connection, account = native_whatsapp(app, db, prefix="wa-e2e", settings=settings)
    _patch_success_pipeline(monkeypatch)

    assert deliver(db, settings, account.external_id, wa_message("wamid.IN1")) == "processed"
    [event] = events(db, connection)
    assert event.event_type == "message.received"
    assert event.payload is not None and event.payload["external_contact_id"] == WA
    _run_event(db, event.event_id, settings=settings)

    conversation = db.scalar(
        select(Conversation).where(Conversation.connection_id == connection.id)
    )
    assert conversation is not None and conversation.channel == "whatsapp"
    contact = db.get(Contact, conversation.contact_id)
    assert contact is not None and contact.display_name == "Sara" and contact.phone == f"+{WA}"
    visitor = db.scalar(select(Message).where(Message.sender_type == "visitor"))
    reply = db.scalar(select(Message).where(Message.sender_type == "ai"))
    assert visitor is not None and visitor.text == "Hello"
    assert reply is not None and reply.text == "Stored answer"
    assert reply.delivery_status == "pending"

    # The inbox shows it like any channel conversation.
    inbox = users.call("admin", "GET", f"/api/v1/tenants/{users.tenant_id}/inbox")
    assert inbox.status_code == 200 and str(conversation.id) in inbox.text

    graph.reply({"messaging_product": "whatsapp", "messages": [{"id": "wamid.OUT1"}]})
    assert run_send(db, settings, reply) is None
    assert reply.channel_message_id == "wamid.OUT1" and reply.accepted_at is not None
    call = graph.last
    assert call.method == "POST" and call.path == f"/{account.external_id}/messages"
    assert call.token == TOKEN
    assert call.json == {
        "messaging_product": "whatsapp",
        "to": WA,
        "type": "text",
        "text": {"body": "Stored answer"},
    }

    # Meta's status webhook advances the delivery state through the shared pipeline.
    status = {"id": "wamid.OUT1", "status": "delivered", "timestamp": str(int(time.time()))}
    assert deliver(db, settings, account.external_id, status, kind="status") == "processed"
    _run_event(db, "whatsapp-status:wamid.OUT1:delivered", settings=settings)
    db.refresh(reply)
    assert reply.delivery_status == "delivered"


def test_agent_reply_and_failed_status_mapping(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings = meta_settings()
    _users, connection, account = native_whatsapp(app, db, prefix="wa-agent", settings=settings)
    connection.ai_enabled = False
    db.commit()
    deliver(db, settings, account.external_id, wa_message("wamid.IN2"))
    _run_event(db, "whatsapp:wamid.IN2", settings=settings)
    conversation = db.scalar(select(Conversation))
    assert conversation is not None
    message = agent_reply(db, settings, conversation, "An agent here")
    graph.reply({"messages": [{"id": "wamid.AG1"}]})
    run_send(db, settings, message)
    assert message.channel_message_id == "wamid.AG1"

    failed = {
        "id": "wamid.AG1",
        "status": "failed",
        "timestamp": str(int(time.time())),
        "errors": [{"code": 131047, "title": "Re-engagement message"}],
    }
    deliver(db, settings, account.external_id, failed, kind="status")
    _run_event(db, "whatsapp-status:wamid.AG1:failed", settings=settings)
    db.refresh(message)
    assert message.delivery_status == "failed" and message.error_code == "window_closed"


def test_duplicate_delivery_is_stored_once_and_unknown_number_is_unrouted(
    app: Any, db: Session
) -> None:
    settings = meta_settings()
    _users, connection, account = native_whatsapp(app, db, prefix="wa-dup", settings=settings)
    assert deliver(db, settings, account.external_id, wa_message("wamid.D1")) == "processed"
    assert deliver(db, settings, account.external_id, wa_message("wamid.D1")) == "processed"
    assert len(events(db, connection)) == 1
    assert db.scalar(select(func.count(Job.id)).where(Job.type == "channel_inbound")) == 1
    assert deliver(db, settings, "999999999", wa_message("wamid.D2")) == "unrouted"


def test_button_interactive_and_media_text_selection(app: Any, db: Session) -> None:
    settings = meta_settings()
    _users, connection, account = native_whatsapp(app, db, prefix="wa-btn", settings=settings)
    phone = account.external_id
    deliver(
        db,
        settings,
        phone,
        wa_message("wamid.B1", type="button", button={"text": "Book now", "payload": "btn_1"}),
    )
    deliver(
        db,
        settings,
        phone,
        wa_message(
            "wamid.B2",
            type="interactive",
            interactive={"type": "list_reply", "list_reply": {"id": "row_2", "title": "Row two"}},
        ),
    )
    deliver(db, settings, phone, wa_message("wamid.B3", type="image", image={"id": "media-1"}))
    deliver(db, settings, phone, wa_message("wamid.B4", type="reaction", reaction={"emoji": "x"}))
    deliver(
        db,
        settings,
        phone,
        wa_message("wamid.B5", type="button", button={"text": "Ok", "payload": "FOLLOW_CHECK:1"}),
    )
    by_id = {e.event_id: e.payload for e in events(db, connection)}
    assert set(by_id) == {"whatsapp:wamid.B1", "whatsapp:wamid.B2", "whatsapp:wamid.B3"}
    assert by_id["whatsapp:wamid.B1"] is not None
    assert by_id["whatsapp:wamid.B1"]["text"] == "Book now"
    assert by_id["whatsapp:wamid.B2"] is not None
    assert by_id["whatsapp:wamid.B2"]["text"] == "Row two"
    assert by_id["whatsapp:wamid.B3"] is not None
    assert by_id["whatsapp:wamid.B3"]["type"] == "unsupported"
    # A reaction still opens the service window (Many records every inbound).
    assert consent_row(db, connection).last_inbound_at is not None


def test_parse_message_rejects_invalid_wa_id() -> None:
    assert parse_message({"from": "abc", "id": "x", "type": "text"}) is None
    parsed = parse_message({"from": "+1 (555) 000-1111", "id": "x", "type": "text"})
    assert parsed is not None and parsed.wa_id == WA


def test_window_closed_blocks_free_form_send_without_calling_meta(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings = meta_settings()
    _users, connection, account = native_whatsapp(app, db, prefix="wa-window", settings=settings)
    connection.ai_enabled = False
    db.commit()
    deliver(db, settings, account.external_id, wa_message("wamid.W1"))
    _run_event(db, "whatsapp:wamid.W1", settings=settings)
    row = consent_row(db, connection)
    row.last_inbound_at = datetime.now(UTC) - timedelta(hours=25)
    db.commit()
    conversation = db.scalar(select(Conversation))
    assert conversation is not None
    message = agent_reply(db, settings, conversation, "Too late")
    assert run_send(db, settings, message) is None
    assert message.delivery_status == "failed" and message.error_code == "window_closed"
    assert graph.calls == []

    # A click-to-WhatsApp referral opens the 72-hour free entry window.
    row.free_entry_expires_at = datetime.now(UTC) + timedelta(hours=10)
    db.commit()
    second = agent_reply(db, settings, conversation, "Within the free entry window")
    graph.reply({"messages": [{"id": "wamid.FE1"}]})
    run_send(db, settings, second)
    assert second.channel_message_id == "wamid.FE1"


def test_stop_is_not_forwarded_and_gates_replies_until_the_customer_writes_again(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings = meta_settings()
    _users, connection, account = native_whatsapp(app, db, prefix="wa-stop", settings=settings)
    connection.ai_enabled = False
    db.commit()
    phone = account.external_id
    deliver(db, settings, phone, wa_message("wamid.S0", text="Hi"))
    _run_event(db, "whatsapp:wamid.S0", settings=settings)
    later = str(int(time.time()) + 2)
    stop = wa_message(
        "wamid.S1",
        type="interactive",
        interactive={
            "type": "button_reply",
            "button_reply": {"id": "stop", "title": "Stop messages"},
        },
    )
    stop["message"]["timestamp"] = later
    deliver(db, settings, phone, stop)
    assert [e.event_id for e in events(db, connection)] == ["whatsapp:wamid.S0"]
    assert consent_row(db, connection).marketing_consent == "opted_out"

    conversation = db.scalar(select(Conversation))
    assert conversation is not None
    message = agent_reply(db, settings, conversation, "Are you sure?")
    run_send(db, settings, message)
    assert message.error_code == "recipient_opted_out" and graph.calls == []

    again = wa_message("wamid.S2", text="Actually, one question")
    again["message"]["timestamp"] = str(int(later) + 5)
    deliver(db, settings, phone, again)
    _run_event(db, "whatsapp:wamid.S2", settings=settings)
    answer = agent_reply(db, settings, conversation, "Sure, ask away")
    graph.reply({"messages": [{"id": "wamid.S-OK"}]})
    run_send(db, settings, answer)
    assert answer.channel_message_id == "wamid.S-OK"


@pytest.mark.parametrize(
    "reply, expected",
    [
        ({"error": {"code": 131026, "message": "undeliverable"}}, "recipient_unreachable"),
        (
            {"error": {"code": 190, "message": "Error validating access token"}},
            "channel_disconnected",
        ),
        ({"error": {"code": 131000, "message": "something"}}, "unknown"),
    ],
)
def test_permanent_meta_errors_are_mapped(
    app: Any, db: Session, graph: MockGraphTransport, reply: dict[str, Any], expected: str
) -> None:
    settings = meta_settings()
    _users, connection, account = native_whatsapp(app, db, prefix="wa-err", settings=settings)
    connection.ai_enabled = False
    db.commit()
    deliver(db, settings, account.external_id, wa_message("wamid.E1"))
    _run_event(db, "whatsapp:wamid.E1", settings=settings)
    conversation = db.scalar(select(Conversation))
    assert conversation is not None
    message = agent_reply(db, settings, conversation, "Reply")
    graph.reply(reply, status_code=400)
    assert run_send(db, settings, message) is None
    assert message.delivery_status == "failed" and message.error_code == expected
    db.refresh(account)
    assert (account.status == "needs_reauth") == (expected == "channel_disconnected")


def test_rate_limit_retries_and_timeout_is_not_retried(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings = meta_settings()
    _users, connection, account = native_whatsapp(app, db, prefix="wa-rate", settings=settings)
    connection.ai_enabled = False
    db.commit()
    deliver(db, settings, account.external_id, wa_message("wamid.R1"))
    _run_event(db, "whatsapp:wamid.R1", settings=settings)
    conversation = db.scalar(select(Conversation))
    assert conversation is not None
    message = agent_reply(db, settings, conversation, "Reply")
    graph.reply({"error": {"code": 130429, "message": "throughput"}}, status_code=400)
    with pytest.raises(SendRetry) as retry:
        run_send(db, settings, message)
    assert retry.value.delay >= 30
    db.rollback()

    second = agent_reply(db, settings, conversation, "Another")
    graph.fail(GraphTimeoutError("Request timed out"))
    assert run_send(db, settings, second) is None
    assert second.delivery_status == "failed" and second.error_code == "unknown"


def test_flag_off_or_missing_token_fails_native_send_without_meta(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings = meta_settings()
    _users, connection, account = native_whatsapp(app, db, prefix="wa-off", settings=settings)
    connection.ai_enabled = False
    db.commit()
    deliver(db, settings, account.external_id, wa_message("wamid.O1"))
    _run_event(db, "whatsapp:wamid.O1", settings=settings)
    conversation = db.scalar(select(Conversation))
    assert conversation is not None
    off = agent_reply(db, settings, conversation, "Flag off")
    run_send(db, meta_settings(meta_native_enabled=False), off)
    assert off.error_code == "channel_disconnected"
    db.execute(
        ChannelCredential.__table__.delete().where(ChannelCredential.connection_id == connection.id)
    )
    db.commit()
    no_token = agent_reply(db, settings, conversation, "No token")
    run_send(db, settings, no_token)
    assert no_token.error_code == "channel_disconnected"
    assert graph.calls == []


def test_meta_jobs_and_processors_do_not_run_with_flag_off(app: Any, db: Session) -> None:
    settings = meta_settings()
    _users, connection, account = native_whatsapp(app, db, prefix="wa-flag", settings=settings)
    job = Job(
        tenant_id=account.tenant_id,
        bot_id=None,
        type="meta_whatsapp_opt_in_welcome",
        payload={},
        status="running",
        attempts=1,
        max_attempts=1,
    )
    db.add(job)
    db.flush()
    reason = run_meta_job(db, job, meta_settings(meta_native_enabled=False))
    assert reason is not None and "META_NATIVE_ENABLED" in reason


def _opt_in_account(db: Session, account: MetaChannelAccount, **extra: Any) -> None:
    account.settings = {
        "opt_in_keywords": ["join"],
        "opt_in_welcome_message": "Welcome to Acme updates!",
        **extra,
    }
    db.commit()


def _welcome_jobs(db: Session) -> list[Job]:
    return list(db.scalars(select(Job).where(Job.type == "meta_whatsapp_opt_in_welcome")))


def test_keyword_opt_in_sends_one_welcome_per_day(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings = meta_settings()
    _users, connection, account = native_whatsapp(app, db, prefix="wa-welcome", settings=settings)
    _opt_in_account(db, account)
    deliver(db, settings, account.external_id, wa_message("wamid.J1", text=" JOIN "))
    assert events(db, connection) == []  # consent commands never reach the bot
    assert consent_row(db, connection).marketing_consent == "opted_in"
    [job] = _welcome_jobs(db)
    graph.reply({"messages": [{"id": "wamid.WEL1"}]})
    assert run_meta_job(db, job, settings) is None
    db.commit()
    assert graph.last.json["text"] == {"body": "Welcome to Acme updates!"}
    assert graph.last.json["to"] == WA
    assert consent_row(db, connection).welcome_sent_at is not None

    # Repeating the keyword within 24 h is quiet (no second call is queued on the mock).
    deliver(db, settings, account.external_id, wa_message("wamid.J2", text="join"))
    second = [j for j in _welcome_jobs(db) if j.id != job.id]
    assert len(second) == 1
    assert run_meta_job(db, second[0], settings) is None
    assert len(graph.calls) == 1


def test_no_welcome_without_text_or_when_opted_out_or_disconnected(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings = meta_settings()
    _users, connection, account = native_whatsapp(app, db, prefix="wa-nowel", settings=settings)
    account.settings = {"opt_in_keywords": ["join"]}
    db.commit()
    deliver(db, settings, account.external_id, wa_message("wamid.N1", text="join"))
    assert _welcome_jobs(db) == []

    _opt_in_account(db, account)
    deliver(db, settings, account.external_id, wa_message("wamid.N2", text="join"))
    [job] = _welcome_jobs(db)
    row = consent_row(db, connection)
    row.marketing_consent = "opted_out"
    db.commit()
    assert run_meta_job(db, job, settings) is None
    row.marketing_consent = "opted_in"
    account.status = "disconnected"
    db.commit()
    assert run_meta_job(db, job, settings) is None
    assert graph.calls == []


def test_default_start_keyword_only_counts_after_an_opt_out(app: Any, db: Session) -> None:
    settings = meta_settings()
    _users, connection, account = native_whatsapp(app, db, prefix="wa-start", settings=settings)
    deliver(db, settings, account.external_id, wa_message("wamid.T1", text="start"))
    # No keywords configured and never opted out: 'start' is an ordinary message.
    assert [e.event_id for e in events(db, connection)] == ["whatsapp:wamid.T1"]
    assert consent_row(db, connection).marketing_consent == "unknown"
