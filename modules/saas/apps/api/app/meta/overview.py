"""Client activity card on the Overview: GET /api/v1/tenants/{tenant_id}/meta/overview (D4b).

Ported meaning of Many `routes_dashboard.py` `/stats/overview` (messages sent, failed sends, new
leads), now tenant-scoped and location-filtered, measured from native Business Mind data only:
conversations and messages of the tenant's `native` channel connections, the contacts those
connections created (channel leads) and the tenant's Meta accounts. No message text, token or
customer identifier is part of the answer. 404 while META_NATIVE_ENABLED is off.
"""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import ColumnElement, and_, func, select
from sqlalchemy.orm import Session as OrmSession
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import Settings, get_settings
from app.core.tenancy import TenantContextDep
from app.db.models import (
    ChannelConnection,
    ContactIdentity,
    Conversation,
    Message,
    MetaChannelAccount,
)
from app.identity.locations import location_filter

META_CHANNELS: tuple[str, ...] = ("whatsapp", "messenger", "instagram")
OUTBOUND_SENDERS: tuple[str, ...] = ("ai", "agent")
ACTIVE_STATUSES: tuple[str, ...] = ("open", "waiting_human")


def require_meta_native(settings: Annotated[Settings, Depends(get_settings)]) -> None:
    if not settings.meta_native_enabled:
        raise StarletteHTTPException(status_code=404, detail="Not Found")


router = APIRouter(tags=["meta-overview"], dependencies=[Depends(require_meta_native)])


class ChannelActivity(BaseModel):
    channel: str
    messages_in: int
    messages_out: int
    failed_sends: int


class ActivityTotals(BaseModel):
    messages_in: int
    messages_out: int
    failed_sends: int
    active_conversations: int
    new_leads: int


class AccountCounts(BaseModel):
    connected: int
    needs_reauth: int
    by_platform: dict[str, int]


class MetaOverviewOut(BaseModel):
    window_days: int
    since: datetime
    totals: ActivityTotals
    channels: list[ChannelActivity]
    accounts: AccountCounts


def native_join() -> ColumnElement[bool]:
    """Conversation -> its native channel connection (same tenant)."""
    return and_(
        ChannelConnection.tenant_id == Conversation.tenant_id,
        ChannelConnection.id == Conversation.connection_id,
        ChannelConnection.mode == "native",
    )


def message_activity(
    db: OrmSession, since: datetime, *scope: ColumnElement[bool]
) -> list[tuple[Any, ...]]:
    """Rows (tenant_id, channel, messages_in, messages_out, failed) on native connections."""
    inbound = func.count().filter(Message.sender_type == "visitor")
    outbound = func.count().filter(Message.sender_type.in_(OUTBOUND_SENDERS))
    failed = func.count().filter(
        Message.sender_type.in_(OUTBOUND_SENDERS), Message.delivery_status == "failed"
    )
    statement = (
        select(Message.tenant_id, Conversation.channel, inbound, outbound, failed)
        .join(
            Conversation,
            (Conversation.tenant_id == Message.tenant_id)
            & (Conversation.id == Message.conversation_id),
        )
        .join(ChannelConnection, native_join())
        .where(Message.created_at >= since, *scope)
        .group_by(Message.tenant_id, Conversation.channel)
    )
    return [tuple(row) for row in db.execute(statement)]


def active_conversations(
    db: OrmSession, since: datetime, *scope: ColumnElement[bool]
) -> dict[Any, int]:
    statement = (
        select(Conversation.tenant_id, func.count())
        .join(ChannelConnection, native_join())
        .where(
            Conversation.status.in_(ACTIVE_STATUSES),
            Conversation.last_message_at >= since,
            *scope,
        )
        .group_by(Conversation.tenant_id)
    )
    return {tenant: int(count) for tenant, count in db.execute(statement)}


