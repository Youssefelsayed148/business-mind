"""Client routes: Instagram connect (Unified Login and Instagram Login) and accounts (D5a).

Logic carried from Many `routes_meta.py` (connect start and callback), `oauth.py`,
`oauth_unified.py`, `accounts.py` and the frozen `routes_instagram.py` (accounts, AI settings,
disconnect, hard delete, media picker); those files are read, never edited. Tenant-scoped with
Business Mind roles. Every route answers a plain 404 while META_NATIVE_ENABLED is off (checked
before authentication). Another tenant's ids answer 404. Tokens are never returned or logged.

Connect: `connect/start` issues a single-use state (bound to tenant, user and provider) and the
Meta login URL. Meta sends the browser back to INSTAGRAM_OAUTH_REDIRECT_URI (a web page) with
`code` and `state`; that page posts both to `connect/callback`. The redirect URI used for the
code exchange comes from the stored state, never from the browser.

- Unified Login (Facebook Login for Business config): one system-user token can cover several
  shared Instagram accounts; each becomes its own native `instagram` connection. A live account
  of another organization is reported as a conflict (D0 decision 3); all conflicts = 409.
- Instagram Login (legacy): one account per login, a 60-day token refreshed daily
  (`tokens.py`).
A reconnect (`account_id` on start) only touches that account.
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal, cast
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as OrmSession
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
from app.meta.credentials import CredentialMissing, read_credential, store_credential
from app.meta.graph import GraphConfig, GraphError, GraphTransport
from app.meta.instagram import client as graph_client
from app.meta.instagram import graph as ig_graph
from app.meta.oauth_state import InvalidOAuthState, consume_state, issue_state
from app.quotas.service import (
    channel_limit_error,
    channel_limit_reached,
    lock_tenant,
)

logger = logging.getLogger(__name__)


def require_meta_native(settings: Annotated[Settings, Depends(get_settings)]) -> None:
    if not settings.meta_native_enabled:
        raise StarletteHTTPException(status_code=404, detail="Not Found")


router = APIRouter(tags=["meta-instagram"], dependencies=[Depends(require_meta_native)])
CsrfOk = Annotated[None, Depends(cookies.require_csrf)]
CurrentSettings = Annotated[Settings, Depends(get_settings)]
PREFIX = "/api/v1/tenants/{tenant_id}/meta/instagram"
MUTATIONS_PER_MINUTE = 20
ACCESS_TOKEN = "access_token"
DEFAULT_TOKEN_SECONDS = 5_184_000  # Many's fallback: 60 days
_ACCOUNT_TAKEN = "This Instagram account is already connected to another organization."

LoginMode = Literal["unified", "instagram"]


class ConnectStartOut(BaseModel):
    login: LoginMode
    authorize_url: str
    state: str


class ConnectCallbackIn(BaseModel):
    code: str = Field(min_length=1, max_length=2048)
    state: str = Field(min_length=1, max_length=256)
    # Optional: the bot that answers these accounts; default is the organization's first bot.
    bot_id: UUID | None = None


class AccountOut(BaseModel):
    id: UUID
    connection_id: UUID
    bot_id: UUID
    ig_user_id: str
    username: str
    login: LoginMode
    status: str
    connection_status: str
    health_status: str
    health_reason: str | None
    ai_enabled: bool
    token_expires_at: datetime | None
    created_at: datetime
    updated_at: datetime


class AccountConflictOut(BaseModel):
    ig_user_id: str
    username: str | None


class ConnectResultOut(BaseModel):
    connected: list[AccountOut]
    conflicts: list[AccountConflictOut]


class AccountListOut(BaseModel):
    items: list[AccountOut]


class AISettingsIn(BaseModel):
    """Many's per-account vertical, AI profile, tone, cap, hand-off and cold-DM fields are not
    ported: the Business Mind bot owns those (D0 decision 4). `ai_enabled` switches the bot off
    for this account; messages still reach the inbox for agents."""

    ai_enabled: bool | None = None


class MediaItemOut(BaseModel):
    media_id: str
    caption: str
    label: str
    media_type: str
    media_url: str | None
    permalink: str | None
    thumbnail_url: str | None
    timestamp: str | None


class MediaListOut(BaseModel):
    account_id: UUID
    media: list[MediaItemOut]
    next_cursor: str | None


def _limit(context: TenantContext, action: str) -> None:
    count, _ = rate_limit(
        context.db,
        key=f"meta-instagram:{action}:{context.user.id}",
        limit=MUTATIONS_PER_MINUTE,
        window_seconds=60,
    )
    if count > MUTATIONS_PER_MINUTE:
        context.db.commit()
        raise ApiError(429, "RATE_LIMITED", "Too many account changes. Please wait a moment.")


def _login(account: MetaChannelAccount) -> LoginMode:
    return "unified" if (account.settings or {}).get("login") == "unified" else "instagram"


def _token_expiry(db: OrmSession, account: MetaChannelAccount) -> datetime | None:
    return cast(
        datetime | None,
        db.scalar(
            select(ChannelCredential.expires_at).where(
                ChannelCredential.tenant_id == account.tenant_id,
                ChannelCredential.connection_id == account.connection_id,
                ChannelCredential.kind == ACCESS_TOKEN,
            )
        ),
    )


def _out(db: OrmSession, account: MetaChannelAccount, connection: ChannelConnection) -> AccountOut:
    return AccountOut(
        id=account.id,
        connection_id=connection.id,
        bot_id=connection.bot_id,
        ig_user_id=account.external_id,
        username=account.display_name,
        login=_login(account),
        status=account.status,
        connection_status=connection.status,
        health_status=connection.health_status,
        health_reason=connection.health_reason,
        ai_enabled=connection.ai_enabled,
        token_expires_at=_token_expiry(db, account),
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
            MetaChannelAccount.id == account_id,
            MetaChannelAccount.platform == "instagram",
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
        action=f"meta_instagram.{action}",
        tenant_id=context.tenant_id,
        actor_user_id=context.user.id,
        target_type="meta_channel_account",
        target_id=str(account.id),
        metadata={"ig_user_id": account.external_id, **metadata},
    )


def _available(settings: Settings) -> list[LoginMode]:
    modes: list[LoginMode] = []
    if not settings.instagram_oauth_redirect_uri.strip():
        return modes
    if settings.instagram_unified_config_id.strip() and settings.meta_app_id.strip():
        modes.append("unified")
    if graph_client.instagram_login_config(settings).app_id:
        modes.append("instagram")
    return modes


@router.get(
    PREFIX + "/connect/start",
    response_model=ConnectStartOut,
    dependencies=[requires_entitlement("channels_meta")],
)
def instagram_connect_start(
    context: TenantContextDep,
    settings: CurrentSettings,
    login: LoginMode | None = None,
    account_id: UUID | None = None,
    ig_user_id: str | None = None,
) -> ConnectStartOut:
    """The Meta login URL and a single-use state. `login` picks the flow (default: Unified
    Login when configured); `account_id` starts a reconnect of that account only, and
    `ig_user_id` connects only that one of the accounts the login shares."""
    modes = _available(settings)
    mode = login or (modes[0] if modes else None)
    if mode is None or mode not in modes:
        raise ApiError(503, "INSTAGRAM_LOGIN_NOT_CONFIGURED", "Instagram login is not configured.")
    state_context: dict[str, Any] = {"login": mode}
    if account_id is not None:
        account, _connection = _account(context, account_id)
        state_context["account_id"] = str(account.id)
    elif ig_user_id is not None:
        if not PROVIDER_ID.fullmatch(ig_user_id):
            raise ApiError(422, "VALIDATION_ERROR", "Invalid Instagram account id.")
        # Only narrows what Meta grants: the callback still takes the id from the grant.
        state_context["ig_user_id"] = ig_user_id
    redirect_uri = settings.instagram_oauth_redirect_uri.strip()
    state_context["redirect_uri"] = redirect_uri
    state = issue_state(
        context.db,
        tenant_id=context.tenant_id,
        user_id=context.user.id,
        provider="instagram",
        ttl_seconds=settings.meta_oauth_state_ttl_seconds,
        context=state_context,
    )
    context.db.commit()
    if mode == "unified":
        url = ig_graph.unified_login_url(
            graph_client.graph_config(settings),
            settings.instagram_unified_config_id.strip(),
            state,
            redirect_uri,
        )
    else:
        url = ig_graph.instagram_login_url(
            graph_client.instagram_login_config(settings), state, redirect_uri
        )
    return ConnectStartOut(login=mode, authorize_url=url, state=state)


class _Grant:
    """Provider-verified result of a login: ids come from Meta, never the browser."""

    def __init__(
        self,
        login: LoginMode,
        token: str,
        expires_at: datetime | None,
        subject: str,
        context_ids: dict[str, str],
        scopes: list[str],
        accounts: list[dict[str, str]],
    ) -> None:
        self.login = login
        self.token = token
        self.expires_at = expires_at
        self.subject = subject
        self.context_ids = context_ids
        self.scopes = scopes
        self.accounts = accounts


def _clean_accounts(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    accounts: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in rows:
        ig_user_id = row.get("ig_user_id") or ""
        if not PROVIDER_ID.fullmatch(ig_user_id) or ig_user_id in seen:
            continue
        seen.add(ig_user_id)
        username = (row.get("username") or "").strip()[:120]
        accounts.append({"ig_user_id": ig_user_id, "username": username or ig_user_id})
    return accounts


def _scopes(value: object) -> list[str]:
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, list):
        return [str(item) for item in value if isinstance(item, str)]
    return []


def _unified_grant(settings: Settings, code: str, redirect_uri: str) -> _Grant:
    config = graph_client.graph_config(settings)
    with graph_client.graph_transport(config, "facebook") as transport:
        token = str(
            ig_graph.exchange_unified_code(transport, config, code, redirect_uri)["access_token"]
        )
        business_id = ig_graph.fetch_client_business_id(transport, config, token)
        shared = ig_graph.fetch_assigned_accounts(transport, config, token)
    if not PROVIDER_ID.fullmatch(business_id):
        raise ValueError("no verified business id")
    return _Grant(
        "unified",
        token,
        None,  # no expiry is guaranteed for the system-user token
        business_id,
        {"business_id": business_id},
        [],
        _clean_accounts(shared),
    )


def _instagram_grant(settings: Settings, code: str, redirect_uri: str) -> _Grant:
    config = graph_client.instagram_login_config(settings)
    with graph_client.graph_transport(config, "instagram_api") as transport:
        short = ig_graph.exchange_code_for_short_lived_token(transport, config, code, redirect_uri)
    with graph_client.graph_transport(config, "instagram") as transport:
        long_lived = ig_graph.exchange_for_long_lived_token(
            transport, config, str(short["access_token"])
        )
    token = str(long_lived["access_token"])
    with graph_client.graph_transport(config, "instagram_versioned") as transport:
        metadata = ig_graph.fetch_account_metadata(transport, config, token)
    ig_user_id = metadata["ig_user_id"]
    if not PROVIDER_ID.fullmatch(ig_user_id):
        raise ValueError("no verified Instagram account id")
    # The app-scoped Instagram user behind the grant (the code exchange's user_id).
    subject = str(short.get("user_id") or "")
    if not PROVIDER_ID.fullmatch(subject):
        subject = ig_user_id
    expires_in = long_lived.get("expires_in")
    seconds = expires_in if isinstance(expires_in, int) and expires_in > 0 else None
    return _Grant(
        "instagram",
        token,
        datetime.now(UTC) + timedelta(seconds=seconds or DEFAULT_TOKEN_SECONDS),
        subject,
        {"user_id": ig_user_id},
        _scopes(short.get("permissions")),
        _clean_accounts([{"ig_user_id": ig_user_id, "username": metadata["username"]}]),
    )


def _choose_bot(context: TenantContext, bot_id: UUID | None) -> Bot:
    statement = select(Bot).where(Bot.tenant_id == context.tenant_id, Bot.status != "archived")
    if bot_id is not None:
        statement = statement.where(Bot.id == bot_id)
    bot = context.db.scalar(statement.order_by(Bot.created_at, Bot.id).limit(1))
    if bot is None:
        if bot_id is not None:
            raise ApiError(404, "NOT_FOUND", "Resource not found.")
        raise ApiError(409, "BOT_REQUIRED", "Create a bot before connecting Instagram.")
    return bot


def _live_account(db: Any, ig_user_id: str, *, lock: bool = False) -> MetaChannelAccount | None:
    statement = select(MetaChannelAccount).where(
        MetaChannelAccount.platform == "instagram",
        MetaChannelAccount.external_id == ig_user_id,
        MetaChannelAccount.status != "disconnected",
    )
    if lock:
        statement = statement.with_for_update()
    return cast(MetaChannelAccount | None, db.scalar(statement))


def _log_refusal(message: str, exc: GraphError) -> None:
    logger.warning(message, extra={"status_code": exc.status_code, "meta_code": exc.meta_code})


def _subscribe(settings: Settings, token: str, accounts: list[dict[str, str]]) -> None:
    """Subscribe each Unified Login account to webhooks; a refusal is logged only (as in
    Many: the account stays connected)."""
    config = graph_client.graph_config(settings)
    with graph_client.graph_transport(config, "facebook") as transport:
        for item in accounts:
            try:
                ig_graph.subscribe_account(transport, config, token, item["ig_user_id"])
            except GraphError as exc:
                _log_refusal("Instagram webhook subscription failed", exc)
        _subscribe_pages(transport, config, token, {item["ig_user_id"] for item in accounts})


def _subscribe_pages(
    transport: GraphTransport, config: GraphConfig, token: str, ig_user_ids: set[str]
) -> None:
    """Also subscribe each account's linked Facebook Page, or Meta sends no DMs."""
    try:
        pages = ig_graph.fetch_linked_pages(transport, config, token)
    except GraphError as exc:
        _log_refusal("Instagram linked Page lookup failed", exc)
        return
    pages = [p for p in pages if p["ig_user_id"] in ig_user_ids]
    for page in pages:
        if not PROVIDER_ID.fullmatch(page["page_id"]):
            continue
        try:
            ig_graph.subscribe_linked_page(transport, config, page["token"], page["page_id"])
        except GraphError as exc:
            _log_refusal("Instagram linked Page subscription failed", exc)
    missing = ig_user_ids - {p["ig_user_id"] for p in pages}
    if missing:
        logger.warning("Instagram account has no granted linked Page: DMs will not arrive")


