"""Client routes: WhatsApp campaigns, outreach health and outreach settings (D2c).

Ported from Many `routes_whatsapp_outreach.py` (campaigns, outreach-health, health-refresh,
outreach-settings). Contacts, consent, templates and QR codes are D2b. Every route answers a
plain 404 while META_NATIVE_ENABLED is off; another tenant's ids answer 404. Roles come from
`app/core/permissions.py` (reads: campaigns.read; changes and sends: campaigns.run).
"""

import math
from collections import Counter
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.sql.elements import ColumnElement

from app.auth import cookies
from app.core.audit import record_audit
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.core.ratelimit import rate_limit
from app.core.tenancy import TenantContext, TenantContextDep
from app.db.models import ChannelConnection, MetaChannelAccount
from app.identity.locations import location_filter
from app.meta.whatsapp.models import WhatsappConsent
from app.meta.whatsapp.router import require_meta_native
from app.meta.whatsapp_campaigns import engine, policy
from app.meta.whatsapp_campaigns.models import WhatsappCampaign, WhatsappCampaignRecipient

router = APIRouter(tags=["meta-whatsapp-campaigns"], dependencies=[Depends(require_meta_native)])
CsrfOk = Annotated[None, Depends(cookies.require_csrf)]
CurrentSettings = Annotated[Settings, Depends(get_settings)]
PREFIX = "/api/v1/tenants/{tenant_id}/meta/whatsapp"
MUTATIONS_PER_MINUTE = 30
CampaignStatus = Literal[
    "draft", "scheduled", "running", "paused", "completed", "cancelled", "failed"
]


# --- schemas --------------------------------------------------------------------------------


class CampaignCreate(BaseModel):
    account_id: UUID
    name: str = Field(min_length=1, max_length=255)
    template_name: str = Field(min_length=1, max_length=512, pattern=r"^[a-z0-9_]+$")
    template_language: str = Field(min_length=2, max_length=15, pattern=r"^[A-Za-z_]+$")
    scheduled_at: datetime | None = None
    throttle_per_minute: int = Field(default=30, ge=1, le=1000)
    variable_mapping: dict[str, Any] = Field(default_factory=dict)


class CampaignPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    template_name: str | None = Field(
        default=None, min_length=1, max_length=512, pattern=r"^[a-z0-9_]+$"
    )
    template_language: str | None = Field(
        default=None, min_length=2, max_length=15, pattern=r"^[A-Za-z_]+$"
    )
    scheduled_at: datetime | None = None
    throttle_per_minute: int | None = Field(default=None, ge=1, le=1000)
    variable_mapping: dict[str, Any] | None = None


class DryRunIn(BaseModel):
    variable_mapping: dict[str, Any] | None = None


class ResumeIn(BaseModel):
    note: str = Field(min_length=1, max_length=4000)


class OutreachSettingsIn(BaseModel):
    ctwa_counts_as_consent: bool | None = None
    transactional_utility_attested: bool | None = None
    outreach_daily_cap: int | None = Field(default=None, ge=1, le=100000)


class CampaignOut(BaseModel):
    id: UUID
    account_id: UUID
    name: str
    status: str
    template_name: str
    template_language: str
    template_category: str | None
    template_status: str
    template_synced_at: datetime | None
    variable_mapping: dict[str, Any]
    throttle_per_minute: int
    scheduled_at: datetime | None
    started_at: datetime | None
    completed_at: datetime | None
    paused_reason: str | None
    total_recipients: int
    sent_count: int
    delivered_count: int
    read_count: int
    failed_count: int
    skipped_count: int
    created_at: datetime
    updated_at: datetime


class CampaignListOut(BaseModel):
    items: list[CampaignOut]


class StartOut(CampaignOut):
    dispatch_queued: bool


class ReasonCount(BaseModel):
    count: int
    reasons: dict[str, int]


class DryRunOut(BaseModel):
    eligible: int
    terminal_skips: ReasonCount
    deferrable_blocks: ReasonCount
    estimated_days_to_finish: int
    daily_cap: int
    used_in_rolling_24h: int


