"""Client routes: WhatsApp Embedded Signup connect and connected accounts (D2a).

Ported from Many `routes_whatsapp.py`, tenant-scoped with Business Mind roles. Every route
answers a plain 404 while META_NATIVE_ENABLED is off (checked before authentication, so the
routes are invisible). Another tenant's ids answer 404. Tokens are never returned or logged.
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, cast
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, status
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.auth import cookies
from app.billing.entitlements import requires_entitlement
from app.core.audit import record_audit
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.core.ratelimit import rate_limit
from app.core.tenancy import TenantContext, TenantContextDep
from app.db.models import Bot, ChannelConnection, ChannelCredential, MetaChannelAccount
from app.identity.locations import location_filter
from app.meta.compliance import save_grant
from app.meta.compliance.signed_request import PROVIDER_ID
from app.meta.credentials import store_credential
from app.meta.graph import FacebookOAuthClient, GraphError, WhatsappOAuthClient
from app.meta.oauth_state import InvalidOAuthState, consume_state, issue_state
from app.meta.whatsapp import client as graph_client
from app.quotas.service import (
    channel_limit_error,
    channel_limit_reached,
    lock_tenant,
)

logger = logging.getLogger(__name__)


def require_meta_native(settings: Annotated[Settings, Depends(get_settings)]) -> None:
    if not settings.meta_native_enabled:
        raise StarletteHTTPException(status_code=404, detail="Not Found")


router = APIRouter(tags=["meta-whatsapp"], dependencies=[Depends(require_meta_native)])
CsrfOk = Annotated[None, Depends(cookies.require_csrf)]
CurrentSettings = Annotated[Settings, Depends(get_settings)]
PREFIX = "/api/v1/tenants/{tenant_id}/meta/whatsapp"
MUTATIONS_PER_MINUTE = 20
DEFAULT_TOKEN_SECONDS = 5_184_000  # Many's fallback: 60 days


class ConnectStartOut(BaseModel):
    app_id: str
    config_id: str
    graph_api_version: str
    state: str


class ConnectCallbackIn(BaseModel):
    code: str = Field(min_length=1, max_length=2048)
    phone_number_id: str = Field(min_length=1, max_length=64, pattern=r"^[0-9]+$")
    waba_id: str = Field(min_length=1, max_length=64, pattern=r"^[0-9]+$")
    state: str = Field(min_length=1, max_length=256)
    # Optional: the bot that answers this number; default is the organization's first bot.
    bot_id: UUID | None = None


class AccountOut(BaseModel):
    id: UUID
    connection_id: UUID
    bot_id: UUID
    phone_number_id: str
    whatsapp_business_account_id: str | None
    display_name: str
    display_phone_number: str | None
    status: str
    connection_status: str
    health_status: str
    ai_enabled: bool
    opt_in_welcome_message: str | None
    opt_in_keywords: list[str] | None
    opt_out_keywords: list[str] | None
    created_at: datetime
    updated_at: datetime


class AccountListOut(BaseModel):
    items: list[AccountOut]


def _keywords(value: list[str] | None) -> list[str] | None:
    if value is None:
        return None
    cleaned = [" ".join(item.split()) for item in value]
    if any(not item or len(item) > 64 for item in cleaned):
        raise ValueError("Each keyword must be 1 to 64 characters.")
    return cleaned


class AISettingsIn(BaseModel):
    """Many's per-number AI profile, tone, cap and hand-off fields are not ported: the
    Business Mind bot owns those (D0 decision 4). `ai_enabled` switches the bot off for
    this number; the welcome text and keywords drive keyword consent."""

    ai_enabled: bool | None = None
    opt_in_welcome_message: str | None = Field(default=None, max_length=1000)
    opt_in_keywords: list[str] | None = Field(default=None, max_length=20)
    opt_out_keywords: list[str] | None = Field(default=None, max_length=20)

    @field_validator("opt_in_keywords", "opt_out_keywords")
    @classmethod
    def clean_keywords(cls, value: list[str] | None) -> list[str] | None:
        return _keywords(value)


def _limit(context: TenantContext, action: str) -> None:
    count, _ = rate_limit(
        context.db,
        key=f"meta-whatsapp:{action}:{context.user.id}",
        limit=MUTATIONS_PER_MINUTE,
        window_seconds=60,
    )
    if count > MUTATIONS_PER_MINUTE:
        context.db.commit()
        raise ApiError(429, "RATE_LIMITED", "Too many account changes. Please wait a moment.")


def _out(account: MetaChannelAccount, connection: ChannelConnection) -> AccountOut:
    settings = dict(account.settings or {})

    def _list(key: str) -> list[str] | None:
        value = settings.get(key)
        return [str(item) for item in value] if isinstance(value, list) else None

    welcome = settings.get("opt_in_welcome_message")
    phone = settings.get("display_phone_number")
    return AccountOut(
        id=account.id,
        connection_id=connection.id,
        bot_id=connection.bot_id,
        phone_number_id=account.external_id,
        whatsapp_business_account_id=account.parent_external_id,
        display_name=account.display_name,
        display_phone_number=phone if isinstance(phone, str) else None,
        status=account.status,
        connection_status=connection.status,
        health_status=connection.health_status,
        ai_enabled=connection.ai_enabled,
        opt_in_welcome_message=welcome if isinstance(welcome, str) else None,
        opt_in_keywords=_list("opt_in_keywords"),
        opt_out_keywords=_list("opt_out_keywords"),
        created_at=account.created_at,
        updated_at=account.updated_at,
    )


def _account(
    context: TenantContext, account_id: UUID, *, lock: bool = False
) -> tuple[MetaChannelAccount, ChannelConnection]:
    statement = (
        select(MetaChannelAccount, ChannelConnection)
        .join(
            ChannelConnection,
            (ChannelConnection.tenant_id == MetaChannelAccount.tenant_id)
            & (ChannelConnection.id == MetaChannelAccount.connection_id),
        )
        .where(
            MetaChannelAccount.tenant_id == context.tenant_id,
            location_filter(ChannelConnection.location_id, context.location_ids),
            MetaChannelAccount.id == account_id,
            MetaChannelAccount.platform == "whatsapp",
        )
    )
    if lock:
        statement = statement.with_for_update()
    row = context.db.execute(statement).one_or_none()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "Resource not found.")
    return cast(tuple[MetaChannelAccount, ChannelConnection], tuple(row))


def _audit(
    context: TenantContext, action: str, account: MetaChannelAccount, **metadata: Any
) -> None:
    record_audit(
        context.db,
        action=f"meta_whatsapp.{action}",
        tenant_id=context.tenant_id,
        actor_user_id=context.user.id,
        target_type="meta_channel_account",
        target_id=str(account.id),
        metadata={"phone_number_id": account.external_id, **metadata},
    )


@router.get(
    PREFIX + "/connect/start",
    response_model=ConnectStartOut,
    dependencies=[requires_entitlement("channels_meta")],
)
def whatsapp_connect_start(context: TenantContextDep, settings: CurrentSettings) -> ConnectStartOut:
    """What the browser needs for Embedded Signup's FB.login(), plus a single-use state."""
    if not settings.whatsapp_embedded_signup_config_id or not settings.meta_app_id:
        raise ApiError(
            503, "WHATSAPP_SIGNUP_NOT_CONFIGURED", "WhatsApp Embedded Signup is not configured."
        )
    state = issue_state(
        context.db,
        tenant_id=context.tenant_id,
        user_id=context.user.id,
        provider="whatsapp",
        ttl_seconds=settings.meta_oauth_state_ttl_seconds,
    )
    context.db.commit()
    return ConnectStartOut(
        app_id=settings.meta_app_id,
        config_id=settings.whatsapp_embedded_signup_config_id,
        graph_api_version=settings.meta_graph_api_version,
        state=state,
    )


