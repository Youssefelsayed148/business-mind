"""Client routes: Facebook Login for Business connect and connected Pages (D3a).

Ported from Many `routes_facebook.py` (connect and accounts; comment campaigns are D4a),
tenant-scoped with Business Mind roles. Every route answers a plain 404 while
META_NATIVE_ENABLED is off (checked before authentication). Another tenant's ids answer 404.
Tokens are never returned or logged.

One connect can grant several Pages: each becomes its own native `messenger` connection with a
`facebook` channel account and its encrypted Page token. A Page live in another organization is
reported as a conflict (D0 decision 3); when every granted Page conflicts the answer is 409.
"""

import logging
from datetime import UTC, datetime
from typing import Annotated, Any, cast
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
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
from app.meta.facebook import client as graph_client
from app.meta.facebook.sender import PAGE_TOKEN
from app.meta.graph import FacebookOAuthClient, GraphError
from app.meta.oauth_state import InvalidOAuthState, consume_state, issue_state
from app.quotas.service import limits_for, lock_tenant

logger = logging.getLogger(__name__)


def require_meta_native(settings: Annotated[Settings, Depends(get_settings)]) -> None:
    if not settings.meta_native_enabled:
        raise StarletteHTTPException(status_code=404, detail="Not Found")


router = APIRouter(tags=["meta-facebook"], dependencies=[Depends(require_meta_native)])
CsrfOk = Annotated[None, Depends(cookies.require_csrf)]
CurrentSettings = Annotated[Settings, Depends(get_settings)]
PREFIX = "/api/v1/tenants/{tenant_id}/meta/facebook"
MUTATIONS_PER_MINUTE = 20
_PAGE_TAKEN = "This Facebook Page is already connected to another organization."


class ConnectStartOut(BaseModel):
    app_id: str
    config_id: str
    graph_api_version: str
    state: str


class ConnectCallbackIn(BaseModel):
    # The user token FB.login() handed the browser; verified with debug_token before use.
    access_token: str = Field(min_length=1, max_length=4096)
    state: str = Field(min_length=1, max_length=256)
    # Optional: the bot that answers these Pages; default is the organization's first bot.
    bot_id: UUID | None = None


class PageOut(BaseModel):
    id: UUID
    connection_id: UUID
    bot_id: UUID
    page_id: str
    page_name: str
    status: str
    connection_status: str
    health_status: str
    ai_enabled: bool
    created_at: datetime
    updated_at: datetime


class PageConflictOut(BaseModel):
    page_id: str
    page_name: str | None


class ConnectResultOut(BaseModel):
    connected: list[PageOut]
    conflicts: list[PageConflictOut]


class PageListOut(BaseModel):
    items: list[PageOut]


class AISettingsIn(BaseModel):
    """Many's per-Page AI profile, tone, cap, hand-off and cold-DM fields are not ported: the
    Business Mind bot owns those (D0 decision 4). `ai_enabled` switches the bot off for this
    Page; messages still reach the inbox for agents."""

    ai_enabled: bool | None = None


def _limit(context: TenantContext, action: str) -> None:
    count, _ = rate_limit(
        context.db,
        key=f"meta-facebook:{action}:{context.user.id}",
        limit=MUTATIONS_PER_MINUTE,
        window_seconds=60,
    )
    if count > MUTATIONS_PER_MINUTE:
        context.db.commit()
        raise ApiError(429, "RATE_LIMITED", "Too many Page changes. Please wait a moment.")


def _out(account: MetaChannelAccount, connection: ChannelConnection) -> PageOut:
    return PageOut(
        id=account.id,
        connection_id=connection.id,
        bot_id=connection.bot_id,
        page_id=account.external_id,
        page_name=account.display_name,
        status=account.status,
        connection_status=connection.status,
        health_status=connection.health_status,
        ai_enabled=connection.ai_enabled,
        created_at=account.created_at,
        updated_at=account.updated_at,
    )


def _page(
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
            MetaChannelAccount.id == account_id,
            MetaChannelAccount.platform == "facebook",
            location_filter(ChannelConnection.location_id, context.location_ids),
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
        action=f"meta_facebook.{action}",
        tenant_id=context.tenant_id,
        actor_user_id=context.user.id,
        target_type="meta_channel_account",
        target_id=str(account.id),
        metadata={"page_id": account.external_id, **metadata},
    )


