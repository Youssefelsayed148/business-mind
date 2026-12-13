"""Campaign engine: start, batch dispatch, sends, breaker, reaper, roll-up, watchdog, health
poll and template sync (Many `workers/whatsapp_tasks.py` + `services/outreach_service.py`).

Celery and Redis are replaced as ADR-028 decides:
- each dispatch is one `meta_whatsapp_campaign_dispatch` job that sends one batch, then enqueues
  the next batch (Many: one dispatcher task plus one Celery task per recipient);
- the per-account token bucket and the account defer gate are one `whatsapp_outreach_buckets`
  row updated under a row lock; the campaign defer gate and the dispatch heartbeat are campaign
  columns (Many: Redis keys with TTLs);
- Celery beat entries are `Schedule`s; per-account work (health, templates) is enqueued as jobs.

Safety rules kept from Many: a recipient is claimed (`pending` -> `sending`) and committed BEFORE
the Graph call; a send without an answer is `outcome_unknown` and never retried; only a definite
Meta rate limit puts a recipient back to `pending`; a policy refusal never spends a token.
"""

import logging
import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.db.models import ChannelConnection, ChannelEvent, Job, MetaChannelAccount
from app.meta.credentials import CredentialMissing, read_credential
from app.meta.facebook.sender import mark_auth_expired
from app.meta.graph import (
    GraphSendResult,
    WhatsappCloudClient,
    WhatsappManagementClient,
    WhatsappPhoneNumberHealth,
)
from app.meta.graph.errors import AUTH_EXPIRED_CODES
from app.meta.jobs import enqueue_meta_job, register_job
from app.meta.scheduling import Schedule, register
from app.meta.whatsapp import client as graph_client
from app.meta.whatsapp.errors import UNKNOWN, is_rate_limited, map_meta_error, status_error_detail
from app.meta.whatsapp.models import WhatsappConsent
from app.meta.whatsapp_campaigns import policy
from app.meta.whatsapp_campaigns.models import (
    WhatsappCampaign,
    WhatsappCampaignRecipient,
    WhatsappOutreachBucket,
)
from app.meta.whatsapp_outreach.models import WhatsappTemplate

logger = logging.getLogger(__name__)

START_JOB = "meta_whatsapp_campaign_start"
DISPATCH_JOB = "meta_whatsapp_campaign_dispatch"
HEALTH_JOB = "meta_whatsapp_health_poll"
TEMPLATE_JOB = "meta_whatsapp_template_sync"

# Many defaults (WHATSAPP_* settings); module constants so tests can tune them.
DISPATCH_BATCH_SIZE = 20
DISPATCH_BACKOFF_SECONDS = 900
DEFER_GATE_TTL_SECONDS = 900
DEFER_GATE_MAX_TTL_SECONDS = 86460
WATCHDOG_SECONDS = 600
BREAKER_WINDOW = 20
BREAKER_FAILURE_THRESHOLD = 0.25
REAP_AFTER_MINUTES = 15
MAX_SEND_ATTEMPTS = 5
RATE_LIMIT_DEFER_SECONDS = 60
STATUS_LOOKBACK = timedelta(days=3)
_SPAM_RATE_LIMIT = 131048
LIVE_CAMPAIGNS = ("draft", "scheduled", "running", "paused")
_TEMPLATE_CATEGORIES = {"marketing", "utility", "authentication"}
_TEMPLATE_STATUSES = {"pending", "approved", "rejected", "paused", "disabled"}


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def _uuid(value: object) -> UUID | None:
    try:
        return UUID(str(value))
    except (TypeError, ValueError):
        return None


# --- lookups (always tenant-scoped) ---------------------------------------------------------


def load_campaign(
    db: OrmSession, tenant_id: UUID, campaign_id: UUID, *, lock: bool = False
) -> WhatsappCampaign | None:
    statement = select(WhatsappCampaign).where(
        WhatsappCampaign.tenant_id == tenant_id, WhatsappCampaign.id == campaign_id
    )
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    return db.scalar(statement)


def load_account(
    db: OrmSession, tenant_id: UUID, account_id: UUID, *, lock: bool = False
) -> MetaChannelAccount | None:
    statement = select(MetaChannelAccount).where(
        MetaChannelAccount.tenant_id == tenant_id,
        MetaChannelAccount.id == account_id,
        MetaChannelAccount.platform == "whatsapp",
    )
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    return db.scalar(statement)


def _token(db: OrmSession, settings: Settings, account: MetaChannelAccount) -> str | None:
    try:
        return read_credential(
            db,
            tenant_id=account.tenant_id,
            connection_id=account.connection_id,
            kind="access_token",
            key_value=settings.meta_token_encryption_keys,
        )
    except (CredentialMissing, ValueError):
        return None


# --- jobs: dedupe and scheduling ------------------------------------------------------------


def _job_pending(
    db: OrmSession,
    tenant_id: UUID,
    job_type: str,
    key: str,
    value: str,
    *,
    exclude: UUID | None = None,
) -> bool:
    statement = select(Job.id).where(
        Job.tenant_id == tenant_id,
        Job.type == job_type,
        Job.status.in_(("pending", "running")),
        Job.payload[key].astext == value,
    )
    if exclude is not None:
        statement = statement.where(Job.id != exclude)
    return db.scalar(statement.limit(1)) is not None


