"""Staff lifecycle and client-safe read routes for channel connections.

D8 (switch-off): the Many delegation routes (create with a Many URL and signing secret, signed
health pull, secret rotation, connect-delegation) are gone. Native connections are created by
the Meta connect flows in ``app.meta``; historic delegated rows stay readable here.
"""

from datetime import UTC, datetime
from typing import Annotated, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.auth import cookies
from app.channels.health import effective_health
from app.core.audit import record_audit
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.core.tenancy import TenantContextDep
from app.db.models import ChannelConnection, User
from app.db.session import get_session
from app.identity.locations import location_filter, validate_locations_in_tenant
from app.platform.staff import PlatformStaffDep

router = APIRouter(tags=["channels"])
DbSession = Annotated[OrmSession, Depends(get_session)]
CurrentSettings = Annotated[Settings, Depends(get_settings)]
CsrfOk = Annotated[None, Depends(cookies.require_csrf)]

ChannelName = Literal["whatsapp", "messenger", "instagram"]
ConnectionStatus = Literal["active", "paused", "revoked"]
HealthStatus = Literal["healthy", "degraded", "unhealthy", "unknown"]


class ChannelConnectionUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    ai_enabled: bool | None = None
    # Honored only with identity v2 on; ignored otherwise. null makes it organization-wide.
    location_id: UUID | None = None

    @field_validator("display_name")
    @classmethod
    def clean_display_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = " ".join(value.split())
        if not value:
            raise ValueError("A display name is required.")
        return value


class StaffConnectionOut(BaseModel):
    id: UUID
    tenant_id: UUID
    bot_id: UUID
    channel: ChannelName
    display_name: str
    many_base_url: str | None  # historic delegated rows only; native rows have none
    many_channel_ref: str | None
    status: ConnectionStatus
    ai_enabled: bool
    secret_key_version: int
    secret_rotated_at: datetime | None
    prev_secret_expires_at: datetime | None
    health_status: HealthStatus
    health_reason: str | None
    health_detail: str | None
    health_updated_at: datetime | None
    last_event_at: datetime | None
    created_by: UUID | None
    created_at: datetime
    updated_at: datetime


class ConnectionListOut(BaseModel):
    items: list[StaffConnectionOut]


class ClientChannelOut(BaseModel):
    channel: ChannelName
    display_name: str
    status: ConnectionStatus
    health_status: HealthStatus
    last_event_at: datetime | None


class ClientChannelListOut(BaseModel):
    items: list[ClientChannelOut]


def _staff_out(connection: ChannelConnection) -> StaffConnectionOut:
    output = StaffConnectionOut.model_validate(connection, from_attributes=True)
    # Read-only staleness (docs/17 §4.3): an old signal shows unknown/stale.
    status, reason = effective_health(connection)
    output.health_status = cast(HealthStatus, status)
    if reason is not None:
        output.health_reason = reason
    return output


def _require_connection(db: OrmSession, connection_id: UUID, *, lock: bool) -> ChannelConnection:
    statement = select(ChannelConnection).where(ChannelConnection.id == connection_id)
    if lock:
        statement = statement.with_for_update()
    connection = db.scalar(statement)
    if connection is None:
        raise ApiError(404, "NOT_FOUND", "Resource not found.")
    return connection


def _checked_location(
    db: OrmSession, settings: Settings, tenant_id: UUID, location_id: UUID | None
) -> UUID | None:
    if location_id is None or not settings.identity_v2_enabled:
        return None
    try:
        validate_locations_in_tenant(db, tenant_id, [location_id])
    except ValueError:
        raise ApiError(404, "NOT_FOUND", "Resource not found.") from None
    return location_id


def _audit(
    db: OrmSession,
    *,
    connection: ChannelConnection,
    actor: User,
    action: str,
    metadata: dict[str, object] | None = None,
) -> None:
    record_audit(
        db,
        action=f"channel_connection.{action}",
        tenant_id=connection.tenant_id,
        actor_user_id=actor.id,
        target_type="channel_connection",
        target_id=str(connection.id),
        metadata={"channel": connection.channel, **(metadata or {})},
    )


@router.get(
    "/api/v1/platform/channel-connections",
    response_model=ConnectionListOut,
)
def list_channel_connections(
    staff: PlatformStaffDep,
    db: DbSession,
    tenant_id: Annotated[UUID | None, Query()] = None,
) -> ConnectionListOut:
    del staff
    statement = select(ChannelConnection).order_by(
        ChannelConnection.created_at.desc(), ChannelConnection.id
    )
    if tenant_id is not None:
        statement = statement.where(ChannelConnection.tenant_id == tenant_id)
    return ConnectionListOut(items=[_staff_out(row) for row in db.scalars(statement)])