@router.get(
    PREFIX + "/connect/start",
    response_model=ConnectStartOut,
    dependencies=[requires_entitlement("channels_meta")],
)
def facebook_connect_start(context: TenantContextDep, settings: CurrentSettings) -> ConnectStartOut:
    """What the browser needs for FB.login() (Login for Business), plus a single-use state."""
    if not settings.facebook_login_config_id or not settings.meta_app_id:
        raise ApiError(
            503, "FACEBOOK_LOGIN_NOT_CONFIGURED", "Facebook Login for Business is not configured."
        )
    state = issue_state(
        context.db,
        tenant_id=context.tenant_id,
        user_id=context.user.id,
        provider="facebook",
        ttl_seconds=settings.meta_oauth_state_ttl_seconds,
    )
    context.db.commit()
    return ConnectStartOut(
        app_id=settings.meta_app_id,
        config_id=settings.facebook_login_config_id,
        graph_api_version=settings.meta_graph_api_version,
        state=state,
    )


class _Grant:
    def __init__(self, subject: str, scopes: list[str], pages: list[dict[str, str]]) -> None:
        self.subject = subject
        self.scopes = scopes
        self.pages = pages


def _verified_grant(settings: Settings, user_token: str) -> _Grant:
    """debug_token first (rejects a token of another app), then long-lived token and the
    granted Pages, each with its own Page token. Page ids come from Meta, never the browser."""
    config = graph_client.graph_config(settings)
    with graph_client.graph_transport(config) as transport:
        oauth = FacebookOAuthClient(transport, config)
        debug = oauth.verify_user_access_token(user_token)
        if debug.get("type", "USER") != "USER":
            raise ValueError("user token required")
        subject = str(debug.get("user_id") or "")
        if not PROVIDER_ID.fullmatch(subject):
            raise ValueError("no verified user id")
        long_lived = oauth.exchange_for_long_lived_token(user_token)
        granted = oauth.list_granted_pages(str(long_lived["access_token"]))
    pages: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in granted:
        page_id = str(row.get("id") or "")
        token = row.get("access_token")
        if not PROVIDER_ID.fullmatch(page_id) or not isinstance(token, str) or not token:
            continue
        if page_id in seen:
            continue
        seen.add(page_id)
        name = row.get("name")
        pages.append({"id": page_id, "name": str(name)[:120] if name else page_id, "token": token})
    scopes = [str(scope) for scope in debug.get("scopes") or [] if isinstance(scope, str)]
    return _Grant(subject, scopes, pages)


def _choose_bot(context: TenantContext, bot_id: UUID | None) -> Bot:
    statement = select(Bot).where(Bot.tenant_id == context.tenant_id, Bot.status != "archived")
    if bot_id is not None:
        statement = statement.where(Bot.id == bot_id)
    bot = context.db.scalar(statement.order_by(Bot.created_at, Bot.id).limit(1))
    if bot is None:
        if bot_id is not None:
            raise ApiError(404, "NOT_FOUND", "Resource not found.")
        raise ApiError(409, "BOT_REQUIRED", "Create a bot before connecting Facebook.")
    return bot


def _live_page(db: Any, page_id: str, *, lock: bool = False) -> MetaChannelAccount | None:
    statement = select(MetaChannelAccount).where(
        MetaChannelAccount.platform == "facebook",
        MetaChannelAccount.external_id == page_id,
        MetaChannelAccount.status != "disconnected",
    )
    if lock:
        statement = statement.with_for_update()
    return cast(MetaChannelAccount | None, db.scalar(statement))


def _subscribe(settings: Settings, pages: list[dict[str, str]]) -> list[dict[str, str]]:
    """Subscribe the app to each Page; a Page Meta refuses is skipped (as in Many)."""
    subscribed: list[dict[str, str]] = []
    config = graph_client.graph_config(settings)
    with graph_client.graph_transport(config) as transport:
        oauth = FacebookOAuthClient(transport, config)
        for page in pages:
            try:
                oauth.subscribe_app_to_page(page["token"], page["id"])
            except GraphError as exc:
                logger.warning(
                    "Facebook Page subscription failed",
                    extra={"status_code": exc.status_code, "meta_code": exc.meta_code},
                )
                continue
            subscribed.append(page)
    return subscribed


