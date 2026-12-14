"""W6 assistant API, mounted at ``/api/v1/assistant/{tenant_id}`` (outside ``/tenants``, like
onboarding, so the reviewed tenant route matrix is untouched). Off = 404 for everything.

Access (W7): any active member can ask for guidance and setup help. Reading the business's
analytics and automations, and proposing changes, still need org-wide access (no location limit)
plus ``analytics.read`` / ``campaigns.read``; proposals need the permission the native automations
API asks for (``automations.PERMISSION_FOR``), checked again at confirm (org-wide only).
Nothing is stored: no conversation text, no proposals. The audit rows hold tool names and the
applied change only.
"""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.assistant import automations as automation_calls
from app.assistant import service, signing
from app.auth import cookies
from app.chat.models import model_from_settings
from app.chat.providers import ChatModel
from app.core.audit import record_audit
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.core.ratelimit import rate_limit
from app.db.models import Bot, Membership, Tenant, User
from app.db.session import get_session
from app.identity.access import Access, resolve_access
from app.quotas.ai import MeteredChatModel

router = APIRouter(prefix="/api/v1/assistant", tags=["assistant"])

DbSession = Annotated[OrmSession, Depends(get_session)]
CurrentSettings = Annotated[Settings, Depends(get_settings)]
CurrentUser = Annotated[User, Depends(cookies.get_current_user)]
CsrfOk = Annotated[None, Depends(cookies.require_csrf)]


def get_chat_model(
    settings: Settings, bot: Bot
) -> ChatModel | None:  # seam: tests replace this, never a real model
    return model_from_settings(settings, bot)


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=service.MAX_MESSAGE_CHARS)


class AskBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    messages: list[Message] = Field(min_length=1, max_length=service.MAX_HISTORY)


class ConfirmBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=10, max_length=2000)


def _not_found() -> ApiError:
    return ApiError(404, "NOT_FOUND", "Resource not found.")


def _gate(
    db: OrmSession, settings: Settings, user: User, tenant_id: UUID, *, org_wide: bool = False
) -> tuple[Tenant, Access]:
    if not settings.assistant_enabled or settings.assistant_signing_key is None:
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
    if access is None or (org_wide and access.location_ids is not None):
        raise _not_found()
    return tenant, access


def _fingerprint(access: Access) -> str:
    return f"{access.org_role}:{access.via_agency}"


@router.get("/{tenant_id}/status")
def status(
    tenant_id: UUID, db: DbSession, settings: CurrentSettings, user: CurrentUser
) -> dict[str, object]:
    tenant, access = _gate(db, settings, user, tenant_id)
    org_wide = access.location_ids is None
    return {
        "enabled": True,
        "data": org_wide and "analytics.read" in access.permissions,
        "automations": org_wide
        and "campaigns.read" in access.permissions
        and automation_calls.automations_available(settings, tenant),
        "asks_per_hour": settings.assistant_asks_per_hour,
    }


@router.post("/{tenant_id}/ask")
def ask(
    tenant_id: UUID,
    body: AskBody,
    request: Request,
    db: DbSession,
    settings: CurrentSettings,
    user: CurrentUser,
    _csrf: CsrfOk,
) -> dict[str, object]:
    tenant, access = _gate(db, settings, user, tenant_id)
    if body.messages[-1].role != "user":
        raise ApiError(422, "VALIDATION_ERROR", "The last message must be from the person.")
    limit = settings.assistant_asks_per_hour
    count, _ = rate_limit(db, key=f"assistant:{user.id}", limit=limit, window_seconds=3600)
    db.commit()  # keep the count even when refused
    if count > limit:
        raise ApiError(429, "RATE_LIMITED", "Too many questions. Please try again later.")
    bot = db.scalar(
        select(Bot)
        .where(Bot.tenant_id == tenant.id, Bot.status != "archived")
        .order_by(Bot.created_at)
    )
    if bot is None:
        raise ApiError(409, "ASSISTANT_NOT_READY", "Create an assistant first.")
    inner = get_chat_model(settings, bot)
    if inner is None:
        raise ApiError(503, "ASSISTANT_NOT_READY", "The assistant is not available right now.")
    model = MeteredChatModel(inner, db, tenant.id, bot.id, settings, "assistant")
    perms = access.permissions if access.location_ids is None else frozenset()
    turn = service.Turn(
        db=db,
        settings=settings,
        user=user,
        tenant=tenant,
        bot=bot,
        model=model,
        session_token=cookies.read_session_token(request, settings),
        fingerprint=_fingerprint(access),
        can_manage={p: needed in perms for p, needed in automation_calls.PERMISSION_FOR.items()},
        can_read_automations="campaigns.read" in perms
        and automation_calls.automations_available(settings, tenant),
        can_read_data="analytics.read" in perms,
    )
    result = service.ask(turn, service.clean_history([m.model_dump() for m in body.messages]))
    record_audit(
        db,
        action="assistant.ask",
        tenant_id=tenant.id,
        actor_user_id=user.id,
        target_type="assistant",
        target_id=None,
        metadata={"tools": turn.tools_used, "proposed": result["proposal"] is not None},
    )
    db.commit()
    return result


@router.post("/{tenant_id}/confirm")
def confirm(
    tenant_id: UUID,
    body: ConfirmBody,
    request: Request,
    db: DbSession,
    settings: CurrentSettings,
    user: CurrentUser,
    _csrf: CsrfOk,
) -> dict[str, object]:
    tenant, access = _gate(db, settings, user, tenant_id, org_wide=True)
    assert settings.assistant_signing_key is not None
    data = signing.verify(
        settings.assistant_signing_key.get_secret_value(),
        body.token,
        tenant_id=tenant.id,
        user_id=user.id,
    )
    permission = automation_calls.PERMISSION_FOR.get(data["p"])
    if permission is None:
        raise ApiError(404, "NOT_FOUND", "That automation no longer exists.")
    if permission not in access.permissions:
        raise ApiError(403, "FORBIDDEN", "You do not have permission for this action.")
    automation_calls.toggle(
        db,
        settings,
        user=user,
        tenant=tenant,
        fingerprint=_fingerprint(access),
        session_token=cookies.read_session_token(request, settings),
        platform=data["p"],
        action=data["a"],
        automation_id=UUID(data["i"]),
    )
    record_audit(
        db,
        action="assistant.apply",
        tenant_id=tenant.id,
        actor_user_id=user.id,
        target_type="automation",
        target_id=data["i"],
        metadata={"platform": data["p"], "action": data["a"]},
    )
    db.commit()
    return {"applied": True, "action": data["a"], "platform": data["p"], "name": data["n"]}