def _verified_grant(
    settings: Settings, payload: ConnectCallbackIn
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Code exchange, long-lived token, then the asset checks. Browser ids are selectors
    only: each is checked against Meta's answer."""
    config = graph_client.graph_config(settings)
    with graph_client.graph_transport(config) as transport:
        oauth = WhatsappOAuthClient(transport, config)
        short_lived = oauth.exchange_code_for_token(payload.code)
        long_lived = oauth.exchange_for_long_lived_token(str(short_lived["access_token"]))
    debug, metadata = verify_assets(
        settings, str(long_lived["access_token"]), payload.waba_id, payload.phone_number_id
    )
    return long_lived, debug, metadata


def verify_assets(
    settings: Settings, token: str, waba_id: str, phone_number_id: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    """debug_token, WABA grant, app subscription and phone metadata for one token."""
    config = graph_client.graph_config(settings)
    with graph_client.graph_transport(config) as transport:
        oauth = WhatsappOAuthClient(transport, config)
        debug = FacebookOAuthClient(transport, config).verify_user_access_token(token)
        waba, numbers = oauth.fetch_waba_grant(token, waba_id)
        if str(waba.get("id")) != waba_id:
            raise ValueError("WABA grant mismatch")
        if phone_number_id not in {str(number.get("id")) for number in numbers}:
            raise ValueError("phone not in provider WABA grant")
        oauth.subscribe_app_to_waba(token, waba_id)
        metadata = oauth.fetch_phone_number_metadata(token, phone_number_id)
        if str(metadata.get("id")) != phone_number_id:
            raise ValueError("phone grant mismatch")
    return debug, metadata


def _choose_bot(context: TenantContext, bot_id: UUID | None) -> Bot:
    statement = select(Bot).where(Bot.tenant_id == context.tenant_id, Bot.status != "archived")
    if bot_id is not None:
        statement = statement.where(Bot.id == bot_id)
    bot = context.db.scalar(statement.order_by(Bot.created_at, Bot.id).limit(1))
    if bot is None:
        if bot_id is not None:
            raise ApiError(404, "NOT_FOUND", "Resource not found.")
        raise ApiError(409, "BOT_REQUIRED", "Create a bot before connecting WhatsApp.")
    return bot


_ASSET_TAKEN = "This WhatsApp number is already connected to another organization."


@router.post(
    PREFIX + "/connect/callback",
    response_model=AccountOut,
    dependencies=[requires_entitlement("channels_meta")],
)
def whatsapp_connect_callback(
    payload: ConnectCallbackIn,
    context: TenantContextDep,
    _csrf: CsrfOk,
    settings: CurrentSettings,
) -> AccountOut:
    """Finish Embedded Signup and create (or reconnect) the native WhatsApp connection."""
    db = context.db
    _limit(context, "connect")
    try:
        consume_state(
            db,
            payload.state,
            tenant_id=context.tenant_id,
            user_id=context.user.id,
            provider="whatsapp",
        )
    except InvalidOAuthState:
        db.rollback()
        raise ApiError(400, "INVALID_STATE", "Invalid or expired connect session.") from None
    # The state is spent even if Meta fails below: a replay must not reuse it.
    db.commit()
    try:
        long_lived, debug, metadata = _verified_grant(settings, payload)
    except ValueError:
        raise ApiError(502, "META_GRANT_INVALID", "Provider grant could not be verified.") from None
    except GraphError as exc:
        logger.warning(
            "WhatsApp Embedded Signup failed",
            extra={"status_code": exc.status_code, "meta_code": exc.meta_code},
        )
        raise ApiError(502, "META_CONNECT_FAILED", "WhatsApp connect failed at Meta.") from None
    expires_in = long_lived.get("expires_in")
    seconds = expires_in if isinstance(expires_in, int) and expires_in > 0 else None
    return save_connection(
        context,
        settings,
        phone_number_id=payload.phone_number_id,
        waba_id=payload.waba_id,
        bot_id=payload.bot_id,
        token=str(long_lived["access_token"]),
        expires_at=datetime.now(UTC) + timedelta(seconds=seconds or DEFAULT_TOKEN_SECONDS),
        debug=debug,
        metadata=metadata,
    )


def save_connection(
    context: TenantContext,
    settings: Settings,
    *,
    phone_number_id: str,
    waba_id: str,
    bot_id: UUID | None,
    token: str,
    expires_at: datetime | None,
    debug: dict[str, Any],
    metadata: dict[str, Any],
) -> AccountOut:
    """Create or reconnect the native connection for an already verified number."""
    db = context.db
    scopes = [str(scope) for scope in debug.get("scopes") or [] if isinstance(scope, str)]
    display_phone = metadata.get("display_phone_number")
    display_phone = str(display_phone)[:64] if display_phone else None
    verified_name = metadata.get("verified_name")
    display_name = str(verified_name)[:120] if verified_name else display_phone or phone_number_id

    tenant = lock_tenant(db, context.tenant_id)
    live = db.scalar(
        select(MetaChannelAccount)
        .where(
            MetaChannelAccount.platform == "whatsapp",
            MetaChannelAccount.external_id == phone_number_id,
            MetaChannelAccount.status != "disconnected",
        )
        .with_for_update()
    )
    # D0 decision 3: one live asset belongs to one organization. Refuse before any change.
    if live is not None and live.tenant_id != context.tenant_id:
        raise ApiError(409, "ASSET_ALREADY_CONNECTED", _ASSET_TAKEN)
    account = live or db.scalar(
        select(MetaChannelAccount)
        .where(
            MetaChannelAccount.tenant_id == context.tenant_id,
            MetaChannelAccount.platform == "whatsapp",
            MetaChannelAccount.external_id == phone_number_id,
        )
        .order_by(MetaChannelAccount.updated_at.desc())
        .limit(1)
        .with_for_update()
    )
    now = datetime.now(UTC)
    if account is None or account.status == "disconnected":
        if channel_limit_reached(db, tenant, "whatsapp"):
            raise channel_limit_error()
    if account is None:
        bot = _choose_bot(context, bot_id)
        connection = ChannelConnection(
            id=uuid4(),
            tenant_id=tenant.id,
            bot_id=bot.id,
            channel="whatsapp",
            display_name=display_name,
            mode="native",
            many_base_url=None,
            many_channel_ref=None,
            secret_ciphertext=None,
            status="active",
            ai_enabled=True,
            health_status="healthy",
            health_updated_at=now,
            created_by=context.user.id,
        )
        db.add(connection)
        db.flush()
        account = MetaChannelAccount(
            tenant_id=tenant.id,
            connection_id=connection.id,
            platform="whatsapp",
            external_id=phone_number_id,
            parent_external_id=waba_id,
            display_name=display_name,
            status="connected",
            settings={"display_phone_number": display_phone},
            connected_by=context.user.id,
            created_at=now,
            updated_at=now,
        )
        db.add(account)
        action = "connected"
    else:
        found = db.scalar(
            select(ChannelConnection)
            .where(
                ChannelConnection.tenant_id == context.tenant_id,
                ChannelConnection.id == account.connection_id,
            )
            .with_for_update()
        )
        if found is None or found.status == "revoked":
            raise ApiError(409, "CONNECTION_REVOKED", "This connection was revoked.")
        connection = found
        if bot_id is not None:
            connection.bot_id = _choose_bot(context, bot_id).id
        connection.status = "active"
        connection.display_name = display_name
        connection.health_status = "healthy"
        connection.health_reason = None
        connection.health_updated_at = now
        connection.updated_at = now
        account.parent_external_id = waba_id
        account.display_name = display_name
        account.status = "connected"
        account.settings = {**(account.settings or {}), "display_phone_number": display_phone}
        account.connected_by = context.user.id
        account.updated_at = now
        action = "reconnected"
    try:
        with db.begin_nested():
            db.flush()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, "ASSET_ALREADY_CONNECTED", _ASSET_TAKEN) from None
    try:
        store_credential(
            db,
            tenant_id=tenant.id,
            connection_id=connection.id,
            kind="access_token",
            token=token,
            key_value=settings.meta_token_encryption_keys,
            expires_at=expires_at,
            scopes=scopes,
        )
        # The verified grantor behind Embedded Signup (debug_token user_id). Meta does not say
        # whether it is the app-scoped user or a business system user, so it is stored as
        # "unresolved": a deauthorize/data-deletion callback can still find the number by
        # its WABA and phone ids (app/meta/compliance).
        subject = str(debug.get("user_id") or "")
        if PROVIDER_ID.fullmatch(subject):
            save_grant(
                db,
                tenant_id=tenant.id,
                connection_id=connection.id,
                platform="whatsapp",
                subject=subject,
                provider_context={"waba_id": waba_id, "phone_id": phone_number_id},
                subject_namespace="unresolved",
                settings=settings,
            )
    except ValueError:
        db.rollback()
        raise ApiError(
            503, "META_ENCRYPTION_UNAVAILABLE", "Meta token encryption is unavailable."
        ) from None
    _audit(context, action, account, waba_id=waba_id, connection_id=str(connection.id))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, "ASSET_ALREADY_CONNECTED", _ASSET_TAKEN) from None
    db.refresh(account)
    db.refresh(connection)
    return _out(account, connection)


