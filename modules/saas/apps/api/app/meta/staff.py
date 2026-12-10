"""Platform staff pages on native Meta data: /api/v1/platform/meta/... (D4b).

Ports Many `routes_dashboard.py` (`/stats/overview`, `/leads`, `/leads/export.csv`, `/logs`) and
`routes_messages.py` (`/messages`, `/messages/{id}/retry`) onto Business Mind tables:

- Channels overview: activity of native connections across organizations.
- Leads: contacts that have an identity on a native connection (the channel lead), with the
  organization, the channel identity and the Meta account it came in on.
- Messages: outbound (bot or agent) messages on native connections with their delivery state.
  Retry re-arms the existing `channel_send` job of a failed message (`requeue_message`); the
  caller names the organization and another organization's message answers 404.
- Logs: audit events of Meta actions (`meta.*`, `meta_*`) plus failed webhook deliveries.
  Automation logs belong to the automations lane (D4a) and are not shown here.

Staff only, exactly like the other /platform routes: the staff check runs first (client users
get 403, anonymous 401); then the routes answer 404 while META_NATIVE_ENABLED is off.
No message text, token or webhook payload is ever returned.
"""

import csv
import io
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy import ColumnElement, String, and_, cast, func, or_, select, true
from sqlalchemy.orm import Session as OrmSession
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.auth.cookies import require_csrf
from app.core.audit import record_audit
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.db.models import (
    AuditEvent,
    ChannelConnection,
    Contact,
    ContactIdentity,
    Conversation,
    Message,
    MetaChannelAccount,
    Tenant,
    User,
)
from app.db.session import get_session
from app.meta.overview import (
    META_CHANNELS,
    OUTBOUND_SENDERS,
    account_rows,
    active_conversations,
    message_activity,
    native_join,
    new_leads,
    window_start,
)
from app.meta.webhooks.models import MetaWebhookDelivery
from app.platform.staff import PlatformStaffDep

router = APIRouter(prefix="/api/v1/platform/meta", tags=["platform meta"])
Database = Annotated[OrmSession, Depends(get_session)]
Csrf = Annotated[None, Depends(require_csrf)]

DELIVERY_STATES = ("pending", "sent", "delivered", "read", "failed", "unconfirmed")
DeliveryFilter = Literal["pending", "sent", "delivered", "read", "failed", "unconfirmed"]
ChannelFilter = Literal["whatsapp", "messenger", "instagram"]
LogLevel = Literal["info", "warning", "error"]
LogSource = Literal["audit", "webhook"]


def require_native(settings: Annotated[Settings, Depends(get_settings)]) -> Settings:
    """Checked after the staff dependency, so client users still get the area's 403."""
    if not settings.meta_native_enabled:
        raise StarletteHTTPException(status_code=404, detail="Not Found")
    return settings


NativeSettings = Annotated[Settings, Depends(require_native)]


class OrganizationRef(BaseModel):
    id: UUID
    name: str


def _tenant_names(db: OrmSession, ids: set[UUID]) -> dict[UUID, str]:
    if not ids:
        return {}
    return {
        row.id: row.name
        for row in db.execute(select(Tenant.id, Tenant.name).where(Tenant.id.in_(ids)))
    }


def _require_tenant(db: OrmSession, tenant_id: UUID) -> Tenant:
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise ApiError(404, "NOT_FOUND", "Resource not found.")
    return tenant


# --- Channels overview -----------------------------------------------------------------------


class OverviewTotals(BaseModel):
    organizations: int
    native_connections: int
    accounts_connected: int
    accounts_needs_reauth: int
    messages_in: int
    messages_out: int
    failed_sends: int
    active_conversations: int
    new_leads: int
    webhook_failures: int


class OrganizationActivity(BaseModel):
    organization: OrganizationRef
    accounts: int
    messages_in: int
    messages_out: int
    failed_sends: int
    new_leads: int


class ChannelTotals(BaseModel):
    channel: str
    messages_in: int
    messages_out: int
    failed_sends: int