class StatsOut(BaseModel):
    campaign: CampaignOut
    recipient_statuses: dict[str, int]
    reasons: dict[str, int]
    row_count: int


class HealthOut(BaseModel):
    account_id: UUID
    display_name: str
    phone_number_id: str
    account_status: str
    blocked_reason: str | None
    quality_rating: str | None
    messaging_limit_tier: str | None
    outreach_paused: bool
    outreach_paused_reason: str | None
    outreach_paused_at: datetime | None
    health_checked_at: datetime | None
    health_age_seconds: float | None
    sent_recipient_count_24h: int
    daily_cap: int
    ctwa_counts_as_consent: bool
    transactional_utility_attested: bool


class HealthListOut(BaseModel):
    items: list[HealthOut]


class AcceptedOut(BaseModel):
    accepted: bool
    account_id: UUID


# --- helpers --------------------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(UTC)


def _limit(context: TenantContext, action: str, limit: int = MUTATIONS_PER_MINUTE) -> None:
    count, _ = rate_limit(
        context.db,
        key=f"meta-whatsapp-campaigns:{action}:{context.user.id}",
        limit=limit,
        window_seconds=60,
    )
    if count > limit:
        context.db.commit()
        raise ApiError(429, "RATE_LIMITED", "Too many changes. Please wait a moment.")


def _conflict(code: str, message: str | None = None) -> ApiError:
    return ApiError(409, code.upper()[:64], message or code.replace("_", " ").capitalize() + ".")


def _visible(context: TenantContext) -> ColumnElement[bool]:
    return location_filter(ChannelConnection.location_id, context.location_ids)


def _account(context: TenantContext, account_id: UUID, *, lock: bool = False) -> MetaChannelAccount:
    statement = (
        select(MetaChannelAccount)
        .join(
            ChannelConnection,
            (ChannelConnection.tenant_id == MetaChannelAccount.tenant_id)
            & (ChannelConnection.id == MetaChannelAccount.connection_id),
        )
        .where(
            MetaChannelAccount.tenant_id == context.tenant_id,
            MetaChannelAccount.id == account_id,
            MetaChannelAccount.platform == "whatsapp",
            _visible(context),
        )
    )
    if lock:
        statement = statement.with_for_update(of=MetaChannelAccount)
    account = context.db.scalar(statement)
    if account is None:
        raise ApiError(404, "NOT_FOUND", "Resource not found.")
    return account


def _campaign(context: TenantContext, campaign_id: UUID, *, lock: bool = False) -> WhatsappCampaign:
    statement = (
        select(WhatsappCampaign)
        .join(
            MetaChannelAccount,
            (MetaChannelAccount.tenant_id == WhatsappCampaign.tenant_id)
            & (MetaChannelAccount.id == WhatsappCampaign.account_id),
        )
        .join(
            ChannelConnection,
            (ChannelConnection.tenant_id == MetaChannelAccount.tenant_id)
            & (ChannelConnection.id == MetaChannelAccount.connection_id),
        )
        .where(
            WhatsappCampaign.tenant_id == context.tenant_id,
            WhatsappCampaign.id == campaign_id,
            _visible(context),
        )
    )
    if lock:
        statement = statement.with_for_update(of=WhatsappCampaign)
    campaign = context.db.scalar(statement)
    if campaign is None:
        raise ApiError(404, "NOT_FOUND", "Resource not found.")
    return campaign


def _out(campaign: WhatsappCampaign) -> CampaignOut:
    return CampaignOut.model_validate(campaign, from_attributes=True)


def _audit(
    context: TenantContext, action: str, campaign: WhatsappCampaign, **metadata: Any
) -> None:
    record_audit(
        context.db,
        action=f"meta_whatsapp_campaign.{action}",
        tenant_id=context.tenant_id,
        actor_user_id=context.user.id,
        target_type="whatsapp_campaign",
        target_id=str(campaign.id),
        metadata={"account_id": str(campaign.account_id), **metadata},
    )


def _queue_template_sync(
    context: TenantContext, settings: Settings, account: MetaChannelAccount
) -> None:
    engine.enqueue_once(
        context.db,
        settings,
        tenant_id=context.tenant_id,
        job_type=engine.TEMPLATE_JOB,
        key="account_id",
        value=account.id,
    )