@router.get(PREFIX + "/accounts", response_model=AccountListOut)
def list_whatsapp_accounts(context: TenantContextDep) -> AccountListOut:
    rows = context.db.execute(
        select(MetaChannelAccount, ChannelConnection)
        .join(
            ChannelConnection,
            (ChannelConnection.tenant_id == MetaChannelAccount.tenant_id)
            & (ChannelConnection.id == MetaChannelAccount.connection_id),
        )
        .where(
            MetaChannelAccount.tenant_id == context.tenant_id,
            location_filter(ChannelConnection.location_id, context.location_ids),
            MetaChannelAccount.platform == "whatsapp",
        )
        .order_by(MetaChannelAccount.created_at, MetaChannelAccount.id)
    ).all()
    return AccountListOut(items=[_out(account, connection) for account, connection in rows])


@router.get(PREFIX + "/accounts/{account_id}", response_model=AccountOut)
def get_whatsapp_account(account_id: UUID, context: TenantContextDep) -> AccountOut:
    return _out(*_account(context, account_id))


@router.patch(PREFIX + "/accounts/{account_id}/ai-settings", response_model=AccountOut)
def update_whatsapp_ai_settings(
    account_id: UUID, payload: AISettingsIn, context: TenantContextDep, _csrf: CsrfOk
) -> AccountOut:
    _limit(context, "settings")
    account, connection = _account(context, account_id, lock=True)
    changes = payload.model_dump(exclude_unset=True)
    now = datetime.now(UTC)
    if "ai_enabled" in changes and changes["ai_enabled"] is not None:
        connection.ai_enabled = bool(changes["ai_enabled"])
        connection.updated_at = now
    stored = dict(account.settings or {})
    for key in ("opt_in_welcome_message", "opt_in_keywords", "opt_out_keywords"):
        if key in changes:
            value = changes[key]
            if isinstance(value, str):
                value = value.strip() or None
            stored[key] = value
    account.settings = stored
    account.updated_at = now
    _audit(context, "settings_updated", account, fields=sorted(changes))
    context.db.commit()
    context.db.refresh(account)
    context.db.refresh(connection)
    return _out(account, connection)