class StaffOverviewOut(BaseModel):
    window_days: int
    since: datetime
    totals: OverviewTotals
    channels: list[ChannelTotals]
    organizations: list[OrganizationActivity]


@router.get("/overview", response_model=StaffOverviewOut)
def channels_overview(
    staff: PlatformStaffDep,
    _settings: NativeSettings,
    db: Database,
    days: Annotated[int, Query(ge=1, le=90)] = 1,
) -> StaffOverviewOut:
    since = window_start(days)
    per_tenant: dict[UUID, dict[str, int]] = {}

    def bucket(tenant_id: UUID) -> dict[str, int]:
        return per_tenant.setdefault(
            tenant_id,
            {"accounts": 0, "messages_in": 0, "messages_out": 0, "failed_sends": 0, "new_leads": 0},
        )

    channels = {
        name: ChannelTotals(channel=name, messages_in=0, messages_out=0, failed_sends=0)
        for name in META_CHANNELS
    }
    for tenant_id, channel, inbound, outbound, failed in message_activity(db, since):
        row = bucket(tenant_id)
        row["messages_in"] += int(inbound)
        row["messages_out"] += int(outbound)
        row["failed_sends"] += int(failed)
        total = channels.setdefault(
            str(channel),
            ChannelTotals(channel=str(channel), messages_in=0, messages_out=0, failed_sends=0),
        )
        total.messages_in += int(inbound)
        total.messages_out += int(outbound)
        total.failed_sends += int(failed)
    connected = needs_reauth = 0
    for tenant_id, _platform, status, count in account_rows(db):
        bucket(tenant_id)["accounts"] += int(count)
        if status == "connected":
            connected += int(count)
        elif status == "needs_reauth":
            needs_reauth += int(count)
    leads = new_leads(db, since)
    for tenant_id, count in leads.items():
        bucket(tenant_id)["new_leads"] += count
    active = active_conversations(db, since)
    native_connections = (
        db.scalar(
            select(func.count())
            .select_from(ChannelConnection)
            .where(ChannelConnection.mode == "native")
        )
        or 0
    )
    webhook_failures = (
        db.scalar(
            select(func.count())
            .select_from(MetaWebhookDelivery)
            .where(MetaWebhookDelivery.status == "failed", MetaWebhookDelivery.received_at >= since)
        )
        or 0
    )
    names = _tenant_names(db, set(per_tenant))
    organizations = sorted(
        (
            OrganizationActivity(
                organization=OrganizationRef(id=tenant_id, name=names.get(tenant_id, "")),
                **values,
            )
            for tenant_id, values in per_tenant.items()
            if tenant_id in names
        ),
        key=lambda row: (-(row.messages_in + row.messages_out), row.organization.name),
    )
    rows = list(channels.values())
    return StaffOverviewOut(
        window_days=days,
        since=since,
        totals=OverviewTotals(
            organizations=len(organizations),
            native_connections=int(native_connections),
            accounts_connected=connected,
            accounts_needs_reauth=needs_reauth,
            messages_in=sum(row.messages_in for row in rows),
            messages_out=sum(row.messages_out for row in rows),
            failed_sends=sum(row.failed_sends for row in rows),
            active_conversations=sum(active.values()),
            new_leads=sum(leads.values()),
            webhook_failures=int(webhook_failures),
        ),
        channels=rows,
        organizations=organizations[:50],
    )


# --- Leads -----------------------------------------------------------------------------------


class LeadIdentity(BaseModel):
    channel: str
    external_id: str
    account_name: str | None
    first_seen: datetime


class LeadOut(BaseModel):
    contact_id: UUID
    organization: OrganizationRef
    display_name: str
    email: str | None
    phone: str | None
    source_channel: str | None
    identities: list[LeadIdentity]
    created_at: datetime
    updated_at: datetime


class LeadListOut(BaseModel):
    total: int
    leads: list[LeadOut]