# --- campaigns ------------------------------------------------------------------------------


@router.get(PREFIX + "/campaigns", response_model=CampaignListOut)
def list_campaigns(
    context: TenantContextDep,
    account_id: UUID | None = None,
    campaign_status: CampaignStatus | None = None,
) -> CampaignListOut:
    statement = (
        select(WhatsappCampaign)
        .join(
            MetaChannelAccount,
            (MetaChannelAccount.tenant_id == WhatsappCampaign.tenant_id)
            & (MetaChannelAccount.id == WhatsappCampaign.account_id),
        )
        .join(
            ChannelConnection,
            (ChannelConnection.tenant_id == MetaChannelAccount.tenant_id)
            & (ChannelConnection.id == MetaChannelAccount.connection_id),
        )
        .where(WhatsappCampaign.tenant_id == context.tenant_id, _visible(context))
    )
    if account_id is not None:
        statement = statement.where(WhatsappCampaign.account_id == account_id)
    if campaign_status is not None:
        statement = statement.where(WhatsappCampaign.status == campaign_status)
    rows = context.db.scalars(
        statement.order_by(WhatsappCampaign.created_at.desc(), WhatsappCampaign.id)
    ).all()
    return CampaignListOut(items=[_out(row) for row in rows])


@router.post(PREFIX + "/campaigns", response_model=CampaignOut, status_code=status.HTTP_201_CREATED)
def create_campaign(
    payload: CampaignCreate,
    context: TenantContextDep,
    _csrf: CsrfOk,
    settings: CurrentSettings,
) -> CampaignOut:
    _limit(context, "create")
    account = _account(context, payload.account_id)
    now = _now()
    campaign = WhatsappCampaign(
        tenant_id=context.tenant_id,
        account_id=account.id,
        name=payload.name.strip(),
        status="scheduled" if payload.scheduled_at else "draft",
        template_name=payload.template_name,
        template_language=payload.template_language,
        scheduled_at=payload.scheduled_at,
        throttle_per_minute=payload.throttle_per_minute,
        variable_mapping=payload.variable_mapping,
        created_by=context.user.id,
        created_at=now,
        updated_at=now,
    )
    context.db.add(campaign)
    context.db.flush()
    _queue_template_sync(context, settings, account)
    _audit(context, "created", campaign)
    context.db.commit()
    context.db.refresh(campaign)
    return _out(campaign)


@router.get(PREFIX + "/campaigns/{campaign_id}", response_model=CampaignOut)
def get_campaign(campaign_id: UUID, context: TenantContextDep) -> CampaignOut:
    return _out(_campaign(context, campaign_id))


@router.patch(PREFIX + "/campaigns/{campaign_id}", response_model=CampaignOut)
def patch_campaign(
    campaign_id: UUID,
    payload: CampaignPatch,
    context: TenantContextDep,
    _csrf: CsrfOk,
    settings: CurrentSettings,
) -> CampaignOut:
    _limit(context, "edit")
    campaign = _campaign(context, campaign_id, lock=True)
    if campaign.status not in {"draft", "scheduled"}:
        raise _conflict("campaign_not_editable")
    changes = payload.model_dump(exclude_unset=True)
    template_changed = False
    for key, value in changes.items():
        if value is None and key != "scheduled_at":
            continue
        if key in {"template_name", "template_language"} and value != getattr(campaign, key):
            template_changed = True
        setattr(campaign, key, value.strip() if key == "name" else value)
    if "scheduled_at" in changes:
        campaign.status = "scheduled" if campaign.scheduled_at else "draft"
    if template_changed:
        campaign.template_status = "unknown"
        campaign.template_category = None
        campaign.template_components = []
        campaign.template_synced_at = None
        _queue_template_sync(context, settings, _account(context, campaign.account_id))
    campaign.updated_at = _now()
    _audit(context, "edited", campaign, fields=sorted(changes))
    context.db.commit()
    context.db.refresh(campaign)
    return _out(campaign)