@router.post(
    PREFIX + "/connect/callback",
    response_model=ConnectResultOut,
    dependencies=[requires_entitlement("channels_meta")],
)
def instagram_connect_callback(
    payload: ConnectCallbackIn,
    context: TenantContextDep,
    _csrf: CsrfOk,
    settings: CurrentSettings,
) -> ConnectResultOut:
    """Finish the login: connect (or reconnect) every Instagram account the grant covers."""
    db = context.db
    _limit(context, "connect")
    try:
        state_context = consume_state(
            db,
            payload.state,
            tenant_id=context.tenant_id,
            user_id=context.user.id,
            provider="instagram",
        )
    except InvalidOAuthState:
        db.rollback()
        raise ApiError(400, "INVALID_STATE", "Invalid or expired connect session.") from None
    # The state is spent even if Meta fails below: a replay must not reuse it.
    db.commit()
    login = state_context.get("login")
    redirect_uri = state_context.get("redirect_uri")
    reconnect_id = state_context.get("account_id")
    if login not in ("unified", "instagram") or not isinstance(redirect_uri, str):
        raise ApiError(400, "INVALID_STATE", "Invalid or expired connect session.")
    try:
        if login == "unified":
            grant = _unified_grant(settings, payload.code, redirect_uri)
        else:
            grant = _instagram_grant(settings, payload.code, redirect_uri)
    except ValueError:
        raise ApiError(502, "META_GRANT_INVALID", "Provider grant could not be verified.") from None
    except GraphError as exc:
        logger.warning(
            "Instagram login failed",
            extra={"status_code": exc.status_code, "meta_code": exc.meta_code},
        )
        raise ApiError(502, "META_CONNECT_FAILED", "Instagram connect failed at Meta.") from None
    if not grant.accounts:
        raise ApiError(
            400, "NO_ACCOUNTS_GRANTED", "No Instagram account was granted in this connection."
        )
    choice = state_context.get("ig_user_id")
    if isinstance(choice, str):
        grant.accounts = [item for item in grant.accounts if item["ig_user_id"] == choice]
        if not grant.accounts:
            raise ApiError(
                409, "ACCOUNT_NOT_SHARED", "This login did not share the chosen account."
            )

    tenant = lock_tenant(db, context.tenant_id)
    reconnect: MetaChannelAccount | None = None
    if isinstance(reconnect_id, str):
        reconnect = db.scalar(
            select(MetaChannelAccount).where(
                MetaChannelAccount.tenant_id == context.tenant_id,
                MetaChannelAccount.id == UUID(reconnect_id),
                MetaChannelAccount.platform == "instagram",
            )
        )
        if reconnect is None or reconnect.external_id not in {
            item["ig_user_id"] for item in grant.accounts
        }:
            db.rollback()
            raise ApiError(
                409, "RECONNECT_MISMATCH", "This login does not cover the account to reconnect."
            )
    bot: Bot | None = None
    conflicts: list[AccountConflictOut] = []
    connected: list[tuple[MetaChannelAccount, ChannelConnection]] = []
    now = datetime.now(UTC)
    for item in grant.accounts:
        if reconnect is not None and item["ig_user_id"] != reconnect.external_id:
            continue
        live = _live_account(db, item["ig_user_id"], lock=True)
        # D0 decision 3: one live asset belongs to one organization.
        if live is not None and live.tenant_id != context.tenant_id:
            conflicts.append(
                AccountConflictOut(ig_user_id=item["ig_user_id"], username=item["username"])
            )
            continue
        account = live or db.scalar(
            select(MetaChannelAccount)
            .where(
                MetaChannelAccount.tenant_id == context.tenant_id,
                MetaChannelAccount.platform == "instagram",
                MetaChannelAccount.external_id == item["ig_user_id"],
            )
            .order_by(MetaChannelAccount.updated_at.desc())
            .limit(1)
            .with_for_update()
        )
        if account is None or account.status == "disconnected":
            if channel_limit_reached(db, tenant, "instagram"):
                db.rollback()
                if reconnect is None and len(grant.accounts) > 1:
                    # Nothing may be connected yet: the login itself shared too many.
                    # The list is this login's own grant, so the person can pick one.
                    raise ApiError(
                        429,
                        "TOO_MANY_ACCOUNTS_SHARED",
                        "This login shared more Instagram accounts than the plan allows.",
                        details={"accounts": grant.accounts},
                    )
                raise channel_limit_error()
        if account is None:
            bot = bot or _choose_bot(context, payload.bot_id)
            connection = ChannelConnection(
                id=uuid4(),
                tenant_id=tenant.id,
                bot_id=bot.id,
                channel="instagram",
                display_name=item["username"],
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
                platform="instagram",
                external_id=item["ig_user_id"],
                parent_external_id=None,
                display_name=item["username"],
                status="connected",
                settings={"login": grant.login},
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
            connection.display_name = item["username"]
            connection.health_status = "healthy"
            connection.health_reason = None
            connection.health_updated_at = now
            connection.updated_at = now
            stored = dict(account.settings or {})
            stored.pop("token_refresh_failed_at", None)
            account.settings = {**stored, "login": grant.login}
            account.display_name = item["username"]
            account.status = "connected"
            account.connected_by = context.user.id
            account.updated_at = now
            action = "reconnected"
        try:
            with db.begin_nested():
                db.flush()
        except IntegrityError:
            db.rollback()
            raise ApiError(409, "ASSET_ALREADY_CONNECTED", _ACCOUNT_TAKEN) from None
        try:
            store_credential(
                db,
                tenant_id=tenant.id,
                connection_id=connection.id,
                kind=ACCESS_TOKEN,
                token=grant.token,
                key_value=settings.meta_token_encryption_keys,
                expires_at=grant.expires_at,
                scopes=grant.scopes,
            )
            # The verified grantor (Unified: the client business; Instagram Login: the
            # app-scoped Instagram user). Meta does not say which namespace a compliance
            # callback will use for it, so it is stored as "unresolved", like WhatsApp.
            save_grant(
                db,
                tenant_id=tenant.id,
                connection_id=connection.id,
                platform="instagram",
                subject=grant.subject,
                provider_context={**grant.context_ids, "user_id": item["ig_user_id"]},
                subject_namespace="unresolved",
                settings=settings,
            )
        except ValueError:
            db.rollback()
            raise ApiError(
                503, "META_ENCRYPTION_UNAVAILABLE", "Meta token encryption is unavailable."
            ) from None
        _audit(context, action, account, connection_id=str(connection.id), login=grant.login)
        connected.append((account, connection))
    if not connected:
        db.rollback()
        raise ApiError(409, "ASSET_ALREADY_CONNECTED", _ACCOUNT_TAKEN)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, "ASSET_ALREADY_CONNECTED", _ACCOUNT_TAKEN) from None
    if grant.login == "unified":
        _subscribe(
            settings,
            grant.token,
            [{"ig_user_id": account.external_id} for account, _ in connected],
        )
    for account, connection in connected:
        db.refresh(account)
        db.refresh(connection)
    return ConnectResultOut(
        connected=[_out(db, account, connection) for account, connection in connected],
        conflicts=conflicts,
    )


