"""Jobs-queue load check (Phase E): throughput and exactly-once claims under parallel workers.

Runs ONLY against a throwaway database whose name ends in ``_test``; it seeds one tenant and
bot, enqueues N no-op jobs, lets W worker threads claim and release them through the real
queue functions (``claim_job`` / ``release_job``), checks every job ran exactly once, prints
the numbers, and deletes everything it created. Workers claim any runnable job, so the
database must hold nothing else (another reason it must be throwaway).

    DATABASE_URL=postgresql://.../bm_load_test \
        python -m scripts.jobs_load_check --jobs 2000 --workers 8

Exit codes: 0 every job ran exactly once, 1 a job was lost or claimed twice, 2 refused or error.
"""

import argparse
import os
import threading
import time
from dataclasses import dataclass
from uuid import UUID, uuid4

from pydantic import SecretStr
from sqlalchemy import delete, func, select
from sqlalchemy.engine import Engine, make_url

from app.core.config import Settings
from app.db.models import Bot, Job, Tenant
from app.db.session import create_db_engine, session_factory
from app.jobs.queue import claim_job, enqueue_job, release_job

# An allowed job type (ck_jobs_type); the check only claims and releases, never runs a handler.
JOB_TYPE = "ingest_batch"


@dataclass(frozen=True)
class LoadResult:
    jobs: int
    workers: int
    seconds: float
    claims: int
    succeeded: int
    attempts_over_one: int

    @property
    def per_second(self) -> float:
        return self.claims / self.seconds if self.seconds > 0 else 0.0

    @property
    def exactly_once(self) -> bool:
        return self.claims == self.jobs == self.succeeded and self.attempts_over_one == 0


def is_throwaway(database_url: str) -> bool:
    name = make_url(database_url).database or ""
    return name.endswith("_test")


def run_load_check(engine: Engine, *, jobs: int, workers: int, settings: Settings) -> LoadResult:
    make_session = session_factory(engine)
    tenant_id: UUID = uuid4()
    with make_session() as db:
        db.add(Tenant(id=tenant_id, name="Load check", slug=f"load-{tenant_id.hex[:8]}"))
        db.flush()
        bot = Bot(tenant_id=tenant_id, id=uuid4(), name="Load check", status="active")
        db.add(bot)
        db.flush()
        for _ in range(jobs):
            enqueue_job(
                db,
                tenant_id=tenant_id,
                bot_id=bot.id,
                job_type=JOB_TYPE,
                payload={"source_ids": []},
                created_by=None,
                settings=settings,
            )
        db.commit()
        bot_id = bot.id

    claims = [0] * workers

    def work(index: int) -> None:
        with make_session() as db:
            while True:
                job = claim_job(db, f"load-{index}", settings)
                if job is None:
                    return
                claims[index] += 1
                release_job(db, job, error=None, settings=settings)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(workers)]
    started = time.perf_counter()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    seconds = time.perf_counter() - started

    with make_session() as db:
        mine = Job.tenant_id == tenant_id
        succeeded = db.scalar(
            select(func.count()).select_from(Job).where(mine, Job.status == "succeeded")
        )
        over_one = db.scalar(select(func.count()).select_from(Job).where(mine, Job.attempts > 1))
        db.execute(delete(Job).where(mine))
        db.execute(delete(Bot).where(Bot.id == bot_id))
        db.execute(delete(Tenant).where(Tenant.id == tenant_id))
        db.commit()
    return LoadResult(
        jobs=jobs,
        workers=workers,
        seconds=seconds,
        claims=sum(claims),
        succeeded=int(succeeded or 0),
        attempts_over_one=int(over_one or 0),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=1000)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args(argv)
    database_url = os.environ.get("DATABASE_URL", "")
    if not database_url:
        print("DATABASE_URL is not set.")
        return 2
    if not is_throwaway(database_url):
        print("Refused: the database name must end in _test (throwaway databases only).")
        return 2
    if args.jobs < 1 or args.workers < 1:
        print("--jobs and --workers must be at least 1.")
        return 2
    settings = Settings.model_construct(
        database_url=SecretStr(database_url),
        job_max_attempts=3,
        job_lease_seconds=300,
        job_backoff_seconds=1,
    )
    engine = create_db_engine(settings)
    try:
        result = run_load_check(engine, jobs=args.jobs, workers=args.workers, settings=settings)
    finally:
        engine.dispose()
    print(
        f"jobs={result.jobs} workers={result.workers} seconds={result.seconds:.2f} "
        f"claims={result.claims} succeeded={result.succeeded} "
        f"per_second={result.per_second:.1f} exactly_once={result.exactly_once}"
    )
    return 0 if result.exactly_once else 1


if __name__ == "__main__":
    raise SystemExit(main())