def _lead_filter(
    tenant_id: UUID | None, channel: str | None, q: str | None
) -> list[ColumnElement[bool]]:
    native = (
        select(ContactIdentity.contact_id)
        .join(
            ChannelConnection,
            (ChannelConnection.tenant_id == ContactIdentity.tenant_id)
            & (ChannelConnection.id == ContactIdentity.connection_id)
            & (ChannelConnection.mode == "native"),
        )
        .where(
            ContactIdentity.tenant_id == Contact.tenant_id,
            ContactIdentity.channel == channel if channel else true(),
        )
    )
    clauses: list[ColumnElement[bool]] = [Contact.id.in_(native)]
    if tenant_id is not None:
        clauses.append(Contact.tenant_id == tenant_id)
    text = (q or "").strip()
    if text:
        escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        clauses.append(
            or_(
                Contact.display_name.ilike(pattern, escape="\\"),
                cast(Contact.email, String).ilike(pattern, escape="\\"),
                Contact.phone.ilike(pattern, escape="\\"),
                Contact.id.in_(
                    select(ContactIdentity.contact_id).where(
                        ContactIdentity.tenant_id == Contact.tenant_id,
                        ContactIdentity.external_id.ilike(pattern, escape="\\"),
                    )
                ),
            )
        )
    return clauses


def _identities_by_contact(
    db: OrmSession, contacts: list[Contact]
) -> dict[UUID, list[LeadIdentity]]:
    if not contacts:
        return {}
    rows = db.execute(
        select(
            ContactIdentity.contact_id,
            ContactIdentity.channel,
            ContactIdentity.external_id,
            ContactIdentity.created_at,
            MetaChannelAccount.display_name,
        )
        .join(
            ChannelConnection,
            (ChannelConnection.tenant_id == ContactIdentity.tenant_id)
            & (ChannelConnection.id == ContactIdentity.connection_id)
            & (ChannelConnection.mode == "native"),
        )
        .outerjoin(
            MetaChannelAccount,
            (MetaChannelAccount.tenant_id == ChannelConnection.tenant_id)
            & (MetaChannelAccount.connection_id == ChannelConnection.id),
        )
        .where(
            or_(
                *(
                    and_(
                        ContactIdentity.tenant_id == row.tenant_id,
                        ContactIdentity.contact_id == row.id,
                    )
                    for row in contacts
                )
            )
        )
        .order_by(ContactIdentity.created_at, ContactIdentity.channel)
    )
    result: dict[UUID, list[LeadIdentity]] = {}
    for contact_id, channel, external_id, created_at, account_name in rows:
        result.setdefault(contact_id, []).append(
            LeadIdentity(
                channel=channel,
                external_id=external_id,
                account_name=account_name,
                first_seen=created_at,
            )
        )
    return result


