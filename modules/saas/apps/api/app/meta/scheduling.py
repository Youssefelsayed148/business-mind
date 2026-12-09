"""Periodic tasks for the native Meta engine (ADR-028; replaces Many's Celery beat).

A task is registered in code (`register`) and has one row in `scheduled_tasks`. Every worker
loop calls `run_due_task`: it claims at most one due row with `FOR UPDATE SKIP LOCKED` and a
lease, moves `next_run_at` forward BEFORE running (so a crash never causes a tight loop), runs
the handler inline, and records the outcome. A row is claimed by one replica only, so each
schedule runs once across all workers. Handlers must be short; long work is enqueued as jobs.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.db.models import ScheduledTask

Handler = Callable[[OrmSession, Settings], None]


@dataclass(frozen=True)
class Schedule:
    name: str
    handler: Handler
    interval_seconds: int | None = None
    daily_at_minute: int | None = None

    def __post_init__(self) -> None:
        if (self.interval_seconds is None) == (self.daily_at_minute is None):
            raise ValueError("A schedule needs exactly one of interval_seconds or daily_at_minute.")
        if self.interval_seconds is not None and self.interval_seconds < 30:
            raise ValueError("interval_seconds must be at least 30.")
        if self.daily_at_minute is not None and not 0 <= self.daily_at_minute < 1440:
            raise ValueError("daily_at_minute must be between 0 and 1439.")


_REGISTRY: dict[str, Schedule] = {}


def register(schedule: Schedule) -> Schedule:
    if schedule.name in _REGISTRY and _REGISTRY[schedule.name] is not schedule:
        raise ValueError(f"Schedule {schedule.name!r} is already registered.")
    _REGISTRY[schedule.name] = schedule
    return schedule


def registered() -> dict[str, Schedule]:
    return dict(_REGISTRY)


def next_run(schedule: Schedule, after: datetime) -> datetime:
    if schedule.interval_seconds is not None:
        return after + timedelta(seconds=schedule.interval_seconds)
    assert schedule.daily_at_minute is not None
    day = after.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    candidate = day + timedelta(minutes=schedule.daily_at_minute)
    return candidate if candidate > after else candidate + timedelta(days=1)


def ensure_schedules(db: OrmSession, now: datetime | None = None) -> None:
    """Create a row for every registered schedule that has none, and keep rules in sync."""
    now = now or datetime.now(UTC)
    for schedule in _REGISTRY.values():
        db.execute(
            insert(ScheduledTask)
            .values(
                name=schedule.name,
                interval_seconds=schedule.interval_seconds,
                daily_at_minute=schedule.daily_at_minute,
                next_run_at=next_run(schedule, now)
                if schedule.daily_at_minute is not None
                else now,
            )
            .on_conflict_do_update(
                index_elements=[ScheduledTask.name],
                set_={
                    "interval_seconds": schedule.interval_seconds,
                    "daily_at_minute": schedule.daily_at_minute,
                },
            )
        )
    db.commit()


def run_due_task(
    db: OrmSession, worker_id: str, settings: Settings, now: datetime | None = None
) -> str | None:
    """Claim and run at most one due schedule; returns its name, or None when idle."""
    now = now or datetime.now(UTC)
    names = list(_REGISTRY)
    if not names:
        return None
    row = db.execute(
        select(ScheduledTask)
        .where(
            ScheduledTask.name.in_(names),
            ScheduledTask.next_run_at <= now,
            (ScheduledTask.lease_expires_at.is_(None)) | (ScheduledTask.lease_expires_at < now),
        )
        .order_by(ScheduledTask.next_run_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    ).scalar_one_or_none()
    if row is None:
        db.rollback()
        return None
    schedule = _REGISTRY[row.name]
    row.next_run_at = next_run(schedule, now)
    row.lease_expires_at = now + timedelta(seconds=settings.scheduler_lease_seconds)
    row.leased_by = worker_id
    row.last_started_at = now
    db.commit()

    error: str | None = None
    try:
        schedule.handler(db, settings)
        db.commit()
    except Exception as exc:  # noqa: BLE001 - one broken schedule must never stop the worker
        db.rollback()
        error = f"{type(exc).__name__} while running the schedule."
    finished = datetime.now(UTC)
    claimed = db.get(ScheduledTask, schedule.name)
    if claimed is not None:
        claimed.lease_expires_at = None
        claimed.leased_by = None
        claimed.last_finished_at = finished
        claimed.last_error = error
        claimed.run_count += 1
        db.commit()
    return schedule.name
