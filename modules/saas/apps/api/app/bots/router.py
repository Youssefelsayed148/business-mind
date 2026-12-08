"""Bots router: thin endpoints over the bot service (docs/03)."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends

from app.auth import cookies
from app.bots.schemas import (
    BotConfig,
    BotCreateRequest,
    BotOut,
    BotUpdateRequest,
    ReadinessOut,
    ToneOut,
)
from app.bots.service import BotService, readiness_items
from app.core.errors import ApiError
from app.core.tenancy import TenantContext, TenantContextDep

router = APIRouter(tags=["bots"])

CsrfOk = Annotated[None, Depends(cookies.require_csrf)]


def _client_bot_out(context: TenantContext, bot: object) -> BotOut:
    out = BotOut.model_validate(bot)
    if context.user.is_platform_staff:
        return out
    if _owns_bots(context):
        # Defence in depth: a client only ever gets the documented BotConfig keys back.
        out.config = {k: v for k, v in out.config.items() if k in BotConfig.model_fields}
        return out
    out.widget_locator = None
    out.config = {}
    out.tone_and_rules = None
    return out


def _owns_bots(context: TenantContext) -> bool:
    """W2: with the flag on, an Owner or Admin sees the full bot (the config holds no secret)."""
    return context.client_owned_enabled and context.has_permission("bots.configure")


def _require_publishable(context: TenantContext, bot_id: UUID) -> None:
    """A client goes live only with a verified email and a checklist with no "todo" item."""
    service = BotService(context.db)
    bot = service.get_bot(context, bot_id)
    if bot.status == "active":
        return
    context.require_verified_email()
    todo = [
        item
        for item in readiness_items(bot, settings=context.settings, db=context.db)
        if item.status == "todo"
    ]
    if todo:
        raise ApiError(
            409,
            "BOT_NOT_READY",
            "Finish the launch checklist before making the bot live.",
            details={"todo": [item.id for item in todo]},
        )


@router.post("/api/v1/tenants/{tenant_id}/bots", response_model=BotOut, status_code=201)
def create_bot(bot: BotCreateRequest, context: TenantContextDep, _: CsrfOk) -> BotOut:
    """Platform staff, or a client Owner or Admin while CLIENT_OWNED_BOTS_ENABLED is on."""
    context.require_client_permission("bots.configure")
    if not context.user.is_platform_staff:
        context.require_verified_email()
    return BotOut.model_validate(BotService(context.db).create_bot(context, bot))


@router.get("/api/v1/tenants/{tenant_id}/bots", response_model=list[BotOut])
def list_bots(context: TenantContextDep, include_archived: bool = False) -> list[BotOut]:
    rows = BotService(context.db).list_bots(context, include_archived=include_archived)
    return [_client_bot_out(context, row) for row in rows]


@router.get("/api/v1/tenants/{tenant_id}/bots/{bot_id}", response_model=BotOut)
def get_bot(bot_id: UUID, context: TenantContextDep) -> BotOut:
    bot = BotService(context.db).get_bot(context, bot_id)
    return _client_bot_out(context, bot)


@router.get("/api/v1/tenants/{tenant_id}/bots/{bot_id}/tone-and-rules", response_model=ToneOut)
def get_tone_and_rules(bot_id: UUID, context: TenantContextDep) -> ToneOut:
    """Staff, or a client Owner or Admin with the flag on: others get 403 (not a hidden UI)."""
    context.require_client_permission("bots.configure")
    bot = BotService(context.db).get_bot(context, bot_id)
    return ToneOut(tone_and_rules=bot.tone_and_rules)


@router.get("/api/v1/tenants/{tenant_id}/bots/{bot_id}/readiness", response_model=ReadinessOut)
def get_readiness(bot_id: UUID, context: TenantContextDep) -> ReadinessOut:
    """Read-only launch checklist computed from the bot's real state (staff; with the flag on
    also Owner, Admin and Manager)."""
    context.require_client_permission("knowledge.write")
    bot = BotService(context.db).get_bot(context, bot_id)
    items = readiness_items(bot, db=context.db)
    return ReadinessOut(ready=all(item.status != "todo" for item in items), items=items)


@router.patch("/api/v1/tenants/{tenant_id}/bots/{bot_id}", response_model=BotOut)
def update_bot(
    bot_id: UUID, body: BotUpdateRequest, context: TenantContextDep, _: CsrfOk
) -> BotOut:
    context.require_client_permission("bots.configure")
    if body.status == "active" and not context.user.is_platform_staff:
        _require_publishable(context, bot_id)
    bot = BotService(context.db).update_bot(context, bot_id, body)
    return _client_bot_out(context, bot)


@router.delete(
    "/api/v1/tenants/{tenant_id}/bots/{bot_id}",
    response_model=BotOut,
    summary="Soft archive",
)
def archive_bot(bot_id: UUID, context: TenantContextDep, _: CsrfOk) -> BotOut:
    """Soft archive: the bot stays, its config stays; the default list hides it."""
    context.require_client_permission("bots.configure")
    return BotOut.model_validate(BotService(context.db).archive_bot(context, bot_id))
