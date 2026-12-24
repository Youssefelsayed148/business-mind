"""Job execution dispatch (ADR-011): run one claimed job to completion.

Handler results become release decisions in the queue (success / retry with
backoff / failed). A ``JobFatal`` (tenant/bot re-validation) fails the job on
its first attempt — retrying cannot fix a foreign or archived target.
"""

from sqlalchemy.orm import Session as OrmSession

from app.channels.outbound import SendRetry
from app.core.config import Settings
from app.db.models import Job
from app.followups.service import mark_follow_up_ready
from app.jobs.queue import release_job
from app.knowledge.ingest import JobFatal, run_ingest_batch
from app.knowledge.storage import Storage


def execute_claimed_job(db: OrmSession, job: Job, settings: Settings, storage: Storage) -> None:
    """Run ``job`` (already claimed and status=running) and release it."""
    from app.embeddings.backfill import LeaseLost

    error: str | None
    try:
        error = _run(job, db, settings, storage)
        if job.cancel_requested:
            # Cancel wins even when the handler had already finished its work.
            error = None
    except SendRetry as retry:
        release_job(db, job, error=str(retry), settings=settings, retry_after_seconds=retry.delay)
        return
    except LeaseLost:
        db.rollback()
        return
    except JobFatal as fatal:
        # Permanent: the target tenant/bot is missing, archived or foreign.
        job.attempts = job.max_attempts
        error = str(fatal)
    except Exception:  # noqa: BLE001 - a broken job must never crash the worker
        db.rollback()
        error = "Unexpected error while running the job."
    release_job(db, job, error=error, settings=settings)


def _run(job: Job, db: OrmSession, settings: Settings, storage: Storage) -> str | None:
    if job.type.startswith("meta_"):
        from app.meta.jobs import run_meta_job
        from app.meta.registry import load_meta_engine

        load_meta_engine()
        return run_meta_job(db, job, settings)
    if job.type == "reembed_backfill":
        from app.embeddings.backfill import run_backfill

        return run_backfill(job, db, settings)
    if job.type == "ingest_batch":
        return run_ingest_batch(job, db, settings, storage)
    if job.type == "retention_purge":
        from app.chat.conversations import run_retention_purge

        purged = run_retention_purge(db, settings)
        print(f"jobs: retention purge removed {purged} message(s)", flush=True)
        return None
    if job.type == "follow_up_delivery":
        return mark_follow_up_ready(db, job)
    if job.type == "sentiment_classify":
        from app.quotas.sentiment import run_sentiment_job

        return run_sentiment_job(db, job, settings)
    if job.type == "channel_send":
        from app.channels.outbound import run_channel_send

        return run_channel_send(db, job, settings)
    if job.type == "channel_inbound":
        from app.channels.inbound import run_channel_inbound

        return run_channel_inbound(db, job, settings)
    if job.type == "channel_health_poll":
        from app.channels.health import run_channel_health_poll

        return run_channel_health_poll(db, job, settings)
    if job.type == "agent_shadow_turn":
        from app.agent.hook import run_shadow_job

        return run_shadow_job(db, job, settings)
    return f"Unknown job type {job.type!r}."
