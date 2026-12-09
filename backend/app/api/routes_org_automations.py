"""W4: one Automations list per organization (Instagram, Facebook, WhatsApp campaigns).

Reads the existing campaign tables of the caller's workspace and exposes on/off, create/edit
and a run log for Instagram comment-to-DM campaigns, whose own routes are not workspace scoped.
Facebook and WhatsApp keep their existing scoped routes for edits. Same flag as W3
(INSTAGRAM_WORKSPACE_SCOPING, router-level 404 when off). Imports nothing from frozen files.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.routes_org_channels import _require_enabled
from app.authz import (
    WorkspaceContext,
    require_workspace_permission,
    require_workspace_role,
)
from app.db.session import get_db
from app.models.automation_log import AutomationLog
from app.models.campaign import Campaign
from app.models.campaign_keyword import CampaignKeyword
from app.models.facebook_campaign import FacebookCampaign
from app.models.facebook_campaign_keyword import FacebookCampaignKeyword
from app.models.facebook_page import FacebookPage
from app.models.instagram_account import InstagramAccount
from app.models.whatsapp_account import WhatsappAccount
from app.models.whatsapp_campaign import WhatsappCampaign
from app.schemas.campaign import CampaignCreate, CampaignResponse, CampaignUpdate
from app.services.audit_service import write_audit_log
from app.services.campaign_service import (
    activate_campaign,
    create_campaign,
    pause_campaign,
    update_campaign,
)

router = APIRouter(prefix="/org-channels/automations", dependencies=[Depends(_require_enabled)])

_ON = {"active", "running", "scheduled"}
Platform = Literal["instagram", "facebook", "whatsapp"]


def _row(
    *, platform: str, kind: str, id: UUID, name: str, account_id: UUID | None,
    account_name: str | None, status: str, triggers: int, sent: int, failed: int,
    updated_at: datetime | None,
) -> dict:
    return {
        "id": str(id), "platform": platform, "kind": kind, "name": name,
        "account_id": str(account_id) if account_id else None,
        "account_name": account_name, "status": status, "enabled": status in _ON,
        "triggers": triggers, "sent": sent, "failed": failed,
        "updated_at": updated_at.isoformat() if updated_at else None,
    }


@router.get("")
async def list_automations(
    channel: Platform | None = None,
    db: Session = Depends(get_db),
    ctx: WorkspaceContext = Depends(require_workspace_role()),
):
    ws = ctx.workspace_id
    rows: list[dict] = []
    if channel in (None, "instagram"):
        names = {a.id: a.ig_username for a in db.query(InstagramAccount).filter(
            InstagramAccount.workspace_id == ws)}
        for c in db.query(Campaign).filter(Campaign.workspace_id == ws):
            rows.append(_row(
                platform="instagram", kind="comment_to_dm", id=c.id, name=c.name,
                account_id=c.instagram_account_id, account_name=names.get(c.instagram_account_id),
                status=c.status, triggers=c.total_triggers or 0, sent=c.successful_sends or 0,
                failed=c.failed_sends or 0, updated_at=c.updated_at,
            ))
    if channel in (None, "facebook"):
        names = {p.id: p.page_name or p.page_id for p in db.query(FacebookPage).filter(
            FacebookPage.workspace_id == ws)}
        for c in db.query(FacebookCampaign).filter(FacebookCampaign.workspace_id == ws):
            rows.append(_row(
                platform="facebook", kind="comment_to_dm", id=c.id, name=c.name,
                account_id=c.facebook_page_id, account_name=names.get(c.facebook_page_id),
                status=c.status, triggers=c.total_triggers or 0, sent=c.successful_sends or 0,
                failed=c.failed_sends or 0, updated_at=c.updated_at,
            ))
    if channel in (None, "whatsapp"):
        names = {a.id: a.display_phone_number or a.phone_number_id for a in db.query(
            WhatsappAccount).filter(WhatsappAccount.workspace_id == ws)}
        for c in db.query(WhatsappCampaign).filter(WhatsappCampaign.workspace_id == ws):
            rows.append(_row(
                platform="whatsapp", kind="outreach", id=c.id, name=c.name,
                account_id=c.whatsapp_account_id, account_name=names.get(c.whatsapp_account_id),
                status=c.status, triggers=c.total_recipients or 0, sent=c.sent_count or 0,
                failed=c.failed_count or 0, updated_at=c.updated_at,
            ))
    rows.sort(key=lambda r: r["updated_at"] or "", reverse=True)
    return rows


def _own_campaign(db: Session, ctx: WorkspaceContext, campaign_id: UUID) -> Campaign:
    campaign = (
        db.query(Campaign)
        .filter(Campaign.id == campaign_id, Campaign.workspace_id == ctx.workspace_id)
        .first()
    )
    if campaign is None:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return campaign


@router.post("/instagram", response_model=CampaignResponse, status_code=201)
async def create_instagram_automation(
    payload: CampaignCreate,
    db: Session = Depends(get_db),
    ctx: WorkspaceContext = Depends(require_workspace_permission("manage_campaigns")),
):
    account = (
        db.query(InstagramAccount)
        .filter(
            InstagramAccount.id == payload.instagram_account_id,
            InstagramAccount.workspace_id == ctx.workspace_id,
        )
        .first()
    )
    if account is None:
        raise HTTPException(status_code=404, detail="Instagram account not found")
    return create_campaign(db, ctx.workspace_id, payload, ctx.user)


@router.patch("/instagram/{campaign_id}", response_model=CampaignResponse)
async def update_instagram_automation(
    campaign_id: UUID,
    payload: CampaignUpdate,
    db: Session = Depends(get_db),
    ctx: WorkspaceContext = Depends(require_workspace_permission("manage_campaigns")),
):
    _own_campaign(db, ctx, campaign_id)
    return update_campaign(db, campaign_id, payload, ctx.user)


@router.post("/instagram/{campaign_id}/activate", response_model=CampaignResponse)
async def turn_on_instagram_automation(
    campaign_id: UUID,
    db: Session = Depends(get_db),
    ctx: WorkspaceContext = Depends(require_workspace_permission("manage_campaigns")),
):
    _own_campaign(db, ctx, campaign_id)
    return activate_campaign(db, campaign_id, ctx.user)


@router.post("/instagram/{campaign_id}/pause", response_model=CampaignResponse)
async def turn_off_instagram_automation(
    campaign_id: UUID,
    db: Session = Depends(get_db),
    ctx: WorkspaceContext = Depends(require_workspace_permission("manage_campaigns")),
):
    _own_campaign(db, ctx, campaign_id)
    return pause_campaign(db, campaign_id, ctx.user)


@router.get("/{platform}/{automation_id}/log")
async def automation_run_log(
    platform: Platform,
    automation_id: UUID,
    limit: int = 50,
    db: Session = Depends(get_db),
    ctx: WorkspaceContext = Depends(require_workspace_role()),
):
    """Newest-first run log. Instagram: that campaign's entries. Facebook and WhatsApp: the
    entries of the campaign's Page or number (the log table has no campaign link for them)."""
    limit = max(1, min(limit, 200))
    ws = ctx.workspace_id
    query = db.query(AutomationLog)
    if platform == "instagram":
        _own_campaign(db, ctx, automation_id)
        query = query.filter(AutomationLog.campaign_id == automation_id)
    elif platform == "facebook":
        fb = (
            db.query(FacebookCampaign)
            .filter(FacebookCampaign.id == automation_id, FacebookCampaign.workspace_id == ws)
            .first()
        )
        if fb is None:
            raise HTTPException(status_code=404, detail="Campaign not found")
        query = query.filter(AutomationLog.facebook_page_id == fb.facebook_page_id)
    else:
        wa = (
            db.query(WhatsappCampaign)
            .filter(WhatsappCampaign.id == automation_id, WhatsappCampaign.workspace_id == ws)
            .first()
        )
        if wa is None:
            raise HTTPException(status_code=404, detail="Campaign not found")
        query = query.filter(AutomationLog.whatsapp_account_id == wa.whatsapp_account_id)
    entries = query.order_by(AutomationLog.created_at.desc()).limit(limit).all()
    return [
        {"id": str(e.id), "action": e.action, "created_at": e.created_at.isoformat(),
         "details": e.details}
        for e in entries
    ]



