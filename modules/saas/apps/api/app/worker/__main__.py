"""The P2 worker: ``python -m app.worker`` (ADR-011).

Same codebase/image as the API (no separate worker app, no Redis). Each loop
claims one runnable job (atomic FOR UPDATE SKIP LOCKED claim with a lease),
runs it, and releases the result (success, retry with backoff, or failure).
A heartbeat file powers the Compose healthcheck; SIGTERM stops after the
current job.
"""

import logging
import os
import signal
import socket
import sys
import time
import uuid
from datetime import UTC, datetime

from app.chat.conversations import run_retention_purge
from app.core.config import get_settings
from app.db.session import create_db_engine, session_factory, set_engine
from app.jobs.queue import claim_job
from app.jobs.runner import execute_claimed_job
from app.knowledge.storage import LocalStorage


def _check_database_guard() -> None:
    """Tests/E2E run the worker only against disposable ``_test`` databases."""
    settings = get_settings()
    if settings.database_url is None:
        print("worker: DATABASE_URL is not configured.", file=sys.stderr)
        raise SystemExit(1)
    database = (settings.database_url.get_secret_value().rsplit("/", 1)[-1]).split("?")[0]
    if settings.worker_allow_only_test_db and not database.endswith("_test"):
        print(
            "worker: refusing to run against a non-_test database "
            f"(WORKER_ALLOW_ONLY_TEST_DB is set): {database}",
            file=sys.stderr,
        )
        raise SystemExit(1)


def _heartbeat_file_touch() -> None:
    try:
        with open(get_settings().worker_heartbeat_file, "w", encoding="utf-8") as handle:
            handle.write(datetime.now(UTC).isoformat())
    except OSError:
        # A missing heartbeat file is a health concern, never a crash.
        pass


def _heartbeat_stale() -> None:
    try:
        from pathlib import Path

        Path(get_settings().worker_heartbeat_file).unlink(missing_ok=True)
    except OSError:
        pass


def main() -> None:
    settings = get_settings()
    _check_database_guard()
    engine = create_db_engine(settings)
    set_engine(engine)
    storage = LocalStorage(settings)
    worker_id = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
    stop = False

    def _stop(_signum: object, _frame: object) -> None:
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    print(f"worker: {worker_id} started", flush=True)
    last_purge = 0.0  # monotonic seconds; first purge runs after the interval
    last_health_poll = 0.0  # monotonic seconds; first poll schedule runs after the interval
    last_schedule_check = -settings.scheduler_poll_seconds  # first check runs at once
    # A dedicated worker (WORKER_JOB_TYPES) only runs its jobs: the other one does the rest.
    maintenance = not settings.worker_job_types.strip()
    if maintenance and settings.meta_native_enabled:
        from app.meta.registry import load_meta_engine
        from app.meta.scheduling import ensure_schedules

        load_meta_engine()
        session = session_factory(engine)()
        try:
            ensure_schedules(session)
        finally:
            session.close()
    started = time.monotonic()
    try:
        while not stop:
            _heartbeat_file_touch()
            if (
                maintenance
                and time.monotonic() - started - last_purge
                >= settings.retention_purge_interval_seconds
            ):
                session = session_factory(engine)()
                try:
                    from app.tenants.deletion import purge_deleted_organizations

                    purge_deleted_organizations(session, settings)
                    run_retention_purge(session, settings)
                    from app.linking.erasure import expire_stuck_cases

                    expire_stuck_cases(session, settings)
                except Exception:
                    session.rollback()
                    logging.exception("Organization/retention maintenance failed; will retry.")
                finally:
                    session.close()
                last_purge = time.monotonic() - started
            if (
                maintenance
                and time.monotonic() - started - last_health_poll
                >= settings.channel_health_poll_interval_seconds
            ):
                session = session_factory(engine)()
                try:
                    from app.channels.health import schedule_health_polls
                    from app.channels.outbound import sweep_unconfirmed

                    scheduled = schedule_health_polls(session, settings)
                    swept = sweep_unconfirmed(session)
                    session.commit()
                    print(
                        f"jobs: scheduled {scheduled} channel health poll(s), "
                        f"{swept} delivery(ies) marked unconfirmed",
                        flush=True,
                    )
                except Exception:
                    session.rollback()
                    logging.exception("Channel health poll scheduling failed; will retry.")
                finally:
                    session.close()
                last_health_poll = time.monotonic() - started
            if (
                maintenance
                and settings.meta_native_enabled
                and time.monotonic() - started - last_schedule_check
                >= settings.scheduler_poll_seconds
            ):
                from app.meta.scheduling import run_due_task

                session = session_factory(engine)()
                try:
                    ran = run_due_task(session, worker_id, settings)
                    if ran:
                        print(f"jobs: ran schedule {ran}", flush=True)
                except Exception:
                    session.rollback()
                    logging.exception("Scheduled task check failed; will retry.")
                finally:
                    session.close()
                last_schedule_check = time.monotonic() - started
            session = session_factory(engine)()
            try:
                job = claim_job(session, worker_id, settings)
                if job is None:
                    _sleep(settings.worker_poll_seconds)
                    continue
                execute_claimed_job(session, job, settings, storage)
            finally:
                session.close()
    finally:
        set_engine(None)
        _heartbeat_stale()
        print(f"worker: {worker_id} stopped", flush=True)


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


if __name__ == "__main__":
    main()