def enqueue_once(
    db: OrmSession,
    settings: Settings,
    *,
    tenant_id: UUID,
    job_type: str,
    key: str,
    value: UUID,
    run_at: datetime | None = None,
    exclude: UUID | None = None,
) -> bool:
    """Enqueue unless the same job is already pending or running (caller commits)."""
    if _job_pending(db, tenant_id, job_type, key, str(value), exclude=exclude):
        return False
    enqueue_meta_job(
        db,
        tenant_id=tenant_id,
        job_type=job_type,
        payload={key: str(value)},
        settings=settings,
        run_at=run_at,
    )
    return True


def schedule_dispatch(
    db: OrmSession,
    settings: Settings,
    campaign: WhatsappCampaign,
    *,
    delay_seconds: float = 0,
    exclude: UUID | None = None,
) -> bool:
    now = _now()
    campaign.last_dispatch_at = now
    return enqueue_once(
        db,
        settings,
        tenant_id=campaign.tenant_id,
        job_type=DISPATCH_JOB,
        key="campaign_id",
        value=campaign.id,
        run_at=now + timedelta(seconds=max(0.0, delay_seconds)),
        exclude=exclude,
    )


# --- token bucket and defer gates -----------------------------------------------------------


@dataclass(frozen=True)
class BucketResult:
    allowed: bool
    retry_after_seconds: int = 0


