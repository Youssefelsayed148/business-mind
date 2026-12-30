"""One automations API for every platform: /api/v1/tenants/{tenant_id}/meta/automations (D4a).

Ported from Many `routes_facebook.py` (campaign routes), `routes_org_automations.py` (list,
on/off, run log, conflicts, clone) and `routes_campaigns.py` (`simulate`, keywords),
tenant-scoped with Business Mind roles: everyone reads (`campaigns.read`), Managers and up edit
(`campaigns.manage`), Admins and up delete (`campaigns.run`). Every route answers a plain 404
while META_NATIVE_ENABLED is off (checked before authentication); another tenant's ids answer
404. The `platform` column is part of every answer, so Instagram (D5b) plugs into the same
routes: only the pipeline behind a platform differs.
"""

from collections import defaultdict
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import Select, delete, func, select
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.auth import cookies
from app.core.audit import record_audit
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.core.ratelimit import rate_limit
from app.core.tenancy import TenantContext, TenantContextDep
from app.db.models import ChannelConnection, MetaChannelAccount
from app.identity.locations import location_filter
from app.meta.automations import service
from app.meta.automations.matching import (
    find_matching_keyword,
    keywords_overlap,
    normalize_comment,
    post_matches,
    render_template,
    validate_template,
)
from app.meta.automations.models import (
    AutomationLog,
    ChannelComment,
    CommentCampaign,
    CommentCampaignKeyword,
)
from app.meta.instagram.messaging import BUTTON_LABEL_LIMIT, CARD_TEXT_LIMIT, is_web_url


def require_meta_native(settings: Annotated[Settings, Depends(get_settings)]) -> None:
    if not settings.meta_native_enabled:
        raise StarletteHTTPException(status_code=404, detail="Not Found")


router = APIRouter(tags=["meta-automations"], dependencies=[Depends(require_meta_native)])
CsrfOk = Annotated[None, Depends(cookies.require_csrf)]
PREFIX = "/api/v1/tenants/{tenant_id}/meta/automations"
ITEM = PREFIX + "/{automation_id}"
MUTATIONS_PER_MINUTE = 30
MAX_KEYWORDS = 50

Platform = Literal["facebook", "instagram"]
Status = Literal["draft", "active", "paused"]
TargetScope = Literal["any_post", "specific_post"]
MatchType = Literal["contains", "exact", "starts_with"]
DeliveryMode = Literal["instant", "follow_prompt"]


# --- schemas ---------------------------------------------------------------------------------


class KeywordOut(BaseModel):
    id: UUID
    keyword: str


class StatsOut(BaseModel):
    triggers: int
    sent: int
    failed: int


class AutomationOut(BaseModel):
    id: UUID
    platform: Platform
    kind: Literal["comment_to_dm"] = "comment_to_dm"
    account_id: UUID
    account_name: str
    account_external_id: str
    account_status: str
    name: str
    description: str | None
    status: Status
    enabled: bool
    target_scope: TargetScope
    target_post_id: str | None
    target_post_label: str | None
    target_post_url: str | None
    match_type: MatchType
    message_template: str
    link_url: str | None
    cooldown_hours: int
    delivery_mode: DeliveryMode
    comment_reply_enabled: bool
    comment_reply_text: str | None
    follow_prompt_title: str | None
    follow_prompt_description: str | None
    follow_prompt_profile_url: str | None
    follow_prompt_button_label: str | None
    follow_prompt_profile_label: str | None
    keywords: list[KeywordOut]
    stats: StatsOut
    created_at: datetime
    updated_at: datetime


class AutomationDetailOut(AutomationOut):
    # Received comments of this automation by outcome (queued, sent, failed, cooldown, ...).
    comments: dict[str, int]


class AutomationListOut(BaseModel):
    items: list[AutomationOut]


