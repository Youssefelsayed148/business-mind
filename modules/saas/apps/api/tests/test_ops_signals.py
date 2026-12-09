"""Phase E alert signals: queue depth/age, failed jobs, scheduler lag, webhook errors."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.db.models import Job, ScheduledTask
from app.meta.ops_signals import DEFAULT_LIMITS, collect
from app.meta.webhooks.models import MetaWebhookDelivery
from scripts import ops_signals
from tests.identity_helpers import make_tenant

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def _values(db: Session, **limits: float) -> dict[str, Any]:
    return {s.name: (s.value, s.ok) for s in collect(db, now=NOW, limits=limits)}


def _delivery(db: Session, tenant: Any, status: str, minutes_ago: int, n: int) -> None:
    for i in range(n):
        db.add(
            MetaWebhookDelivery(
                delivery_digest=f"d-{status}-{minutes_ago}-{i}",
                event_key=f"k-{status}-{minutes_ago}-{i}",
                kind="message",
                tenant_id=tenant if status == "received" else None,
                status=status,
                received_at=NOW - timedelta(minutes=minutes_ago),
            )
        )


def test_empty_database_is_all_ok(db: Session) -> None:
    values = _values(db)
    assert set(values) == set(DEFAULT_LIMITS)
    assert all(ok and value == 0 for value, ok in values.values())


def test_each_signal_counts_and_trips_its_limit(db: Session) -> None:
    tenant = make_tenant(db, "Ops")
    for minutes in (1, 30):
        db.add(
            Job(
                tenant_id=tenant,
                type="meta_test_signal",
                status="pending",
                run_at=NOW - timedelta(minutes=minutes),
            )
        )
    db.add(Job(tenant_id=tenant, type="meta_future", status="pending", run_at=NOW + timedelta(1)))
    db.add(
        Job(
            tenant_id=tenant,
            type="meta_test_signal",
            status="failed",
            run_at=NOW,
            finished_at=NOW - timedelta(minutes=5),
        )
    )
    db.add(
        ScheduledTask(name="lagging", interval_seconds=300, next_run_at=NOW - timedelta(minutes=20))
    )
    db.add(ScheduledTask(name="fine", interval_seconds=300, next_run_at=NOW + timedelta(minutes=1)))
    _delivery(db, tenant, "failed", 10, 2)
    _delivery(db, tenant, "failed", 120, 5)  # older than an hour: not counted
    _delivery(db, tenant, "unrouted", 5, 1)
    _delivery(db, tenant, "received", 30, 3)  # stuck
    _delivery(db, tenant, "received", 1, 4)  # fresh, not stuck
    db.commit()

    values = _values(db)
    assert values["jobs_pending"] == (2, True)
    assert values["jobs_oldest_pending_seconds"] == (1800.0, False)
    assert values["jobs_failed_last_hour"] == (1, True)
    assert values["scheduler_lag_seconds"] == (1200.0, False)
    assert values["webhook_failed_last_hour"] == (2, True)
    assert values["webhook_unrouted_last_hour"] == (1, True)
    assert values["webhook_stuck_received"] == (3, True)

    tight = _values(db, jobs_pending=1, webhook_stuck_received=2)
    assert tight["jobs_pending"] == (2, False)
    assert tight["webhook_stuck_received"] == (3, False)


def test_cli_exit_codes_and_output_without_content(
    db: Session, engine: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", engine.url.render_as_string(hide_password=False))
    assert ops_signals.main([]) == 0
    assert "[OK  ] jobs_pending: 0" in capsys.readouterr().out
    tenant = make_tenant(db, "Cli")
    db.add(Job(tenant_id=tenant, type="meta_x", status="pending", run_at=datetime.now(UTC)))
    db.commit()
    assert ops_signals.main(["--max-jobs_pending", "0", "--json"]) == 1
    out = capsys.readouterr().out
    assert '"jobs_pending": {"limit": 0.0, "ok": false, "value": 1}' in out
    monkeypatch.delenv("DATABASE_URL")
    assert ops_signals.main([]) == 2
