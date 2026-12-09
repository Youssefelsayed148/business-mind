"""Phase E: the jobs-queue load check runs every job exactly once and cleans up after itself."""

from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.models import Job, Tenant
from scripts import jobs_load_check
from scripts.jobs_load_check import is_throwaway, run_load_check


def test_parallel_workers_run_each_job_exactly_once_and_rows_are_removed(
    engine: Engine, db: Session
) -> None:
    settings = Settings.model_construct(
        job_max_attempts=3, job_lease_seconds=300, job_backoff_seconds=1
    )
    result = run_load_check(engine, jobs=60, workers=4, settings=settings)
    assert result.claims == 60
    assert result.succeeded == 60
    assert result.exactly_once
    assert db.scalar(select(func.count()).select_from(Job)) == 0
    assert db.scalar(select(func.count()).select_from(Tenant)) == 0


def test_only_throwaway_databases_are_accepted(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    assert is_throwaway("postgresql://u@h:5432/bm_load_test")
    assert not is_throwaway("postgresql://u@h:5432/business_mind")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u@h:5432/business_mind")
    assert jobs_load_check.main(["--jobs", "5"]) == 2
    assert "Refused" in capsys.readouterr().out
    monkeypatch.delenv("DATABASE_URL")
    assert jobs_load_check.main([]) == 2