def _bucket(db: OrmSession, account: MetaChannelAccount, capacity: int) -> WhatsappOutreachBucket:
    db.execute(
        insert(WhatsappOutreachBucket)
        .values(
            account_id=account.id,
            tenant_id=account.tenant_id,
            tokens=float(capacity),
            refilled_at=_now(),
        )
        .on_conflict_do_nothing(index_elements=[WhatsappOutreachBucket.account_id])
    )
    bucket = db.scalar(
        select(WhatsappOutreachBucket)
        .where(
            WhatsappOutreachBucket.account_id == account.id,
            WhatsappOutreachBucket.tenant_id == account.tenant_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    assert bucket is not None
    return bucket


def acquire_account_token(
    db: OrmSession, account: MetaChannelAccount, throttle_per_minute: int, now: datetime
) -> BucketResult:
    """Take one token from the account's bucket (capacity = throttle, refilled per minute)."""
    capacity = max(1, throttle_per_minute)
    bucket = _bucket(db, account, capacity)
    refill_per_second = capacity / 60.0
    refilled = _aware(bucket.refilled_at) or now
    elapsed = max(0.0, (now - refilled).total_seconds())
    tokens = min(float(capacity), bucket.tokens + elapsed * refill_per_second)
    if tokens >= 1:
        bucket.tokens = tokens - 1
        bucket.refilled_at = max(now, refilled)
        return BucketResult(True)
    bucket.tokens = tokens
    bucket.refilled_at = max(now, refilled)
    return BucketResult(False, max(1, math.ceil((1 - tokens) / refill_per_second)))


def _bounded(seconds: float) -> int:
    return int(max(1, min(math.ceil(seconds), DEFER_GATE_MAX_TTL_SECONDS)))


def set_account_gate(
    db: OrmSession, account: MetaChannelAccount, reason: str, seconds: float, now: datetime
) -> None:
    bucket = _bucket(db, account, 1)
    until = now + timedelta(seconds=_bounded(seconds))
    current = _aware(bucket.defer_until)
    if current is None or current < until:
        bucket.defer_until = until
        bucket.defer_reason = reason[:64]


def set_campaign_gate(
    campaign: WhatsappCampaign, reason: str, seconds: float, now: datetime
) -> None:
    until = now + timedelta(seconds=_bounded(seconds))
    current = _aware(campaign.defer_until)
    if current is None or current < until:
        campaign.defer_until = until
        campaign.defer_reason = reason[:64]


def clear_gates(
    db: OrmSession, account: MetaChannelAccount, campaign: WhatsappCampaign | None = None
) -> None:
    db.execute(
        update(WhatsappOutreachBucket)
        .where(
            WhatsappOutreachBucket.account_id == account.id,
            WhatsappOutreachBucket.tenant_id == account.tenant_id,
        )
        .values(defer_until=None, defer_reason=None)
    )
    if campaign is not None:
        campaign.defer_until = None
        campaign.defer_reason = None


def gate_seconds(
    db: OrmSession, account: MetaChannelAccount, campaign: WhatsappCampaign, now: datetime
) -> int:
    """Seconds until both gates are open (0 when open)."""
    account_until = db.scalar(
        select(WhatsappOutreachBucket.defer_until).where(
            WhatsappOutreachBucket.account_id == account.id,
            WhatsappOutreachBucket.tenant_id == account.tenant_id,
        )
    )
    candidates = [_aware(account_until), _aware(campaign.defer_until)]
    waits = [(until - now).total_seconds() for until in candidates if until and until > now]
    return math.ceil(max(waits)) if waits else 0


def _daily_cap_retry_seconds(db: OrmSession, account: MetaChannelAccount, now: datetime) -> int:
    stamp = func.coalesce(WhatsappCampaignRecipient.sent_at, WhatsappCampaignRecipient.reserved_at)
    oldest = db.scalar(
        select(func.min(stamp))
        .join(
            WhatsappCampaign,
            (WhatsappCampaign.tenant_id == WhatsappCampaignRecipient.tenant_id)
            & (WhatsappCampaign.id == WhatsappCampaignRecipient.campaign_id),
        )
        .where(
            WhatsappCampaign.tenant_id == account.tenant_id,
            WhatsappCampaign.account_id == account.id,
            WhatsappCampaignRecipient.status.in_(policy.SENT_STATUSES),
            stamp >= now - timedelta(hours=24),
        )
    )
    oldest = _aware(oldest)
    if oldest is None:
        return DEFER_GATE_TTL_SECONDS
    return _bounded((oldest + timedelta(hours=24) - now).total_seconds() + 1)


# --- start ----------------------------------------------------------------------------------


def _audience(db: OrmSession, account: MetaChannelAccount) -> list[WhatsappConsent]:
    """The connection's contacts that have not opted out (D2b owns the contact list).

    Consent and category rules run per recipient at send time, so a skipped contact carries
    its reason in the stats (Many `start_whatsapp_campaign` + `evaluate_can_send`)."""
    return list(
        db.scalars(
            select(WhatsappConsent)
            .where(
                WhatsappConsent.tenant_id == account.tenant_id,
                WhatsappConsent.connection_id == account.connection_id,
                WhatsappConsent.marketing_consent != "opted_out",
            )
            .order_by(WhatsappConsent.id)
        ).all()
    )


def run_start(db: OrmSession, job: Job, settings: Settings) -> str | None:
    """Freeze the audience and move draft/scheduled -> running (Many `start_whatsapp_campaign`)."""
    db.expire_all()
    campaign_id = _uuid(job.payload.get("campaign_id"))
    if campaign_id is None:
        return "Invalid job payload."
    campaign = load_campaign(db, job.tenant_id, campaign_id, lock=True)
    if campaign is None or campaign.status == "running":
        return None
    if campaign.status not in {"draft", "scheduled"}:
        return None
    now = _now()
    scheduled = _aware(campaign.scheduled_at)
    if campaign.status == "scheduled" and scheduled and scheduled > now:
        enqueue_meta_job(
            db,
            tenant_id=campaign.tenant_id,
            job_type=START_JOB,
            payload={"campaign_id": str(campaign.id)},
            settings=settings,
            run_at=scheduled,
            max_attempts=1,
        )
        db.commit()
        return None
    account = load_account(db, campaign.tenant_id, campaign.account_id)
    if account is None:
        return "whatsapp_campaign_account_missing"
    reason = policy.health_reason(account, now)
    if reason is not None:
        return reason
    if campaign.template_status != "approved":
        return "template_not_approved"
    if campaign.template_category == "authentication":
        return "template_category_unsupported"
    try:
        policy.validate_variable_mapping(campaign.variable_mapping, campaign.template_components)
    except policy.VariableMappingError as exc:
        return f"whatsapp_campaign_variable_mapping_invalid:{exc}"
    existing = {
        row.consent_id: row
        for row in db.scalars(
            select(WhatsappCampaignRecipient).where(
                WhatsappCampaignRecipient.tenant_id == campaign.tenant_id,
                WhatsappCampaignRecipient.campaign_id == campaign.id,
            )
        )
    }
    for consent in _audience(db, account):
        status, error = "pending", None
        try:
            policy.resolve_variables(campaign.variable_mapping, campaign.template_components, None)
        except policy.VariableMappingError:
            status, error = "skipped_not_eligible", "variable_unresolved"
        row = existing.get(consent.id)
        if row is None:
            db.add(
                WhatsappCampaignRecipient(
                    tenant_id=campaign.tenant_id,
                    campaign_id=campaign.id,
                    consent_id=consent.id,
                    wa_id=consent.wa_id,
                    status=status,
                    error_code=error,
                )
            )
        elif row.status in {"pending", "skipped_not_eligible"}:
            row.status, row.error_code, row.error_message = status, error, None
            row.updated_at = now
    db.flush()
    campaign.status = "running"
    campaign.started_at = campaign.started_at or now
    campaign.completed_at = None
    campaign.paused_reason = None
    campaign.updated_at = now
    refresh_counts(db, campaign)
    schedule_dispatch(db, settings, campaign)
    db.commit()
    return None


# --- dispatch and send ----------------------------------------------------------------------


def _skip(row: WhatsappCampaignRecipient, reason: str, now: datetime) -> None:
    row.status = "skipped_not_eligible"
    row.error_code = reason
    row.error_message = None
    row.updated_at = now


def _claim(db: OrmSession, row: WhatsappCampaignRecipient, now: datetime) -> bool:
    claimed = db.execute(
        update(WhatsappCampaignRecipient)
        .where(
            WhatsappCampaignRecipient.id == row.id,
            WhatsappCampaignRecipient.tenant_id == row.tenant_id,
            WhatsappCampaignRecipient.status == "pending",
        )
        .values(
            status="sending",
            reserved_at=now,
            error_code=None,
            error_message=None,
            updated_at=now,
        )
        .returning(WhatsappCampaignRecipient.id)
    ).scalar_one_or_none()
    return claimed is not None


def _send(
    settings: Settings,
    token: str,
    account: MetaChannelAccount,
    campaign: WhatsappCampaign,
    wa_id: str,
    components: list[dict[str, Any]],
) -> GraphSendResult:
    config = graph_client.graph_config(settings)
    with graph_client.graph_transport(config) as transport:
        return WhatsappCloudClient(transport, config).send_template_message(
            token,
            account.external_id,
            wa_id,
            campaign.template_name,
            campaign.template_language,
            components,
        )


def should_pause_campaign(db: OrmSession, campaign: WhatsappCampaign) -> bool:
    """Circuit breaker: pause when too many of the latest finished sends failed."""
    db.flush()
    window = max(1, BREAKER_WINDOW)
    stamp = func.coalesce(WhatsappCampaignRecipient.sent_at, WhatsappCampaignRecipient.reserved_at)
    rows = db.scalars(
        select(WhatsappCampaignRecipient.status)
        .where(
            WhatsappCampaignRecipient.tenant_id == campaign.tenant_id,
            WhatsappCampaignRecipient.campaign_id == campaign.id,
            WhatsappCampaignRecipient.status.in_(("sent", "delivered", "read", "failed")),
        )
        .order_by(stamp.desc().nullslast(), WhatsappCampaignRecipient.id.desc())
        .limit(window)
    ).all()
    if len(rows) < window:
        return False
    if sum(status == "failed" for status in rows) / len(rows) > BREAKER_FAILURE_THRESHOLD:
        campaign.status = "paused"
        campaign.paused_reason = "circuit_breaker"
        campaign.updated_at = _now()
        logger.warning("WhatsApp campaign paused by the circuit breaker: %s", campaign.id)
        return True
    return False


def _record_failure(row: WhatsappCampaignRecipient, result: GraphSendResult, now: datetime) -> str:
    api_error = result.meta_error_code is not None or isinstance(
        result.raw_response.get("error"), dict
    )
    mapped = map_meta_error(result.meta_error_code)
    if not api_error:
        reason = policy.OUTCOME_UNKNOWN
    elif mapped != UNKNOWN:
        reason = mapped
    else:
        reason = result.error_code or "send_failed"
    row.status = "failed"
    row.error_code = reason[:64]
    # Never Meta's free text (it can echo the recipient); the numeric code only.
    row.error_message = status_error_detail(result.meta_error_code) if api_error else None
    row.updated_at = now
    return reason


def run_dispatch(db: OrmSession, job: Job, settings: Settings) -> str | None:
    """Send one batch of pending recipients, then enqueue the next batch or finish."""
    db.expire_all()
    campaign_id = _uuid(job.payload.get("campaign_id"))
    if campaign_id is None:
        return "Invalid job payload."
    campaign = load_campaign(db, job.tenant_id, campaign_id)
    if campaign is None or campaign.status != "running":
        return None
    account = load_account(db, campaign.tenant_id, campaign.account_id)
    if account is None:
        return None
    now = _now()
    wait = gate_seconds(db, account, campaign, now)
    if policy.account_health(account).outreach_paused:
        set_account_gate(db, account, "outreach_paused", DISPATCH_BACKOFF_SECONDS, now)
        wait = max(wait, DISPATCH_BACKOFF_SECONDS)
    if wait:
        schedule_dispatch(db, settings, campaign, delay_seconds=wait, exclude=job.id)
        db.commit()
        return None

    batch = db.scalars(
        select(WhatsappCampaignRecipient)
        .where(
            WhatsappCampaignRecipient.tenant_id == campaign.tenant_id,
            WhatsappCampaignRecipient.campaign_id == campaign.id,
            WhatsappCampaignRecipient.status == "pending",
        )
        .order_by(WhatsappCampaignRecipient.id)
        .limit(max(1, DISPATCH_BATCH_SIZE))
    ).all()
    for row in batch:
        outcome = _send_one(db, settings, job, campaign.id, row.id)
        if outcome == "stop":
            db.commit()
            return None
        if outcome == "rescheduled":
            return None

    db.expire_all()
    campaign_now = load_campaign(db, job.tenant_id, campaign_id)
    if campaign_now is None:
        return None
    pending = db.scalar(
        select(WhatsappCampaignRecipient.id)
        .where(
            WhatsappCampaignRecipient.tenant_id == campaign_now.tenant_id,
            WhatsappCampaignRecipient.campaign_id == campaign_now.id,
            WhatsappCampaignRecipient.status == "pending",
        )
        .limit(1)
    )
    if campaign_now.status == "running" and pending is not None:
        schedule_dispatch(db, settings, campaign_now, exclude=job.id)
    else:
        campaign_now.last_dispatch_at = _now()
    rollup_campaign(db, campaign_now)
    db.commit()
    return None


def _send_one(
    db: OrmSession, settings: Settings, job: Job, campaign_id: UUID, recipient_id: UUID
) -> str:
    """One recipient. Returns 'next', 'stop' (campaign no longer sends) or 'rescheduled'."""
    now = _now()
    campaign = load_campaign(db, job.tenant_id, campaign_id, lock=True)
    if campaign is None or campaign.status != "running":
        return "stop"
    # The account lock serialises the daily-cap check across concurrent dispatch jobs.
    account = load_account(db, campaign.tenant_id, campaign.account_id, lock=True)
    row = db.scalar(
        select(WhatsappCampaignRecipient)
        .where(
            WhatsappCampaignRecipient.tenant_id == campaign.tenant_id,
            WhatsappCampaignRecipient.id == recipient_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if account is None or row is None or row.status != "pending":
        db.commit()
        return "next"
    consent = db.scalar(
        select(WhatsappConsent)
        .where(
            WhatsappConsent.tenant_id == campaign.tenant_id, WhatsappConsent.id == row.consent_id
        )
        .execution_options(populate_existing=True)
    )
    if consent is None:
        _skip(row, "account_mismatch", now)
        db.commit()
        return "next"
    try:
        values = policy.resolve_variables(
            campaign.variable_mapping, campaign.template_components, None
        )
        components = policy.render_components(campaign.template_components, values)
    except (policy.VariableMappingError, KeyError):
        _skip(row, "variable_unresolved", now)
        db.commit()
        return "next"
    decision = policy.evaluate_can_send(
        db, campaign=campaign, account=account, consent=consent, recipient=row, now=now
    )
    if not decision.allowed:
        reason = decision.reason_code or "account_mismatch"
        if not decision.deferrable:
            _skip(row, reason, now)
            db.commit()
            return "next"
        seconds = (
            _daily_cap_retry_seconds(db, account, now)
            if reason == "daily_cap_reached"
            else DEFER_GATE_TTL_SECONDS
        )
        if reason in policy.ACCOUNT_DEFERRALS:
            set_account_gate(db, account, reason, seconds, now)
        else:
            set_campaign_gate(campaign, reason, seconds, now)
        schedule_dispatch(db, settings, campaign, delay_seconds=_bounded(seconds), exclude=job.id)
        db.commit()
        return "rescheduled"
    bucket = acquire_account_token(db, account, campaign.throttle_per_minute, now)
    if not bucket.allowed:
        # Rate limit: the recipient stays pending; the next batch runs when a token is due.
        schedule_dispatch(
            db, settings, campaign, delay_seconds=bucket.retry_after_seconds, exclude=job.id
        )
        db.commit()
        return "rescheduled"
    if not _claim(db, row, now):
        db.commit()
        return "next"
    # Durability boundary: the claim is committed before the Graph call.
    db.commit()
    # Re-read consent under a lock held until the send's outcome is committed: a STOP that
    # arrived after the policy check is honoured, and one arriving now waits for this send.
    current = db.scalar(
        select(WhatsappConsent)
        .where(
            WhatsappConsent.tenant_id == campaign.tenant_id, WhatsappConsent.id == row.consent_id
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if current is None or current.marketing_consent == "opted_out":
        db.refresh(row)
        _skip(row, "contact_opted_out" if current is not None else "account_mismatch", _now())
        db.commit()
        return "next"

    token = _token(db, settings, account)
    if token is None:
        result: GraphSendResult | None = None
    else:
        try:
            result = _send(settings, token, account, campaign, consent.wa_id, components)
        except ValueError:
            result = None
    db.refresh(row)
    finished = _now()
    if result is None:
        row.status = "failed"
        row.error_code = "access_token_missing" if token is None else "send_failed"
        row.updated_at = finished
    elif result.success:
        row.status = "sent"
        row.provider_message_id = result.provider_message_id
        row.sent_at = finished
        row.updated_at = finished
    elif (
        result.meta_error_code is not None
        and is_rate_limited(result.meta_error_code)
        and row.attempts + 1 < MAX_SEND_ATTEMPTS
    ):
        # Meta answered "rate limited": nothing was sent, so the row goes back to pending.
        row.status = "pending"
        row.attempts += 1
        row.reserved_at = None
        row.updated_at = finished
        campaign = load_campaign(db, job.tenant_id, campaign_id, lock=True) or campaign
        set_campaign_gate(campaign, "rate_limited", RATE_LIMIT_DEFER_SECONDS, finished)
        schedule_dispatch(
            db, settings, campaign, delay_seconds=RATE_LIMIT_DEFER_SECONDS, exclude=job.id
        )
        db.commit()
        return "rescheduled"
    else:
        _record_failure(row, result, finished)
    db.flush()
    campaign = load_campaign(db, job.tenant_id, campaign_id, lock=True) or campaign
    if should_pause_campaign(db, campaign):
        db.commit()
        return "stop"
    if result is not None and result.meta_error_code == _SPAM_RATE_LIMIT:
        account_now = load_account(db, campaign.tenant_id, campaign.account_id)
        if account_now is not None:
            set_account_gate(
                db, account_now, str(_SPAM_RATE_LIMIT), DEFER_GATE_TTL_SECONDS, finished
            )
        schedule_dispatch(
            db, settings, campaign, delay_seconds=DEFER_GATE_TTL_SECONDS, exclude=job.id
        )
        db.commit()
        return "rescheduled"
    db.commit()
    return "next"


# --- roll-up, status webhooks, reaper, watchdog ---------------------------------------------

_STATUS_RANK = {"sent": 1, "delivered": 2, "read": 3}


def apply_status_events(db: OrmSession, campaign: WhatsappCampaign) -> int:
    """Advance sent recipients from the stored `message.status` contract events (the D2a
    status processor stores them on the connection; a status never moves backwards)."""
    account = load_account(db, campaign.tenant_id, campaign.account_id)
    if account is None:
        return 0
    rows = db.scalars(
        select(WhatsappCampaignRecipient).where(
            WhatsappCampaignRecipient.tenant_id == campaign.tenant_id,
            WhatsappCampaignRecipient.campaign_id == campaign.id,
            WhatsappCampaignRecipient.status.in_(("sent", "delivered")),
            WhatsappCampaignRecipient.provider_message_id.is_not(None),
        )
    ).all()
    by_id = {row.provider_message_id: row for row in rows if row.provider_message_id}
    changed = 0
    ids = list(by_id)
    for start in range(0, len(ids), 500):
        chunk = ids[start : start + 500]
        payloads = db.scalars(
            select(ChannelEvent.payload).where(
                ChannelEvent.tenant_id == campaign.tenant_id,
                ChannelEvent.connection_id == account.connection_id,
                ChannelEvent.event_type == "message.status",
                ChannelEvent.payload["external_message_id"].astext.in_(chunk),
            )
        ).all()
        for payload in payloads:
            if not isinstance(payload, dict):
                continue
            row = by_id.get(str(payload.get("external_message_id")))
            status = payload.get("status")
            if row is None or not isinstance(status, str):
                continue
            if status == "failed" and row.status == "sent":
                row.status = "failed"
                row.error_code = str(payload.get("error_code") or "send_failed")[:64]
                row.error_message = None
                changed += 1
            elif _STATUS_RANK.get(status, 0) > _STATUS_RANK.get(row.status, 99):
                row.status = status
                changed += 1
    return changed


def refresh_counts(db: OrmSession, campaign: WhatsappCampaign) -> dict[str, int]:
    db.flush()
    counts: dict[str, int] = {
        status: int(count)
        for status, count in db.execute(
            select(WhatsappCampaignRecipient.status, func.count(WhatsappCampaignRecipient.id))
            .where(
                WhatsappCampaignRecipient.tenant_id == campaign.tenant_id,
                WhatsappCampaignRecipient.campaign_id == campaign.id,
            )
            .group_by(WhatsappCampaignRecipient.status)
        ).all()
    }
    campaign.total_recipients = sum(counts.values())
    campaign.sent_count = sum(counts.get(s, 0) for s in ("sent", "delivered", "read"))
    campaign.delivered_count = sum(counts.get(s, 0) for s in ("delivered", "read"))
    campaign.read_count = counts.get("read", 0)
    campaign.failed_count = counts.get("failed", 0)
    campaign.skipped_count = sum(c for s, c in counts.items() if s.startswith("skipped_"))
    return counts


def rollup_campaign(db: OrmSession, campaign: WhatsappCampaign) -> bool:
    """Statuses, counters and completion for one campaign; True when it completed now."""
    apply_status_events(db, campaign)
    counts = refresh_counts(db, campaign)
    outstanding = sum(counts.get(s, 0) for s in ("pending", "sending"))
    if campaign.status == "running" and outstanding == 0:
        campaign.status = "completed"
        campaign.completed_at = _now()
        campaign.updated_at = campaign.completed_at
        return True
    return False


def rollup_campaigns(db: OrmSession, settings: Settings) -> None:
    """Schedule: roll up running campaigns and recently finished ones (late statuses)."""
    since = _now() - STATUS_LOOKBACK
    campaigns = db.scalars(
        select(WhatsappCampaign).where(
            WhatsappCampaign.status.in_(("running", "paused"))
            | ((WhatsappCampaign.status == "completed") & (WhatsappCampaign.completed_at >= since))
        )
    ).all()
    for campaign in campaigns:
        rollup_campaign(db, campaign)
    db.commit()


def reap_stale_sends(db: OrmSession, settings: Settings, now: datetime | None = None) -> int:
    """Schedule: a send claimed long ago without an outcome is `outcome_unknown`, never retried."""
    cutoff = (now or _now()) - timedelta(minutes=REAP_AFTER_MINUTES)
    rows = db.scalars(
        select(WhatsappCampaignRecipient)
        .where(
            WhatsappCampaignRecipient.status == "sending",
            WhatsappCampaignRecipient.reserved_at < cutoff,
        )
        .with_for_update(skip_locked=True)
    ).all()
    for row in rows:
        row.status = "failed"
        row.error_code = policy.OUTCOME_UNKNOWN
        row.error_message = "Send did not reach a recorded outcome"
        row.updated_at = now or _now()
    db.commit()
    return len(rows)


def _reaper_schedule(db: OrmSession, settings: Settings) -> None:
    reaped = reap_stale_sends(db, settings)
    if reaped:
        logger.warning("WhatsApp stale sends marked outcome_unknown: %s", reaped)


def run_watchdog(db: OrmSession, settings: Settings) -> None:
    """Schedule: a running campaign with pending recipients and no recent dispatch is kicked."""
    now = _now()
    stale = now - timedelta(seconds=WATCHDOG_SECONDS)
    campaigns = db.scalars(
        select(WhatsappCampaign).where(
            WhatsappCampaign.status == "running",
            (WhatsappCampaign.last_dispatch_at.is_(None))
            | (WhatsappCampaign.last_dispatch_at < stale),
        )
    ).all()
    for campaign in campaigns:
        pending = db.scalar(
            select(WhatsappCampaignRecipient.id)
            .where(
                WhatsappCampaignRecipient.tenant_id == campaign.tenant_id,
                WhatsappCampaignRecipient.campaign_id == campaign.id,
                WhatsappCampaignRecipient.status == "pending",
            )
            .limit(1)
        )
        if pending is None:
            continue
        account = load_account(db, campaign.tenant_id, campaign.account_id)
        delay = gate_seconds(db, account, campaign, now) if account is not None else 0
        if schedule_dispatch(db, settings, campaign, delay_seconds=delay):
            logger.info("WhatsApp campaign watchdog kicked dispatch: %s", campaign.id)
    db.commit()


# --- account health and template sync -------------------------------------------------------


def _tier_rank(value: str | None) -> int | None:
    if not value:
        return None
    normalized = value.upper()
    if "UNLIMITED" in normalized:
        return 10**12
    match = re.search(r"(\d+(?:\.\d+)?)\s*([KM]?)", normalized.replace("_", ""))
    if not match:
        return None
    return int(float(match.group(1)) * {"": 1, "K": 1000, "M": 1_000_000}[match.group(2)])


def pause_running_campaigns(db: OrmSession, account: MetaChannelAccount, reason: str) -> int:
    result = db.execute(
        update(WhatsappCampaign)
        .where(
            WhatsappCampaign.tenant_id == account.tenant_id,
            WhatsappCampaign.account_id == account.id,
            WhatsappCampaign.status == "running",
        )
        .values(status="paused", paused_reason=reason, updated_at=_now())
    )
    return int(getattr(result, "rowcount", 0) or 0)


def _connected_account(db: OrmSession, job: Job) -> MetaChannelAccount | None:
    account_id = _uuid(job.payload.get("account_id"))
    if account_id is None:
        return None
    account = load_account(db, job.tenant_id, account_id, lock=True)
    if account is None or account.status != "connected":
        return None
    connection = db.scalar(
        select(ChannelConnection).where(
            ChannelConnection.tenant_id == account.tenant_id,
            ChannelConnection.id == account.connection_id,
            ChannelConnection.mode == "native",
        )
    )
    return account if connection is not None else None


def _flag_expired_token(
    db: OrmSession, account: MetaChannelAccount, meta_error_code: int | None
) -> None:
    """Meta refused the token itself: ask for a reconnect instead of still showing healthy."""
    if meta_error_code not in AUTH_EXPIRED_CODES:
        return
    connection = db.scalar(
        select(ChannelConnection).where(
            ChannelConnection.tenant_id == account.tenant_id,
            ChannelConnection.id == account.connection_id,
        )
    )
    if connection is not None:
        mark_auth_expired(account, connection)
        db.commit()


def run_health_poll(db: OrmSession, job: Job, settings: Settings) -> str | None:
    """One account's phone quality and tier (Many `poll_whatsapp_account_health`)."""
    db.expire_all()
    account = _connected_account(db, job)
    if account is None or not account.parent_external_id:
        return None
    token = _token(db, settings, account)
    if token is None:
        return None
    config = graph_client.graph_config(settings)
    with graph_client.graph_transport(config) as transport:
        result = WhatsappManagementClient(transport).get_phone_number_health(
            token, account.parent_external_id
        )
    if not result.success:
        logger.warning("WhatsApp health poll failed for account %s", account.id)
        _flag_expired_token(db, account, result.meta_error_code)
        return None
    rows: list[WhatsappPhoneNumberHealth] = list(result.data or [])
    row = next((item for item in rows if item.id == account.external_id), None)
    if row is None:
        return None
    health = policy.account_health(account)
    now = _now()
    old_rank = _tier_rank(health.messaging_limit_tier)
    new_rank = _tier_rank(row.messaging_limit_tier)
    tier_dropped = old_rank is not None and new_rank is not None and new_rank < old_rank
    quality = row.quality_rating.upper() if row.quality_rating else health.quality_rating
    values: dict[str, Any] = {"health_checked_at": now}
    if row.quality_rating is not None:
        values["quality_rating"] = quality
    if row.messaging_limit_tier is not None:
        values["messaging_limit_tier"] = row.messaging_limit_tier[:64]
    policy.update_account_settings(account, **values)
    if quality == "RED" or tier_dropped:
        reason = "quality_red" if quality == "RED" else "messaging_limit_tier_dropped"
        policy.pause_account_outreach(account, reason, now)
        pause_running_campaigns(db, account, "account_health")
    else:
        clear_gates(db, account)
    db.commit()
    return None


def sync_campaign_templates(
    db: OrmSession, account: MetaChannelAccount, templates: list[dict[str, Any]], now: datetime
) -> int:
    """Refresh the template snapshot of the account's live campaigns from Meta's list."""
    by_key = {
        (str(row.get("name")), str(row.get("language"))): row
        for row in templates
        if isinstance(row.get("name"), str) and isinstance(row.get("language"), str)
    }
    campaigns = db.scalars(
        select(WhatsappCampaign).where(
            WhatsappCampaign.tenant_id == account.tenant_id,
            WhatsappCampaign.account_id == account.id,
            WhatsappCampaign.status.in_(LIVE_CAMPAIGNS),
        )
    ).all()
    for campaign in campaigns:
        row = by_key.get((campaign.template_name, campaign.template_language))
        if row is None:
            campaign.template_status = "missing"
        else:
            category = str(row.get("category", "")).lower()
            if category in _TEMPLATE_CATEGORIES:
                campaign.template_category = category
            components = row.get("components")
            if isinstance(components, list):
                campaign.template_components = [c for c in components if isinstance(c, dict)]
            status = str(row.get("status", "")).lower()
            if status in _TEMPLATE_STATUSES:
                campaign.template_status = status
        campaign.template_synced_at = now
        campaign.updated_at = now
    return len(campaigns)


def apply_local_template(db: OrmSession, campaign: WhatsappCampaign, connection_id: UUID) -> None:
    """Take the campaign's template from the account's own template list when that was synced
    after the campaign's copy, so "Sync Meta" or a status webhook counts at once instead of at
    the next hourly run."""
    row = db.scalar(
        select(WhatsappTemplate).where(
            WhatsappTemplate.tenant_id == campaign.tenant_id,
            WhatsappTemplate.connection_id == connection_id,
            WhatsappTemplate.name == campaign.template_name,
            WhatsappTemplate.language == campaign.template_language,
        )
    )
    if row is None or row.status not in _TEMPLATE_STATUSES:
        return
    synced = row.last_synced_at
    if synced is None or (campaign.template_synced_at and synced <= campaign.template_synced_at):
        return
    campaign.template_status = row.status
    if row.category in _TEMPLATE_CATEGORIES:
        campaign.template_category = row.category
    campaign.template_components = list(row.components or [])
    campaign.template_synced_at = synced
    campaign.updated_at = _now()


def run_template_sync(db: OrmSession, job: Job, settings: Settings) -> str | None:
    db.expire_all()
    account = _connected_account(db, job)
    if account is None or not account.parent_external_id:
        return None
    token = _token(db, settings, account)
    if token is None:
        return None
    config = graph_client.graph_config(settings)
    with graph_client.graph_transport(config) as transport:
        result = WhatsappManagementClient(transport).list_templates(
            token, account.parent_external_id
        )
    if not result.success:
        logger.warning("WhatsApp template sync failed for account %s", account.id)
        _flag_expired_token(db, account, result.meta_error_code)
        return None
    templates = [row for row in (result.data or []) if isinstance(row, dict)]
    sync_campaign_templates(db, account, templates, _now())
    db.commit()
    return None


def _connected_accounts(db: OrmSession) -> list[MetaChannelAccount]:
    return list(
        db.scalars(
            select(MetaChannelAccount)
            .join(
                ChannelConnection,
                (ChannelConnection.tenant_id == MetaChannelAccount.tenant_id)
                & (ChannelConnection.id == MetaChannelAccount.connection_id),
            )
            .where(
                MetaChannelAccount.platform == "whatsapp",
                MetaChannelAccount.status == "connected",
                ChannelConnection.mode == "native",
                ChannelConnection.status == "active",
            )
        ).all()
    )


def _fan_out(job_type: str) -> Any:
    def handler(db: OrmSession, settings: Settings) -> None:
        for account in _connected_accounts(db):
            enqueue_once(
                db,
                settings,
                tenant_id=account.tenant_id,
                job_type=job_type,
                key="account_id",
                value=account.id,
            )
        db.commit()

    return handler


SCHEDULES = (
    Schedule("meta_whatsapp_health_poll", _fan_out(HEALTH_JOB), interval_seconds=15 * 60),
    Schedule("meta_whatsapp_template_sync", _fan_out(TEMPLATE_JOB), interval_seconds=60 * 60),
    Schedule("meta_whatsapp_stale_send_reaper", _reaper_schedule, interval_seconds=5 * 60),
    Schedule("meta_whatsapp_campaign_rollup", rollup_campaigns, interval_seconds=5 * 60),
    Schedule("meta_whatsapp_campaign_watchdog", run_watchdog, interval_seconds=5 * 60),
)


def register_engine() -> None:
    register_job(START_JOB, run_start)
    register_job(DISPATCH_JOB, run_dispatch)
    register_job(HEALTH_JOB, run_health_poll)
    register_job(TEMPLATE_JOB, run_template_sync)
    for schedule in SCHEDULES:
        register(schedule)
