"""Phase E load check: a burst of signed webhooks, with racing duplicates, is stored once each
and every message reaches its processor exactly once (mocks only, no Meta calls)."""

import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings, get_settings
from app.db.models import Job, MetaChannelAccount
from app.meta import events
from app.meta.events import MetaEvent
from app.meta.jobs import run_meta_job
from app.meta.webhooks.models import MetaWebhookDelivery
from app.meta.webhooks.processing import JOB_TYPE
from tests.meta_webhook_helpers import dumps, make_account, meta_settings, sign, wa_message

UNIQUE = 120
WORKERS = 8


@pytest.fixture
def meta_client(app: FastAPI) -> Iterator[TestClient]:
    app.dependency_overrides[get_settings] = lambda: meta_settings()
    with TestClient(app) as client:
        yield client


def test_burst_with_racing_duplicates_is_stored_and_processed_once(
    meta_client: TestClient, db: OrmSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_account(db)
    seen: list[str] = []

    def processor(
        db: OrmSession, settings: Settings, account: MetaChannelAccount, event: MetaEvent
    ) -> None:
        seen.append(str(event.payload["message_id"]))

    monkeypatch.setitem(events._PROCESSORS, ("whatsapp", "message"), processor)

    bodies = [dumps(wa_message(wamid=f"wamid.burst.{i}")) for i in range(UNIQUE)]
    # Every body is sent twice, so each duplicate races its original.
    sends = [body for body in bodies for _ in range(2)]

    def post(body: bytes) -> tuple[int, Any]:
        response = meta_client.post(
            "/api/meta/webhook",
            content=body,
            headers={"Content-Type": "application/json", "X-Hub-Signature-256": sign(body)},
        )
        return response.status_code, response.json()

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = list(pool.map(post, sends))
    seconds = time.perf_counter() - started
    print(f"burst: {len(sends)} posts, {WORKERS} threads, {seconds:.2f}s")

    assert {code for code, _ in results} == {200}
    assert sum(1 for _, body in results if body == {"status": "duplicate"}) == UNIQUE

    db.expire_all()
    assert db.scalar(select(func.count()).select_from(MetaWebhookDelivery)) == UNIQUE
    settings = meta_settings()
    for job in db.scalars(select(Job).where(Job.type == JOB_TYPE).order_by(Job.created_at)):
        assert run_meta_job(db, job, settings) is None
    assert sorted(seen) == sorted(f"wamid.burst.{i}" for i in range(UNIQUE))