@router.get(PREFIX + "/accounts", response_model=AccountListOut)
def list_instagram_accounts(context: TenantContextDep) -> AccountListOut:
    rows = context.db.execute(
        select(MetaChannelAccount, ChannelConnection)
        .join(
            ChannelConnection,
            (ChannelConnection.tenant_id == MetaChannelAccount.tenant_id)
            & (ChannelConnection.id == MetaChannelAccount.connection_id),
        )
        .where(
            MetaChannelAccount.tenant_id == context.tenant_id,
            MetaChannelAccount.platform == "instagram",
            location_filter(ChannelConnection.location_id, context.location_ids),
        )
        .order_by(MetaChannelAccount.created_at, MetaChannelAccount.id)
    ).all()
    return AccountListOut(
        items=[_out(context.db, account, connection) for account, connection in rows]
    )


@router.get(PREFIX + "/accounts/{account_id}", response_model=AccountOut)
def get_instagram_account(account_id: UUID, context: TenantContextDep) -> AccountOut:
    return _out(context.db, *_account(context, account_id))


@router.patch(PREFIX + "/accounts/{account_id}/ai-settings", response_model=AccountOut)
def update_instagram_ai_settings(
    account_id: UUID, payload: AISettingsIn, context: TenantContextDep, _csrf: CsrfOk
) -> AccountOut:
    _limit(context, "settings")
    account, connection = _account(context, account_id, lock=True)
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
    return _out(context.db, account, connection)


