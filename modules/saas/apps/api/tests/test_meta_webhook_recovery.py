"""Recovery sweep, payload retention and migration 0042 (ported from Many
`test_webhook_recovery.py` and `test_webhook_retention.py`)."""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session as OrmSession

from app.db.models import Job
from app.meta import registry, scheduling
from app.meta.webhooks import recovery, retention
from app.meta.webhooks.models import MetaWebhookDelivery
from app.meta.webhooks.processing import JOB_TYPE
from tests.conftest import run_migrations
from tests.meta_webhook_helpers import make_account, meta_settings


def _row(
    db: OrmSession,
    tenant_id: UUID | None,
    status: str,
    age: timedelta,
    payload: dict[str, Any] | None = None,
    processed_age: timedelta | None = None,
) -> MetaWebhookDelivery:
    now = datetime.now(UTC)
    row = MetaWebhookDelivery(
        id=uuid4(),
        delivery_digest=uuid4().hex,
        event_key=f"sha256:v1:{uuid4().hex}",
        object="whatsapp_business_account",
        platform="whatsapp",
        kind="message",
        external_account_id="phone-1",
        tenant_id=tenant_id,
        payload=payload if payload is not None else {"text": "x"},
        status=status,
        received_at=now - age,
        processed_at=None if processed_age is None else now - processed_age,
    )
    db.add(row)
    db.commit()
    return row


def _jobs(db: OrmSession) -> list[Job]:
    return list(db.scalars(select(Job).where(Job.type == JOB_TYPE)))


def test_stale_received_change_is_requeued_exactly_once(db: OrmSession) -> None:
    tenant_id = make_account(db).tenant_id
    row = _row(db, tenant_id, "received", timedelta(minutes=10))
    assert recovery.sweep(db, meta_settings())["requeued"] == 1
    assert recovery.sweep(db, meta_settings())["requeued"] == 0
    (job,) = _jobs(db)
    assert job.tenant_id == tenant_id and job.payload == {"delivery_ids": [str(row.id)]}


def test_fresh_old_and_finished_changes_are_untouched(db: OrmSession) -> None:
    tenant_id = make_account(db).tenant_id
    _row(db, tenant_id, "received", timedelta(minutes=1))
    _row(db, tenant_id, "received", timedelta(hours=48))
    _row(db, tenant_id, "processed", timedelta(hours=1))
    _row(db, None, "unrouted", timedelta(hours=1))
    _row(db, tenant_id, "ignored", timedelta(hours=1))
    assert recovery.sweep(db, meta_settings()) == {"requeued": 0, "jobs": 0, "failed_alerted": 0}
    assert _jobs(db) == []


def test_failed_change_is_alerted_once_and_not_rerun(
    db: OrmSession, caplog: pytest.LogCaptureFixture
) -> None:
    tenant_id = make_account(db).tenant_id
    row = _row(
        db,
        tenant_id,
        "failed",
        timedelta(minutes=30),
        {"text": "PRIVATE-BODY"},
        timedelta(minutes=29),
    )
    with caplog.at_level(logging.WARNING):
        assert recovery.sweep(db, meta_settings())["failed_alerted"] == 1
        assert recovery.sweep(db, meta_settings())["failed_alerted"] == 0
    assert _jobs(db) == []
    db.refresh(row)
    assert row.status == "failed" and row.alerted_at is not None
    assert str(row.id) in caplog.text and "PRIVATE-BODY" not in caplog.text


def test_schedules_and_job_are_registered_through_the_engine_registry() -> None:
    assert "app.meta.webhooks" in registry._MODULES
    registry.load_meta_engine()
    schedules = scheduling.registered()
    assert schedules[recovery.SCHEDULE_NAME].interval_seconds == 300
    assert schedules[retention.SCHEDULE_NAME].daily_at_minute == 210
    from app.meta import jobs

    assert JOB_TYPE in jobs._HANDLERS


def test_scheduler_runs_the_recovery_sweep(db: OrmSession) -> None:
    tenant_id = make_account(db).tenant_id
    _row(db, tenant_id, "received", timedelta(minutes=10))
    db.execute(text("DELETE FROM scheduled_tasks"))
    db.commit()
    scheduling.ensure_schedules(db)
    db.execute(
        text("UPDATE scheduled_tasks SET next_run_at = now() + interval '1 day' WHERE name <> :n"),
        {"n": recovery.SCHEDULE_NAME},
    )
    db.commit()
    assert scheduling.run_due_task(db, "worker-1", meta_settings()) == recovery.SCHEDULE_NAME
    assert len(_jobs(db)) == 1


def test_payload_purge_is_thirty_days_idempotent_and_keeps_rows(db: OrmSession) -> None:
    rows = [
        _row(db, None, "unrouted", timedelta(days=31), {"text": "old"}),
        _row(db, None, "unrouted", timedelta(days=30), {"text": "boundary"}),
        _row(db, None, "unrouted", timedelta(days=29), {"text": "recent"}),
    ]
    now = datetime.now(UTC)  # after the rows, so the 30-day row is on the boundary
    ids = [row.id for row in rows]
    assert retention.purge_payloads(db, now=now) == 2
    db.commit()
    db.expire_all()
    assert [db.get(MetaWebhookDelivery, key).payload for key in ids] == [  # type: ignore[union-attr]
        None,
        None,
        {"text": "recent"},
    ]
    assert retention.purge_payloads(db, now=now) == 0
    assert db.scalar(select(MetaWebhookDelivery.event_key).where(MetaWebhookDelivery.id == ids[0]))
    # The cleared payload is SQL NULL, not JSON null.
    assert (
        db.scalar(text("SELECT count(*) FROM meta_webhook_deliveries WHERE payload IS NULL")) == 2
    )


def test_migration_0042_up_down_up(db: OrmSession, engine: Engine) -> None:
    database_url = engine.url.render_as_string(hide_password=False)
    db.close()

    def table_exists() -> bool:
        with engine.connect() as connection:
            return bool(
                connection.execute(text("SELECT to_regclass('meta_webhook_deliveries')")).scalar()
            )

    run_migrations(database_url, upgrade_to="", downgrade_to="0041_meta_foundations")
    assert not table_exists()
    run_migrations(database_url, upgrade_to="head")
    assert table_exists()
    with engine.connect() as connection:
        version = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        indexes = set(
            connection.execute(
                text("SELECT indexname FROM pg_indexes WHERE tablename = 'meta_webhook_deliveries'")
            ).scalars()
        )
    assert version >= "0042_meta_webhook_deliveries"
    assert "uq_meta_webhook_deliveries_event_key" in indexes


def test_downgrade_refuses_while_rows_exist(db: OrmSession, engine: Engine) -> None:
    _row(db, None, "unrouted", timedelta(minutes=1))
    database_url = engine.url.render_as_string(hide_password=False)
    db.close()
    with pytest.raises(RuntimeError, match="Refusing to downgrade 0042"):
        run_migrations(database_url, upgrade_to="", downgrade_to="0041_meta_foundations")
