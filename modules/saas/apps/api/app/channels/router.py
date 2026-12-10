"""Staff lifecycle and client-safe read routes for delegated channels."""

import ipaddress
import json
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal, cast
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session as OrmSession
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.auth import cookies
from app.auth.security import hash_token
from app.channels import internal_channel_policy
from app.channels.health import check_health, effective_health
from app.channels.secrets import encrypt_secret
from app.core.audit import record_audit
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.core.tenancy import TenantContextDep
from app.db.models import Bot, ChannelConnection, Tenant, User
from app.db.session import get_session
from app.identity.locations import location_filter, validate_locations_in_tenant
from app.platform.staff import PlatformStaffDep
from app.quotas.service import limits_for, lock_tenant

router = APIRouter(tags=["channels"])
DbSession = Annotated[OrmSession, Depends(get_session)]
CurrentSettings = Annotated[Settings, Depends(get_settings)]
CsrfOk = Annotated[None, Depends(cookies.require_csrf)]

ChannelName = Literal["whatsapp", "messenger", "instagram"]
ConnectionStatus = Literal["active", "paused", "revoked"]
HealthStatus = Literal["healthy", "degraded", "unhealthy", "unknown"]


_SAFE_CHANNEL_REF = re.compile(r"[A-Za-z0-9_.-]{1,128}")


