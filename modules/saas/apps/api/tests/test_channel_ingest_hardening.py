"""R-03 inbound hardening: channel match, clock clamp, receipt ordering and contact refresh.

D8: the signed-route and Many channel-reference checks went with the Many bridge."""

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ChannelEvent, Contact, Job, Message
from tests.conftest import build_test_settings
from tests.test_channel_events import _connection, _payload, _post, _post_received, _run_event

STUB = build_test_settings(chat_stub_model=True)


def test_channel_must_match_the_connection_with_422(client: Any, app: Any, db: Session) -> None:
    connection_id, secret = _connection(app, db)  # a WhatsApp connection
    raw = json.dumps(_payload(connection_id, event_id="evt-wrong", channel="instagram")).encode()
    response = _post(client, connection_id, secret, raw)
    assert response.status_code == 422
    assert db.scalar(select(ChannelEvent).where(ChannelEvent.event_id == "evt-wrong")) is None
    ok = json.dumps(_payload(connection_id, event_id="evt-right")).encode()
    assert _post(client, connection_id, secret, ok).status_code == 202


def test_received_at_is_clamped_to_a_sane_window(client: Any, app: Any, db: Session) -> None:
    connection_id, secret = _connection(app, db)
    now = datetime.now(UTC)
    cases = {
        "old": (now - timedelta(days=3)).isoformat(),
        "future": (now + timedelta(hours=2)).isoformat(),
        "fine": (now - timedelta(hours=1)).isoformat(),
    }
    for name, stamp in cases.items():
        body = _payload(
            connection_id,
            event_id=f"evt-{name}",
            external_message_id=f"msg-{name}",
            received_at=stamp,
        )
        assert _post(client, connection_id, secret, json.dumps(body).encode()).status_code == 202
        _run_event(db, f"evt-{name}", settings=STUB)
    created = {
        message.channel_message_id: message.created_at
        for message in db.scalars(select(Message).where(Message.sender_type == "visitor"))
    }
    assert abs((created["msg-old"] - now).total_seconds()) < 120
    assert abs((created["msg-future"] - now).total_seconds()) < 120
    assert abs((created["msg-fine"] - (now - timedelta(hours=1))).total_seconds()) < 5


def test_an_earlier_unprocessed_event_runs_before_a_later_one(
    client: Any, app: Any, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.chat.conversations.default_model", lambda _bot=None: None)
    no_model = build_test_settings(chat_stub_model=False)
    connection_id, secret = _connection(app, db)
    for name in ("first", "second"):
        _post_received(
            client, connection_id, secret, event_id=f"evt-{name}", external_message_id=name
        )
    _run_event(db, "evt-second", settings=no_model)  # the later job wins the race
    first = db.scalar(select(ChannelEvent).where(ChannelEvent.event_id == "evt-first"))
    second = db.scalar(select(ChannelEvent).where(ChannelEvent.event_id == "evt-second"))
    assert first is not None and second is not None
    assert first.status == second.status == "processed"
    assert first.processed_at is not None and second.processed_at is not None
    assert first.processed_at <= second.processed_at
    answers = list(
        db.scalars(select(Message).where(Message.sender_type == "ai").order_by(Message.created_at))
    )
    # No model is configured in this test, so both turns degrade to the busy reply,
    # which is capped at one per conversation per window (A8).
    assert len(answers) == 1
    visitors = list(
        db.scalars(
            select(Message.channel_message_id)
            .where(Message.sender_type == "visitor")
            .order_by(Message.created_at, Message.id)
        )
    )
    assert visitors == ["first", "second"]
    before = db.scalar(select(Message.id).where(Message.sender_type == "visitor"))
    # The first event's own job later finds it processed: no duplicates.
    _run_event(db, "evt-first", settings=no_model)
    assert db.scalar(select(Message.id).where(Message.sender_type == "visitor")) == before
    assert len(list(db.scalars(select(Message).where(Message.sender_type == "ai")))) == 1
    assert db.scalar(select(Job.id).where(Job.status == "failed")) is None


def test_contact_details_refresh_but_staff_edits_are_kept(
    client: Any, app: Any, db: Session
) -> None:
    connection_id, secret = _connection(app, db)

    def send(name: str, contact: dict[str, str]) -> None:
        body = _payload(
            connection_id, event_id=f"evt-{name}", external_message_id=name, contact=contact
        )
        assert _post(client, connection_id, secret, json.dumps(body).encode()).status_code == 202
        _run_event(db, f"evt-{name}", settings=STUB)

    send("c1", {"name": "Old Name", "phone": "+100"})
    contact = db.scalar(select(Contact))
    assert contact is not None and contact.display_name == "Old Name"
    send("c2", {"name": "New Name", "phone": "+200", "handle": "@new"})
    db.refresh(contact)
    assert contact.display_name == "New Name" and contact.phone == "+200"
    assert contact.custom_fields["channel_handle"] == "@new"
    contact.display_name = "Typed by staff"
    db.commit()
    send("c3", {"name": "Third Name"})
    db.refresh(contact)
    assert contact.display_name == "Typed by staff"