@router.get("/leads", response_model=LeadListOut)
def list_leads(
    staff: PlatformStaffDep,
    _settings: NativeSettings,
    db: Database,
    tenant_id: UUID | None = None,
    channel: ChannelFilter | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> LeadListOut:
    clauses = _lead_filter(tenant_id, channel, q)
    total = db.scalar(select(func.count()).select_from(Contact).where(*clauses)) or 0
    contacts = list(
        db.scalars(
            select(Contact)
            .where(*clauses)
            .order_by(Contact.created_at.desc(), Contact.id)
            .limit(limit)
            .offset(offset)
        )
    )
    names = _tenant_names(db, {row.tenant_id for row in contacts})
    identities = _identities_by_contact(db, contacts)
    return LeadListOut(
        total=int(total),
        leads=[
            LeadOut(
                contact_id=row.id,
                organization=OrganizationRef(id=row.tenant_id, name=names.get(row.tenant_id, "")),
                display_name=row.display_name,
                email=row.email,
                phone=row.phone,
                source_channel=row.source_channel,
                identities=identities.get(row.id, []),
                created_at=row.created_at,
                updated_at=row.updated_at,
            )
            for row in contacts
        ],
    )


@router.get("/leads/export.csv")
def export_leads(
    staff: PlatformStaffDep,
    _settings: NativeSettings,
    db: Database,
    tenant_id: UUID,
    channel: ChannelFilter | None = None,
) -> Response:
    """One organization's channel leads as CSV, one row per native channel identity."""
    from app.contacts.router import _export_phone, _export_safe

    tenant = _require_tenant(db, tenant_id)
    rows = db.execute(
        select(
            Contact,
            ContactIdentity.channel,
            ContactIdentity.external_id,
            ContactIdentity.created_at,
            MetaChannelAccount.display_name,
        )
        .join(
            ContactIdentity,
            (ContactIdentity.tenant_id == Contact.tenant_id)
            & (ContactIdentity.contact_id == Contact.id),
        )
        .join(
            ChannelConnection,
            (ChannelConnection.tenant_id == ContactIdentity.tenant_id)
            & (ChannelConnection.id == ContactIdentity.connection_id)
            & (ChannelConnection.mode == "native"),
        )
        .outerjoin(
            MetaChannelAccount,
            (MetaChannelAccount.tenant_id == ChannelConnection.tenant_id)
            & (MetaChannelAccount.connection_id == ChannelConnection.id),
        )
        .where(
            Contact.tenant_id == tenant.id,
            ContactIdentity.channel == channel if channel else true(),
        )
        .order_by(Contact.created_at.desc(), Contact.id, ContactIdentity.channel)
    )
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "contact_id",
            "display_name",
            "email",
            "phone",
            "channel",
            "user_id",
            "account",
            "first_seen",
            "last_seen",
        ]
    )
    count = 0
    for contact, identity_channel, external_id, first_seen, account_name in rows:
        count += 1
        writer.writerow(
            [
                contact.id,
                _export_safe(contact.display_name or ""),
                _export_safe(contact.email or ""),
                _export_phone(contact.phone),
                _export_safe(identity_channel),
                _export_safe(external_id),
                _export_safe(account_name or ""),
                first_seen.isoformat(),
                contact.updated_at.isoformat(),
            ]
        )
    record_audit(
        db,
        action="meta.leads.exported",
        tenant_id=tenant.id,
        actor_user_id=staff.id,
        target_type="contacts",
        metadata={"rows": count, "channel": channel},
    )
    db.commit()
    return Response(
        output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=leads.csv"},
    )


# --- Messages --------------------------------------------------------------------------------


class StaffMessageOut(BaseModel):
    id: UUID
    organization: OrganizationRef
    conversation_id: UUID
    channel: str
    account_name: str | None
    sender_type: str
    delivery_status: str | None
    error_code: str | None
    provider_message_id: str | None
    connection_status: str
    retryable: bool
    created_at: datetime
    accepted_at: datetime | None


class StaffMessageListOut(BaseModel):
    total: int
    messages: list[StaffMessageOut]


def _message_query(tenant_id: UUID | None, channel: str | None, status: str | None) -> Any:
    statement = (
        select(
            Message, Conversation.channel, ChannelConnection.status, MetaChannelAccount.display_name
        )
        .join(
            Conversation,
            (Conversation.tenant_id == Message.tenant_id)
            & (Conversation.id == Message.conversation_id),
        )
        .join(ChannelConnection, native_join())
        .outerjoin(
            MetaChannelAccount,
            (MetaChannelAccount.tenant_id == ChannelConnection.tenant_id)
            & (MetaChannelAccount.connection_id == ChannelConnection.id),
        )
        .where(Message.sender_type.in_(OUTBOUND_SENDERS), Conversation.source == "channel")
    )
    if tenant_id is not None:
        statement = statement.where(Message.tenant_id == tenant_id)
    if channel:
        statement = statement.where(Conversation.channel == channel)
    if status:
        statement = statement.where(Message.delivery_status == status)
    return statement