@router.get(
    "/api/v1/platform/channel-connections/{connection_id}",
    response_model=StaffConnectionOut,
)
def get_channel_connection(
    connection_id: UUID, staff: PlatformStaffDep, db: DbSession
) -> StaffConnectionOut:
    del staff
    return _staff_out(_require_connection(db, connection_id, lock=False))


@router.patch(
    "/api/v1/platform/channel-connections/{connection_id}",
    response_model=StaffConnectionOut,
)
def update_channel_connection(
    connection_id: UUID,
    payload: ChannelConnectionUpdate,
    _csrf: CsrfOk,
    staff: PlatformStaffDep,
    db: DbSession,
    settings: CurrentSettings,
) -> StaffConnectionOut:
    connection = _require_connection(db, connection_id, lock=True)
    if connection.status == "revoked":
        raise ApiError(409, "CONNECTION_REVOKED", "A revoked connection cannot be changed.")
    values = payload.model_dump(exclude_unset=True)
    if "location_id" in values:
        if settings.identity_v2_enabled:
            values["location_id"] = _checked_location(
                db, settings, connection.tenant_id, values["location_id"]
            )
        else:
            del values["location_id"]
    for name, value in values.items():
        setattr(connection, name, value)
    connection.updated_at = datetime.now(UTC)
    _audit(
        db,
        connection=connection,
        actor=staff,
        action="updated",
        metadata={"fields": sorted(values)},
    )
    db.commit()
    db.refresh(connection)
    return _staff_out(connection)


def _change_status(
    connection_id: UUID,
    *,
    target_status: Literal["active", "paused", "revoked"],
    staff: User,
    db: OrmSession,
) -> StaffConnectionOut:
    connection = _require_connection(db, connection_id, lock=True)
    if connection.status == "revoked" and target_status != "revoked":
        raise ApiError(409, "CONNECTION_REVOKED", "A revoked connection cannot be resumed.")
    if target_status == "active" and connection.status == "active":
        return _staff_out(connection)
    if target_status == "paused" and connection.status == "paused":
        return _staff_out(connection)
    connection.status = target_status
    if target_status == "revoked":
        connection.ai_enabled = False
    connection.updated_at = datetime.now(UTC)
    _audit(db, connection=connection, actor=staff, action=target_status)
    db.commit()
    db.refresh(connection)
    return _staff_out(connection)


@router.post(
    "/api/v1/platform/channel-connections/{connection_id}/pause",
    response_model=StaffConnectionOut,
)
def pause_channel_connection(
    connection_id: UUID, _csrf: CsrfOk, staff: PlatformStaffDep, db: DbSession
) -> StaffConnectionOut:
    return _change_status(connection_id, target_status="paused", staff=staff, db=db)


@router.post(
    "/api/v1/platform/channel-connections/{connection_id}/resume",
    response_model=StaffConnectionOut,
)
def resume_channel_connection(
    connection_id: UUID, _csrf: CsrfOk, staff: PlatformStaffDep, db: DbSession
) -> StaffConnectionOut:
    return _change_status(connection_id, target_status="active", staff=staff, db=db)


@router.post(
    "/api/v1/platform/channel-connections/{connection_id}/revoke",
    response_model=StaffConnectionOut,
)
def revoke_channel_connection(
    connection_id: UUID, _csrf: CsrfOk, staff: PlatformStaffDep, db: DbSession
) -> StaffConnectionOut:
    return _change_status(connection_id, target_status="revoked", staff=staff, db=db)


@router.get(
    "/api/v1/tenants/{tenant_id}/channels",
    response_model=ClientChannelListOut,
)
def list_client_channels(context: TenantContextDep) -> ClientChannelListOut:
    connections = context.db.scalars(
        select(ChannelConnection)
        .where(
            ChannelConnection.tenant_id == context.tenant_id,
            location_filter(ChannelConnection.location_id, context.location_ids),
        )
        .order_by(ChannelConnection.created_at, ChannelConnection.id)
    )
    # The client contract intentionally omits Many URLs, channel refs, and secrets.
    items: list[ClientChannelOut] = []
    for row in connections:
        health_status, _reason = effective_health(row)
        items.append(
            ClientChannelOut(
                channel=cast(ChannelName, row.channel),
                display_name=row.display_name,
                status=cast(ConnectionStatus, row.status),
                health_status=cast(HealthStatus, health_status),
                last_event_at=row.last_event_at,
            )
        )
    return ClientChannelListOut(items=items)