def new_leads(db: OrmSession, since: datetime, *scope: ColumnElement[bool]) -> dict[Any, int]:
    """Contacts first seen on a native connection inside the window (one per contact)."""
    statement = (
        select(ContactIdentity.tenant_id, func.count(func.distinct(ContactIdentity.contact_id)))
        .join(
            ChannelConnection,
            (ChannelConnection.tenant_id == ContactIdentity.tenant_id)
            & (ChannelConnection.id == ContactIdentity.connection_id)
            & (ChannelConnection.mode == "native"),
        )
        .where(ContactIdentity.created_at >= since, *scope)
        .group_by(ContactIdentity.tenant_id)
    )
    return {tenant: int(count) for tenant, count in db.execute(statement)}


def account_rows(db: OrmSession, *scope: ColumnElement[bool]) -> list[tuple[Any, ...]]:
    """Rows (tenant_id, platform, status, count) of live Meta accounts."""
    statement = (
        select(
            MetaChannelAccount.tenant_id,
            MetaChannelAccount.platform,
            MetaChannelAccount.status,
            func.count(),
        )
        .join(
            ChannelConnection,
            (ChannelConnection.id == MetaChannelAccount.connection_id)
            & (ChannelConnection.tenant_id == MetaChannelAccount.tenant_id),
        )
        .where(MetaChannelAccount.status != "disconnected", *scope)
        .group_by(
            MetaChannelAccount.tenant_id, MetaChannelAccount.platform, MetaChannelAccount.status
        )
    )
    return [tuple(row) for row in db.execute(statement)]


def window_start(days: int) -> datetime:
    return datetime.now(UTC) - timedelta(days=days)


@router.get("/api/v1/tenants/{tenant_id}/meta/overview", response_model=MetaOverviewOut)
def meta_overview(
    context: TenantContextDep,
    days: Annotated[int, Query(ge=1, le=90)] = 7,
) -> MetaOverviewOut:
    since = window_start(days)
    db = context.db
    tenant = ChannelConnection.tenant_id == context.tenant_id
    located = location_filter(ChannelConnection.location_id, context.location_ids)
    per_channel = {
        channel: ChannelActivity(channel=channel, messages_in=0, messages_out=0, failed_sends=0)
        for channel in META_CHANNELS
    }
    for _tenant, channel, inbound, outbound, failed in message_activity(
        db, since, Message.tenant_id == context.tenant_id, tenant, located
    ):
        row = per_channel.setdefault(
            str(channel),
            ChannelActivity(channel=str(channel), messages_in=0, messages_out=0, failed_sends=0),
        )
        row.messages_in += int(inbound)
        row.messages_out += int(outbound)
        row.failed_sends += int(failed)
    active = active_conversations(db, since, Conversation.tenant_id == context.tenant_id, located)
    leads = new_leads(db, since, ContactIdentity.tenant_id == context.tenant_id, located)
    connected = needs_reauth = 0
    by_platform: dict[str, int] = {"whatsapp": 0, "facebook": 0, "instagram": 0}
    for _tenant, platform, status, count in account_rows(
        db, MetaChannelAccount.tenant_id == context.tenant_id, located
    ):
        by_platform[str(platform)] = by_platform.get(str(platform), 0) + int(count)
        if status == "connected":
            connected += int(count)
        elif status == "needs_reauth":
            needs_reauth += int(count)
    channels = list(per_channel.values())
    return MetaOverviewOut(
        window_days=days,
        since=since,
        totals=ActivityTotals(
            messages_in=sum(row.messages_in for row in channels),
            messages_out=sum(row.messages_out for row in channels),
            failed_sends=sum(row.failed_sends for row in channels),
            active_conversations=active.get(context.tenant_id, 0),
            new_leads=leads.get(context.tenant_id, 0),
        ),
        channels=channels,
        accounts=AccountCounts(
            connected=connected, needs_reauth=needs_reauth, by_platform=by_platform
        ),
    )


__all__ = [
    "META_CHANNELS",
    "OUTBOUND_SENDERS",
    "account_rows",
    "active_conversations",
    "message_activity",
    "native_join",
    "new_leads",
    "router",
    "window_start",
]