@router.delete(PREFIX + "/accounts/{account_id}", response_model=AccountOut)
def disconnect_whatsapp_account(
    account_id: UUID, context: TenantContextDep, _csrf: CsrfOk
) -> AccountOut:
    """Stop the number: no more inbound routing or sends, token removed. Reconnect with a
    new Embedded Signup. History stays; hard delete removes it."""
    _limit(context, "disconnect")
    account, connection = _account(context, account_id, lock=True)
    now = datetime.now(UTC)
    account.status = "disconnected"
    account.updated_at = now
    if connection.status == "active":
        connection.status = "paused"
    connection.updated_at = now
    context.db.execute(
        delete(ChannelCredential).where(
            ChannelCredential.tenant_id == context.tenant_id,
            ChannelCredential.connection_id == connection.id,
        )
    )
    _audit(context, "disconnected", account)
    context.db.commit()
    context.db.refresh(account)
    context.db.refresh(connection)
    return _out(account, connection)


@router.delete(PREFIX + "/accounts/{account_id}/hard", status_code=status.HTTP_204_NO_CONTENT)
def hard_delete_whatsapp_account(
    account_id: UUID, context: TenantContextDep, _csrf: CsrfOk
) -> Response:
    """Delete the connection and everything hanging off it: account, token, consent rows,
    channel events, conversations and their messages, contact identities (FK cascades).
    CRM contacts themselves stay."""
    _limit(context, "hard_delete")
    account, connection = _account(context, account_id, lock=True)
    _audit(context, "hard_deleted", account, connection_id=str(connection.id))
    context.db.delete(connection)
    context.db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
