"""W3: one organization-scoped view of the Meta channels (Instagram, Facebook, WhatsApp).

Why this file exists: the Instagram account routes (`routes_instagram.py`, frozen) list and read
accounts of every workspace and never check the caller's workspace. Client logins are kept out of
them by `core/client_scope.py`. These routes give a client Owner or Admin the same abilities for
their own organization only, reading the same tables. They import nothing from the frozen files.

Every route needs the `X-Workspace-Id` header and a membership in that workspace (same rule as
the WhatsApp and Facebook routes). An account of another workspace answers 404, like a missing
one. Everything answers 404 while `INSTAGRAM_WORKSPACE_SCOPING` is off.
"""

import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from app.authz import WorkspaceContext, require_workspace_permission, require_workspace_role
from app.core.config import settings
from app.db.session import get_db
from app.integrations.meta.accounts import fetch_instagram_media
from app.integrations.meta.errors import MetaAPIError
from app.integrations.meta.oauth import build_oauth_url
from app.models.automation_log import AutomationLog
from app.models.campaign import Campaign
from app.models.facebook_page import FacebookPage
from app.models.instagram_account import InstagramAccount
from app.models.meta_token import MetaToken
from app.models.whatsapp_account import WhatsappAccount
from app.services.audit_service import write_audit_log
from app.services.rate_limit_service import enforce_user_rate_limit
from app.services.token_service import get_decrypted_token

logger = logging.getLogger(__name__)

NOT_FOUND = "Account not found"


def _require_enabled() -> None:
    if not settings.INSTAGRAM_WORKSPACE_SCOPING:
        raise HTTPException(status_code=404, detail="Not Found")


router = APIRouter(prefix="/org-channels", dependencies=[Depends(_require_enabled)])

_redis_client: Redis | None = None


def _redis() -> Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = Redis.from_url(settings.REDIS_URL, decode_responses=True)
    return _redis_client


def _limit_mutation(ctx: WorkspaceContext) -> None:
    enforce_user_rate_limit(
        ctx.user,
        "account_mutation",
        settings.ACCOUNT_MUTATION_USER_LIMIT,
        settings.ACCOUNT_MUTATION_USER_WINDOW_SECONDS,
        "Too many account changes. Please wait a moment and try again.",
    )


# --- One response shape for the three channels (W3.4) -------------------------------

Health = Literal["healthy", "needs_reconnect", "disconnected", "erasing"]


def _health(status: str, token_expires_at: datetime | None, has_token: bool) -> Health:
    if status == "erasure_pending":
        return "erasing"
    if status == "disconnected":
        return "disconnected"
    if status != "connected" or not has_token:
        return "needs_reconnect"
    if token_expires_at is not None:
        expires = token_expires_at if token_expires_at.tzinfo else token_expires_at.replace(tzinfo=timezone.utc)
        if expires <= datetime.now(timezone.utc):
            return "needs_reconnect"
    return "healthy"


def _shape(
    *,
    id: uuid.UUID,
    platform: str,
    name: str,
    status: str,
    health: Health,
    ai_enabled: bool,
    ai_cold_dm_enabled: bool | None,
    ai_daily_message_cap: int | None,
    ai_messages_sent_today: int | None,
    ai_handoff_after_turns: int | None,
    expires_at: datetime | None,
    updated_at: datetime | None,
) -> dict:
    return {
        "id": str(id),
        "platform": platform,
        "name": name,
        "status": status,
        "health": health,
        "ai": {
            "enabled": ai_enabled,
            "cold_dm_enabled": ai_cold_dm_enabled,
            "daily_message_cap": ai_daily_message_cap,
            "messages_sent_today": ai_messages_sent_today,
            "handoff_after_turns": ai_handoff_after_turns,
        },
        "token_expires_at": expires_at.isoformat() if expires_at else None,
        "updated_at": updated_at.isoformat() if updated_at else None,
    }


def _newest_token(db: Session, account_id: uuid.UUID) -> MetaToken | None:
    return (
        db.query(MetaToken)
        .filter(MetaToken.instagram_account_id == account_id)
        .order_by(MetaToken.created_at.desc())
        .first()
    )