@router.post(PREFIX + "/campaigns/{campaign_id}/dry-run", response_model=DryRunOut)
def dry_run_campaign(
    campaign_id: UUID,
    context: TenantContextDep,
    _csrf: CsrfOk,
    payload: DryRunIn | None = None,
) -> DryRunOut:
    """Who would receive it now, who never will and why, without sending anything."""
    campaign = _campaign(context, campaign_id)
    account = _account(context, campaign.account_id)
    engine.apply_local_template(context.db, campaign, account.connection_id)
    mapping = (
        payload.variable_mapping
        if payload is not None and payload.variable_mapping is not None
        else campaign.variable_mapping
    )
    now = _now()
    consents = context.db.scalars(
        select(WhatsappConsent).where(
            WhatsappConsent.tenant_id == context.tenant_id,
            WhatsappConsent.connection_id == account.connection_id,
        )
    ).all()
    terminal: Counter[str] = Counter()
    deferrable: Counter[str] = Counter()
    eligible = 0
    for consent in consents:
        decision = policy.evaluate_can_send(
            context.db,
            campaign=campaign,
            account=account,
            consent=consent,
            recipient=None,
            now=now,
            enforce_campaign_status=False,
            enforce_daily_cap=False,
        )
        if not decision.allowed and not decision.deferrable:
            terminal[decision.reason_code or "unknown"] += 1
            continue
        try:
            policy.resolve_variables(mapping, campaign.template_components, None)
        except policy.VariableMappingError:
            terminal["variable_unresolved"] += 1
            continue
        if decision.allowed:
            eligible += 1
        else:
            deferrable[decision.reason_code or "unknown"] += 1
    health = policy.account_health(account)
    used = policy.daily_recipient_count(context.db, account, now)
    sendable_total = eligible + sum(deferrable.values())
    remaining_today = max(0, health.outreach_daily_cap - used)
    cap_blocked = max(0, eligible - remaining_today)
    if cap_blocked:
        deferrable["daily_cap_reached"] += cap_blocked
    days = math.ceil((sendable_total + used) / health.outreach_daily_cap) if sendable_total else 0
    context.db.commit()
    return DryRunOut(
        eligible=eligible - cap_blocked,
        terminal_skips=ReasonCount(count=sum(terminal.values()), reasons=dict(terminal)),
        deferrable_blocks=ReasonCount(count=sum(deferrable.values()), reasons=dict(deferrable)),
        estimated_days_to_finish=days,
        daily_cap=health.outreach_daily_cap,
        used_in_rolling_24h=used,
    )


