"""Meta job types (`meta_*`) and their handlers (ADR-028).

Each ported Many task registers a handler here instead of editing the generic runner. Meta jobs
carry `tenant_id` and no bot (`ck_jobs_bot_required`); payloads hold ids only, never tokens or
message bodies.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.db.models import Job

JobHandler = Callable[[OrmSession, Job, Settings], str | None]

_HANDLERS: dict[str, JobHandler] = {}


def register_job(job_type: str, handler: JobHandler) -> JobHandler:
    if not job_type.startswith("meta_"):
        raise ValueError("Meta job types must start with 'meta_'.")
    if job_type in _HANDLERS and _HANDLERS[job_type] is not handler:
        raise ValueError(f"Job type {job_type!r} is already registered.")
    _HANDLERS[job_type] = handler
    return handler


def enqueue_meta_job(
    db: OrmSession,
    *,
    tenant_id: UUID,
    job_type: str,
    payload: dict[str, Any],
    settings: Settings,
    run_at: datetime | None = None,
    max_attempts: int | None = None,
) -> Job:
    """Create one pending Meta job (caller commits)."""
    if job_type not in _HANDLERS:
        raise ValueError(f"Unknown Meta job type {job_type!r}.")
    now = datetime.now(UTC)
    job = Job(
        id=uuid4(),
        tenant_id=tenant_id,
        bot_id=None,
        type=job_type,
        payload=payload,
        status="pending",
        attempts=0,
        max_attempts=max_attempts or settings.job_max_attempts,
        run_at=run_at or now,
        created_by=None,
        created_at=now,
        updated_at=now,
    )
    db.add(job)
    db.flush()
    return job


def run_meta_job(db: OrmSession, job: Job, settings: Settings) -> str | None:
    """Dispatch a claimed `meta_*` job; an unknown type fails with a clear reason."""
    handler = _HANDLERS.get(job.type)
    if handler is None:
        return f"No handler is registered for job type {job.type}."
    if not settings.meta_native_enabled:
        return "META_NATIVE_ENABLED is off; Meta jobs do not run."
    return handler(db, job, settings)
