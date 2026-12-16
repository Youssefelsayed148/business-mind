"""Away message: working hours, who gets it, the cool-down and who may change it."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.away import service as away
from app.db.models import AwayMessage, ChannelConnection, Job, Message
from tests.helpers import seeded_tenant
from tests.test_channel_events import _connection, _patch_success_pipeline
from tests.test_channel_turn import _send


def rule(**values: Any) -> AwayMessage:
    base: dict[str, Any] = {
        "enabled": True,
        "timezone": "Africa/Cairo",
        "days": [0, 1, 2, 3, 4],
        "start_time": "09:00",
        "end_time": "17:00",
    }
    return AwayMessage(**{**base, **values})


def cairo(day: int, clock: str) -> datetime:
    """2026-12-14 is a Monday."""
    hour, minute = map(int, clock.split(":"))
    return datetime(2026, 12, day, hour, minute, tzinfo=ZoneInfo("Africa/Cairo")).astimezone(UTC)


def test_working_hours_in_the_organizations_time_zone() -> None:
    assert away.is_open(rule(), cairo(14, "09:00"))
    assert not away.is_open(rule(), cairo(14, "08:59"))
    assert not away.is_open(rule(), cairo(14, "17:00"))
    assert not away.is_open(rule(), cairo(19, "12:00"))  # Saturday


def test_hours_that_run_past_midnight() -> None:
    night = rule(start_time="18:00", end_time="02:00", days=[0])
    assert away.is_open(night, cairo(14, "23:00"))
    assert away.is_open(night, cairo(15, "01:00"))  # still Monday's shift
    assert not away.is_open(night, cairo(15, "23:00"))
    assert not away.is_open(night, cairo(14, "01:00"))


def _closed_always(db: Session, connection_id: UUID, **values: Any) -> UUID:
    """A rule with no working day, so every moment is outside working hours."""
    connection = db.get(ChannelConnection, connection_id)
    assert connection is not None
    base: dict[str, Any] = {
        "days": [],
        "message_en": "We are closed.",
        "message_ar": "",
        "channels": ["whatsapp"],
        "bot_outside_hours": "answer",
    }
    db.add(rule(tenant_id=connection.tenant_id, **{**base, **values}))
    db.commit()
    return connection.tenant_id


def _outgoing(db: Session) -> list[str]:
    db.expire_all()
    rows = db.scalars(
        select(Message).where(Message.sender_type == "ai").order_by(Message.created_at)
    )
    return [row.text for row in rows]


def test_bot_keeps_answering_and_no_away_message_is_needed(
    client: Any, app: Any, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    connection_id, secret = _connection(app, db)
    _closed_always(db, connection_id)
    _patch_success_pipeline(monkeypatch)
    _send(client, db, connection_id, secret, "a1", text="hello")
    assert _outgoing(db) == ["Stored answer"]


def test_bot_off_sends_the_away_message_once_in_twelve_hours(
    client: Any, app: Any, db: Session
) -> None:
    connection_id, secret = _connection(app, db)
    tenant_id = _closed_always(db, connection_id)
    connection = db.get(ChannelConnection, connection_id)
    assert connection is not None
    connection.ai_enabled = False
    db.commit()
    _send(client, db, connection_id, secret, "b1", text="hello")
    _send(client, db, connection_id, secret, "b2", text="anyone?")
    assert _outgoing(db) == ["We are closed."]
    saved = db.get(AwayMessage, tenant_id)
    assert saved is not None and saved.sent_count == 1
    assert len(db.scalars(select(Job).where(Job.type == "channel_send")).all()) == 1


def test_quiet_bot_sends_only_the_away_message(
    client: Any, app: Any, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    connection_id, secret = _connection(app, db)
    _closed_always(db, connection_id, bot_outside_hours="quiet")
    _patch_success_pipeline(monkeypatch)
    _send(client, db, connection_id, secret, "c1", text="hello")
    assert _outgoing(db) == ["We are closed."]


def test_a_channel_that_was_not_chosen_gets_nothing(client: Any, app: Any, db: Session) -> None:
    connection_id, secret = _connection(app, db)
    _closed_always(db, connection_id, channels=["messenger"])
    connection = db.get(ChannelConnection, connection_id)
    assert connection is not None
    connection.ai_enabled = False
    db.commit()
    _send(client, db, connection_id, secret, "d1", text="hello")
    assert _outgoing(db) == []


def test_admins_save_it_and_viewers_only_read(app: FastAPI, db: Session) -> None:
    users = seeded_tenant(app, db, "away-api")
    try:
        path = f"/api/v1/tenants/{users.tenant_id}/away-message"
        first = users.call("viewer", "GET", path)
        assert first.status_code == 200 and first.json()["configured"] is False
        body = {
            "enabled": True,
            "timezone": "Africa/Cairo",
            "days": [0, 1],
            "start_time": "09:00",
            "end_time": "17:00",
            "message_en": "We are closed.",
            "channels": ["whatsapp"],
        }
        assert users.call("viewer", "PUT", path, json=body).status_code == 403
        for bad in (
            {"timezone": "Mars/Base"},
            {"message_en": "  "},
            {"end_time": "09:00"},
            {"channels": ["instagram"]},
        ):
            assert users.call("admin", "PUT", path, json={**body, **bad}).status_code == 422
        saved = users.call("admin", "PUT", path, json=body)
        assert saved.status_code == 200, saved.text
        assert users.call("viewer", "GET", path).json()["message_en"] == "We are closed."
    finally:
        users.cleanup()
