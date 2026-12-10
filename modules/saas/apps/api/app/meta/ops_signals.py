"""Phase E alert signals for the native channel engine (read-only counts, no content).

Covers the plan's alert list that `/health` cannot see: job queue depth and age, failed jobs,
scheduler lag, webhook processing errors and failed outbound channel sends. Each signal is a
number compared with a threshold; `scripts/ops_signals.py` prints them and exits non-zero when
one is over, so `scripts/ops/alert_check.py` (ALERT_SIGNALS_CMD) can mail it.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session as OrmSession

from app.db.models import Job, Message, ScheduledTask
from app.meta.webhooks.models import MetaWebhookDelivery

# Defaults; each can be overridden (scripts/ops_signals.py --max-<name>).
DEFAULT_LIMITS: dict[str, float] = {
    "jobs_pending": 500,
    "jobs_oldest_pending_seconds": 900,
    "jobs_failed_last_hour": 20,
    "scheduler_lag_seconds": 600,
    "webhook_failed_last_hour": 10,
    "webhook_unrouted_last_hour": 50,
    "webhook_stuck_received": 50,
    "channel_sends_failed_last_hour": 20,
}


@dataclass(frozen=True)
class Signal:
    name: str
    value: float
    limit: float

    @property
    def ok(self) -> bool:
        return self.value <= self.limit


def _count(db: OrmSession, statement: object) -> int:
    return int(db.scalar(statement) or 0)  # type: ignore[call-overload]


def collect(
    db: OrmSession, *, now: datetime | None = None, limits: dict[str, float] | None = None
) -> list[Signal]:
    now = now or datetime.now(UTC)
    hour_ago = now - timedelta(hours=1)
    stuck_before = now - timedelta(minutes=15)
    merged = {**DEFAULT_LIMITS, **(limits or {})}
    due_pending = (Job.status == "pending") & (Job.run_at <= now)
    oldest = db.scalar(select(func.min(Job.run_at)).where(due_pending))
    oldest_seconds = max(0.0, (now - oldest).total_seconds()) if oldest is not None else 0.0
    earliest_due = db.scalar(
        select(func.min(ScheduledTask.next_run_at)).where(ScheduledTask.next_run_at <= now)
    )
    lag = max(0.0, (now - earliest_due).total_seconds()) if earliest_due is not None else 0.0
    values: dict[str, float] = {
        "jobs_pending": _count(db, select(func.count()).select_from(Job).where(due_pending)),
        "jobs_oldest_pending_seconds": round(oldest_seconds, 1),
        "jobs_failed_last_hour": _count(
            db,
            select(func.count())
            .select_from(Job)
            .where(Job.status == "failed", Job.finished_at >= hour_ago),
        ),
        "scheduler_lag_seconds": round(lag, 1),
        "webhook_failed_last_hour": _count(
            db,
            select(func.count())
            .select_from(MetaWebhookDelivery)
            .where(
                MetaWebhookDelivery.status == "failed",
                MetaWebhookDelivery.received_at >= hour_ago,
            ),
        ),
        "webhook_unrouted_last_hour": _count(
            db,
            select(func.count())
            .select_from(MetaWebhookDelivery)
            .where(
                MetaWebhookDelivery.status == "unrouted",
                MetaWebhookDelivery.received_at >= hour_ago,
            ),
        ),
        # Stored but not processed for 15 minutes: the processing job is not running.
        "webhook_stuck_received": _count(
            db,
            select(func.count())
            .select_from(MetaWebhookDelivery)
            .where(
                MetaWebhookDelivery.status == "received",
                MetaWebhookDelivery.received_at < stuck_before,
            ),
        ),
        "channel_sends_failed_last_hour": _count(
            db,
            select(func.count())
            .select_from(Message)
            .where(Message.delivery_status == "failed", Message.created_at >= hour_ago),
        ),
    }
    return [Signal(name, values[name], float(merged[name])) for name in DEFAULT_LIMITS]