def _instagram_shape(account: InstagramAccount, db: Session) -> dict:
    token = _newest_token(db, account.id)
    expires = token.expires_at if token else None
    has_token = token is not None and token.status != "expired"
    out = _shape(
        id=account.id,
        platform="instagram",
        name=account.ig_username or account.ig_user_id,
        status=account.status,
        health=_health(account.status, expires, has_token),
        ai_enabled=account.ai_enabled,
        ai_cold_dm_enabled=account.ai_cold_dm_enabled,
        ai_daily_message_cap=account.ai_daily_message_cap,
        ai_messages_sent_today=account.ai_messages_sent_today,
        ai_handoff_after_turns=account.ai_handoff_after_turns,
        expires_at=expires,
        updated_at=account.updated_at,
    )
    out["business_vertical"] = account.business_vertical
    out["ai"]["business_profile"] = account.ai_business_profile
    out["ai"]["tone_instructions"] = account.ai_tone_instructions
    return out


def _facebook_shape(page: FacebookPage) -> dict:
    return _shape(
        id=page.id,
        platform="facebook",
        name=page.page_name or page.page_id,
        status=page.status,
        health=_health(page.status, None, True),
        ai_enabled=page.ai_enabled,
        ai_cold_dm_enabled=page.ai_cold_dm_enabled,
        ai_daily_message_cap=page.ai_daily_message_cap,
        ai_messages_sent_today=page.ai_messages_sent_today,
        ai_handoff_after_turns=page.ai_handoff_after_turns,
        expires_at=None,
        updated_at=page.updated_at,
    )


def _whatsapp_shape(account: WhatsappAccount) -> dict:
    return _shape(
        id=account.id,
        platform="whatsapp",
        name=account.display_phone_number or account.phone_number_id,
        status=account.status,
        health=_health(account.status, None, True),
        ai_enabled=account.ai_enabled,
        ai_cold_dm_enabled=None,
        ai_daily_message_cap=getattr(account, "ai_daily_message_cap", None),
        ai_messages_sent_today=getattr(account, "ai_messages_sent_today", None),
        ai_handoff_after_turns=getattr(account, "ai_handoff_after_turns", None),
        expires_at=None,
        updated_at=account.updated_at,
    )


def _own_instagram(db: Session, ctx: WorkspaceContext, account_id: UUID) -> InstagramAccount:
    account = (
        db.query(InstagramAccount)
        .filter(InstagramAccount.id == account_id, InstagramAccount.workspace_id == ctx.workspace_id)
        .first()
    )
    if account is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return account


# --- Routes -----------------------------------------------------------------------


@router.get("/accounts")
async def list_channels(
    db: Session = Depends(get_db),
    ctx: WorkspaceContext = Depends(require_workspace_role()),
):
    """Every channel of this organization in one list, one shape."""
    instagram = db.query(InstagramAccount).filter(InstagramAccount.workspace_id == ctx.workspace_id).all()
    facebook = db.query(FacebookPage).filter(FacebookPage.workspace_id == ctx.workspace_id).all()
    whatsapp = db.query(WhatsappAccount).filter(WhatsappAccount.workspace_id == ctx.workspace_id).all()
    return [
        *[_instagram_shape(a, db) for a in instagram],
        *[_facebook_shape(p) for p in facebook],
        *[_whatsapp_shape(w) for w in whatsapp],
    ]


@router.get("/instagram/accounts/{account_id}")
async def get_instagram_account(
    account_id: UUID,
    db: Session = Depends(get_db),
    ctx: WorkspaceContext = Depends(require_workspace_role()),
):
    return _instagram_shape(_own_instagram(db, ctx, account_id), db)


@router.get("/instagram/accounts/{account_id}/health")
async def instagram_health(
    account_id: UUID,
    db: Session = Depends(get_db),
    ctx: WorkspaceContext = Depends(require_workspace_role()),
):
    account = _own_instagram(db, ctx, account_id)
    shape = _instagram_shape(account, db)
    return {
        "account_id": shape["id"],
        "health": shape["health"],
        "token_expires_at": shape["token_expires_at"],
    }


class InstagramAISettings(BaseModel):
    business_vertical: Literal["general", "restaurant", "real_estate", "clinical"] | None = None
    ai_enabled: bool | None = None
    ai_cold_dm_enabled: bool | None = None
    ai_business_profile: str | None = Field(default=None, max_length=4000)
    ai_tone_instructions: str | None = Field(default=None, max_length=1000)
    ai_daily_message_cap: int | None = Field(default=None, ge=0, le=5000)
    ai_handoff_after_turns: int | None = Field(default=None, ge=1, le=50)


@router.patch("/instagram/accounts/{account_id}/ai-settings")
async def update_instagram_ai_settings(
    account_id: UUID,
    payload: InstagramAISettings,
    db: Session = Depends(get_db),
    ctx: WorkspaceContext = Depends(require_workspace_permission("manage_accounts")),
):
    _limit_mutation(ctx)
    account = _own_instagram(db, ctx, account_id)
    if account.status == "erasure_pending":
        raise HTTPException(status_code=409, detail="Account erasure pending")
    update_data = payload.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(account, field, value)
    db.add(
        AutomationLog(instagram_account_id=account.id, action="ai_settings_updated", details=update_data)
    )
    db.commit()
    db.refresh(account)
    return _instagram_shape(account, db)