# ---------------------------------------------------------------------------------------------
# W5 safeguards: overlap warnings and clone. Comment-to-DM only (Instagram, Facebook); no new
# table, no change to the matcher or to any frozen file.
# ---------------------------------------------------------------------------------------------

_LIVE_OR_DRAFT = ("active", "draft")
_NOT_COPIED = {
    "id", "status", "created_at", "updated_at",
    "total_triggers", "successful_sends", "failed_sends",
}


def _related(a: str, b: str, type_a: str, type_b: str) -> bool:
    """True when one comment could match a keyword of A and a keyword of B."""
    if a == b:
        return True
    if type_a == "exact" and type_b == "exact":
        return False
    if type_a == "exact":
        return (b in a) if type_b == "contains" else a.startswith(b)
    if type_b == "exact":
        return (a in b) if type_a == "contains" else b.startswith(a)
    return a in b or b in a


def _conflicts_for(platform: str, items: list, scope_key) -> list[dict]:
    out: list[dict] = []
    for i, x in enumerate(items):
        for y in items[i + 1:]:
            if x.status != "active" and y.status != "active":
                continue
            sx, sy = scope_key(x), scope_key(y)
            if sx is not None and sy is not None and sx != sy:
                continue
            shared = sorted({
                a for a in (k.normalized_keyword for k in x.keywords)
                for b in (k.normalized_keyword for k in y.keywords)
                if _related(a, b, x.match_type, y.match_type)
            })
            if not shared:
                continue
            out.append({
                "platform": platform,
                "account_id": str(getattr(x, "instagram_account_id", None)
                                  or getattr(x, "facebook_page_id", None)),
                "keywords": shared,
                "live": x.status == "active" and y.status == "active",
                "automations": [
                    {"id": str(c.id), "name": c.name, "status": c.status} for c in (x, y)
                ],
            })
    return out