class ChannelConnectionCreate(BaseModel):
    tenant_id: UUID
    bot_id: UUID
    channel: ChannelName
    display_name: str = Field(min_length=1, max_length=120)
    many_base_url: str = Field(min_length=8, max_length=500)
    many_channel_ref: str | None = Field(default=None, max_length=128)
    # Honored only with identity v2 on (design 4.2); ignored otherwise.
    location_id: UUID | None = None
    # Opt-in so existing callers keep creating active connections; the staff UI sends true.
    start_paused: bool = False

    @field_validator("display_name")
    @classmethod
    def clean_display_name(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("A display name is required.")
        return value

    @field_validator("many_channel_ref")
    @classmethod
    def clean_channel_ref(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if value and not _SAFE_CHANNEL_REF.fullmatch(value):
            # G-04: the reference becomes a path segment in calls to Many.
            raise ValueError(
                "The channel reference may use letters, digits, '_', '-' and '.' only."
            )
        if value in (".", ".."):
            raise ValueError("The channel reference is not valid.")
        return value or None


class ChannelConnectionUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    many_base_url: str | None = Field(default=None, min_length=8, max_length=500)
    many_channel_ref: str | None = Field(default=None, max_length=128)
    ai_enabled: bool | None = None
    # Honored only with identity v2 on; ignored otherwise. null makes it organization-wide.
    location_id: UUID | None = None

    @field_validator("many_channel_ref")
    @classmethod
    def clean_channel_ref(cls, value: str | None) -> str | None:
        return ChannelConnectionCreate.clean_channel_ref(value)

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
    many_base_url: str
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


class CreatedConnectionOut(StaffConnectionOut):
    secret: str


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


def _validate_base_url(value: str, settings: Settings) -> str:
    if internal_channel_policy.enabled():
        try:
            internal_channel_policy.parse_url(
                value, require_https=settings.environment == "production"
            )
        except ValueError as exc:
            raise ApiError(422, "INVALID_MANY_URL", "Channel URL policy rejected target.") from exc
        return value.rstrip("/")

    parsed = urlsplit(value.strip())
    if parsed.scheme not in {"https", "http"} or not parsed.hostname:
        raise ApiError(422, "INVALID_MANY_URL", "Many base URL must use HTTP or HTTPS.")
    hostname = parsed.hostname.rstrip(".").lower()
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        address = None
        if hostname == "localhost" or hostname.endswith(
            (".localhost", ".local", ".internal", ".lan", ".home.arpa")
        ):
            raise ApiError(
                422, "INVALID_MANY_URL", "Many base URL must use a public host."
            ) from None
        numeric_labels = hostname.split(".")
        if all(
            label.isdecimal()
            or (
                label.startswith("0x")
                and len(label) > 2
                and all(character in "0123456789abcdef" for character in label[2:])
            )
            for label in numeric_labels
        ):
            raise ApiError(422, "INVALID_MANY_URL", "Many base URL has an invalid host.") from None
    if address is not None and not address.is_global:
        raise ApiError(422, "INVALID_MANY_URL", "Many base URL must use a public host.")
    if (
        parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ApiError(
            422, "INVALID_MANY_URL", "Many base URL must not include credentials or query data."
        )
    if settings.environment == "production" and parsed.scheme != "https":
        raise ApiError(422, "INVALID_MANY_URL", "Many base URL must use HTTPS in production.")
    try:
        if parsed.port is not None and not 1 <= parsed.port <= 65535:
            raise ValueError("port out of range")
    except ValueError as exc:
        raise ApiError(422, "INVALID_MANY_URL", "Many base URL has an invalid port.") from exc
    path = parsed.path.rstrip("/")
    return f"{parsed.scheme}://{parsed.netloc}{path}"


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


@router.post(
    "/api/v1/platform/channel-connections",
    response_model=CreatedConnectionOut,
    status_code=status.HTTP_201_CREATED,
)
def create_channel_connection(
    payload: ChannelConnectionCreate,
    _csrf: CsrfOk,
    staff: PlatformStaffDep,
    db: DbSession,
    settings: CurrentSettings,
) -> CreatedConnectionOut:
    tenant = lock_tenant(db, payload.tenant_id)
    bot = db.scalar(select(Bot).where(Bot.tenant_id == tenant.id, Bot.id == payload.bot_id))
    if bot is None:
        raise ApiError(404, "NOT_FOUND", "Resource not found.")
    limit = limits_for(tenant).channel_connections
    used = int(
        db.scalar(
            select(func.count())
            .select_from(ChannelConnection)
            .where(
                ChannelConnection.tenant_id == tenant.id,
                ChannelConnection.status != "revoked",
            )
        )
        or 0
    )
    if used >= limit:
        raise ApiError(429, "QUOTA_EXCEEDED", "The channel connection limit has been reached.")
    try:
        many_base_url = _validate_base_url(payload.many_base_url, settings)
        # Validate configuration before inserting anything; plaintext is returned once only.
        encryption_key = settings.channel_secret_encryption_keys
        secret = secrets.token_urlsafe(32)
        ciphertext = encrypt_secret(secret, encryption_key)
    except ValueError as exc:
        raise ApiError(
            503, "CHANNEL_ENCRYPTION_UNAVAILABLE", "Channel secret encryption is unavailable."
        ) from exc
    _require_free_channel_ref(db, payload.channel, payload.many_channel_ref, exclude=None)
    location_id = _checked_location(db, settings, tenant.id, payload.location_id)
    connection = ChannelConnection(
        id=uuid4(),
        tenant_id=tenant.id,
        bot_id=bot.id,
        channel=payload.channel,
        display_name=payload.display_name,
        many_base_url=many_base_url,
        many_channel_ref=payload.many_channel_ref,
        status="paused" if payload.start_paused else "active",
        ai_enabled=True,
        secret_ciphertext=ciphertext,
        secret_key_version=1,
        health_status="unknown",
        created_by=staff.id,
        location_id=location_id,
    )
    db.add(connection)
    _audit(db, connection=connection, actor=staff, action="created")
    db.commit()
    db.refresh(connection)
    return CreatedConnectionOut(**_staff_out(connection).model_dump(), secret=secret)


@router.get(
    "/api/v1/platform/channel-connections/{connection_id}",
    response_model=StaffConnectionOut,
)
def get_channel_connection(
    connection_id: UUID, staff: PlatformStaffDep, db: DbSession
) -> StaffConnectionOut:
    del staff
    return _staff_out(_require_connection(db, connection_id, lock=False))


def _require_free_channel_ref(
    db: OrmSession, channel: str, ref: str | None, *, exclude: UUID | None
) -> None:
    """One live connection per Many channel (D11); revoked ones free the reference."""
    if not ref:
        return
    statement = select(ChannelConnection.id).where(
        ChannelConnection.channel == channel,
        ChannelConnection.many_channel_ref == ref,
        ChannelConnection.status != "revoked",
    )
    if exclude is not None:
        statement = statement.where(ChannelConnection.id != exclude)
    taken = db.scalar(statement)
    if taken is not None:
        raise ApiError(
            409, "CHANNEL_REF_IN_USE", "This Many channel is already linked to a connection."
        )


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
    if "many_base_url" in values and values["many_base_url"] is not None:
        values["many_base_url"] = _validate_base_url(values["many_base_url"], settings)
    if values.get("many_channel_ref"):
        _require_free_channel_ref(
            db, connection.channel, values["many_channel_ref"], exclude=connection.id
        )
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


@router.post(
    "/api/v1/platform/channel-connections/{connection_id}/check-health",
    response_model=StaffConnectionOut,
)
def check_channel_connection_health(
    connection_id: UUID,
    _csrf: CsrfOk,
    staff: PlatformStaffDep,
    db: DbSession,
    settings: CurrentSettings,
) -> StaffConnectionOut:
    """Staff "Check now": one signed health pull, applied with an audit row."""
    connection = _require_connection(db, connection_id, lock=True)
    if connection.status == "revoked":
        raise ApiError(409, "CONNECTION_REVOKED", "A revoked connection has no health to check.")
    check_health(db, connection, settings, actor=staff)
    db.commit()
    db.refresh(connection)
    return _staff_out(connection)


@router.post(
    "/api/v1/platform/channel-connections/{connection_id}/rotate-secret",
    response_model=CreatedConnectionOut,
)
def rotate_channel_secret(
    connection_id: UUID,
    _csrf: CsrfOk,
    staff: PlatformStaffDep,
    db: DbSession,
    settings: CurrentSettings,
) -> CreatedConnectionOut:
    connection = _require_connection(db, connection_id, lock=True)
    if connection.status == "revoked":
        raise ApiError(409, "CONNECTION_REVOKED", "A revoked connection cannot rotate its secret.")
    secret = secrets.token_urlsafe(32)
    try:
        ciphertext = encrypt_secret(secret, settings.channel_secret_encryption_keys)
    except ValueError as exc:
        raise ApiError(
            503, "CHANNEL_ENCRYPTION_UNAVAILABLE", "Channel secret encryption is unavailable."
        ) from exc
    now = datetime.now(UTC)
    connection.prev_secret_ciphertext = connection.secret_ciphertext
    connection.prev_secret_expires_at = now + timedelta(hours=24)
    connection.secret_ciphertext = ciphertext
    connection.secret_key_version += 1
    connection.secret_rotated_at = now
    connection.updated_at = now
    _audit(
        db,
        connection=connection,
        actor=staff,
        action="secret_rotated",
        metadata={"secret_key_version": connection.secret_key_version},
    )
    db.commit()
    db.refresh(connection)
    return CreatedConnectionOut(**_staff_out(connection).model_dump(), secret=secret)


class DelegationConnectedOut(StaffConnectionOut):
    delegation: Literal["enabled"] = "enabled"


_DELEGATION_PLATFORMS = {"messenger": "facebook", "whatsapp": "whatsapp"}


def _push_delegation_to_many(
    *,
    db: OrmSession,
    settings: Settings,
    request: Request,
    staff: User,
    tenant: Tenant,
    path: str,
    body: bytes,
) -> None:
    """One PATCH to Many's delegation route as the signed-in staff user. Raises ApiError."""
    # Imported here, not at the top: many_proxy imports app.channels.outbound, which imports this
    # module, so a top-level import is a cycle that stops the API from starting.
    from app.identity import many_proxy

    token_hash = cookies.read_session_token(request, settings)
    session_hash = hash_token(token_hash) if token_hash else None
    key = many_proxy.token_key(staff, org_id=tenant.id, staff=True, fingerprint="staff")
    headers = {"content-type": "application/json", "accept": "application/json"}
    for attempt in (1, 2):
        try:
            token = many_proxy.many_token(
                db,
                settings,
                staff,
                org_id=tenant.id,
                staff=True,
                fingerprint="staff",
                session_token_hash=session_hash,
            )
            result = many_proxy.forward(
                settings,
                token=token,
                workspace_id=tenant.many_workspace_id,
                method="PATCH",
                path=path,
                query="",
                request_headers=headers,
                body=body,
            )
        except many_proxy.ManyUnavailable as exc:
            raise many_proxy.unavailable() from exc
        if result.status == 401 and attempt == 1:
            many_proxy.drop_token(key)
            continue
        if result.status == 200:
            return
        if result.status in (401, 403) or result.status >= 500:
            raise many_proxy.unavailable()
        # Many's answer is not echoed: it is not meant for this caller to relay.
        raise ApiError(
            422,
            "DELEGATION_REFUSED",
            f"Many did not accept the delegation settings (status {result.status}).",
        )
    raise many_proxy.unavailable()  # pragma: no cover


@router.post(
    "/api/v1/platform/channel-connections/{connection_id}/connect-delegation",
    response_model=DelegationConnectedOut,
)
def connect_channel_delegation(
    connection_id: UUID,
    request: Request,
    _csrf: CsrfOk,
    staff: PlatformStaffDep,
    db: DbSession,
    settings: CurrentSettings,
) -> DelegationConnectedOut:
    """Turn on SaaS delegation for a Facebook or WhatsApp connection in one step.

    A fresh secret is made in memory, sent to Many over the server-side proxy together with the
    connection id and this API's public URL, and only after Many accepts is it stored (encrypted)
    here. The secret is never returned or logged. If Many refuses, nothing is stored here.
    Off (404) unless CHANNEL_AUTO_DELEGATE_ENABLED and the Many proxy are on.
    """
    if not (
        settings.channel_auto_delegate_enabled
        and settings.many_proxy_enabled
        and settings.identity_v2_enabled
        and settings.sso_issuer_enabled
    ):
        raise StarletteHTTPException(status_code=404, detail="Not Found")
    connection = _require_connection(db, connection_id, lock=False)
    platform = _DELEGATION_PLATFORMS.get(connection.channel)
    if platform is None:
        raise ApiError(
            422,
            "CHANNEL_NOT_SUPPORTED",
            "Automatic delegation supports Facebook and WhatsApp only.",
        )
    if connection.status == "revoked":
        raise ApiError(409, "CONNECTION_REVOKED", "A revoked connection cannot be delegated.")
    if not connection.many_channel_ref:
        raise ApiError(
            422, "CHANNEL_REF_REQUIRED", "Set the Many channel reference before connecting."
        )
    tenant = db.get(Tenant, connection.tenant_id)
    if tenant is None or tenant.many_workspace_id is None:
        raise ApiError(409, "TENANT_NOT_MAPPED", "This organization has no Many workspace.")
    secret = secrets.token_urlsafe(32)
    try:
        ciphertext = encrypt_secret(secret, settings.channel_secret_encryption_keys)
    except ValueError as exc:
        raise ApiError(
            503, "CHANNEL_ENCRYPTION_UNAVAILABLE", "Channel secret encryption is unavailable."
        ) from exc
    body = json.dumps(
        {
            "saas_connection_id": str(connection.id),
            "saas_base_url": settings.channel_saas_public_url,
            "secret": secret,
            "saas_delegation_enabled": True,
        }
    ).encode("utf-8")
    # Many first: the token exchange commits its own rate-limit row, so nothing about this
    # connection may be staged before this call returns.
    _push_delegation_to_many(
        db=db,
        settings=settings,
        request=request,
        staff=staff,
        tenant=tenant,
        path=f"{platform}/accounts/{connection.many_channel_ref}/saas-delegation",
        body=body,
    )
    del body
    connection = _require_connection(db, connection_id, lock=True)
    now = datetime.now(UTC)
    connection.prev_secret_ciphertext = connection.secret_ciphertext
    connection.prev_secret_expires_at = now + timedelta(hours=24)
    connection.secret_ciphertext = ciphertext
    connection.secret_key_version += 1
    connection.secret_rotated_at = now
    connection.updated_at = now
    _audit(
        db,
        connection=connection,
        actor=staff,
        action="delegation_connected",
        metadata={"secret_key_version": connection.secret_key_version, "platform": platform},
    )
    db.commit()
    db.refresh(connection)
    return DelegationConnectedOut(**_staff_out(connection).model_dump())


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