@router.post(
    PREFIX + "/connect/callback",
    response_model=ConnectResultOut,
    dependencies=[requires_entitlement("channels_meta")],
)
def facebook_connect_callback(
    payload: ConnectCallbackIn,
    context: TenantContextDep,
    _csrf: CsrfOk,
    settings: CurrentSettings,
) -> ConnectResultOut:
    """Finish Facebook Login for Business: connect (or reconnect) every granted Page."""
    db = context.db
    _limit(context, "connect")
    try:
        consume_state(
            db,
            payload.state,
            tenant_id=context.tenant_id,
            user_id=context.user.id,
            provider="facebook",
        )
    except InvalidOAuthState:
        db.rollback()
        raise ApiError(400, "INVALID_STATE", "Invalid or expired connect session.") from None
    # The state is spent even if Meta fails below: a replay must not reuse it.
    db.commit()
    try:
        grant = _verified_grant(settings, payload.access_token)
    except ValueError:
        raise ApiError(502, "META_GRANT_INVALID", "Provider grant could not be verified.") from None
    except GraphError as exc:
        logger.warning(
            "Facebook Login for Business failed",
            extra={"status_code": exc.status_code, "meta_code": exc.meta_code},
        )
        raise ApiError(502, "META_CONNECT_FAILED", "Facebook connect failed at Meta.") from None
    if not grant.pages:
        raise ApiError(400, "NO_PAGES_GRANTED", "No Facebook Page was granted in this connection.")

    # Refuse Pages live in another organization before subscribing to them (D0 decision 3).
    conflicts: list[PageConflictOut] = []
    candidates: list[dict[str, str]] = []
    for page in grant.pages:
        live = _live_page(db, page["id"])
        if live is not None and live.tenant_id != context.tenant_id:
            conflicts.append(PageConflictOut(page_id=page["id"], page_name=page["name"]))
        else:
            candidates.append(page)
    db.commit()  # end the read transaction before the Graph calls
    if not candidates:
        raise ApiError(409, "ASSET_ALREADY_CONNECTED", _PAGE_TAKEN)
    subscribed = _subscribe(settings, candidates)
    if not subscribed:
        raise ApiError(502, "META_CONNECT_FAILED", "Facebook connect failed at Meta.")

    tenant = lock_tenant(db, context.tenant_id)
    bot: Bot | None = None
    connected: list[tuple[MetaChannelAccount, ChannelConnection]] = []
    now = datetime.now(UTC)
    for page in subscribed:
        live = _live_page(db, page["id"], lock=True)
        if live is not None and live.tenant_id != context.tenant_id:
            conflicts.append(PageConflictOut(page_id=page["id"], page_name=page["name"]))
            continue
        account = live or db.scalar(
            select(MetaChannelAccount)
            .where(
                MetaChannelAccount.tenant_id == context.tenant_id,
                MetaChannelAccount.platform == "facebook",
                MetaChannelAccount.external_id == page["id"],
            )
            .order_by(MetaChannelAccount.updated_at.desc())
            .limit(1)
            .with_for_update()
        )
        if account is None:
            bot = bot or _choose_bot(context, payload.bot_id)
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
            if used >= limits_for(tenant).channel_connections:
                raise ApiError(
                    429, "QUOTA_EXCEEDED", "The channel connection limit has been reached."
                )
            connection = ChannelConnection(
                id=uuid4(),
                tenant_id=tenant.id,
                bot_id=bot.id,
                channel="messenger",
                display_name=page["name"],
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
                platform="facebook",
                external_id=page["id"],
                parent_external_id=None,
                display_name=page["name"],
                status="connected",
                settings={},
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
                continue
            connection = found
            if payload.bot_id is not None:
                connection.bot_id = _choose_bot(context, payload.bot_id).id
            connection.status = "active"
            connection.display_name = page["name"]
            connection.health_status = "healthy"
            connection.health_reason = None
            connection.health_updated_at = now
            connection.updated_at = now
            account.display_name = page["name"]
            account.status = "connected"
            account.connected_by = context.user.id
            account.updated_at = now
            action = "reconnected"
        try:
            with db.begin_nested():
                db.flush()
        except IntegrityError:
            raise ApiError(409, "ASSET_ALREADY_CONNECTED", _PAGE_TAKEN) from None
        try:
            # Page tokens from Login for Business carry no expiry (as in Many).
            store_credential(
                db,
                tenant_id=tenant.id,
                connection_id=connection.id,
                kind=PAGE_TOKEN,
                token=page["token"],
                key_value=settings.meta_token_encryption_keys,
                scopes=grant.scopes,
            )
            # The verified app-scoped user behind the grant: a deauthorize or data-deletion
            # callback for this user finds the Page (app/meta/compliance).
            save_grant(
                db,
                tenant_id=tenant.id,
                connection_id=connection.id,
                platform="facebook",
                subject=grant.subject,
                provider_context={"page_id": page["id"]},
                settings=settings,
            )
        except ValueError:
            db.rollback()
            raise ApiError(
                503, "META_ENCRYPTION_UNAVAILABLE", "Meta token encryption is unavailable."
            ) from None
        _audit(context, action, account, connection_id=str(connection.id))
        connected.append((account, connection))
    if not connected:
        db.rollback()
        raise ApiError(409, "ASSET_ALREADY_CONNECTED", _PAGE_TAKEN)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, "ASSET_ALREADY_CONNECTED", _PAGE_TAKEN) from None
    for account, connection in connected:
        db.refresh(account)
        db.refresh(connection)
    return ConnectResultOut(
        connected=[_out(account, connection) for account, connection in connected],
        conflicts=conflicts,
    )


