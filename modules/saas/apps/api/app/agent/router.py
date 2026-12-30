"""v2 agent staff API, mounted at ``/api/v1/agent/{tenant_id}`` (outside ``/tenants``, like the
assistant, so the reviewed tenant route matrix is untouched). Flag off = 404 for everything.

* Settings: read with ``org.read``; change with ``org.settings`` (org-wide people only).
* Agent turns of a conversation and the action ledger: ``inbox.read``, org-wide only.
Message text is never in the audit; the turn log holds steps without customer text.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import case, select
from sqlalchemy.orm import Session as OrmSession

from app.agent import policy
from app.agent.tools.registry import REGISTRY
from app.auth import cookies
from app.core.audit import record_audit
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.db.models import (
    AgentAction,
    AgentSettings,
    AgentTurn,
    Conversation,
    Membership,
    Tenant,
    User,
)
from app.db.session import get_session
from app.identity.access import Access, resolve_access

router = APIRouter(prefix="/api/v1/agent", tags=["agent"])

DbSession = Annotated[OrmSession, Depends(get_session)]
CurrentSettings = Annotated[Settings, Depends(get_settings)]
CurrentUser = Annotated[User, Depends(cookies.get_current_user)]
CsrfOk = Annotated[None, Depends(cookies.require_csrf)]

STUCK_AFTER = timedelta(minutes=5)
LIMIT_KEYS = ("max_order_value", "max_items", "cancel_window_hours", "orders_per_contact_day")


def _not_found() -> ApiError:
    return ApiError(404, "NOT_FOUND", "Resource not found.")


def gate(
    db: OrmSession, settings: Settings, user: User, tenant_id: UUID, permission: str
) -> tuple[Tenant, Access]:
    if not settings.agent_enabled or settings.agent_signing_key is None:
        raise _not_found()
    tenant = db.get(Tenant, tenant_id)
    if tenant is None or tenant.status != "active":
        raise _not_found()
    membership = db.scalar(
        select(Membership).where(
            Membership.tenant_id == tenant.id,
            Membership.user_id == user.id,
            Membership.status == "active",
        )
    )
    access = resolve_access(db, user=user, tenant=tenant, membership=membership)
    if access is None or access.location_ids is not None or permission not in access.permissions:
        raise _not_found()
    return tenant, access


class SettingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool
    autonomy: Literal["shadow", "supervised", "autonomous"]
    tools: list[str] = Field(default_factory=list, max_length=40)
    limits: dict[str, int] = Field(default_factory=dict)


def _settings_out(row: AgentSettings | None) -> dict[str, Any]:
    return {
        "enabled": bool(row and row.enabled),
        "autonomy": row.autonomy if row else "shadow",
        "tools": list(row.tools) if row else [],
        "limits": dict(row.limits) if row else {},
        "catalog": [
            {
                "name": tool.name,
                "tier": tool.tier,
                "verify": tool.verify,
                "needs_store": tool.needs_store,
                "always_on": tool.name in policy.ALWAYS_ON,
            }
            for tool in REGISTRY.values()
        ],
        "limit_keys": list(LIMIT_KEYS),
    }


@router.get("/{tenant_id}/settings")
def get_agent_settings(
    tenant_id: UUID, db: DbSession, settings: CurrentSettings, user: CurrentUser
) -> dict[str, Any]:
    tenant, _ = gate(db, settings, user, tenant_id, "org.read")
    return _settings_out(db.get(AgentSettings, tenant.id))


@router.put("/{tenant_id}/settings")
def put_agent_settings(
    tenant_id: UUID,
    body: SettingsBody,
    db: DbSession,
    settings: CurrentSettings,
    user: CurrentUser,
    _csrf: CsrfOk,
) -> dict[str, Any]:
    tenant, _ = gate(db, settings, user, tenant_id, "org.settings")
    unknown = set(body.tools) - set(REGISTRY)
    if unknown:
        raise ApiError(422, "VALIDATION_ERROR", "Unknown tool.")
    bad_limits = [
        k for k, v in body.limits.items() if k not in LIMIT_KEYS or v < 0 or v > 10_000_000
    ]
    if bad_limits:
        raise ApiError(422, "VALIDATION_ERROR", "Unknown or invalid limit.")
    row = db.get(AgentSettings, tenant.id)
    if row is None:
        row = AgentSettings(tenant_id=tenant.id)
        db.add(row)
    before = {"enabled": row.enabled, "autonomy": row.autonomy}
    row.enabled = body.enabled
    row.autonomy = body.autonomy
    row.tools = sorted(set(body.tools))
    row.limits = dict(body.limits)
    row.updated_by = user.id
    row.updated_at = datetime.now(UTC)
    record_audit(
        db,
        action="agent.settings_changed",
        tenant_id=tenant.id,
        actor_user_id=user.id,
        target_type="agent_settings",
        target_id=str(tenant.id),
        metadata={
            "before": before,
            "enabled": body.enabled,
            "autonomy": body.autonomy,
            "tools": row.tools,
            "limits": row.limits,
        },
    )
    db.commit()
    return _settings_out(row)


@router.get("/{tenant_id}/conversations/{conversation_id}/turns")
def conversation_turns(
    tenant_id: UUID,
    conversation_id: UUID,
    db: DbSession,
    settings: CurrentSettings,
    user: CurrentUser,
) -> dict[str, Any]:
    tenant, _ = gate(db, settings, user, tenant_id, "inbox.read")
    conversation = db.get(Conversation, conversation_id)
    if conversation is None or conversation.tenant_id != tenant.id:
        raise _not_found()
    turns = db.scalars(
        select(AgentTurn)
        .where(AgentTurn.tenant_id == tenant.id, AgentTurn.conversation_id == conversation.id)
        .order_by(AgentTurn.created_at.desc())
        .limit(50)
    ).all()
    return {
        "items": [
            {
                "id": str(t.id),
                "mode": t.mode,
                "outcome": t.outcome,
                "handover_reason": t.handover_reason,
                "handover_summary": t.handover_summary,
                "reply": t.reply,
                "steps": t.steps,
                "model_calls": t.model_calls,
                "visitor_message_id": str(t.visitor_message_id) if t.visitor_message_id else None,
                "created_at": t.created_at.isoformat(),
            }
            for t in turns
        ]
    }


@router.get("/{tenant_id}/actions")
def list_actions(
    tenant_id: UUID,
    db: DbSession,
    settings: CurrentSettings,
    user: CurrentUser,
    status: str | None = None,
) -> dict[str, Any]:
    tenant, _ = gate(db, settings, user, tenant_id, "inbox.read")
    # A row left "running" (the process died during the store call) has an unknown outcome.
    stale = datetime.now(UTC) - STUCK_AFTER
    shown = case(
        ((AgentAction.status == "running") & (AgentAction.updated_at < stale), "unknown"),
        else_=AgentAction.status,
    )
    query = select(AgentAction, shown).where(AgentAction.tenant_id == tenant.id)
    if status is not None:
        query = query.where(shown == status)
    rows = db.execute(query.order_by(AgentAction.created_at.desc()).limit(100)).all()
    return {
        "items": [
            {
                "id": str(a.id),
                "conversation_id": str(a.conversation_id),
                "tool": a.tool,
                "summary": a.summary,
                "status": shown_status,
                "result_code": a.result_code,
                "confirmed_via": a.confirmed_via,
                "created_at": a.created_at.isoformat(),
                "updated_at": a.updated_at.isoformat(),
            }
            for a, shown_status in rows
        ]
    }


def _tell_customer(
    db: OrmSession, settings: Settings, conversation: Conversation, text: str
) -> None:
    from app.channels.outbound import enqueue_message
    from app.chat.conversations import append_message

    message = append_message(db, conversation, sender_type="ai", text=text, can_answer=True)
    if conversation.source == "channel":
        message.delivery_status = "pending"
        enqueue_message(db, conversation, message, settings)


def _language(db: OrmSession, conversation: Conversation) -> str:
    from app.db.models import Bot

    bot = db.get(Bot, conversation.bot_id)
    config = bot.config if bot is not None and isinstance(bot.config, dict) else {}
    return str(config.get("default_language") or "en")


@router.post("/{tenant_id}/actions/{action_id}/{decision}")
def decide_action(
    tenant_id: UUID,
    action_id: UUID,
    decision: Literal["approve", "reject"],
    db: DbSession,
    settings: CurrentSettings,
    user: CurrentUser,
    _csrf: CsrfOk,
) -> dict[str, Any]:
    """Supervised mode: a person completes (or refuses) what the customer confirmed."""
    from app.agent import ledger, messages, store
    from app.agent.hook import _confirmation_text

    tenant, _ = gate(db, settings, user, tenant_id, "inbox.reply")
    action = ledger.lock(db, tenant.id, action_id)
    if action is None:
        raise _not_found()
    now = datetime.now(UTC)
    if action.status != "confirmed":
        raise ApiError(409, "ACTION_NOT_PENDING", "This request is not waiting for approval.")
    conversation = db.get(Conversation, action.conversation_id)
    if conversation is None or conversation.tenant_id != tenant.id:
        raise _not_found()
    language = _language(db, conversation)
    if action.expires_at <= now:
        action.status, action.updated_at = "expired", now
        db.commit()
        raise ApiError(409, "ACTION_EXPIRED", "This request expired.")
    action.decided_by = user.id
    if decision == "reject":
        action.status, action.result_code, action.updated_at = "failed", "REJECTED", now
        _tell_customer(
            db,
            settings,
            conversation,
            messages.text("action_rejected", language, summary=action.summary),
        )
        status = "failed"
    else:
        outcome = ledger.execute(db, action, store.connector_for(db, settings, tenant.id), now=now)
        _tell_customer(db, settings, conversation, _confirmation_text(outcome, action, language))
        status = outcome.status
    record_audit(
        db,
        action=f"agent.action_{decision}d",
        tenant_id=tenant.id,
        actor_user_id=user.id,
        target_type="agent_action",
        target_id=str(action.id),
        metadata={"tool": action.tool, "status": status, "result_code": action.result_code},
    )
    db.commit()
    return {"id": str(action.id), "status": action.status, "result_code": action.result_code}


@router.get("/{tenant_id}/stats")
def agent_stats(
    tenant_id: UUID,
    db: DbSession,
    settings: CurrentSettings,
    user: CurrentUser,
    days: int = 7,
) -> dict[str, Any]:
    """Monitoring (design phase 6): turns, outcomes, handover reasons, actions by status."""
    from sqlalchemy import func

    tenant, _ = gate(db, settings, user, tenant_id, "analytics.read")
    days = max(1, min(days, 90))
    since = datetime.now(UTC) - timedelta(days=days)
    turns = db.execute(
        select(AgentTurn.mode, AgentTurn.outcome, func.count(), func.sum(AgentTurn.model_calls))
        .where(AgentTurn.tenant_id == tenant.id, AgentTurn.created_at >= since)
        .group_by(AgentTurn.mode, AgentTurn.outcome)
    ).all()
    reasons = db.execute(
        select(AgentTurn.handover_reason, func.count())
        .where(
            AgentTurn.tenant_id == tenant.id,
            AgentTurn.created_at >= since,
            AgentTurn.handover_reason.is_not(None),
        )
        .group_by(AgentTurn.handover_reason)
    ).all()
    actions = db.execute(
        select(AgentAction.tool, AgentAction.status, func.count())
        .where(AgentAction.tenant_id == tenant.id, AgentAction.created_at >= since)
        .group_by(AgentAction.tool, AgentAction.status)
    ).all()
    return {
        "days": days,
        "turns": [
            {"mode": m, "outcome": o, "count": int(c), "model_calls": int(calls or 0)}
            for m, o, c, calls in turns
        ],
        "handover_reasons": {str(r): int(c) for r, c in reasons},
        "actions": [{"tool": t, "status": s, "count": int(c)} for t, s, c in actions],
    }
