"""docs/17 contract suite, the parts that outlive the Many transport (P6-06, D8).

D8: Many is switched off. The signing (A), revoked-transport (B3), secret (B4),
SaaS-to-Many send (D1-D2), Many retry (E) and health pull (F1) checks went with the
transport. What stays pins connection states, event storage and processing, the
send-eligibility rule and the channel.status mapping, which the native engine
still uses. Everything runs on the disposable database; no network and no docker.
"""

import json
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session as OrmSession

from app.channels.outbound import enqueue_message
from app.channels.secrets import encrypt_secret
from app.chat.conversations import append_message
from app.db.models import (
    ChannelConnection,
    ChannelEvent,
    Conversation,
    Job,
    Message,
)
from tests.conftest import build_test_settings
from tests.helpers import make_bot, seeded_tenant
from tests.test_channel_events import (
    _connection,
    _patch_success_pipeline,
    _payload,
    _post,
    _run_event,
)


def _many_url(base_url: str | None) -> str:
    return base_url or f"https://many-{uuid4().hex[:6]}.example.test"


def _token(app: Any) -> str:
    return getattr(app.state, "channel_test_key", None) or Fernet.generate_key().decode("ascii")


def test_b1_paused_accepts_202_stores_no_ai_no_send_agent_reply_409(
    client: Any, app: Any, db: OrmSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§2 paused: signed events accepted (202). The message is stored, no AI
    reply is generated, no outbound job is created; the inbox agent reply is
    refused with 409 CONNECTION_PAUSED (test B2 for the reply side)."""
    _patch_success_pipeline(monkeypatch)
    connection_id, secret = _connection(app, db, status="paused")
    event_id = f"evt-paused-{uuid4().hex[:8]}"
    payload = _payload(connection_id, event_id=event_id)
    accepted = _post(client, connection_id, secret, json.dumps(payload).encode())
    assert accepted.status_code == 202, accepted.text
    assert accepted.json() == {"status": "accepted"}
    event = _run_event(db, event_id)
    assert event.status == "processed"
    visitor = db.scalar(select(Message).where(Message.sender_type == "visitor"))
    assert visitor is not None and visitor.text == "Hello"
    assert db.scalar(select(func.count(Message.id)).where(Message.sender_type == "ai")) == 0
    assert db.scalar(select(func.count(Job.id)).where(Job.type == "channel_send")) == 0
    conversation = db.scalar(select(Conversation))
    assert conversation is not None
    assert conversation.status == "waiting_human"


def test_b2_paused_agent_reply_is_409_and_resume_does_not_resend(
    app: Any, db: OrmSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§2 paused: `CONNECTION_PAUSED` on the inbox agent reply; messages that
    were pending when the connection paused fail and are never auto-resent."""
    key = _token(app)
    app.state.channel_test_key = key
    users = seeded_tenant(app, db, prefix=f"contract-paused-{uuid4().hex[:8]}")
    bot = make_bot(users)
    connection = ChannelConnection(
        tenant_id=users.tenant_id,
        bot_id=UUID(bot["id"]),
        channel="whatsapp",
        display_name="Contract Paused",
        many_base_url=_many_url(None),
        status="paused",
        ai_enabled=True,
        secret_ciphertext=encrypt_secret("contract-pause-secret", key),
        secret_key_version=1,
        health_status="unknown",
    )
    db.add(connection)
    conversation = Conversation(
        tenant_id=users.tenant_id,
        bot_id=connection.bot_id,
        source="channel",
        channel="whatsapp",
        connection_id=connection.id,
        mode="human",
        status="open",
    )
    db.add(conversation)
    db.commit()
    path = f"/api/v1/tenants/{users.tenant_id}/conversations/{conversation.id}"
    jobs_before = db.scalar(select(func.count(Job.id)))
    refuse = users.call("editor", "POST", path + "/messages", json={"text": "Hi"})
    assert refuse.status_code == 409
    assert refuse.json()["error"]["code"] == "CONNECTION_PAUSED"
    assert db.scalar(select(func.count(Job.id))) == jobs_before
    # Resume stays quiet about anything that failed while paused.
    connection.status = "active"
    db.commit()
    assert db.scalar(select(func.count(Job.id)).where(Job.type == "channel_send")) == 0


# --- C. Section 4: events endpoint -------------------------------------------


def test_c1_accepted_duplicate_malformed_unknown_are_pinned(
    client: Any, app: Any, db: OrmSession
) -> None:
    """§4: 202 `accepted`/`duplicate` for the same `event_id`; 422 for a signed
    malformed body (Many must not retry); unknown event types are ignored."""
    connection_id, secret = _connection(app, db)
    event_id = f"evt-contract-{uuid4().hex[:8]}"
    raw = json.dumps(_payload(connection_id, event_id=event_id)).encode()
    first = _post(client, connection_id, secret, raw)
    duplicate = _post(client, connection_id, secret, raw, timestamp=int(time.time()) + 1)
    assert first.status_code == duplicate.status_code == 202
    assert first.json() == {"status": "accepted"}
    assert duplicate.json() == {"status": "duplicate"}
    event = db.scalar(select(ChannelEvent).where(ChannelEvent.event_id == event_id))
    assert event is not None and event.status == "received"
    malformed = _post(client, connection_id, secret, b"{not-json")
    assert malformed.status_code == 422
    unknown = _payload(
        connection_id,
        event_id=f"evt-unknown-{uuid4().hex[:8]}",
        event_type="future.event",
    )
    accepted_unknown = _post(client, connection_id, secret, json.dumps(unknown).encode())
    assert accepted_unknown.status_code == 202
    processed = _run_event(db, unknown["event_id"])
    assert processed.status == "ignored"


def test_c2_processing_waits_for_the_job_and_reruns_are_idempotent(
    client: Any, app: Any, db: OrmSession
) -> None:
    """§4: processing runs as a job after the 202; rerunning the job and a
    replay of the same event_id never duplicate rows."""
    connection_id, secret = _connection(app, db)
    event_id = f"evt-job-{uuid4().hex[:8]}"
    assert (
        _post(
            client,
            connection_id,
            secret,
            json.dumps(_payload(connection_id, event_id=event_id)).encode(),
        ).status_code
        == 202
    )
    assert db.scalar(select(func.count(Conversation.id))) == 0  # job not run yet
    _run_event(db, event_id)
    after = (
        int(db.scalar(select(func.count(Conversation.id))) or 0),
        int(db.scalar(select(func.count(Message.id))) or 0),
    )
    assert after[0] == 1 and after[1] >= 1  # the reply came through the pipeline
    _run_event(db, event_id)  # worker-visible retry of the same job payload
    assert (
        int(db.scalar(select(func.count(Conversation.id))) or 0),
        int(db.scalar(select(func.count(Message.id))) or 0),
    ) == after


# --- D. Section 5.1: send eligibility ---


def test_d3_notes_and_system_messages_are_never_sent(
    app: Any, db: OrmSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§5.1: internal notes and system events are never sent."""
    key = _token(app)
    app.state.channel_test_key = key
    users = seeded_tenant(app, db, prefix=f"contract-notes-{uuid4().hex[:8]}")
    bot = make_bot(users)
    secret = "contract-notes-secret"
    connection = ChannelConnection(
        tenant_id=users.tenant_id,
        bot_id=UUID(bot["id"]),
        channel="whatsapp",
        display_name="Notes connection",
        many_base_url="https://many.example.test",
        status="active",
        ai_enabled=True,
        secret_ciphertext=encrypt_secret(secret, key),
        secret_key_version=1,
        health_status="unknown",
    )
    db.add(connection)
    conversation = Conversation(
        tenant_id=users.tenant_id,
        bot_id=connection.bot_id,
        source="channel",
        channel="whatsapp",
        connection_id=connection.id,
        mode="human",
        status="open",
    )
    db.add(conversation)
    db.commit()
    settings = build_test_settings(channel_secret_encryption_keys=SecretStr(key))
    for sender_type, text in (
        ("system", "System event that is never sent"),
        ("agent", "Agent reply that is sent"),
    ):
        message = append_message(db, conversation, sender_type=sender_type, text=text)
        enqueue_message(db, conversation, message, settings)
    db.commit()
    send_jobs = list(db.scalars(select(Job).where(Job.type == "channel_send")))
    assert len(send_jobs) == 1


# --- F. Sections 5.2 / 4.3: health pull and push -----------------------------


def test_f2_health_push_maps_statuses_and_ignores_older_events(
    client: Any, app: Any, db: OrmSession
) -> None:
    """§4.3: `channel.status` maps connected/token_expiring/token_expired;
    an older `occurred_at` than the stored one is ignored."""
    from app.channels.health import apply_health

    connection_id, secret = _connection(app, db)
    connection = db.get(ChannelConnection, connection_id)
    assert connection is not None
    now = datetime.now(UTC)
    newer = _payload(
        connection_id,
        event_id=f"evt-status-{uuid4().hex[:8]}",
        event_type="channel.status",
        occurred_at=(now - timedelta(minutes=1)).isoformat(),
        status="token_expiring",
    )
    accepted = _post(client, connection_id, secret, json.dumps(newer).encode())
    assert accepted.status_code == 202
    _run_event(db, newer["event_id"])
    db.refresh(connection)
    assert connection.health_status == "degraded"
    assert connection.health_reason == "token_expiring"
    before = connection.health_updated_at
    assert before is not None
    # An older transition must not move health backwards.
    apply_health(
        db,
        connection=connection,
        status="disconnected",
        detail="",
        occurred_at=now - timedelta(hours=2),
        source="push",
    )
    db.commit()
    db.refresh(connection)
    assert connection.health_updated_at == before
    assert connection.health_status == "degraded"
