"""D2c WhatsApp campaigns: the Many rules not covered by the engine and API tests.

Ported/adapted from Many `test_whatsapp_tasks.py`, `test_whatsapp_outreach_services.py`,
`test_whatsapp_outreach_invariants.py` and `test_whatsapp_phase5.py`: start idempotency and
variable-mapping refusals, never-retried failures (131049, 131048, client-side), daily cap and
health deferrals, the breaker threshold, the atomic claim, health poll and template sync rules,
dry-run zero writes, resume after a flag, cancel, CTWA consent and category rules, and the
single production caller of the template send. Every Meta call goes to a MockGraphTransport.
"""

import ast
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.permissions import TENANT_ROUTE_PERMISSIONS, TENANT_ROUTE_ROLES
from app.db.models import AuditEvent, ChannelConnection, Job, MetaChannelAccount
from app.meta.events import MetaEvent, dispatch
from app.meta.graph.testing import MockGraphTransport
from app.meta.jobs import run_meta_job
from app.meta.registry import load_meta_engine
from app.meta.whatsapp.models import WhatsappConsent
from app.meta.whatsapp_campaigns import engine, policy
from app.meta.whatsapp_campaigns.models import (
    WhatsappCampaign,
    WhatsappCampaignRecipient,
    WhatsappOutreachBucket,
)
from app.meta.whatsapp_campaigns.router import router as campaigns_router
from tests.test_meta_wa_campaigns_engine import (
    contact,
    drain,
    enqueue_start,
    make_campaign,
    recipients,
    run_next,
    sent_ok,
    setup,
)
from tests.test_meta_whatsapp_messaging import graph as graph  # noqa: F401 (fixture)
from tests.test_meta_whatsapp_messaging import meta_settings, native_whatsapp

PREFIX = "/api/v1/tenants/{tenant_id}/meta/whatsapp"
API_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture
def settings() -> Iterator[Settings]:
    load_meta_engine()
    yield meta_settings()


def pending_dispatches(db: Session) -> list[Job]:
    db.expire_all()
    return list(
        db.scalars(
            select(Job).where(Job.type == engine.DISPATCH_JOB, Job.status == "pending")
        ).all()
    )


def bucket(db: Session, account: MetaChannelAccount) -> WhatsappOutreachBucket | None:
    db.expire_all()
    return db.get(WhatsappOutreachBucket, account.id)


def add_recipient(
    db: Session,
    campaign: WhatsappCampaign,
    consent: WhatsappConsent,
    status: str,
    **extra: Any,
) -> WhatsappCampaignRecipient:
    row = WhatsappCampaignRecipient(
        tenant_id=campaign.tenant_id,
        campaign_id=campaign.id,
        consent_id=consent.id,
        wa_id=consent.wa_id,
        status=status,
        **extra,
    )
    db.add(row)
    db.commit()
    return row


def delegate(connection: ChannelConnection) -> None:
    """Hand the connection back to Many (a delegated row needs its Many fields)."""
    connection.mode = "delegated"
    connection.many_base_url = "http://many.invalid"
    connection.secret_ciphertext = "not-a-real-secret"


def run_job(db: Session, settings: Settings, job_type: str, account: MetaChannelAccount) -> Job:
    engine.enqueue_once(
        db,
        settings,
        tenant_id=account.tenant_id,
        job_type=job_type,
        key="account_id",
        value=account.id,
    )
    db.commit()
    job = run_next(db, settings)
    assert job is not None and job.type == job_type
    return job


# --- start ----------------------------------------------------------------------------------


def test_start_is_idempotent_and_queues_one_dispatch(
    app: Any, db: Session, settings: Settings
) -> None:
    _, connection, account = setup(app, db, settings, "war-idem")
    contact(db, connection, "15550001001")
    contact(db, connection, "15550001002", consent="opted_out")
    campaign = make_campaign(db, account)
    enqueue_start(db, settings, campaign)
    assert run_next(db, settings) is not None
    # A second start job (double click, retried job) changes nothing.
    second = Job(
        tenant_id=account.tenant_id,
        type=engine.START_JOB,
        status="running",
        payload={"campaign_id": str(campaign.id)},
    )
    db.add(second)
    db.commit()
    assert run_meta_job(db, second, settings) is None

    db.refresh(campaign)
    assert (campaign.status, campaign.total_recipients) == ("running", 1)
    assert list(recipients(db, campaign)) == ["15550001001"]
    assert len(pending_dispatches(db)) == 1


