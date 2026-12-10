"""Daily refresh of Instagram Login long-lived tokens (scheduled task, ADR-028).

Logic carried from Many `services/token_service.py` (`get_tokens_expiring_within`,
`refresh_token`) and the frozen `workers/instagram_token_tasks.py` (read, not edited):
tokens expiring within 10 days are refreshed once a day at 03:30 UTC. Per token the outcome
is "refreshed", "too_young" (under 24 hours old, retried on a later run), "expired" (past its
expiry: the account needs a new login) or "failed".

Differences from Many: a failed refresh of a still-valid token keeps the account connected
(the token still works) but marks it: the connection health becomes "degraded" with a reason
and the account settings record the failure time, so the Channels page can warn. A later
success clears that mark. An expired token marks the account "needs_reauth". Unified Login
tokens carry no expiry and are never refreshed here. Tokens are never logged.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.core.audit import record_audit
from app.core.config import Settings
from app.db.models import ChannelConnection, ChannelCredential, MetaChannelAccount
from app.meta.credentials import decrypt_token, store_credential
from app.meta.graph import GraphError
from app.meta.instagram import client as graph_client
from app.meta.instagram.graph import refresh_long_lived_token
from app.meta.scheduling import Schedule, register

logger = logging.getLogger(__name__)

SCHEDULE_NAME = "meta_instagram_token_refresh"
ACCESS_TOKEN = "access_token"
REFRESH_WINDOW = timedelta(days=10)
MIN_TOKEN_AGE = timedelta(hours=24)
DEFAULT_TOKEN_SECONDS = 5_184_000  # 60 days, Many's fallback
BATCH_LIMIT = 500
FAILED_REASON = "instagram_token_refresh_failed"
EXPIRED_REASON = "instagram_token_expired"

Outcome = Literal["refreshed", "too_young", "expired", "failed", "skipped"]


@dataclass(frozen=True)
class _Target:
    credential_id: UUID
    tenant_id: UUID
    connection_id: UUID
    account_id: UUID


def due_credentials(db: OrmSession, now: datetime | None = None) -> list[_Target]:
    """Instagram Login tokens of live accounts whose expiry falls within the window (or has
    passed), soonest first. Tokens without an expiry (Unified Login) are skipped."""
    now = now or datetime.now(UTC)
    rows = db.execute(
        select(
            ChannelCredential.id,
            ChannelCredential.tenant_id,
            ChannelCredential.connection_id,
            MetaChannelAccount.id,
        )
        .join(
            MetaChannelAccount,
            (MetaChannelAccount.tenant_id == ChannelCredential.tenant_id)
            & (MetaChannelAccount.connection_id == ChannelCredential.connection_id),
        )
        .where(
            MetaChannelAccount.platform == "instagram",
            MetaChannelAccount.status == "connected",
            ChannelCredential.kind == ACCESS_TOKEN,
            ChannelCredential.expires_at.is_not(None),
            ChannelCredential.expires_at <= now + REFRESH_WINDOW,
        )
        .order_by(ChannelCredential.expires_at, ChannelCredential.id)
        .limit(BATCH_LIMIT)
    ).all()
    return [_Target(*row) for row in rows]


def _load(
    db: OrmSession, target: _Target
) -> tuple[ChannelCredential, MetaChannelAccount, ChannelConnection] | None:
    credential = db.scalar(
        select(ChannelCredential)
        .where(
            ChannelCredential.tenant_id == target.tenant_id,
            ChannelCredential.id == target.credential_id,
        )
        .with_for_update()
    )
    account = db.scalar(
        select(MetaChannelAccount)
        .where(
            MetaChannelAccount.tenant_id == target.tenant_id,
            MetaChannelAccount.id == target.account_id,
        )
        .with_for_update()
    )
    connection = db.scalar(
        select(ChannelConnection)
        .where(
            ChannelConnection.tenant_id == target.tenant_id,
            ChannelConnection.id == target.connection_id,
        )
        .with_for_update()
    )
    if credential is None or account is None or connection is None:
        return None
    return credential, account, connection


def _audit(db: OrmSession, account: MetaChannelAccount, action: str, **metadata: object) -> None:
    record_audit(
        db,
        action=f"meta_instagram.{action}",
        tenant_id=account.tenant_id,
        actor_user_id=None,
        target_type="meta_channel_account",
        target_id=str(account.id),
        metadata={"ig_user_id": account.external_id, **metadata},
    )


def _mark_failed(db: OrmSession, target: _Target, now: datetime) -> None:
    loaded = _load(db, target)
    if loaded is None:
        db.rollback()
        return
    _credential, account, connection = loaded
    account.settings = {**(account.settings or {}), "token_refresh_failed_at": now.isoformat()}
    account.updated_at = now
    connection.health_status = "degraded"
    connection.health_reason = FAILED_REASON
    connection.health_updated_at = now
    connection.updated_at = now
    _audit(db, account, "token_refresh_failed")
    db.commit()


def refresh_one(
    db: OrmSession, settings: Settings, target: _Target, now: datetime | None = None
) -> Outcome:
    """Refresh one token in place (commits). Holds no row lock during the Graph call."""
    now = now or datetime.now(UTC)
    loaded = _load(db, target)
    if loaded is None:
        db.rollback()
        return "skipped"
    credential, account, connection = loaded
    if account.status != "connected" or (account.settings or {}).get("login") == "unified":
        db.rollback()
        return "skipped"
    if credential.expires_at is not None and credential.expires_at <= now:
        account.status = "needs_reauth"
        account.updated_at = now
        connection.health_status = "unhealthy"
        connection.health_reason = EXPIRED_REASON
        connection.health_updated_at = now
        connection.updated_at = now
        _audit(db, account, "token_expired")
        db.commit()
        return "expired"
    if now - credential.updated_at < MIN_TOKEN_AGE:
        db.rollback()
        return "too_young"
    try:
        token = decrypt_token(credential.ciphertext, settings.meta_token_encryption_keys)
    except ValueError:
        db.rollback()
        _mark_failed(db, target, now)
        return "failed"
    seen_version = credential.key_version
    db.commit()  # release the row locks before calling Meta

    config = graph_client.instagram_login_config(settings)
    try:
        with graph_client.graph_transport(config, "instagram") as transport:
            data = refresh_long_lived_token(transport, config, token)
    except GraphError as exc:
        logger.warning(
            "Instagram token refresh failed",
            extra={"status_code": exc.status_code, "meta_code": exc.meta_code},
        )
        _mark_failed(db, target, now)
        return "failed"

    loaded = _load(db, target)
    if loaded is None or loaded[0].key_version != seen_version:
        # Disconnected, deleted or reconnected meanwhile: keep what is stored now.
        db.rollback()
        return "skipped"
    credential, account, connection = loaded
    expires_in = data.get("expires_in")
    seconds = expires_in if isinstance(expires_in, int) and expires_in > 0 else None
    try:
        store_credential(
            db,
            tenant_id=credential.tenant_id,
            connection_id=credential.connection_id,
            kind=ACCESS_TOKEN,
            token=str(data["access_token"]),
            key_value=settings.meta_token_encryption_keys,
            expires_at=now + timedelta(seconds=seconds or DEFAULT_TOKEN_SECONDS),
            scopes=list(credential.scopes or []),
        )
    except ValueError:
        db.rollback()
        _mark_failed(db, target, now)
        return "failed"
    stored = dict(account.settings or {})
    stored.pop("token_refresh_failed_at", None)
    account.settings = stored
    account.updated_at = now
    if connection.health_reason == FAILED_REASON:
        connection.health_status = "healthy"
        connection.health_reason = None
        connection.health_updated_at = now
        connection.updated_at = now
    _audit(db, account, "token_refreshed")
    db.commit()
    return "refreshed"


def refresh_expiring_tokens(
    db: OrmSession, settings: Settings, now: datetime | None = None
) -> dict[str, int]:
    """One run over every due token; returns counts per outcome (never tokens)."""
    now = now or datetime.now(UTC)
    counts: dict[str, int] = {
        "refreshed": 0,
        "too_young": 0,
        "expired": 0,
        "failed": 0,
        "skipped": 0,
    }
    targets = due_credentials(db, now)
    db.commit()
    for target in targets:
        try:
            outcome = refresh_one(db, settings, target, now)
        except Exception:  # noqa: BLE001 - one broken account must not stop the run
            db.rollback()
            logger.exception("Unexpected error refreshing an Instagram token")
            _mark_failed(db, target, now)
            outcome = "failed"
        counts[outcome] += 1
    return counts


def _run(db: OrmSession, settings: Settings) -> None:
    counts = refresh_expiring_tokens(db, settings)
    logger.info("Instagram token refresh run finished", extra=counts)


# 03:30 UTC daily, the time of Many's Instagram token refresh beat entry.
SCHEDULE = register(Schedule(name=SCHEDULE_NAME, handler=_run, daily_at_minute=210))