@router.post(
    PREFIX + "/campaigns/{campaign_id}/start",
    response_model=StartOut,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_campaign(
    campaign_id: UUID, context: TenantContextDep, _csrf: CsrfOk, settings: CurrentSettings
) -> StartOut:
    _limit(context, "transition")
    campaign = _campaign(context, campaign_id, lock=True)
    if campaign.status not in {"draft", "scheduled"}:
        raise _conflict("illegal_campaign_transition")
    account = _account(context, campaign.account_id)
    engine.apply_local_template(context.db, campaign, account.connection_id)
    if campaign.template_status != "approved":
        raise _conflict("template_not_approved", "The template is not approved by Meta yet.")
    if campaign.template_category == "authentication":
        raise _conflict("template_category_unsupported")
    try:
        policy.validate_variable_mapping(campaign.variable_mapping, campaign.template_components)
    except policy.VariableMappingError as exc:
        raise _conflict("variable_mapping_invalid", str(exc)[:300]) from None
    reason = policy.health_reason(account, _now())
    if reason:
        raise _conflict(reason)
    # The start job freezes the audience and moves the campaign to running.
    scheduled = campaign.scheduled_at
    engine.enqueue_once(
        context.db,
        settings,
        tenant_id=context.tenant_id,
        job_type=engine.START_JOB,
        key="campaign_id",
        value=campaign.id,
        run_at=scheduled if scheduled and scheduled > _now() else None,
    )
    _audit(context, "start_requested", campaign)
    context.db.commit()
    return StartOut(**_out(campaign).model_dump(), dispatch_queued=True)


@router.post(PREFIX + "/campaigns/{campaign_id}/pause", response_model=CampaignOut)
def pause_campaign(campaign_id: UUID, context: TenantContextDep, _csrf: CsrfOk) -> CampaignOut:
    _limit(context, "transition")
    campaign = _campaign(context, campaign_id, lock=True)
    if campaign.status != "running":
        raise _conflict("illegal_campaign_transition")
    campaign.status = "paused"
    campaign.paused_reason = "operator"
    campaign.updated_at = _now()
    _audit(context, "status_changed", campaign, old="running", new="paused")
    context.db.commit()
    context.db.refresh(campaign)
    return _out(campaign)


@router.post(PREFIX + "/campaigns/{campaign_id}/resume", response_model=CampaignOut)
def resume_campaign(
    campaign_id: UUID,
    payload: ResumeIn,
    context: TenantContextDep,
    _csrf: CsrfOk,
    settings: CurrentSettings,
) -> CampaignOut:
    """Resume after a pause: health must be fresh, not RED, and polled AFTER the pause."""
    _limit(context, "transition")
    campaign = _campaign(context, campaign_id, lock=True)
    if campaign.status != "paused":
        raise _conflict("illegal_campaign_transition")
    account = _account(context, campaign.account_id, lock=True)
    now = _now()
    reason = policy.health_reason(account, now)
    if reason and reason != "outreach_paused":
        raise _conflict(reason)
    health = policy.account_health(account)
    paused_at = health.outreach_paused_at
    if paused_at is None and not health.outreach_paused:
        # A campaign pause (operator or breaker) does not pause the account: require a health
        # poll newer than the campaign's own transition.
        paused_at = campaign.updated_at
    checked = health.health_checked_at
    if paused_at is None or checked is None or checked <= paused_at:
        raise _conflict("health_unconfirmed", "Refresh the account health before resuming.")
    campaign.status = "running"
    campaign.paused_reason = None
    campaign.completed_at = None
    campaign.updated_at = now
    policy.update_account_settings(
        account, outreach_paused=False, outreach_paused_reason=None, outreach_paused_at=None
    )
    engine.clear_gates(context.db, account, campaign)
    engine.schedule_dispatch(context.db, settings, campaign)
    _audit(context, "status_changed", campaign, old="paused", new="running", note=payload.note)
    context.db.commit()
    context.db.refresh(campaign)
    return _out(campaign)


@router.post(PREFIX + "/campaigns/{campaign_id}/cancel", response_model=CampaignOut)
def cancel_campaign(campaign_id: UUID, context: TenantContextDep, _csrf: CsrfOk) -> CampaignOut:
    _limit(context, "transition")
    campaign = _campaign(context, campaign_id, lock=True)
    if campaign.status not in {"draft", "scheduled", "running", "paused"}:
        raise _conflict("illegal_campaign_transition")
    old = campaign.status
    campaign.status = "cancelled"
    campaign.updated_at = _now()
    # Pending recipients stay as they are; dispatch only ever selects running campaigns.
    _audit(context, "status_changed", campaign, old=old, new="cancelled")
    context.db.commit()
    context.db.refresh(campaign)
    return _out(campaign)


@router.get(PREFIX + "/campaigns/{campaign_id}/stats", response_model=StatsOut)
def campaign_stats(campaign_id: UUID, context: TenantContextDep) -> StatsOut:
    campaign = _campaign(context, campaign_id)
    scope = (
        WhatsappCampaignRecipient.tenant_id == context.tenant_id,
        WhatsappCampaignRecipient.campaign_id == campaign.id,
    )
    grouped = {
        str(key): int(count)
        for key, count in context.db.execute(
            select(WhatsappCampaignRecipient.status, func.count(WhatsappCampaignRecipient.id))
            .where(*scope)
            .group_by(WhatsappCampaignRecipient.status)
        ).all()
    }
    reasons = {
        str(key): int(count)
        for key, count in context.db.execute(
            select(WhatsappCampaignRecipient.error_code, func.count(WhatsappCampaignRecipient.id))
            .where(*scope, WhatsappCampaignRecipient.error_code.is_not(None))
            .group_by(WhatsappCampaignRecipient.error_code)
        ).all()
    }
    return StatsOut(
        campaign=_out(campaign),
        recipient_statuses=grouped,
        reasons=reasons,
        row_count=sum(grouped.values()),
    )


# --- health and outreach settings ------------------------------------------------------------


def _health_out(context: TenantContext, account: MetaChannelAccount) -> HealthOut:
    now = _now()
    health = policy.account_health(account)
    checked = health.health_checked_at
    return HealthOut(
        account_id=account.id,
        display_name=account.display_name,
        phone_number_id=account.external_id,
        account_status=account.status,
        blocked_reason=policy.health_reason(account, now),
        quality_rating=health.quality_rating,
        messaging_limit_tier=health.messaging_limit_tier,
        outreach_paused=health.outreach_paused,
        outreach_paused_reason=health.outreach_paused_reason,
        outreach_paused_at=health.outreach_paused_at,
        health_checked_at=checked,
        health_age_seconds=(now - checked).total_seconds() if checked else None,
        sent_recipient_count_24h=policy.daily_recipient_count(context.db, account, now),
        daily_cap=health.outreach_daily_cap,
        ctwa_counts_as_consent=health.ctwa_counts_as_consent,
        transactional_utility_attested=health.transactional_utility_attested,
    )


@router.get(PREFIX + "/health", response_model=HealthListOut)
def outreach_health(context: TenantContextDep) -> HealthListOut:
    accounts = context.db.scalars(
        select(MetaChannelAccount)
        .join(
            ChannelConnection,
            (ChannelConnection.tenant_id == MetaChannelAccount.tenant_id)
            & (ChannelConnection.id == MetaChannelAccount.connection_id),
        )
        .where(
            MetaChannelAccount.tenant_id == context.tenant_id,
            MetaChannelAccount.platform == "whatsapp",
            MetaChannelAccount.status != "disconnected",
            _visible(context),
        )
        .order_by(MetaChannelAccount.created_at, MetaChannelAccount.id)
    ).all()
    return HealthListOut(items=[_health_out(context, account) for account in accounts])


@router.post(
    PREFIX + "/health/{account_id}/refresh",
    response_model=AcceptedOut,
    status_code=status.HTTP_202_ACCEPTED,
)
def refresh_health(
    account_id: UUID, context: TenantContextDep, _csrf: CsrfOk, settings: CurrentSettings
) -> AcceptedOut:
    account = _account(context, account_id)
    # One refresh per account per minute (Many's Redis NX key).
    count, _ = rate_limit(
        context.db, key=f"meta-whatsapp-health:{account.id}", limit=1, window_seconds=60
    )
    if count > 1:
        context.db.commit()
        raise ApiError(429, "RATE_LIMITED", "Health was refreshed recently. Please wait a minute.")
    engine.enqueue_once(
        context.db,
        settings,
        tenant_id=context.tenant_id,
        job_type=engine.HEALTH_JOB,
        key="account_id",
        value=account.id,
    )
    context.db.commit()
    return AcceptedOut(accepted=True, account_id=account.id)


@router.patch(PREFIX + "/outreach-settings/{account_id}", response_model=HealthOut)
def update_outreach_settings(
    account_id: UUID, payload: OutreachSettingsIn, context: TenantContextDep, _csrf: CsrfOk
) -> HealthOut:
    """Consent and cap rules for campaigns. Opt-in/out keywords and the welcome text are the
    account's AI settings (D2a) and are not duplicated here."""
    _limit(context, "settings")
    account = _account(context, account_id, lock=True)
    values = {k: v for k, v in payload.model_dump(exclude_unset=True).items() if v is not None}
    before = policy.account_health(account)
    old = {key: getattr(before, key) for key in values}
    if values:
        policy.update_account_settings(account, **values)
    record_audit(
        context.db,
        action="meta_whatsapp.outreach_settings_updated",
        tenant_id=context.tenant_id,
        actor_user_id=context.user.id,
        target_type="meta_channel_account",
        target_id=str(account.id),
        metadata={"old": old, "new": values},
    )
    context.db.commit()
    context.db.refresh(account)
    return _health_out(context, account)
