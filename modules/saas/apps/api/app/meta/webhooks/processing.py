"""`meta_webhook_process` job: dispatch stored changes to the channel processors.

Ported from Many `workers/tasks.py:process_webhook_event`. A job belongs to one tenant and
carries the ids of that tenant's stored rows (never content). Each row is claimed with
`FOR UPDATE SKIP LOCKED` while still `received`, so a recovery re-enqueue or a retry never
processes a change twice. The outcome is recorded per row:
- processed: a processor ran; ignored: no processor for that (platform, kind) yet;
- unrouted: the account is gone, no longer native, or now belongs to another tenant;
- failed: the processor raised (Many: not retried, its dedupe key is consumed; recovery alerts).
"""

import logging
from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.db.models import Job
from app.meta.events import MetaEvent, Platform, dispatch, resolve_account
from app.meta.jobs import enqueue_meta_job, register_job
from app.meta.webhooks.models import MetaWebhookDelivery

logger = logging.getLogger(__name__)

JOB_TYPE = "meta_webhook_process"
MAX_IDS_PER_JOB = 500


def enqueue_rows(db: OrmSession, settings: Settings, rows: Iterable[MetaWebhookDelivery]) -> int:
    """One job per tenant (chunked); returns the number of jobs created. Caller commits."""
    by_tenant: dict[UUID, list[str]] = defaultdict(list)
    for row in rows:
        if row.tenant_id is not None:
            by_tenant[row.tenant_id].append(str(row.id))
    jobs = 0
    for tenant_id, ids in by_tenant.items():
        for start in range(0, len(ids), MAX_IDS_PER_JOB):
            enqueue_meta_job(
                db,
                tenant_id=tenant_id,
                job_type=JOB_TYPE,
                payload={"delivery_ids": ids[start : start + MAX_IDS_PER_JOB]},
                settings=settings,
            )
            jobs += 1
    return jobs


def _event(row: MetaWebhookDelivery) -> MetaEvent:
    return MetaEvent(
        platform=cast(Platform, row.platform),
        kind=row.kind,
        external_account_id=row.external_account_id or "",
        event_key=row.event_key,
        occurred_at=row.occurred_at,
        payload=dict(row.payload or {}),
    )


def process_row(db: OrmSession, settings: Settings, row: MetaWebhookDelivery) -> str:
    """Dispatch one claimed row and record its outcome (no commit)."""
    row.attempts += 1
    account = resolve_account(db, row.platform or "", row.external_account_id or "")
    if account is None or account.tenant_id != row.tenant_id:
        outcome = "unrouted"
    else:
        try:
            with db.begin_nested():
                outcome = dispatch(db, settings, _event(row))
            row.error = None
        except Exception as exc:  # noqa: BLE001 - one broken change must not stop the others
            outcome = "failed"
            row.error = type(exc).__name__[:100]
            logger.warning(
                "Meta webhook change failed (row %s, %s/%s, %s)",
                row.id,
                row.platform,
                row.kind,
                row.error,
            )
    row.status = outcome
    row.processed_at = datetime.now(UTC)
    return outcome


def handle_process_job(db: OrmSession, job: Job, settings: Settings) -> str | None:
    payload: dict[str, Any] = job.payload or {}
    raw_ids = payload.get("delivery_ids")
    if not isinstance(raw_ids, list):
        return "Invalid job payload."
    ids: list[UUID] = []
    for value in raw_ids:
        try:
            ids.append(UUID(str(value)))
        except ValueError:
            return "Invalid job payload."
    rows = (
        db.execute(
            select(MetaWebhookDelivery)
            .where(
                MetaWebhookDelivery.id.in_(ids),
                # Tenant isolation: a job only ever touches its own tenant's rows.
                MetaWebhookDelivery.tenant_id == job.tenant_id,
                MetaWebhookDelivery.status == "received",
            )
            .order_by(MetaWebhookDelivery.received_at, MetaWebhookDelivery.id)
            .with_for_update(skip_locked=True)
        )
        .scalars()
        .all()
    )
    counts: dict[str, int] = defaultdict(int)
    for row in rows:
        counts[process_row(db, settings, row)] += 1
    db.commit()
    if rows:
        logger.info("Meta webhook job %s: %s", job.id, dict(sorted(counts.items())))
    return None


register_job(JOB_TYPE, handle_process_job)