def _message_out(
    message: Message, channel: str, connection_status: str, account_name: str | None, name: str
) -> StaffMessageOut:
    return StaffMessageOut(
        id=message.id,
        organization=OrganizationRef(id=message.tenant_id, name=name),
        conversation_id=message.conversation_id,
        channel=channel,
        account_name=account_name,
        sender_type=message.sender_type,
        delivery_status=message.delivery_status,
        error_code=message.error_code,
        provider_message_id=message.channel_message_id,
        connection_status=connection_status,
        retryable=message.delivery_status == "failed" and connection_status == "active",
        created_at=message.created_at,
        accepted_at=message.accepted_at,
    )


@router.get("/messages", response_model=StaffMessageListOut)
def list_messages(
    staff: PlatformStaffDep,
    _settings: NativeSettings,
    db: Database,
    tenant_id: UUID | None = None,
    channel: ChannelFilter | None = None,
    status: DeliveryFilter | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> StaffMessageListOut:
    statement = _message_query(tenant_id, channel, status)
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = list(
        db.execute(
            statement.order_by(Message.created_at.desc(), Message.id).limit(limit).offset(offset)
        )
    )
    names = _tenant_names(db, {row[0].tenant_id for row in rows})
    return StaffMessageListOut(
        total=int(total),
        messages=[
            _message_out(
                message, channel_name, connection_status, account, names.get(message.tenant_id, "")
            )
            for message, channel_name, connection_status, account in rows
        ],
    )


class RetryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tenant_id: UUID


class RetryOut(BaseModel):
    message: StaffMessageOut


@router.post("/messages/{message_id}/retry", response_model=RetryOut)
def retry_message(
    message_id: UUID,
    body: RetryIn,
    staff: PlatformStaffDep,
    _csrf: Csrf,
    settings: NativeSettings,
    db: Database,
) -> RetryOut:
    """Send a failed native message again by re-arming its `channel_send` job."""
    from app.channels.outbound import requeue_message
    from app.inbox.handoff import add_system_message

    found = db.execute(
        _message_query(body.tenant_id, None, None)
        .where(Message.id == message_id)
        .with_for_update(of=Message)
    ).first()
    if found is None:
        raise ApiError(404, "NOT_FOUND", "Message not found.")
    message, channel_name, _status, account_name = found
    if message.delivery_status != "failed":
        raise ApiError(
            409, "NOT_RETRYABLE", "Only messages that were not delivered can be retried."
        )
    conversation = db.scalar(
        select(Conversation)
        .where(
            Conversation.tenant_id == message.tenant_id, Conversation.id == message.conversation_id
        )
        .with_for_update()
    )
    connection = (
        db.scalar(
            select(ChannelConnection)
            .where(
                ChannelConnection.tenant_id == message.tenant_id,
                ChannelConnection.id == conversation.connection_id,
            )
            .with_for_update()
        )
        if conversation is not None
        else None
    )
    if conversation is None or connection is None or connection.mode != "native":
        raise ApiError(404, "NOT_FOUND", "Message not found.")
    if connection.status != "active":
        raise ApiError(
            409,
            "CONNECTION_PAUSED",
            "This channel connection is paused or revoked. Resume it before retrying.",
        )
    previous_error = message.error_code
    requeue_message(db, conversation, message, settings)
    add_system_message(
        db,
        conversation=conversation,
        text="A message was sent again.",
        action="meta.message.retried",
        actor_user_id=staff.id,
        metadata={
            "message_id": str(message.id),
            "previous_error": previous_error,
            "by": "platform_staff",
        },
    )
    db.commit()
    name = _tenant_names(db, {message.tenant_id}).get(message.tenant_id, "")
    return RetryOut(
        message=_message_out(message, channel_name, connection.status, account_name, name)
    )


# --- Logs ------------------------------------------------------------------------------------


class LogOut(BaseModel):
    id: UUID
    source: LogSource
    level: LogLevel
    event_type: str
    message: str
    organization: OrganizationRef | None
    actor_email: str | None
    target_type: str | None
    target_id: str | None
    metadata: dict[str, Any]
    created_at: datetime


class LogListOut(BaseModel):
    logs: list[LogOut]


def _audit_level(action: str) -> LogLevel:
    if action.endswith(("failed", ".error")):
        return "error"
    if ".compliance." in action or action.endswith((".deleted", ".hard_deleted", ".revoked")):
        return "warning"
    return "info"


def _meta_action() -> ColumnElement[bool]:
    return or_(AuditEvent.action.like("meta.%"), AuditEvent.action.like("meta\\_%", escape="\\"))


@router.get("/logs", response_model=LogListOut)
def list_logs(
    staff: PlatformStaffDep,
    _settings: NativeSettings,
    db: Database,
    tenant_id: UUID | None = None,
    level: LogLevel | None = None,
    source: LogSource | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> LogListOut:
    rows: list[LogOut] = []
    tenant_ids: set[UUID] = set()
    audits: list[tuple[AuditEvent, str | None]] = []
    if source in (None, "audit"):
        statement = (
            select(AuditEvent, User.email)
            .outerjoin(User, User.id == AuditEvent.actor_user_id)
            .where(_meta_action())
        )
        if tenant_id is not None:
            statement = statement.where(AuditEvent.tenant_id == tenant_id)
        audits = [
            (event, email)
            for event, email in db.execute(
                statement.order_by(AuditEvent.created_at.desc(), AuditEvent.id).limit(
                    limit * 5 if level else limit
                )
            )
            if level is None or _audit_level(event.action) == level
        ][:limit]
        tenant_ids.update(event.tenant_id for event, _ in audits if event.tenant_id)
    failures: list[MetaWebhookDelivery] = []
    if source in (None, "webhook") and level in (None, "error"):
        statement_w = select(MetaWebhookDelivery).where(MetaWebhookDelivery.status == "failed")
        if tenant_id is not None:
            statement_w = statement_w.where(MetaWebhookDelivery.tenant_id == tenant_id)
        failures = list(
            db.scalars(
                statement_w.order_by(
                    MetaWebhookDelivery.received_at.desc(), MetaWebhookDelivery.id
                ).limit(limit)
            )
        )
        tenant_ids.update(row.tenant_id for row in failures if row.tenant_id)
    names = _tenant_names(db, tenant_ids)

    def org(value: UUID | None) -> OrganizationRef | None:
        return OrganizationRef(id=value, name=names.get(value, "")) if value else None

    for event, email in audits:
        rows.append(
            LogOut(
                id=event.id,
                source="audit",
                level=_audit_level(event.action),
                event_type=event.action,
                message=event.action.replace("_", " ").replace(".", " ").strip().capitalize(),
                organization=org(event.tenant_id),
                actor_email=str(email) if email else None,
                target_type=event.target_type,
                target_id=event.target_id,
                metadata=dict(event.metadata_json or {}),
                created_at=event.created_at,
            )
        )
    for delivery in failures:
        platform = delivery.platform or "unknown"
        rows.append(
            LogOut(
                id=delivery.id,
                source="webhook",
                level="error",
                event_type=f"webhook.{delivery.kind}.failed",
                message=f"{platform.capitalize()} webhook {delivery.kind} could not be processed.",
                organization=org(delivery.tenant_id),
                actor_email=None,
                target_type="meta_webhook_delivery",
                target_id=str(delivery.id),
                metadata={
                    "platform": delivery.platform,
                    "kind": delivery.kind,
                    "error": delivery.error,
                    "attempts": delivery.attempts,
                    "external_account_id": delivery.external_account_id,
                    "occurred_at": delivery.occurred_at.isoformat()
                    if delivery.occurred_at
                    else None,
                },
                created_at=delivery.received_at,
            )
        )
    rows.sort(key=lambda row: row.created_at, reverse=True)
    return LogListOut(logs=rows[:limit])


__all__ = ["DELIVERY_STATES", "router"]