@router.delete("/instagram/accounts/{account_id}")
async def disconnect_instagram_account(
    account_id: UUID,
    db: Session = Depends(get_db),
    ctx: WorkspaceContext = Depends(require_workspace_permission("disconnect_accounts")),
):
    """Same effect as the staff route: mark disconnected, expire tokens, pause active campaigns."""
    _limit_mutation(ctx)
    account = _own_instagram(db, ctx, account_id)
    if account.status == "erasure_pending":
        raise HTTPException(status_code=409, detail="Account erasure pending")
    now = datetime.now(timezone.utc)
    account.status = "disconnected"
    account.updated_at = now
    db.query(MetaToken).filter(MetaToken.instagram_account_id == account.id).update(
        {"status": "expired"}, synchronize_session=False
    )
    active = (
        db.query(Campaign)
        .filter(Campaign.instagram_account_id == account.id, Campaign.status == "active")
        .all()
    )
    for campaign in active:
        campaign.status = "paused"
        campaign.updated_at = now
        db.add(
            AutomationLog(
                campaign_id=campaign.id,
                instagram_account_id=account.id,
                action="campaign_paused_account_disconnected",
                details={"campaign_name": campaign.name},
            )
        )
    db.add(
        AutomationLog(
            instagram_account_id=account.id,
            action="account_disconnected",
            details={"paused_campaigns": len(active)},
        )
    )
    name = account.ig_username or account.ig_user_id
    write_audit_log(
        db,
        "account_disconnected",
        f"{ctx.user.email} disconnected account {name}",
        actor=ctx.user,
        entity_type="account",
        entity_id=account.id,
        entity_name=name,
        severity="warning",
        metadata={"ig_user_id": account.ig_user_id, "paused_campaigns": len(active)},
        commit=False,
    )
    db.commit()
    db.refresh(account)
    return _instagram_shape(account, db)


def _start_oauth(ctx: WorkspaceContext, account_id: UUID | None) -> dict:
    state = str(uuid.uuid4())
    scope = {"workspace_id": str(ctx.workspace_id)}
    if account_id is not None:
        scope["account_id"] = str(account_id)
    try:
        _redis().setex(f"oauth_state:{state}", 600, json.dumps(scope))
    except RedisError:
        logger.error("Failed to store OAuth state in Redis")
        raise HTTPException(status_code=503, detail="Authentication service temporarily unavailable")
    return {"oauth_url": build_oauth_url(state)}


@router.get("/instagram/connect/start")
async def instagram_connect_start(
    ctx: WorkspaceContext = Depends(require_workspace_permission("manage_accounts")),
):
    """Start the Instagram login for this organization. The callback is the existing
    `/meta/connect/callback`, which reads the workspace from the stored state."""
    _limit_mutation(ctx)
    return _start_oauth(ctx, None)


@router.post("/instagram/accounts/{account_id}/reconnect")
async def instagram_reconnect(
    account_id: UUID,
    db: Session = Depends(get_db),
    ctx: WorkspaceContext = Depends(require_workspace_permission("manage_accounts")),
):
    _limit_mutation(ctx)
    account = _own_instagram(db, ctx, account_id)
    if account.status == "erasure_pending":
        raise HTTPException(status_code=409, detail="Account erasure pending")
    return _start_oauth(ctx, account.id)


@router.get("/instagram/accounts/{account_id}/media")
async def instagram_media(
    account_id: UUID,
    limit: int = 25,
    after: str | None = None,
    db: Session = Depends(get_db),
    ctx: WorkspaceContext = Depends(require_workspace_role()),
):
    account = _own_instagram(db, ctx, account_id)
    access_token = get_decrypted_token(db, account.id)
    if not access_token:
        raise HTTPException(
            status_code=400,
            detail="This Instagram account has no valid access token. Please reconnect it.",
        )
    try:
        result = await fetch_instagram_media(access_token, limit=max(1, min(limit, 50)), after=after, ig_user_id=account.ig_user_id)
    except MetaAPIError as exc:
        logger.warning("Failed to fetch Instagram media", extra={"account_id": str(account_id)})
        raise HTTPException(status_code=502, detail=f"Could not load posts from Instagram: {exc}")
    return {"account_id": str(account_id), "media": result["media"], "next_cursor": result["next_cursor"]}
