"""Payload retention for stored webhook changes (ported from Many
`contact_erasure.purge_webhook_payloads` and its daily `saas-retention-purge` task).

Raw change payloads (message bodies, phone numbers) are cleared 30 days after receipt; the row
with its hashed dedupe key, status and timestamps stays, so a very late Meta retry is still a
duplicate. Idempotent; reports a count only.
"""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import null, update
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.meta.scheduling import Schedule, register
from app.meta.webhooks.models import MetaWebhookDelivery

logger = logging.getLogger(__name__)

SCHEDULE_NAME = "meta_webhook_retention"
PAYLOAD_RETENTION = timedelta(days=30)


def purge_payloads(db: OrmSession, now: datetime | None = None) -> int:
    """Clear payloads at least 30 days old (no commit); returns the number cleared."""
    now = now or datetime.now(UTC)
    result = db.execute(
        update(MetaWebhookDelivery)
        .where(
            MetaWebhookDelivery.received_at <= now - PAYLOAD_RETENTION,
            MetaWebhookDelivery.payload.is_not(None),
        )
        .values(payload=null())
        .execution_options(synchronize_session=False)
    )
    return int(getattr(result, "rowcount", 0) or 0)


def _run(db: OrmSession, settings: Settings) -> None:
    cleared = purge_payloads(db)
    db.commit()
    logger.info("Meta webhook retention: %d payload(s) cleared", cleared)


# 03:30 UTC, the time of Many's daily retention purge.
SCHEDULE = register(Schedule(name=SCHEDULE_NAME, handler=_run, daily_at_minute=210))
