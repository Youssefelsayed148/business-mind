"""Recovery sweep for stored webhook changes (ported from Many `workers/webhook_recovery_tasks.py`).

Every 5 minutes: a change still `received` 5 minutes to 24 hours after it arrived (its job
failed, was lost, or ran while the flag was off) is re-enqueued ONCE (`requeued_at` replaces
Many's Redis marker). `failed` changes are not re-run (their work may be half done); each is
reported once in the log (`alerted_at`). Only ids, kinds and counts are logged.
"""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.meta.scheduling import Schedule, register
from app.meta.webhooks.models import MetaWebhookDelivery
from app.meta.webhooks.processing import enqueue_rows

logger = logging.getLogger(__name__)

SCHEDULE_NAME = "meta_webhook_recovery"
STALE_AFTER = timedelta(minutes=5)
MAX_AGE = timedelta(hours=24)
BATCH_SIZE = 100


def sweep(db: OrmSession, settings: Settings, now: datetime | None = None) -> dict[str, int]:
    """One sweep; commits. Returns counts only."""
    now = now or datetime.now(UTC)
    stale = (
        db.execute(
            select(MetaWebhookDelivery)
            .where(
                MetaWebhookDelivery.status == "received",
                MetaWebhookDelivery.tenant_id.is_not(None),
                MetaWebhookDelivery.requeued_at.is_(None),
                MetaWebhookDelivery.received_at <= now - STALE_AFTER,
                MetaWebhookDelivery.received_at >= now - MAX_AGE,
            )
            .order_by(MetaWebhookDelivery.received_at)
            .limit(BATCH_SIZE)
            .with_for_update(skip_locked=True)
        )
        .scalars()
        .all()
    )
    for row in stale:
        row.requeued_at = now
    jobs = enqueue_rows(db, settings, stale)

    failed = (
        db.execute(
            select(MetaWebhookDelivery)
            .where(
                MetaWebhookDelivery.status == "failed",
                MetaWebhookDelivery.alerted_at.is_(None),
                MetaWebhookDelivery.processed_at >= now - MAX_AGE,
            )
            .order_by(MetaWebhookDelivery.processed_at)
            .limit(BATCH_SIZE)
            .with_for_update(skip_locked=True)
        )
        .scalars()
        .all()
    )
    for row in failed:
        row.alerted_at = now
        logger.warning(
            "Meta webhook change failed processing and will not be retried "
            "(row %s, tenant %s, %s/%s, %s)",
            row.id,
            row.tenant_id,
            row.platform,
            row.kind,
            row.error,
        )
    db.commit()
    counts = {"requeued": len(stale), "jobs": jobs, "failed_alerted": len(failed)}
    if stale or failed:
        logger.info("Meta webhook recovery sweep: %s", counts)
    return counts


def _run(db: OrmSession, settings: Settings) -> None:
    sweep(db, settings)


SCHEDULE = register(Schedule(name=SCHEDULE_NAME, handler=_run, interval_seconds=300))