class _Editable(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    target_scope: TargetScope | None = None
    target_post_id: str | None = Field(default=None, max_length=255)
    target_post_label: str | None = Field(default=None, max_length=255)
    target_post_url: str | None = Field(default=None, max_length=2000)
    match_type: MatchType | None = None
    message_template: str | None = Field(default=None, max_length=1000)
    link_url: str | None = Field(default=None, max_length=2000)
    cooldown_hours: int | None = Field(default=None, ge=0, le=8760)
    delivery_mode: DeliveryMode | None = None
    comment_reply_enabled: bool | None = None
    comment_reply_text: str | None = Field(default=None, max_length=1000)
    # Meta's limits for a card (title and text) and for a button title.
    follow_prompt_title: str | None = Field(default=None, max_length=CARD_TEXT_LIMIT)
    follow_prompt_description: str | None = Field(default=None, max_length=CARD_TEXT_LIMIT)
    follow_prompt_profile_url: str | None = Field(default=None, max_length=2000)
    follow_prompt_button_label: str | None = Field(default=None, max_length=BUTTON_LABEL_LIMIT)
    follow_prompt_profile_label: str | None = Field(default=None, max_length=BUTTON_LABEL_LIMIT)


class AutomationCreate(_Editable):
    account_id: UUID
    name: str = Field(min_length=1, max_length=255)
    keywords: list[str] = Field(default_factory=list, max_length=MAX_KEYWORDS)


class AutomationUpdate(_Editable):
    pass


class KeywordIn(BaseModel):
    keyword: str = Field(min_length=1, max_length=255)


class SimulateIn(BaseModel):
    comment_text: str = Field(min_length=1, max_length=2000)
    username: str = Field(default="there", max_length=120)
    post_id: str | None = Field(default=None, max_length=255)


class SimulateOut(BaseModel):
    matched: bool
    matched_keyword: str | None
    rendered_message: str | None
    # Why a real comment like this one would not be answered now (empty: it would be).
    blocked_by: list[str]


class LogEntryOut(BaseModel):
    id: UUID
    action: str
    created_at: datetime
    details: dict[str, Any]


class LogOut(BaseModel):
    items: list[LogEntryOut]


class ConflictAutomationOut(BaseModel):
    id: UUID
    name: str
    status: Status


class ConflictOut(BaseModel):
    platform: Platform
    account_id: UUID
    keywords: list[str]
    live: bool
    automations: list[ConflictAutomationOut]


class ConflictListOut(BaseModel):
    items: list[ConflictOut]


# --- helpers ---------------------------------------------------------------------------------


def _limit(context: TenantContext, action: str) -> None:
    count, _ = rate_limit(
        context.db,
        key=f"meta-automations:{action}:{context.user.id}",
        limit=MUTATIONS_PER_MINUTE,
        window_seconds=60,
    )
    if count > MUTATIONS_PER_MINUTE:
        context.db.commit()
        raise ApiError(429, "RATE_LIMITED", "Too many automation changes. Please wait a moment.")


def _not_found() -> ApiError:
    return ApiError(404, "NOT_FOUND", "Resource not found.")


def _scoped_accounts(context: TenantContext) -> Select[tuple[MetaChannelAccount]]:
    """Accounts of this tenant inside the caller's locations (join for every lookup)."""
    return (
        select(MetaChannelAccount)
        .join(
            ChannelConnection,
            (ChannelConnection.tenant_id == MetaChannelAccount.tenant_id)
            & (ChannelConnection.id == MetaChannelAccount.connection_id),
        )
        .where(
            MetaChannelAccount.tenant_id == context.tenant_id,
            location_filter(ChannelConnection.location_id, context.location_ids),
        )
    )


def _account(context: TenantContext, account_id: UUID) -> MetaChannelAccount:
    account = context.db.scalar(
        _scoped_accounts(context).where(MetaChannelAccount.id == account_id)
    )
    if account is None or account.platform not in service.PLATFORM_TOKEN:
        raise _not_found()
    return account


def _campaign(
    context: TenantContext, automation_id: UUID, *, lock: bool = False
) -> tuple[CommentCampaign, MetaChannelAccount]:
    statement = (
        select(CommentCampaign, MetaChannelAccount)
        .join(
            MetaChannelAccount,
            (MetaChannelAccount.tenant_id == CommentCampaign.tenant_id)
            & (MetaChannelAccount.id == CommentCampaign.account_id),
        )
        .join(
            ChannelConnection,
            (ChannelConnection.tenant_id == MetaChannelAccount.tenant_id)
            & (ChannelConnection.id == MetaChannelAccount.connection_id),
        )
        .where(
            CommentCampaign.tenant_id == context.tenant_id,
            CommentCampaign.id == automation_id,
            location_filter(ChannelConnection.location_id, context.location_ids),
        )
    )
    if lock:
        statement = statement.with_for_update(of=CommentCampaign)
    row = context.db.execute(statement).one_or_none()
    if row is None:
        raise _not_found()
    return cast(tuple[CommentCampaign, MetaChannelAccount], tuple(row))


def _out(
    campaign: CommentCampaign,
    account: MetaChannelAccount,
    keywords: list[CommentCampaignKeyword],
) -> AutomationOut:
    return AutomationOut(
        id=campaign.id,
        platform=cast(Platform, campaign.platform),
        account_id=account.id,
        account_name=account.display_name,
        account_external_id=account.external_id,
        account_status=account.status,
        name=campaign.name,
        description=campaign.description,
        status=cast(Status, campaign.status),
        enabled=campaign.status == "active",
        target_scope=cast(TargetScope, campaign.target_scope),
        target_post_id=campaign.target_post_id,
        target_post_label=campaign.target_post_label,
        target_post_url=campaign.target_post_url,
        match_type=cast(MatchType, campaign.match_type),
        message_template=campaign.message_template,
        link_url=campaign.link_url,
        cooldown_hours=campaign.cooldown_hours,
        delivery_mode=cast(DeliveryMode, campaign.delivery_mode),
        comment_reply_enabled=campaign.comment_reply_enabled,
        comment_reply_text=campaign.comment_reply_text,
        follow_prompt_title=campaign.follow_prompt_title,
        follow_prompt_description=campaign.follow_prompt_description,
        follow_prompt_profile_url=campaign.follow_prompt_profile_url,
        follow_prompt_button_label=campaign.follow_prompt_button_label,
        follow_prompt_profile_label=campaign.follow_prompt_profile_label,
        keywords=[KeywordOut(id=k.id, keyword=k.normalized_keyword) for k in keywords],
        stats=StatsOut(
            triggers=campaign.total_triggers,
            sent=campaign.successful_sends,
            failed=campaign.failed_sends,
        ),
        created_at=campaign.created_at,
        updated_at=campaign.updated_at,
    )


def _keywords(context: TenantContext, campaign: CommentCampaign) -> list[CommentCampaignKeyword]:
    return service.keywords_by_campaign(context.db, context.tenant_id, [campaign.id])[campaign.id]


def _detail(
    context: TenantContext, campaign: CommentCampaign, account: MetaChannelAccount
) -> AutomationDetailOut:
    counts = context.db.execute(
        select(ChannelComment.status, func.count())
        .where(
            ChannelComment.tenant_id == context.tenant_id,
            ChannelComment.campaign_id == campaign.id,
        )
        .group_by(ChannelComment.status)
    ).all()
    base = _out(campaign, account, _keywords(context, campaign))
    return AutomationDetailOut(**base.model_dump(), comments={str(s): int(n) for s, n in counts})


def _audit(context: TenantContext, action: str, campaign: CommentCampaign, **meta: Any) -> None:
    record_audit(
        context.db,
        action=f"meta_automation.{action}",
        tenant_id=context.tenant_id,
        actor_user_id=context.user.id,
        target_type="comment_campaign",
        target_id=str(campaign.id),
        metadata={"platform": campaign.platform, **meta},
    )


def _normalized(keyword: str) -> str:
    value = normalize_comment(keyword)
    if not value:
        raise ApiError(422, "VALIDATION_ERROR", "A keyword cannot be empty after normalization.")
    return value[:255]


def _check_template(template: str) -> None:
    try:
        validate_template(template)
    except ValueError as exc:
        raise ApiError(422, "INVALID_TEMPLATE", str(exc)) from None


def _apply(campaign: CommentCampaign, changes: dict[str, Any]) -> None:
    """Many's edit rules: a template is validated; `any_post` clears the chosen post; a
    specific-post automation needs a post; Facebook has no follow gate (instant only)."""
    if changes.get("message_template") is not None:
        _check_template(changes["message_template"])
    profile_url = (changes.get("follow_prompt_profile_url") or "").strip()
    if profile_url and not is_web_url(profile_url):
        raise ApiError(422, "INVALID_PROFILE_URL", "The profile link must start with https://.")
    if changes.get("target_scope") == "any_post":
        changes.update(target_post_id=None, target_post_label=None, target_post_url=None)
    for field, value in changes.items():
        if (
            field
            in {
                "name",
                "match_type",
                "target_scope",
                "message_template",
                "cooldown_hours",
                "delivery_mode",
                "comment_reply_enabled",
            }
            and value is None
        ):
            continue  # not nullable: None means "unchanged"
        setattr(campaign, field, value)
    if campaign.target_scope == "specific_post" and not campaign.target_post_id:
        raise ApiError(422, "POST_REQUIRED", "Choose the post this automation answers comments on.")
    if campaign.platform == "facebook" and campaign.delivery_mode != "instant":
        raise ApiError(
            422, "DELIVERY_MODE_UNSUPPORTED", "Facebook automations only support instant delivery."
        )


# --- routes ----------------------------------------------------------------------------------


@router.get(PREFIX, response_model=AutomationListOut)
def list_automations(
    context: TenantContextDep, platform: Platform | None = None
) -> AutomationListOut:
    accounts = _scoped_accounts(context).subquery()
    statement = (
        select(CommentCampaign, MetaChannelAccount)
        .join(
            MetaChannelAccount,
            (MetaChannelAccount.tenant_id == CommentCampaign.tenant_id)
            & (MetaChannelAccount.id == CommentCampaign.account_id),
        )
        .where(
            CommentCampaign.tenant_id == context.tenant_id,
            CommentCampaign.account_id.in_(select(accounts.c.id)),
        )
        .order_by(CommentCampaign.updated_at.desc(), CommentCampaign.id)
    )
    if platform is not None:
        statement = statement.where(CommentCampaign.platform == platform)
    rows = context.db.execute(statement).all()
    keywords = service.keywords_by_campaign(
        context.db, context.tenant_id, [campaign.id for campaign, _ in rows]
    )
    return AutomationListOut(
        items=[_out(campaign, account, keywords[campaign.id]) for campaign, account in rows]
    )


@router.post(PREFIX, response_model=AutomationDetailOut, status_code=status.HTTP_201_CREATED)
def create_automation(
    payload: AutomationCreate, context: TenantContextDep, _csrf: CsrfOk
) -> AutomationDetailOut:
    _limit(context, "create")
    account = _account(context, payload.account_id)
    now = datetime.now(UTC)
    campaign = CommentCampaign(
        tenant_id=context.tenant_id,
        account_id=account.id,
        platform=account.platform,
        name=payload.name,
        status="draft",
        target_scope="any_post",
        match_type="contains",
        message_template="",
        cooldown_hours=168,
        delivery_mode="instant",
        comment_reply_enabled=False,
        total_triggers=0,
        successful_sends=0,
        failed_sends=0,
        created_by=context.user.id,
        created_at=now,
        updated_at=now,
    )
    _apply(campaign, payload.model_dump(exclude={"account_id", "keywords"}, exclude_unset=True))
    context.db.add(campaign)
    context.db.flush()
    seen: set[str] = set()
    for raw in payload.keywords:
        value = normalize_comment(raw)[:255]
        if value and value not in seen:
            seen.add(value)
            context.db.add(
                CommentCampaignKeyword(
                    tenant_id=context.tenant_id, campaign_id=campaign.id, normalized_keyword=value
                )
            )
    _audit(context, "created", campaign, account_id=str(account.id))
    context.db.commit()
    return _detail(context, campaign, account)


@router.get(PREFIX + "/conflicts", response_model=ConflictListOut)
def automation_conflicts(context: TenantContextDep) -> ConflictListOut:
    """Pairs of automations on one account whose keywords and post overlap, so one comment
    could match both (only the older one answers). `live`: both are on; otherwise one is a
    draft that would overlap once turned on. Read-only."""
    accounts = _scoped_accounts(context).subquery()
    campaigns = list(
        context.db.scalars(
            select(CommentCampaign)
            .where(
                CommentCampaign.tenant_id == context.tenant_id,
                CommentCampaign.status.in_(("active", "draft")),
                CommentCampaign.account_id.in_(select(accounts.c.id)),
            )
            .order_by(CommentCampaign.created_at, CommentCampaign.id)
        )
    )
    keywords = service.keywords_by_campaign(
        context.db, context.tenant_id, [c.id for c in campaigns]
    )
    groups: dict[UUID, list[CommentCampaign]] = defaultdict(list)
    for campaign in campaigns:
        groups[campaign.account_id].append(campaign)
    out: list[ConflictOut] = []
    for group in groups.values():
        for i, x in enumerate(group):
            for y in group[i + 1 :]:
                if x.status != "active" and y.status != "active":
                    continue
                sx = x.target_post_id if x.target_scope == "specific_post" else None
                sy = y.target_post_id if y.target_scope == "specific_post" else None
                if sx is not None and sy is not None and sx != sy:
                    continue
                shared = sorted(
                    {
                        a.normalized_keyword
                        for a in keywords[x.id]
                        for b in keywords[y.id]
                        if keywords_overlap(
                            a.normalized_keyword, b.normalized_keyword, x.match_type, y.match_type
                        )
                    }
                )
                if not shared:
                    continue
                out.append(
                    ConflictOut(
                        platform=cast(Platform, x.platform),
                        account_id=x.account_id,
                        keywords=shared,
                        live=x.status == "active" and y.status == "active",
                        automations=[
                            ConflictAutomationOut(
                                id=c.id, name=c.name, status=cast(Status, c.status)
                            )
                            for c in (x, y)
                        ],
                    )
                )
    return ConflictListOut(items=out)


@router.get(ITEM, response_model=AutomationDetailOut)
def get_automation(automation_id: UUID, context: TenantContextDep) -> AutomationDetailOut:
    return _detail(context, *_campaign(context, automation_id))


@router.patch(ITEM, response_model=AutomationDetailOut)
def update_automation(
    automation_id: UUID, payload: AutomationUpdate, context: TenantContextDep, _csrf: CsrfOk
) -> AutomationDetailOut:
    _limit(context, "update")
    campaign, account = _campaign(context, automation_id, lock=True)
    changes = payload.model_dump(exclude_unset=True)
    _apply(campaign, changes)
    campaign.updated_at = datetime.now(UTC)
    _audit(context, "updated", campaign, fields=sorted(changes))
    context.db.commit()
    return _detail(context, campaign, account)


def _set_status(
    context: TenantContext, automation_id: UUID, new_status: Status
) -> AutomationDetailOut:
    _limit(context, "status")
    campaign, account = _campaign(context, automation_id, lock=True)
    service.change_status(context.db, campaign, account, new_status, actor_user_id=context.user.id)
    context.db.commit()
    return _detail(context, campaign, account)


@router.post(ITEM + "/activate", response_model=AutomationDetailOut)
def activate_automation(
    automation_id: UUID, context: TenantContextDep, _csrf: CsrfOk
) -> AutomationDetailOut:
    return _set_status(context, automation_id, "active")


@router.post(ITEM + "/pause", response_model=AutomationDetailOut)
def pause_automation(
    automation_id: UUID, context: TenantContextDep, _csrf: CsrfOk
) -> AutomationDetailOut:
    return _set_status(context, automation_id, "paused")


@router.delete(ITEM, status_code=status.HTTP_204_NO_CONTENT)
def delete_automation(automation_id: UUID, context: TenantContextDep, _csrf: CsrfOk) -> Response:
    """Delete the automation, its keywords and cooldowns. Received comments and the run log
    stay (their link to the automation is cleared)."""
    _limit(context, "delete")
    campaign, _account_row = _campaign(context, automation_id, lock=True)
    _audit(context, "deleted", campaign, name=campaign.name)
    context.db.delete(campaign)
    context.db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(ITEM + "/log", response_model=LogOut)
def automation_log(
    automation_id: UUID,
    context: TenantContextDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> LogOut:
    campaign, _account_row = _campaign(context, automation_id)
    rows = context.db.scalars(
        select(AutomationLog)
        .where(
            AutomationLog.tenant_id == context.tenant_id,
            AutomationLog.campaign_id == campaign.id,
        )
        .order_by(AutomationLog.created_at.desc(), AutomationLog.id.desc())
        .limit(limit)
    )
    return LogOut(
        items=[
            LogEntryOut(id=r.id, action=r.action, created_at=r.created_at, details=r.details)
            for r in rows
        ]
    )


_NOT_COPIED = {
    "id",
    "status",
    "created_at",
    "updated_at",
    "created_by",
    "total_triggers",
    "successful_sends",
    "failed_sends",
}


@router.post(
    ITEM + "/clone", response_model=AutomationDetailOut, status_code=status.HTTP_201_CREATED
)
def clone_automation(
    automation_id: UUID, context: TenantContextDep, _csrf: CsrfOk
) -> AutomationDetailOut:
    """Copy as a draft named '<name> (copy)' with zeroed counters and the same keywords."""
    _limit(context, "clone")
    source, account = _campaign(context, automation_id)
    values = {
        column.key: getattr(source, column.key)
        for column in CommentCampaign.__table__.columns
        if column.key not in _NOT_COPIED
    }
    now = datetime.now(UTC)
    values["name"] = f"{source.name} (copy)"[:255]
    copy = CommentCampaign(
        **values,
        status="draft",
        total_triggers=0,
        successful_sends=0,
        failed_sends=0,
        created_by=context.user.id,
        created_at=now,
        updated_at=now,
    )
    context.db.add(copy)
    context.db.flush()
    for keyword in _keywords(context, source):
        context.db.add(
            CommentCampaignKeyword(
                tenant_id=context.tenant_id,
                campaign_id=copy.id,
                normalized_keyword=keyword.normalized_keyword,
            )
        )
    _audit(context, "cloned", copy, source_id=str(source.id))
    context.db.commit()
    return _detail(context, copy, account)


@router.post(ITEM + "/simulate", response_model=SimulateOut)
def simulate_automation(
    automation_id: UUID, payload: SimulateIn, context: TenantContextDep, _csrf: CsrfOk
) -> SimulateOut:
    """Dry match of a sample comment: which keyword it hits and the DM it would get. Nothing
    is stored or sent."""
    campaign, account = _campaign(context, automation_id)
    keywords = [k.normalized_keyword for k in _keywords(context, campaign)]
    matched = find_matching_keyword(payload.comment_text, keywords, campaign.match_type)
    blocked: list[str] = []
    if campaign.status != "active":
        blocked.append("not_active")
    if account.status != "connected":
        blocked.append("account_not_connected")
    if payload.post_id is not None and not post_matches(
        campaign.target_scope, campaign.target_post_id, payload.post_id
    ):
        blocked.append("other_post")
    rendered: str | None = None
    if matched:
        try:
            rendered = render_template(
                campaign.message_template,
                {
                    "username": payload.username or "there",
                    "campaign_name": campaign.name,
                    "keyword": matched,
                    "link": campaign.link_url or "",
                },
            )
        except ValueError:
            blocked.append("invalid_template")
    else:
        blocked.append("no_keyword_match")
    return SimulateOut(
        matched=matched is not None,
        matched_keyword=matched,
        rendered_message=rendered,
        blocked_by=blocked,
    )


@router.post(
    ITEM + "/keywords", response_model=AutomationDetailOut, status_code=status.HTTP_201_CREATED
)
def add_keyword(
    automation_id: UUID, payload: KeywordIn, context: TenantContextDep, _csrf: CsrfOk
) -> AutomationDetailOut:
    _limit(context, "keyword")
    campaign, account = _campaign(context, automation_id, lock=True)
    value = _normalized(payload.keyword)
    if len(_keywords(context, campaign)) >= MAX_KEYWORDS:
        raise ApiError(422, "TOO_MANY_KEYWORDS", f"An automation can have {MAX_KEYWORDS} keywords.")
    try:
        with context.db.begin_nested():
            context.db.add(
                CommentCampaignKeyword(
                    tenant_id=context.tenant_id, campaign_id=campaign.id, normalized_keyword=value
                )
            )
            context.db.flush()
    except IntegrityError:
        raise ApiError(
            409, "KEYWORD_EXISTS", "This keyword is already in the automation."
        ) from None
    campaign.updated_at = datetime.now(UTC)
    _audit(context, "keyword_added", campaign)
    context.db.commit()
    return _detail(context, campaign, account)


@router.delete(ITEM + "/keywords/{keyword_id}", response_model=AutomationDetailOut)
def delete_keyword(
    automation_id: UUID, keyword_id: UUID, context: TenantContextDep, _csrf: CsrfOk
) -> AutomationDetailOut:
    _limit(context, "keyword")
    campaign, account = _campaign(context, automation_id, lock=True)
    removed = context.db.execute(
        delete(CommentCampaignKeyword)
        .where(
            CommentCampaignKeyword.tenant_id == context.tenant_id,
            CommentCampaignKeyword.campaign_id == campaign.id,
            CommentCampaignKeyword.id == keyword_id,
        )
        .returning(CommentCampaignKeyword.id)
    ).first()
    if removed is None:
        raise _not_found()
    campaign.updated_at = datetime.now(UTC)
    _audit(context, "keyword_removed", campaign)
    context.db.commit()
    return _detail(context, campaign, account)
