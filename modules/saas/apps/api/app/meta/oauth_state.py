"""Single-use OAuth `state` for Meta connect flows (replaces Many's Redis setex, ADR-028).

Only a SHA-256 hash of the state is stored. A state is bound to the tenant, the user and the
provider that started the flow; consuming it checks all three, expiry and single use under a
row lock.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import delete
from sqlalchemy.orm import Session as OrmSession

from app.auth.security import generate_session_token, hash_token
from app.db.models import OAuthState


class InvalidOAuthState(ValueError):
    """Unknown, used, expired or foreign state (one generic error for the caller)."""


def issue_state(
    db: OrmSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    provider: str,
    ttl_seconds: int,
    context: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> str:
    """Create a state and return the raw value to put in the redirect (caller commits)."""
    now = now or datetime.now(UTC)
    raw = generate_session_token()
    db.add(
        OAuthState(
            state_hash=hash_token(raw),
            tenant_id=tenant_id,
            user_id=user_id,
            provider=provider,
            context=dict(context or {}),
            expires_at=now + timedelta(seconds=ttl_seconds),
            created_at=now,
        )
    )
    db.flush()
    return raw


def consume_state(
    db: OrmSession,
    raw: str,
    *,
    tenant_id: UUID,
    user_id: UUID,
    provider: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Mark the state used and return its context; raise InvalidOAuthState otherwise."""
    now = now or datetime.now(UTC)
    if not raw or len(raw) > 256:
        raise InvalidOAuthState("invalid state")
    row = db.get(OAuthState, hash_token(raw), with_for_update=True)
    if (
        row is None
        or row.used_at is not None
        or row.expires_at <= now
        or row.tenant_id != tenant_id
        or row.user_id != user_id
        or row.provider != provider
    ):
        raise InvalidOAuthState("invalid state")
    row.used_at = now
    db.flush()
    return dict(row.context)


def purge_expired_states(db: OrmSession, now: datetime | None = None) -> int:
    now = now or datetime.now(UTC)
    result = db.execute(delete(OAuthState).where(OAuthState.expires_at < now - timedelta(days=1)))
    return int(result.rowcount or 0)  # type: ignore[attr-defined]
