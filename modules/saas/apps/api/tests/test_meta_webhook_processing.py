"""`meta_webhook_process` job (ported from Many `test_webhook_processing.py` and
`test_webhook_object_dispatch.py`; adds tenant A/B isolation)."""

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.db.models import Job, MetaChannelAccount
from app.meta import events
from app.meta.events import MetaEvent
from app.meta.jobs import enqueue_meta_job, run_meta_job
from app.meta.registry import load_meta_engine
from app.meta.webhooks.models import MetaWebhookDelivery
from app.meta.webhooks.processing import JOB_TYPE
from app.meta.webhooks.storage import store_delivery
from tests.meta_webhook_helpers import dumps, make_account, meta_settings, wa_message

Seen = list[tuple[Any, str, str]]


@pytest.fixture
def seen(monkeypatch: pytest.MonkeyPatch) -> Iterator[Seen]:
    """A test processor for WhatsApp messages; restored after the test."""
    calls: Seen = []

    def processor(
        db: OrmSession, settings: Settings, account: MetaChannelAccount, event: MetaEvent
    ) -> None:
        calls.append((account.tenant_id, event.external_account_id, event.payload["message_id"]))

    monkeypatch.setitem(events._PROCESSORS, ("whatsapp", "message"), processor)
    yield calls


def _store(db: OrmSession, payload: dict[str, Any]) -> None:
    store_delivery(db, meta_settings(), payload, dumps(payload))


def _run_jobs(db: OrmSession, settings: Settings | None = None) -> list[str | None]:
    settings = settings or meta_settings()
    results = []
    for job in db.scalars(select(Job).where(Job.type == JOB_TYPE).order_by(Job.created_at)):
        results.append(run_meta_job(db, job, settings))
    return results


def _rows(db: OrmSession) -> list[MetaWebhookDelivery]:
    db.expire_all()
    return list(db.scalars(select(MetaWebhookDelivery)))


def test_routed_change_reaches_its_processor_once(db: OrmSession, seen: Seen) -> None:
    account = make_account(db)
    _store(db, wa_message())
    assert _run_jobs(db) == [None]
    assert seen == [(account.tenant_id, "phone-1", "wamid.1")]
    (row,) = _rows(db)
    assert (row.status, row.attempts, row.error) == ("processed", 1, None)
    assert row.processed_at is not None
    # Running the same job again (a retry or a recovery re-enqueue) does nothing.
    assert _run_jobs(db) == [None]
    assert len(seen) == 1


def test_event_for_tenant_a_never_reaches_tenant_b(db: OrmSession, seen: Seen) -> None:
    account_a = make_account(db, external_id="phone-a")
    account_b = make_account(db, external_id="phone-b")
    _store(db, wa_message(phone_number_id="phone-a", wamid="wamid.a"))
    _store(db, wa_message(phone_number_id="phone-b", wamid="wamid.b"))
    row_a = next(row for row in _rows(db) if row.tenant_id == account_a.tenant_id)
    # A forged job for tenant B naming tenant A's row touches nothing.
    forged = enqueue_meta_job(
        db,
        tenant_id=account_b.tenant_id,
        job_type=JOB_TYPE,
        payload={"delivery_ids": [str(row_a.id)]},
        settings=meta_settings(),
    )
    db.commit()
    assert run_meta_job(db, forged, meta_settings()) is None
    assert seen == []
    assert {row.status for row in _rows(db)} == {"received"}
    _run_jobs(db)
    assert sorted(seen) == sorted(
        [
            (account_a.tenant_id, "phone-a", "wamid.a"),
            (account_b.tenant_id, "phone-b", "wamid.b"),
        ]
    )


def test_account_moved_to_another_tenant_is_unrouted(db: OrmSession, seen: Seen) -> None:
    old = make_account(db, external_id="phone-x")
    _store(db, wa_message(phone_number_id="phone-x"))
    old.status = "disconnected"
    db.commit()
    make_account(db, external_id="phone-x")  # reconnected by a different organization
    _run_jobs(db)
    assert seen == []
    (row,) = _rows(db)
    assert row.status == "unrouted" and row.tenant_id == old.tenant_id


def test_change_without_processor_is_ignored(
    db: OrmSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Every message kind has a processor now, so take this one away for the test.
    load_meta_engine()
    monkeypatch.delitem(events._PROCESSORS, ("whatsapp", "message"))
    make_account(db)
    _store(db, wa_message())
    _run_jobs(db)
    assert _rows(db)[0].status == "ignored"


def test_failing_processor_marks_only_that_change_failed(
    db: OrmSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_account(db)
    calls: list[str] = []

    def processor(
        db: OrmSession, settings: Settings, account: MetaChannelAccount, event: MetaEvent
    ) -> None:
        calls.append(event.payload["message_id"])
        if event.payload["message_id"] == "wamid.bad":
            raise RuntimeError("PRIVATE-BODY should never be stored")

    monkeypatch.setitem(events._PROCESSORS, ("whatsapp", "message"), processor)
    payload = wa_message(wamid="wamid.bad")
    payload["entry"].append(wa_message(wamid="wamid.good")["entry"][0])
    _store(db, payload)
    assert _run_jobs(db) == [None]
    statuses = {
        row.payload["message_id"]: (row.status, row.error) for row in _rows(db) if row.payload
    }
    assert statuses == {"wamid.bad": ("failed", "RuntimeError"), "wamid.good": ("processed", None)}


def test_flag_off_jobs_do_not_run(db: OrmSession, seen: Seen) -> None:
    make_account(db)
    _store(db, wa_message())
    off = meta_settings(meta_native_enabled=False)
    assert _run_jobs(db, off) == ["META_NATIVE_ENABLED is off; Meta jobs do not run."]
    assert seen == [] and _rows(db)[0].status == "received"


def test_invalid_job_payload_fails_cleanly(db: OrmSession) -> None:
    account = make_account(db)
    for payload in ({}, {"delivery_ids": ["not-a-uuid"]}):
        job = enqueue_meta_job(
            db,
            tenant_id=account.tenant_id,
            job_type=JOB_TYPE,
            payload=payload,
            settings=meta_settings(),
        )
        assert run_meta_job(db, job, meta_settings()) == "Invalid job payload."
