"""Channel health read models, staleness and the kept poll migration.

D8: the signed Many health pull, the check-now route and the poll scheduler are gone.
Health now comes from contract `channel.status` events and the native Meta engine.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from sqlalchemy.orm import Session

import app.channels.health as health
from app.db.models import ChannelConnection
from tests.helpers import make_bot, seeded_tenant
from tests.test_channels import _configure_channel_key, _insert_connection, _platform_call


def _staff_connection(
    app: Any, db: Session, *, status: str = "active"
) -> tuple[Any, ChannelConnection, str]:
    """A seeded tenant plus one native connection. The third value is kept for old callers."""
    key = _configure_channel_key(app, Fernet.generate_key().decode("ascii"))
    app.state.channel_test_key = key
    users = seeded_tenant(
        app, db, prefix=f"channel-health-{uuid4().hex[:8]}", plan_label="business"
    )
    bot = make_bot(users)
    connection = db.get(
        ChannelConnection, _insert_connection(db, users.tenant_id, bot["id"], status=status)
    )
    assert connection is not None
    return users, connection, ""


def _direct_connection(db: Session, app: Any, *, status: str = "active") -> ChannelConnection:
    users, connection, _ = _staff_connection(app, db, status=status)
    del users
    return connection


def test_future_signal_counts_as_now_so_freshness_is_not_frozen() -> None:
    connection = ChannelConnection(
        health_status="healthy",
        health_reason="connected",
        health_updated_at=datetime.now(UTC) + timedelta(hours=2),
    )
    assert health.effective_health(connection) == ("healthy", "connected")
    connection.health_updated_at = datetime.now(UTC) - timedelta(minutes=40)
    assert health.effective_health(connection) == ("unknown", "stale")


def test_poll_migration_round_trip_and_unique_live_job(db: Any, engine: Any) -> None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from sqlalchemy import text

    from tests.conftest import API_DIR, run_migrations

    url = engine.url.render_as_string(hide_password=False)
    db.close()
    run_migrations(url, upgrade_to="", downgrade_to="0025_channel_send")
    run_migrations(url)
    with engine.connect() as conn:
        version = conn.scalar(text("SELECT version_num FROM alembic_version"))
        heads = ScriptDirectory.from_config(Config(API_DIR / "alembic.ini")).get_heads()
        assert len(heads) == 1
        assert version == heads[0]
        assert (
            conn.scalar(
                text(
                    "SELECT count(*) FROM pg_indexes "
                    "WHERE indexname = 'ix_jobs_channel_health_poll_last'"
                )
            )
            == 1
        )
        assert (
            conn.scalar(
                text(
                    "SELECT count(*) FROM pg_constraint "
                    "WHERE conname = 'ck_jobs_type' AND pg_get_constraintdef(oid) "
                    "LIKE '%channel_health_poll%'"
                )
            )
            == 1
        )
        assert (
            conn.scalar(
                text(
                    "SELECT count(*) FROM pg_indexes "
                    "WHERE indexname = 'uq_channel_health_poll_connection'"
                )
            )
            == 1
        )


def test_staleness_shows_unknown_stale_in_both_read_models(
    app: Any, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    users, connection, secret = _staff_connection(app, db)
    connection.health_status = "healthy"
    connection.health_reason = "connected"
    connection.health_updated_at = datetime.now(UTC) - timedelta(minutes=30)
    db.commit()

    staff_detail = _platform_call(
        users.as_user("staff"), "GET", f"/channel-connections/{connection.id}"
    )
    staff_list = _platform_call(users.as_user("staff"), "GET", "/channel-connections")
    assert staff_detail.status_code == staff_list.status_code == 200
    assert staff_detail.json()["health_status"] == "unknown"
    assert staff_detail.json()["health_reason"] == "stale"
    assert staff_list.json()["items"][0]["health_status"] == "unknown"
    assert staff_list.json()["items"][0]["health_reason"] == "stale"
    client_list = users.call("viewer", "GET", f"/api/v1/tenants/{users.tenant_id}/channels")
    assert client_list.status_code == 200
    item = client_list.json()["items"][0]
    assert set(item) == {
        "channel",
        "display_name",
        "status",
        "health_status",
        "last_event_at",
    }
    assert item["health_status"] == "unknown"

    # A fresh signal keeps the stored state.
    connection.health_updated_at = datetime.now(UTC) - timedelta(minutes=5)
    db.commit()
    fresh = _platform_call(users.as_user("staff"), "GET", f"/channel-connections/{connection.id}")
    assert fresh.json()["health_status"] == "healthy"
    assert fresh.json()["health_reason"] == "connected"
    client_fresh = users.call("viewer", "GET", f"/api/v1/tenants/{users.tenant_id}/channels")
    assert client_fresh.json()["items"][0]["health_status"] == "healthy"