@router.get("/conflicts")
async def automation_conflicts(
    db: Session = Depends(get_db),
    ctx: WorkspaceContext = Depends(require_workspace_role()),
):
    """Pairs of comment-to-DM automations on the same account whose keywords and target post
    overlap, so one comment could send two DMs. `live` = both are on now; otherwise one is a
    draft that would overlap once turned on. Read-only; Instagram and Facebook."""
    ws = ctx.workspace_id
    out: list[dict] = []
    ig = db.query(Campaign).filter(
        Campaign.workspace_id == ws, Campaign.status.in_(_LIVE_OR_DRAFT)).all()
    by_acc: dict = {}
    for c in ig:
        by_acc.setdefault(c.instagram_account_id, []).append(c)
    for group in by_acc.values():
        out += _conflicts_for(
            "instagram", group,
            lambda c: c.target_media_id if c.target_scope == "specific_media" else None)
    fb = db.query(FacebookCampaign).filter(
        FacebookCampaign.workspace_id == ws,
        FacebookCampaign.status.in_(_LIVE_OR_DRAFT)).all()
    by_page: dict = {}
    for c in fb:
        by_page.setdefault(c.facebook_page_id, []).append(c)
    for group in by_page.values():
        out += _conflicts_for(
            "facebook", group,
            lambda c: c.target_post_id if c.target_scope == "specific_post" else None)
    return out


@router.post("/{platform}/{automation_id}/clone", status_code=201)
async def clone_automation(
    platform: Literal["instagram", "facebook"],
    automation_id: UUID,
    db: Session = Depends(get_db),
    ctx: WorkspaceContext = Depends(require_workspace_permission("manage_campaigns")),
):
    """Copy one automation as a DRAFT named '<name> (copy)' with zeroed counters and the same
    keywords. The copy is never on; the owner turns it on after editing."""
    if platform == "instagram":
        model, kw_model = Campaign, CampaignKeyword
    else:
        model, kw_model = FacebookCampaign, FacebookCampaignKeyword
    src = (
        db.query(model)
        .filter(model.id == automation_id, model.workspace_id == ctx.workspace_id)
        .first()
    )
    if src is None:
        raise HTTPException(status_code=404, detail="Campaign not found")
    values = {
        c.key: getattr(src, c.key)
        for c in model.__table__.columns
        if c.key not in _NOT_COPIED
    }
    values["name"] = f"{src.name} (copy)"[:255]
    copy = model(status="draft", **values)
    db.add(copy)
    db.flush()
    for k in src.keywords:
        db.add(kw_model(campaign_id=copy.id, normalized_keyword=k.normalized_keyword))
    db.commit()
    db.refresh(copy)
    write_audit_log(
        db, "campaign_cloned", f"{ctx.user.email} cloned campaign {src.name}",
        actor=ctx.user, entity_type="campaign", entity_id=copy.id, entity_name=copy.name,
        metadata={"source_id": str(src.id), "platform": platform},
    )
    return {"id": str(copy.id), "platform": platform, "name": copy.name, "status": copy.status}