@pytest.mark.parametrize(
    "mapping,error",
    [
        ({}, "placeholders_mismatch"),
        ({"1": {"source": "contact.unknown"}}, "source_unsupported"),
        ({"1": {"source": "literal", "value": ""}}, "variable_1_unresolved"),
    ],
)
def test_start_refuses_structural_variable_mapping_errors(
    app: Any, db: Session, settings: Settings, mapping: dict[str, Any], error: str
) -> None:
    users, connection, account = setup(app, db, settings, "war-map-" + error[:8])
    contact(db, connection, "15550001011")
    campaign = make_campaign(db, account, variable_mapping=mapping)

    response = users.call(
        "admin",
        "POST",
        PREFIX.format(tenant_id=users.tenant_id) + f"/campaigns/{campaign.id}/start",
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "VARIABLE_MAPPING_INVALID"
    assert error in response.json()["error"]["message"]

    enqueue_start(db, settings, campaign)  # a start job queued earlier still refuses
    job = run_next(db, settings)
    assert job is not None and job.status == "failed" and error in (job.error or "")
    db.refresh(campaign)
    assert campaign.status == "draft"
    assert recipients(db, campaign) == {}


def test_unresolved_value_is_skipped_before_meta(
    app: Any, db: Session, graph: MockGraphTransport, settings: Settings
) -> None:
    _, connection, account = setup(app, db, settings, "war-unresolved")
    contact(db, connection, "15550001021")
    # No display name on the native consent row and no fallback: unresolved for the contact.
    campaign = make_campaign(
        db, account, variable_mapping={"1": {"source": "contact.display_name"}}
    )
    enqueue_start(db, settings, campaign)

    drain(db, settings)

    assert not graph.calls
    row = recipients(db, campaign)["15550001021"]
    assert (row.status, row.error_code) == ("skipped_not_eligible", "variable_unresolved")
    db.refresh(campaign)
    assert (campaign.status, campaign.skipped_count, campaign.sent_count) == ("completed", 1, 0)


def test_authentication_template_is_refused(app: Any, db: Session, settings: Settings) -> None:
    users, _, account = setup(app, db, settings, "war-auth")
    campaign = make_campaign(db, account, template_category="authentication")
    response = users.call(
        "admin",
        "POST",
        PREFIX.format(tenant_id=users.tenant_id) + f"/campaigns/{campaign.id}/start",
    )
    assert response.json()["error"]["code"] == "TEMPLATE_CATEGORY_UNSUPPORTED"
    enqueue_start(db, settings, campaign)
    job = run_next(db, settings)
    assert job is not None and job.error == "template_category_unsupported"


# --- failures that are never retried -------------------------------------------------------


@pytest.mark.parametrize("kind", ["meta_131049", "not_json_502"])
def test_definite_and_unknown_failures_are_never_retried(
    app: Any, db: Session, graph: MockGraphTransport, settings: Settings, kind: str
) -> None:
    _, connection, account = setup(app, db, settings, "war-noretry-" + kind[:6])
    contact(db, connection, "15550001031")
    campaign = make_campaign(db, account)
    enqueue_start(db, settings, campaign)
    if kind == "meta_131049":
        graph.reply({"error": {"code": 131049, "message": "Ecosystem limit"}}, status_code=400)
    else:
        graph.reply_not_json(status_code=502)

    drain(db, settings)

    row = recipients(db, campaign)["15550001031"]
    assert (row.status, row.attempts) == ("failed", 0)
    if kind == "meta_131049":
        assert row.error_code != policy.OUTCOME_UNKNOWN
        assert row.error_message == "meta code 131049"
    else:
        assert row.error_code == policy.OUTCOME_UNKNOWN
    assert len(graph.calls) == 1
    assert pending_dispatches(db) == []
    db.refresh(campaign)
    assert (campaign.status, campaign.failed_count) == ("completed", 1)


def test_131048_closes_the_account_gate_and_is_never_retried(
    app: Any, db: Session, graph: MockGraphTransport, settings: Settings
) -> None:
    _, connection, account = setup(app, db, settings, "war-spam")
    contact(db, connection, "15550001041")
    contact(db, connection, "15550001042")
    campaign = make_campaign(db, account)
    enqueue_start(db, settings, campaign)
    graph.reply({"error": {"code": 131048, "message": "Spam rate limit"}}, status_code=400)

    run_next(db, settings)  # start
    run_next(db, settings)  # dispatch: first send hits 131048, the batch stops

    assert len(graph.calls) == 1
    rows = recipients(db, campaign)
    first = str(graph.calls[0].json["to"])
    other = ({"15550001041", "15550001042"} - {first}).pop()
    assert (rows[first].status, rows[first].attempts) == ("failed", 0)
    assert rows[other].status == "pending"
    gate = bucket(db, account)
    assert gate is not None and gate.defer_reason == "131048"
    assert gate.defer_until is not None and gate.defer_until > datetime.now(UTC) + timedelta(
        minutes=10
    )
    deferred = pending_dispatches(db)
    assert len(deferred) == 1 and deferred[0].run_at > datetime.now(UTC) + timedelta(minutes=10)
    assert run_next(db, settings, due_only=True) is None


def test_claim_requires_pending_status(app: Any, db: Session, settings: Settings) -> None:
    _, connection, account = setup(app, db, settings, "war-claim")
    consent = contact(db, connection, "15550001051")
    campaign = make_campaign(db, account, status="running")
    row = add_recipient(db, campaign, consent, "sent")
    assert engine._claim(db, row, datetime.now(UTC)) is False
    db.rollback()
    row.status = "pending"
    db.commit()
    assert engine._claim(db, row, datetime.now(UTC)) is True
    assert engine._claim(db, row, datetime.now(UTC)) is False  # a second worker loses
    db.commit()


# --- deferrals --------------------------------------------------------------------------------


def test_daily_cap_defers_the_batch_once_until_capacity_frees(
    app: Any, db: Session, graph: MockGraphTransport, settings: Settings
) -> None:
    _, connection, account = setup(app, db, settings, "war-cap")
    policy.update_account_settings(account, outreach_daily_cap=1)
    db.commit()
    for wa_id in ("15550001061", "15550001062", "15550001063"):
        contact(db, connection, wa_id)
    campaign = make_campaign(db, account)
    enqueue_start(db, settings, campaign)
    sent_ok(graph, 1)

    run_next(db, settings, due_only=True)  # start
    run_next(db, settings, due_only=True)  # dispatch: one send, then the cap is reached

    assert len(graph.calls) == 1
    assert sorted(row.status for row in recipients(db, campaign).values()) == [
        "pending",
        "pending",
        "sent",
    ]
    gate = bucket(db, account)
    assert gate is not None and gate.defer_reason == "daily_cap_reached"
    deferred = pending_dispatches(db)
    assert len(deferred) == 1  # one deferred dispatch for the whole batch
    assert deferred[0].run_at > datetime.now(UTC) + timedelta(hours=23)
    assert run_next(db, settings, due_only=True) is None


def test_stale_health_defers_without_sending(
    app: Any, db: Session, graph: MockGraphTransport, settings: Settings
) -> None:
    _, connection, account = setup(app, db, settings, "war-stale")
    contact(db, connection, "15550001071")
    campaign = make_campaign(db, account)
    enqueue_start(db, settings, campaign)
    run_next(db, settings)  # start (health fresh)
    policy.update_account_settings(
        account, health_checked_at=datetime.now(UTC) - timedelta(hours=2)
    )
    db.commit()

    run_next(db, settings)  # dispatch

    assert not graph.calls
    assert recipients(db, campaign)["15550001071"].status == "pending"
    gate = bucket(db, account)
    assert gate is not None and gate.defer_reason == "health_stale"
    assert len(pending_dispatches(db)) == 1


def test_outcome_unknown_counts_toward_the_daily_cap(
    app: Any, db: Session, settings: Settings
) -> None:
    _, connection, account = setup(app, db, settings, "war-capcount")
    campaign = make_campaign(db, account, status="running")
    now = datetime.now(UTC)
    unknown = contact(db, connection, "15550001081")
    known = contact(db, connection, "15550001082")
    add_recipient(
        db, campaign, unknown, "failed", error_code=policy.OUTCOME_UNKNOWN, reserved_at=now
    )
    add_recipient(
        db, campaign, known, "failed", error_code="recipient_unreachable", reserved_at=now
    )
    db.refresh(account)
    assert policy.daily_recipient_count(db, account, now) == 1


# --- breaker, paused, cancelled -------------------------------------------------------------


def test_circuit_breaker_uses_a_strict_greater_than_threshold(
    app: Any, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(engine, "BREAKER_WINDOW", 4)
    monkeypatch.setattr(engine, "BREAKER_FAILURE_THRESHOLD", 0.25)
    _, connection, account = setup(app, db, settings, "war-breaker")
    campaign = make_campaign(db, account, status="running")
    now = datetime.now(UTC)
    statuses = ["failed", "sent", "sent", "sent"]
    for index, status in enumerate(statuses):
        consent = contact(db, connection, f"1555000109{index}")
        add_recipient(db, campaign, consent, status, sent_at=now - timedelta(seconds=index))
    assert engine.should_pause_campaign(db, campaign) is False  # 1/4 == 0.25: not above
    assert campaign.status == "running"

    consent = contact(db, connection, "15550001099")
    add_recipient(db, campaign, consent, "failed", sent_at=now + timedelta(seconds=1))
    assert engine.should_pause_campaign(db, campaign) is True  # latest 4: 2 failed
    assert (campaign.status, campaign.paused_reason) == ("paused", "circuit_breaker")


def test_breaker_paused_and_cancelled_campaigns_send_nothing(
    app: Any, db: Session, graph: MockGraphTransport, settings: Settings
) -> None:
    users, connection, account = setup(app, db, settings, "war-stopped")
    paused = make_campaign(db, account, status="paused", paused_reason="circuit_breaker")
    running = make_campaign(db, account, name="Running", status="running")
    add_recipient(db, paused, contact(db, connection, "15550001101"), "pending")
    pending = add_recipient(db, running, contact(db, connection, "15550001102"), "pending")
    for campaign in (paused, running):
        engine.schedule_dispatch(db, settings, campaign)
    db.commit()

    cancelled = users.call(
        "admin",
        "POST",
        PREFIX.format(tenant_id=users.tenant_id) + f"/campaigns/{running.id}/cancel",
    )
    assert cancelled.json()["status"] == "cancelled"
    drain(db, settings)

    assert not graph.calls
    db.refresh(pending)
    assert pending.status == "pending"  # cancel leaves pending recipients as they are
    assert recipients(db, paused)["15550001101"].status == "pending"


# --- reaper and roll-up ---------------------------------------------------------------------


def test_reaper_and_rollup_complete_the_campaign(app: Any, db: Session, settings: Settings) -> None:
    _, connection, account = setup(app, db, settings, "war-reap")
    campaign = make_campaign(db, account, status="running")
    now = datetime.now(UTC)
    add_recipient(db, campaign, contact(db, connection, "15550001111"), "sent", sent_at=now)
    add_recipient(
        db,
        campaign,
        contact(db, connection, "15550001112"),
        "sending",
        reserved_at=now - timedelta(minutes=30),
    )
    engine.rollup_campaigns(db, settings)
    db.refresh(campaign)
    assert campaign.status == "running"  # a send is still outstanding

    assert engine.reap_stale_sends(db, settings) == 1
    engine.rollup_campaigns(db, settings)
    db.refresh(campaign)
    assert campaign.status == "completed" and campaign.completed_at is not None
    assert (campaign.sent_count, campaign.failed_count) == (1, 1)


# --- health poll and template sync ----------------------------------------------------------


def test_green_poll_clears_gates_but_never_unpauses_outreach(
    app: Any, db: Session, graph: MockGraphTransport, settings: Settings
) -> None:
    _, _, account = setup(app, db, settings, "war-green")
    before = datetime.now(UTC) - timedelta(minutes=5)
    policy.update_account_settings(
        account,
        outreach_paused=True,
        outreach_paused_reason="manual",
        outreach_paused_at=before,
        health_checked_at=before,
    )
    engine.set_account_gate(db, account, "quality_red", 900, datetime.now(UTC))
    db.commit()
    graph.reply({"data": [{"id": account.external_id, "quality_rating": "GREEN"}]})

    run_job(db, settings, engine.HEALTH_JOB, account)

    db.refresh(account)
    health = policy.account_health(account)
    assert health.outreach_paused and health.outreach_paused_reason == "manual"
    assert health.quality_rating == "GREEN"
    assert health.health_checked_at is not None and health.health_checked_at > before
    gate = bucket(db, account)
    assert gate is not None and gate.defer_until is None


def test_failed_health_poll_leaves_the_timestamp_unchanged(
    app: Any, db: Session, graph: MockGraphTransport, settings: Settings
) -> None:
    _, _, account = setup(app, db, settings, "war-pollfail")
    before = policy.account_health(account).health_checked_at
    graph.reply({"error": {"code": 2, "message": "Service unavailable"}}, status_code=500)

    run_job(db, settings, engine.HEALTH_JOB, account)

    db.refresh(account)
    assert policy.account_health(account).health_checked_at == before


def test_tier_drop_pauses_outreach(
    app: Any, db: Session, graph: MockGraphTransport, settings: Settings
) -> None:
    _, _, account = setup(app, db, settings, "war-tier")
    policy.update_account_settings(account, messaging_limit_tier="TIER_10K")
    db.commit()
    campaign = make_campaign(db, account, status="running")
    graph.reply(
        {
            "data": [
                {
                    "id": account.external_id,
                    "quality_rating": "YELLOW",
                    "messaging_limit_tier": "TIER_1K",
                }
            ]
        }
    )
    run_job(db, settings, engine.HEALTH_JOB, account)
    db.refresh(account)
    assert policy.account_health(account).outreach_paused_reason == "messaging_limit_tier_dropped"
    db.refresh(campaign)
    assert (campaign.status, campaign.paused_reason) == ("paused", "account_health")


def test_scheduled_fan_out_skips_disconnected_and_delegated_accounts(
    app: Any, db: Session, settings: Settings
) -> None:
    _, _, live = setup(app, db, settings, "war-fan-live")
    _, _, gone = native_whatsapp(
        app, db, prefix="war-fan-gone", phone="100200501", settings=settings
    )
    _, delegated_conn, delegated = native_whatsapp(
        app, db, prefix="war-fan-deleg", phone="100200502", settings=settings
    )
    gone_row = db.get(MetaChannelAccount, gone.id)
    assert gone_row is not None
    gone_row.status = "disconnected"
    connection = db.get(ChannelConnection, delegated_conn.id)
    assert connection is not None
    delegate(connection)
    db.commit()

    for job_type in (engine.TEMPLATE_JOB, engine.HEALTH_JOB):
        engine._fan_out(job_type)(db, settings)
        engine._fan_out(job_type)(db, settings)  # idempotent while pending
        jobs = db.scalars(select(Job).where(Job.type == job_type)).all()
        assert [job.payload["account_id"] for job in jobs] == [str(live.id)]
        assert jobs[0].tenant_id == live.tenant_id
    assert delegated.id != live.id


def test_template_sync_marks_a_deleted_template_missing_and_start_refuses(
    app: Any, db: Session, graph: MockGraphTransport, settings: Settings
) -> None:
    _, _, account = setup(app, db, settings, "war-missing")
    campaign = make_campaign(db, account)
    graph.reply({"data": [{"name": "other", "language": "en_US", "status": "APPROVED"}]})
    run_job(db, settings, engine.TEMPLATE_JOB, account)
    db.refresh(campaign)
    assert campaign.template_status == "missing"
    enqueue_start(db, settings, campaign)
    job = run_next(db, settings)
    assert job is not None and job.error == "template_not_approved"


# --- dry run, resume, outreach settings -------------------------------------------------------


def _counts(db: Session) -> dict[str, int]:
    db.expire_all()
    return {
        "recipients": int(db.scalar(select(func.count(WhatsappCampaignRecipient.id))) or 0),
        "jobs": int(db.scalar(select(func.count(Job.id))) or 0),
        "audit": int(db.scalar(select(func.count(AuditEvent.id))) or 0),
        "consent": int(db.scalar(select(func.count(WhatsappConsent.id))) or 0),
    }


def test_dry_run_writes_nothing_and_splits_terminal_from_deferrable(
    app: Any, db: Session, settings: Settings
) -> None:
    users, connection, account = setup(app, db, settings, "war-dry")
    contact(db, connection, "15550001121")
    contact(db, connection, "15550001122", consent="opted_out")
    campaign = make_campaign(db, account)
    path = PREFIX.format(tenant_id=users.tenant_id) + f"/campaigns/{campaign.id}/dry-run"
    before = _counts(db)

    result = users.call("admin", "POST", path, json={}).json()

    assert _counts(db) == before
    assert result["eligible"] == 1
    assert result["terminal_skips"]["reasons"] == {"contact_opted_out": 1}
    assert result["deferrable_blocks"]["count"] == 0
    assert result["estimated_days_to_finish"] == 1

    # Health gone RED: the eligible contact becomes a deferrable block, not a terminal skip.
    policy.update_account_settings(account, quality_rating="RED")
    db.commit()
    blocked = users.call("admin", "POST", path, json={}).json()
    assert blocked["eligible"] == 0
    assert blocked["deferrable_blocks"]["reasons"] == {"quality_red": 1}
    assert blocked["terminal_skips"]["reasons"] == {"contact_opted_out": 1}


def test_flagged_resume_requires_a_new_successful_health_poll(
    app: Any, db: Session, graph: MockGraphTransport, settings: Settings
) -> None:
    users, connection, account = setup(app, db, settings, "war-flag")
    contact(db, connection, "15550001131")
    campaign = make_campaign(db, account)
    enqueue_start(db, settings, campaign)
    run_next(db, settings)  # start -> running, dispatch queued
    db.query(Job).filter(Job.type == engine.DISPATCH_JOB).delete()
    db.commit()
    assert (
        dispatch(
            db,
            settings,
            MetaEvent(
                platform="whatsapp",
                kind="phone_quality",
                external_account_id=account.parent_external_id or "",
                event_key="war-flag-1",
                payload={"display_phone_number": "", "event": "FLAGGED"},
            ),
        )
        == "processed"
    )
    db.commit()
    db.refresh(campaign)
    assert (campaign.status, campaign.paused_reason) == ("paused", "account_health")
    path = PREFIX.format(tenant_id=users.tenant_id) + f"/campaigns/{campaign.id}/resume"

    early = users.call("admin", "POST", path, json={"note": "too soon"})
    assert (early.status_code, early.json()["error"]["code"]) == (409, "HEALTH_UNCONFIRMED")
    assert users.call("admin", "POST", path, json={"note": ""}).status_code == 422

    graph.reply({"data": [{"id": account.external_id, "quality_rating": "GREEN"}]})
    run_job(db, settings, engine.HEALTH_JOB, account)
    resumed = users.call("admin", "POST", path, json={"note": "poll confirmed"})
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["status"] == "running"
    db.refresh(account)
    health = policy.account_health(account)
    assert not health.outreach_paused and health.outreach_paused_at is None
    assert len(pending_dispatches(db)) == 1
    audit = db.scalars(
        select(AuditEvent).where(AuditEvent.action == "meta_whatsapp_campaign.status_changed")
    ).all()
    assert [row.target_id for row in audit] == [str(campaign.id)]

    # Health gone stale while paused again: resume is refused with the stale reason.
    paused = users.call("admin", "POST", path.replace("/resume", "/pause"))
    assert paused.json()["status"] == "paused"
    policy.update_account_settings(
        account, health_checked_at=datetime.now(UTC) - timedelta(hours=2)
    )
    db.commit()
    stale = users.call("admin", "POST", path, json={"note": "stale"})
    assert stale.json()["error"]["code"] == "HEALTH_STALE"


def test_restricting_account_update_pauses_outreach_and_campaigns(
    app: Any, db: Session, settings: Settings
) -> None:
    _, _, account = setup(app, db, settings, "war-acctupd")
    campaign = make_campaign(db, account, status="running")

    def event(name: str) -> MetaEvent:
        return MetaEvent(
            platform="whatsapp",
            kind="account_update",
            external_account_id=account.parent_external_id or "",
            event_key=f"war-acct-{name}",
            payload={"field": "account_update", "raw": {"event": name}},
        )

    assert dispatch(db, settings, event("VERIFIED_ACCOUNT")) == "processed"
    db.commit()
    db.refresh(account)
    assert not policy.account_health(account).outreach_paused
    assert (account.settings or {})["last_account_update_event"] == "VERIFIED_ACCOUNT"

    assert dispatch(db, settings, event("DISABLED_UPDATE")) == "processed"
    db.commit()
    db.refresh(account)
    health = policy.account_health(account)
    assert health.outreach_paused
    assert health.outreach_paused_reason == "account_update_disabled_update"
    db.refresh(campaign)
    assert (campaign.status, campaign.paused_reason) == ("paused", "account_health")


def test_ctwa_entry_is_temporary_consent_and_utility_needs_attestation(
    app: Any, db: Session, settings: Settings
) -> None:
    _, connection, account = setup(app, db, settings, "war-ctwa")
    now = datetime.now(UTC)
    entry = contact(db, connection, "15550001141", consent="unknown")
    entry.free_entry_expires_at = now + timedelta(hours=24)
    db.commit()
    campaign = make_campaign(db, account, status="running")

    def decide() -> policy.SendDecision:
        db.refresh(account)
        return policy.evaluate_can_send(
            db, campaign=campaign, account=account, consent=entry, recipient=None, now=now
        )

    assert decide().reason_code == "marketing_consent_required"
    policy.update_account_settings(account, ctwa_counts_as_consent=True)
    db.commit()
    assert decide().allowed
    entry.free_entry_expires_at = now - timedelta(seconds=1)
    db.commit()
    assert decide().reason_code == "marketing_consent_required"

    campaign.template_category = "utility"
    db.commit()
    refused = decide()
    assert (refused.reason_code, refused.deferrable) == (
        "transactional_attestation_required",
        False,
    )
    policy.update_account_settings(account, transactional_utility_attested=True)
    db.commit()
    assert decide().allowed


def test_health_response_exposes_the_current_outreach_settings(
    app: Any, db: Session, settings: Settings
) -> None:
    users, _, account = setup(app, db, settings, "war-settings")
    root = PREFIX.format(tenant_id=users.tenant_id)
    patched = users.call(
        "admin",
        "PATCH",
        root + f"/outreach-settings/{account.id}",
        json={"transactional_utility_attested": True, "outreach_daily_cap": 77},
    )
    assert patched.status_code == 200, patched.text
    item = users.call("viewer", "GET", root + "/health").json()["items"][0]
    assert (item["transactional_utility_attested"], item["daily_cap"]) == (True, 77)
    assert item["ctwa_counts_as_consent"] is False
    assert item["blocked_reason"] is None
    assert (
        users.call(
            "admin",
            "PATCH",
            root + f"/outreach-settings/{account.id}",
            json={"outreach_daily_cap": 0},
        ).status_code
        == 422
    )
    audit = db.scalar(
        select(AuditEvent).where(AuditEvent.action == "meta_whatsapp.outreach_settings_updated")
    )
    assert audit is not None and audit.target_id == str(account.id)


def test_manual_refresh_polls_one_account_only(
    app: Any, db: Session, graph: MockGraphTransport, settings: Settings
) -> None:
    users, _, account = setup(app, db, settings, "war-refresh")
    root = PREFIX.format(tenant_id=users.tenant_id)
    assert users.call("admin", "POST", root + f"/health/{account.id}/refresh").status_code == 202
    jobs = db.scalars(select(Job).where(Job.type == engine.HEALTH_JOB)).all()
    assert [job.payload for job in jobs] == [{"account_id": str(account.id)}]
    graph.reply({"data": [{"id": account.external_id, "quality_rating": "GREEN"}]})
    assert run_next(db, settings) is not None
    assert [call.path for call in graph.calls] == ["/900800/phone_numbers"]


# --- invariants (Many test_whatsapp_outreach_invariants.py) ---------------------------------


def test_template_send_has_only_the_approved_production_callers() -> None:
    """The campaign sender (D2c) and the admin test send (D2b); nothing else sends templates."""
    callers: list[str] = []
    for path in sorted((API_DIR / "app").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "send_template_message"
            ):
                callers.append(str(path.relative_to(API_DIR)))
    assert callers == [
        "app/meta/whatsapp_campaigns/engine.py",
        "app/meta/whatsapp_outreach/template_send.py",
    ]


def test_every_campaign_route_declares_role_and_permission() -> None:
    routes = {
        (method, route.path)
        for route in campaigns_router.routes
        for method in getattr(route, "methods", set())
    }
    assert len(routes) == 13
    for key in routes:
        assert key in TENANT_ROUTE_ROLES, key
        assert key in TENANT_ROUTE_PERMISSIONS, key
        expected = "campaigns.read" if key[0] == "GET" else "campaigns.run"
        assert TENANT_ROUTE_PERMISSIONS[key] == expected, key


def test_jobs_skip_a_delegated_connection(
    app: Any, db: Session, graph: MockGraphTransport, settings: Settings
) -> None:
    _, connection, account = setup(app, db, settings, "war-deleg-job")
    row = db.get(ChannelConnection, connection.id)
    assert row is not None
    delegate(row)
    db.commit()
    run_job(db, settings, engine.HEALTH_JOB, account)
    run_job(db, settings, engine.TEMPLATE_JOB, account)
    assert not graph.calls


def test_template_used_by_an_unfinished_campaign_cannot_be_deleted(
    app: Any, db: Session, settings: Settings
) -> None:
    from app.meta.whatsapp_campaigns.template_use import template_used_by_unfinished_campaign
    from app.meta.whatsapp_outreach import template_service
    from app.meta.whatsapp_outreach.models import WhatsappTemplate

    load_meta_engine()
    assert template_used_by_unfinished_campaign in template_service.in_use_checks
    _, connection, account = setup(app, db, settings, "war-tuse")
    _, other_connection, other_account = native_whatsapp(
        app, db, prefix="war-tuse-b", phone="100200399", settings=settings
    )

    def template(conn: ChannelConnection, tenant_id: Any, name: str) -> WhatsappTemplate:
        return WhatsappTemplate(tenant_id=tenant_id, connection_id=conn.id, name=name)

    campaign = make_campaign(db, account, status="paused", template_name="spring_offer")
    mine = template(connection, account.tenant_id, "spring_offer")
    assert template_service.template_in_use(db, mine)  # any language of the name counts
    assert not template_service.template_in_use(db, template(connection, account.tenant_id, "x"))
    # Same name on tenant B's number is not blocked by tenant A's campaign.
    theirs = template(other_connection, other_account.tenant_id, "spring_offer")
    assert not template_service.template_in_use(db, theirs)
    for finished in ("completed", "cancelled", "failed"):
        campaign.status = finished
        db.commit()
        assert not template_service.template_in_use(db, mine)