@router.get(PREFIX + "/pages", response_model=PageListOut)
def list_facebook_pages(context: TenantContextDep) -> PageListOut:
    rows = context.db.execute(
        select(MetaChannelAccount, ChannelConnection)
        .join(
            ChannelConnection,
            (ChannelConnection.tenant_id == MetaChannelAccount.tenant_id)
            & (ChannelConnection.id == MetaChannelAccount.connection_id),
        )
        .where(
            MetaChannelAccount.tenant_id == context.tenant_id,
            MetaChannelAccount.platform == "facebook",
            location_filter(ChannelConnection.location_id, context.location_ids),
        )
        .order_by(MetaChannelAccount.created_at, MetaChannelAccount.id)
    ).all()
    return PageListOut(items=[_out(account, connection) for account, connection in rows])


@router.get(PREFIX + "/pages/{account_id}", response_model=PageOut)
def get_facebook_page(account_id: UUID, context: TenantContextDep) -> PageOut:
    return _out(*_page(context, account_id))


@router.patch(PREFIX + "/pages/{account_id}/ai-settings", response_model=PageOut)
def update_facebook_ai_settings(
    account_id: UUID, payload: AISettingsIn, context: TenantContextDep, _csrf: CsrfOk
) -> PageOut:
    _limit(context, "settings")
    account, connection = _page(context, account_id, lock=True)
    changes = payload.model_dump(exclude_unset=True)
    now = datetime.now(UTC)
    if changes.get("ai_enabled") is not None:
        connection.ai_enabled = bool(changes["ai_enabled"])
        connection.updated_at = now
    account.updated_at = now
    _audit(context, "settings_updated", account, fields=sorted(changes))
    context.db.commit()
    context.db.refresh(account)
    context.db.refresh(connection)
    return _out(account, connection)


@router.delete(PREFIX + "/pages/{account_id}", response_model=PageOut)
def disconnect_facebook_page(account_id: UUID, context: TenantContextDep, _csrf: CsrfOk) -> PageOut:
    """Stop the Page: no more inbound routing or sends, Page token removed. Reconnect with a
    new Facebook login. History stays; hard delete removes it."""
    _limit(context, "disconnect")
    account, connection = _page(context, account_id, lock=True)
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


@router.delete(PREFIX + "/pages/{account_id}/hard", status_code=status.HTTP_204_NO_CONTENT)
def hard_delete_facebook_page(
    account_id: UUID, context: TenantContextDep, _csrf: CsrfOk
) -> Response:
    """Delete the connection and everything hanging off it: Page account, token, grant,
    channel events, conversations and their messages, contact identities (FK cascades).
    CRM contacts themselves stay."""
    _limit(context, "hard_delete")
    account, connection = _page(context, account_id, lock=True)
    _audit(context, "hard_deleted", account, connection_id=str(connection.id))
    context.db.delete(connection)
    context.db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