@router.delete(PREFIX + "/accounts/{account_id}", response_model=AccountOut)
def disconnect_instagram_account(
    account_id: UUID, context: TenantContextDep, _csrf: CsrfOk
) -> AccountOut:
    """Stop the account: no more inbound routing or sends, token removed. Idempotent.
    Reconnect with a new login. History stays; hard delete removes it."""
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
    return _out(context.db, account, connection)


@router.delete(PREFIX + "/accounts/{account_id}/hard", status_code=status.HTTP_204_NO_CONTENT)
def hard_delete_instagram_account(
    account_id: UUID, context: TenantContextDep, _csrf: CsrfOk
) -> Response:
    """Delete the connection and everything hanging off it: account, token, grant, channel
    events, conversations and their messages, contact identities (FK cascades). Only this
    account's data goes; CRM contacts themselves stay."""
    _limit(context, "hard_delete")
    account, connection = _account(context, account_id, lock=True)
    _audit(context, "hard_deleted", account, connection_id=str(connection.id))
    context.db.delete(connection)
    context.db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(PREFIX + "/accounts/{account_id}/media", response_model=MediaListOut)
def list_instagram_media(
    account_id: UUID,
    context: TenantContextDep,
    settings: CurrentSettings,
    limit: Annotated[int, Query(ge=1, le=50)] = 25,
    after: Annotated[str | None, Query(max_length=512, pattern=r"^[A-Za-z0-9_\-=]+$")] = None,
) -> MediaListOut:
    """The account's published posts for the comment-campaign post picker."""
    account, connection = _account(context, account_id)
    if account.status == "disconnected":
        raise ApiError(409, "RECONNECT_REQUIRED", "Reconnect this Instagram account first.")
    try:
        token = read_credential(
            context.db,
            tenant_id=context.tenant_id,
            connection_id=connection.id,
            kind=ACCESS_TOKEN,
            key_value=settings.meta_token_encryption_keys,
        )
    except (CredentialMissing, ValueError):
        raise ApiError(
            409, "RECONNECT_REQUIRED", "Reconnect this Instagram account first."
        ) from None
    unified = _login(account) == "unified"
    ig_user_id = account.external_id
    context.db.commit()  # end the read transaction before the Graph call
    config = (
        graph_client.graph_config(settings)
        if unified
        else graph_client.instagram_login_config(settings)
    )
    try:
        with graph_client.graph_transport(
            config, "facebook" if unified else "instagram_versioned"
        ) as transport:
            result = ig_graph.fetch_media(
                transport,
                config,
                token,
                unified=unified,
                ig_user_id=ig_user_id,
                limit=limit,
                after=after,
            )
    except GraphError as exc:
        logger.warning(
            "Instagram media list failed",
            extra={"status_code": exc.status_code, "meta_code": exc.meta_code},
        )
        raise ApiError(502, "META_MEDIA_FAILED", "Could not load posts from Instagram.") from None
    return MediaListOut(
        account_id=account_id,
        media=[MediaItemOut.model_validate(item) for item in result["media"]],
        next_cursor=result["next_cursor"],
    )
