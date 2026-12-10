"""D2c WhatsApp campaigns: start, batch dispatch, consent, rate limits, breaker, reaper,
roll-up, health poll, template sync and schedule registration.

Ported/adapted from Many `test_whatsapp_tasks.py`, `test_outreach_service.py` and
`test_whatsapp_campaign_dispatch.py`. Every Meta call goes to a MockGraphTransport; no network.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.models import ChannelConnection, ChannelEvent, Job, MetaChannelAccount
from app.meta import scheduling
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
from tests.helpers import TenantUsers
from tests.test_meta_whatsapp_messaging import graph as graph  # noqa: F401 (fixture)
from tests.test_meta_whatsapp_messaging import meta_settings, native_whatsapp

PREFIX = "/api/v1/tenants/{tenant_id}/meta/whatsapp"
BODY = [{"type": "BODY", "text": "Hello {{1}}, our offer is live."}]
MAPPING = {"1": {"source": "contact.display_name", "fallback": "friend"}}
CAMPAIGN_JOBS = (engine.START_JOB, engine.DISPATCH_JOB, engine.TEMPLATE_JOB, engine.HEALTH_JOB)


@pytest.fixture
def settings() -> Iterator[Settings]:
    load_meta_engine()
    yield meta_settings()


def healthy(db: Session, account: MetaChannelAccount, **extra: Any) -> None:
    policy.update_account_settings(
        account, quality_rating="GREEN", health_checked_at=datetime.now(UTC), **extra
    )
    db.commit()


def contact(
    db: Session, connection: ChannelConnection, wa_id: str, consent: str = "opted_in"
) -> WhatsappConsent:
    row = WhatsappConsent(
        tenant_id=connection.tenant_id,
        connection_id=connection.id,
        wa_id=wa_id,
        marketing_consent=consent,
    )
    db.add(row)
    db.commit()
    return row


def make_campaign(
    db: Session, account: MetaChannelAccount, *, throttle: int = 60, **extra: Any
) -> WhatsappCampaign:
    values: dict[str, Any] = {
        "name": "Spring offer",
        "status": "draft",
        "template_name": "spring_offer",
        "template_language": "en_US",
        "template_category": "marketing",
        "template_status": "approved",
        "template_components": BODY,
        "variable_mapping": MAPPING,
        "throttle_per_minute": throttle,
    }
    values.update(extra)
    campaign = WhatsappCampaign(tenant_id=account.tenant_id, account_id=account.id, **values)
    db.add(campaign)
    db.commit()
    return campaign


def enqueue_start(db: Session, settings: Settings, campaign: WhatsappCampaign) -> None:
    engine.enqueue_once(
        db,
        settings,
        tenant_id=campaign.tenant_id,
        job_type=engine.START_JOB,
        key="campaign_id",
        value=campaign.id,
    )
    db.commit()


def run_next(db: Session, settings: Settings, *, due_only: bool = False) -> Job | None:
    """Claim and run the oldest pending campaign job the way the worker does."""
    statement = select(Job).where(Job.type.in_(CAMPAIGN_JOBS), Job.status == "pending")
    if due_only:
        statement = statement.where(Job.run_at <= datetime.now(UTC))
    job = db.scalar(statement.order_by(Job.run_at, Job.created_at).limit(1))
    if job is None:
        return None
    job.status, job.attempts = "running", job.attempts + 1
    db.commit()
    error = run_meta_job(db, job, settings)
    db.refresh(job)
    job.status, job.error = ("failed", error) if error else ("succeeded", None)
    db.commit()
    return job


def drain(db: Session, settings: Settings, *, limit: int = 20) -> list[Job]:
    ran: list[Job] = []
    while len(ran) < limit and (job := run_next(db, settings)) is not None:
        ran.append(job)
    return ran


def recipients(db: Session, campaign: WhatsappCampaign) -> dict[str, WhatsappCampaignRecipient]:
    db.expire_all()
    rows = db.scalars(
        select(WhatsappCampaignRecipient).where(
            WhatsappCampaignRecipient.campaign_id == campaign.id
        )
    ).all()
    return {row.wa_id: row for row in rows}


def sent_ok(graph: MockGraphTransport, count: int, prefix: str = "wamid.ok") -> None:
    for index in range(count):
        graph.reply({"messages": [{"id": f"{prefix}{index}"}]})


def setup(
    app: Any, db: Session, settings: Settings, prefix: str
) -> tuple[TenantUsers, ChannelConnection, MetaChannelAccount]:
    users, connection, account = native_whatsapp(app, db, prefix=prefix, settings=settings)
    healthy(db, account)
    return users, connection, account


def test_schedules_jobs_and_processors_register(settings: Settings) -> None:
    names = set(scheduling.registered())
    assert {
        "meta_whatsapp_health_poll",
        "meta_whatsapp_template_sync",
        "meta_whatsapp_stale_send_reaper",
        "meta_whatsapp_campaign_rollup",
        "meta_whatsapp_campaign_watchdog",
    } <= names
    intervals = {s.name: s.interval_seconds for s in engine.SCHEDULES}
    assert intervals["meta_whatsapp_health_poll"] == 900
    assert intervals["meta_whatsapp_template_sync"] == 3600
    from app.meta.events import registered_kinds
    from app.meta.jobs import _HANDLERS

    assert {engine.START_JOB, engine.DISPATCH_JOB, engine.HEALTH_JOB, engine.TEMPLATE_JOB} <= set(
        _HANDLERS
    )
    assert {
        ("whatsapp", "template_status"),
        ("whatsapp", "phone_quality"),
        ("whatsapp", "account_update"),
    } <= registered_kinds()


def test_campaign_to_three_contacts_runs_in_batches_and_fills_stats(
    app: Any,
    db: Session,
    graph: MockGraphTransport,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(engine, "DISPATCH_BATCH_SIZE", 2)
    _, connection, account = setup(app, db, settings, "wac-batch")
    for wa_id in ("15550000001", "15550000002", "15550000003"):
        contact(db, connection, wa_id)
    campaign = make_campaign(db, account)
    enqueue_start(db, settings, campaign)
    sent_ok(graph, 3)

    ran = drain(db, settings)

    assert [job.type for job in ran] == [
        engine.START_JOB,
        engine.DISPATCH_JOB,
        engine.DISPATCH_JOB,
    ]
    assert all(job.status == "succeeded" for job in ran)
    assert len(graph.calls) == 3
    call = graph.calls[0]
    assert call.path == f"/{account.external_id}/messages"
    assert call.json["template"]["name"] == "spring_offer"
    assert call.json["template"]["components"] == [
        {"type": "body", "parameters": [{"type": "text", "text": "friend"}]}
    ]
    rows = recipients(db, campaign)
    assert {row.status for row in rows.values()} == {"sent"}
    db.refresh(campaign)
    assert campaign.status == "completed"
    assert (campaign.total_recipients, campaign.sent_count, campaign.failed_count) == (3, 3, 0)

    # Delivery and read statuses (stored by D2a's status processor) roll up.
    first = rows["15550000001"]
    for status in ("delivered", "read"):
        db.add(
            ChannelEvent(
                tenant_id=account.tenant_id,
                connection_id=connection.id,
                event_type="message.status",
                event_id=f"{first.provider_message_id}:{status}",
                payload={"external_message_id": first.provider_message_id, "status": status},
            )
        )
    db.commit()
    engine.rollup_campaigns(db, settings)
    db.refresh(campaign)
    assert (campaign.delivered_count, campaign.read_count) == (1, 1)
    assert recipients(db, campaign)["15550000001"].status == "read"


def test_opted_out_contacts_are_never_sent(
    app: Any, db: Session, graph: MockGraphTransport, settings: Settings
) -> None:
    _, connection, account = setup(app, db, settings, "wac-optout")
    contact(db, connection, "15550000011")
    contact(db, connection, "15550000012", consent="opted_out")
    late = contact(db, connection, "15550000013")
    campaign = make_campaign(db, account)
    enqueue_start(db, settings, campaign)
    assert run_next(db, settings) is not None  # start freezes the audience
    rows = recipients(db, campaign)
    assert set(rows) == {"15550000011", "15550000013"}  # opted out before start: excluded

    late.marketing_consent = "opted_out"  # opts out after start, before its send
    db.commit()
    sent_ok(graph, 1)
    drain(db, settings)

    assert [call.json["to"] for call in graph.calls] == ["15550000011"]
    rows = recipients(db, campaign)
    assert rows["15550000013"].status == "skipped_not_eligible"
    assert rows["15550000013"].error_code == "contact_opted_out"
    db.refresh(campaign)
    assert (campaign.status, campaign.sent_count, campaign.skipped_count) == ("completed", 1, 1)


def test_token_bucket_defers_instead_of_dropping(
    app: Any, db: Session, graph: MockGraphTransport, settings: Settings
) -> None:
    _, connection, account = setup(app, db, settings, "wac-bucket")
    contact(db, connection, "15550000021")
    contact(db, connection, "15550000022")
    campaign = make_campaign(db, account, throttle=1)  # one send per minute
    enqueue_start(db, settings, campaign)
    sent_ok(graph, 1)

    run_next(db, settings)  # start
    run_next(db, settings)  # dispatch: one token, then the bucket is empty

    assert len(graph.calls) == 1
    statuses = sorted(row.status for row in recipients(db, campaign).values())
    assert statuses == ["pending", "sent"]
    next_job = db.scalar(
        select(Job).where(Job.type == engine.DISPATCH_JOB, Job.status == "pending")
    )
    assert next_job is not None
    assert next_job.run_at > datetime.now(UTC) + timedelta(seconds=30)
    assert run_next(db, settings, due_only=True) is None  # not due yet: nothing is sent early

    # A minute later the bucket has a token again and the deferred contact is sent.
    bucket = db.get(WhatsappOutreachBucket, account.id)
    assert bucket is not None
    bucket.refilled_at = datetime.now(UTC) - timedelta(seconds=61)
    db.commit()
    sent_ok(graph, 1, prefix="wamid.late")
    drain(db, settings)
    assert sorted(row.status for row in recipients(db, campaign).values()) == ["sent", "sent"]


def test_meta_rate_limit_puts_recipient_back_to_pending(
    app: Any, db: Session, graph: MockGraphTransport, settings: Settings
) -> None:
    _, connection, account = setup(app, db, settings, "wac-ratelimit")
    contact(db, connection, "15550000031")
    campaign = make_campaign(db, account)
    enqueue_start(db, settings, campaign)
    graph.reply({"error": {"code": 130429, "message": "Rate limit hit"}}, status_code=400)

    run_next(db, settings)
    run_next(db, settings)

    row = recipients(db, campaign)["15550000031"]
    assert (row.status, row.attempts, row.reserved_at) == ("pending", 1, None)
    db.refresh(campaign)
    assert campaign.status == "running"
    assert campaign.defer_reason == "rate_limited"
    deferred = db.scalar(
        select(Job).where(Job.type == engine.DISPATCH_JOB, Job.status == "pending")
    )
    assert deferred is not None and deferred.run_at > datetime.now(UTC)

    campaign.defer_until = None
    db.commit()
    sent_ok(graph, 1)
    drain(db, settings)
    assert recipients(db, campaign)["15550000031"].status == "sent"


def test_circuit_breaker_pauses_campaign(
    app: Any,
    db: Session,
    graph: MockGraphTransport,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(engine, "BREAKER_WINDOW", 2)
    _, connection, account = setup(app, db, settings, "wac-breaker")
    for wa_id in ("15550000041", "15550000042", "15550000043"):
        contact(db, connection, wa_id)
    campaign = make_campaign(db, account)
    enqueue_start(db, settings, campaign)
    for _ in range(2):
        graph.reply({"error": {"code": 131026, "message": "Undeliverable"}}, status_code=400)

    drain(db, settings)

    db.refresh(campaign)
    assert (campaign.status, campaign.paused_reason) == ("paused", "circuit_breaker")
    rows = recipients(db, campaign)
    assert sorted(row.status for row in rows.values()) == ["failed", "failed", "pending"]
    assert {row.error_code for row in rows.values() if row.status == "failed"} == {
        "recipient_unreachable"
    }
    assert len(graph.calls) == 2  # the third contact was never sent


def test_timeout_is_outcome_unknown_and_never_retried(
    app: Any, db: Session, graph: MockGraphTransport, settings: Settings
) -> None:
    from app.meta.graph import GraphTimeoutError

    _, connection, account = setup(app, db, settings, "wac-timeout")
    contact(db, connection, "15550000051")
    campaign = make_campaign(db, account)
    enqueue_start(db, settings, campaign)
    graph.fail(GraphTimeoutError("timed out"))

    drain(db, settings)

    row = recipients(db, campaign)["15550000051"]
    assert (row.status, row.error_code) == ("failed", policy.OUTCOME_UNKNOWN)
    assert len(graph.calls) == 1


def test_stale_send_reaper_marks_outcome_unknown(app: Any, db: Session, settings: Settings) -> None:
    _, connection, account = setup(app, db, settings, "wac-reaper")
    consent_old = contact(db, connection, "15550000061")
    consent_new = contact(db, connection, "15550000062")
    campaign = make_campaign(db, account, status="running")
    now = datetime.now(UTC)
    for consent, reserved in ((consent_old, now - timedelta(minutes=20)), (consent_new, now)):
        db.add(
            WhatsappCampaignRecipient(
                tenant_id=account.tenant_id,
                campaign_id=campaign.id,
                consent_id=consent.id,
                wa_id=consent.wa_id,
                status="sending",
                reserved_at=reserved,
            )
        )
    db.commit()

    assert engine.reap_stale_sends(db, settings) == 1

    rows = recipients(db, campaign)
    assert (rows["15550000061"].status, rows["15550000061"].error_code) == (
        "failed",
        policy.OUTCOME_UNKNOWN,
    )
    assert rows["15550000062"].status == "sending"


def test_watchdog_kicks_a_stalled_campaign(app: Any, db: Session, settings: Settings) -> None:
    _, connection, account = setup(app, db, settings, "wac-watchdog")
    consent = contact(db, connection, "15550000071")
    campaign = make_campaign(
        db,
        account,
        status="running",
        last_dispatch_at=datetime.now(UTC) - timedelta(minutes=30),
    )
    db.add(
        WhatsappCampaignRecipient(
            tenant_id=account.tenant_id,
            campaign_id=campaign.id,
            consent_id=consent.id,
            wa_id=consent.wa_id,
            status="pending",
        )
    )
    db.commit()

    engine.run_watchdog(db, settings)
    engine.run_watchdog(db, settings)  # idempotent: one pending dispatch job

    jobs = db.scalars(select(Job).where(Job.type == engine.DISPATCH_JOB)).all()
    assert len(jobs) == 1 and jobs[0].payload == {"campaign_id": str(campaign.id)}


def test_health_poll_red_quality_pauses_account_and_running_campaigns(
    app: Any, db: Session, graph: MockGraphTransport, settings: Settings
) -> None:
    _, _, account = setup(app, db, settings, "wac-health")
    campaign = make_campaign(db, account, status="running")
    engine._fan_out(engine.HEALTH_JOB)(db, settings)
    graph.reply(
        {
            "data": [
                {
                    "id": account.external_id,
                    "quality_rating": "RED",
                    "messaging_limit_tier": "TIER_1K",
                }
            ]
        }
    )
    poll = db.scalar(
        select(Job).where(
            Job.type == engine.HEALTH_JOB, Job.payload["account_id"].astext == str(account.id)
        )
    )
    assert poll is not None
    poll.status = "running"
    db.commit()
    assert run_meta_job(db, poll, settings) is None

    db.refresh(account)
    health = policy.account_health(account)
    assert health.quality_rating == "RED"
    assert health.outreach_paused and health.outreach_paused_reason == "quality_red"
    db.refresh(campaign)
    assert (campaign.status, campaign.paused_reason) == ("paused", "account_health")
    assert graph.calls[0].path == "/900800/phone_numbers"


def test_template_sync_fills_campaign_template_snapshot(
    app: Any, db: Session, graph: MockGraphTransport, settings: Settings
) -> None:
    _, _, account = setup(app, db, settings, "wac-templates")
    campaign = make_campaign(
        db, account, template_status="unknown", template_category=None, template_components=[]
    )
    graph.reply(
        {
            "data": [
                {
                    "id": "t-1",
                    "name": "spring_offer",
                    "language": "en_US",
                    "status": "APPROVED",
                    "category": "MARKETING",
                    "components": BODY,
                }
            ]
        }
    )
    engine.enqueue_once(
        db,
        settings,
        tenant_id=account.tenant_id,
        job_type=engine.TEMPLATE_JOB,
        key="account_id",
        value=account.id,
    )
    db.commit()
    assert run_next(db, settings) is not None

    db.refresh(campaign)
    assert (campaign.template_status, campaign.template_category) == ("approved", "marketing")
    assert campaign.template_components == BODY


def test_jobs_refuse_while_flag_is_off(app: Any, db: Session, settings: Settings) -> None:
    _, _, account = setup(app, db, settings, "wac-flagoff")
    campaign = make_campaign(db, account)
    enqueue_start(db, settings, campaign)
    job = run_next(db, meta_settings(meta_native_enabled=False))
    assert job is not None and job.status == "failed"
    db.refresh(campaign)
    assert campaign.status == "draft"


def test_jobs_never_touch_another_tenants_campaign(
    app: Any, db: Session, settings: Settings
) -> None:
    _, _, account_a = setup(app, db, settings, "wac-tenant-a")
    users_b, _, _ = native_whatsapp(
        app, db, prefix="wac-tenant-b", phone="100200399", settings=settings
    )
    campaign_a = make_campaign(db, account_a)
    # A job filed under tenant B that names tenant A's campaign does nothing.
    db.add(
        Job(
            tenant_id=users_b.tenant_id,
            type=engine.START_JOB,
            payload={"campaign_id": str(campaign_a.id)},
        )
    )
    db.commit()
    job = run_next(db, settings)
    assert job is not None and job.status == "succeeded"
    db.refresh(campaign_a)
    assert campaign_a.status == "draft"
    assert recipients(db, campaign_a) == {}
    assert isinstance(users_b.tenant_id, UUID)


def test_stop_after_the_policy_check_is_honoured_before_the_send(
    app: Any,
    db: Session,
    graph: MockGraphTransport,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, connection, account = setup(app, db, settings, "wac-race")
    row = contact(db, connection, "15550000021")
    campaign = make_campaign(db, account)
    enqueue_start(db, settings, campaign)
    assert run_next(db, settings) is not None
    original = policy.evaluate_can_send

    def check_then_stop(*args: Any, **kwargs: Any) -> Any:
        decision = original(*args, **kwargs)
        # The STOP lands between the policy check and the Graph call.
        db.execute(
            update(WhatsappConsent)
            .where(WhatsappConsent.id == row.id)
            .values(marketing_consent="opted_out")
        )
        return decision

    monkeypatch.setattr(policy, "evaluate_can_send", check_then_stop)
    drain(db, settings)

    assert graph.calls == []
    rows = recipients(db, campaign)
    assert rows["15550000021"].status == "skipped_not_eligible"
    assert rows["15550000021"].error_code == "contact_opted_out"
