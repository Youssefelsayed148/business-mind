"""Connection health: staleness and transitions for channel connections.

PLAN D10 / docs/17 section 4.3: health is learned from ``channel.status`` events stored on the
connection. With no signal for 15 minutes the effective health is ``unknown`` with reason
``stale``. Every transition writes an audit row.

D8 (switch-off): the signed health pull to Many, the staff "Check now" pull and the periodic
``channel_health_poll`` job are removed; native Meta health comes from ``app.meta`` schedules.
"""

import unicodedata
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy.orm import Session as OrmSession

from app.core.audit import record_audit

if TYPE_CHECKING:
    from app.db.models import ChannelConnection, User

HEALTH_STATUS_MAP: dict[str, str] = {
    "connected": "healthy",
    "token_expiring": "degraded",
    "webhook_unhealthy": "degraded",
    "token_expired": "unhealthy",
    "disconnected": "unhealthy",
}
STALE_AFTER_MINUTES = 15
STALE_AFTER = timedelta(minutes=STALE_AFTER_MINUTES)


def clean_text(value: object, limit: int) -> str | None:
    """Collapse whitespace and strip control characters within ``limit``."""
    if not isinstance(value, str):
        return None
    cleaned = "".join(char for char in value if not unicodedata.category(char).startswith("C"))
    cleaned = " ".join(cleaned.split()).strip()[:limit]
    return cleaned or None


def newest_signal_at(connection: "ChannelConnection") -> datetime | None:
    """The freshest health signal: the newest of last event and last update."""
    if connection.last_event_at is not None and (
        connection.health_updated_at is None
        or connection.last_event_at > connection.health_updated_at
    ):
        return connection.last_event_at
    return connection.health_updated_at


def effective_health(
    connection: "ChannelConnection", *, now: datetime | None = None
) -> tuple[str, str | None]:
    """The health a UI must show: the stored state, or ``unknown/stale``.

    When the newest signal is older than 15 minutes — the channel going
    silent, or this worker being down — the stored state is no
    longer trustworthy and is shown as ``unknown`` with reason ``stale``.
    """
    stored_status = connection.health_status or "unknown"
    stored_reason = connection.health_reason
    newest = newest_signal_at(connection)
    if newest is not None and ((now or datetime.now(UTC)) - newest) > STALE_AFTER:
        return "unknown", "stale"
    return stored_status, stored_reason


def _record_transition(
    db: OrmSession,
    connection: "ChannelConnection",
    *,
    previous: tuple[str, str | None],
    source: str,
    actor: "User | None" = None,
) -> None:
    """One audit row per health transition (D10); ids only, never content."""
    current = (connection.health_status or "unknown", connection.health_reason)
    if previous == current:
        return
    record_audit(
        db,
        action="channel_connection.health_changed",
        tenant_id=connection.tenant_id,
        actor_user_id=actor.id if actor is not None else None,
        target_type="channel_connection",
        target_id=str(connection.id),
        metadata={"channel": connection.channel, "source": source, "from": previous[0]},
    )


def apply_health(
    db: OrmSession,
    connection: "ChannelConnection",
    *,
    status: str,
    detail: str | None,
    occurred_at: datetime,
    source: str,
    actor: "User | None" = None,
) -> bool:
    """Store one health signal if it is newer than the stored one.

    Older signals are ignored (identical to the pushed-event rule). Every
    transition writes an audit row (D10). Returns True when it changed.
    """
    previous = (connection.health_status or "unknown", connection.health_reason)
    if connection.health_updated_at is not None and occurred_at < connection.health_updated_at:
        return False
    connection.health_status = HEALTH_STATUS_MAP[status]
    connection.health_reason = status
    connection.health_detail = detail
    connection.health_updated_at = occurred_at
    connection.updated_at = datetime.now(UTC)
    _record_transition(db, connection, previous=previous, source=source, actor=actor)
    return True


def degrade_health(
    db: OrmSession,
    connection: "ChannelConnection",
    *,
    reason: str,
    source: str = "pull",
    actor: "User | None" = None,
) -> None:
    """Record a health-pull failure as degraded health (own audit row)."""
    now = datetime.now(UTC)
    previous = (connection.health_status or "unknown", connection.health_reason)
    connection.health_status = "degraded"
    connection.health_reason = reason
    connection.health_detail = None
    connection.health_updated_at = now
    connection.updated_at = now
    _record_transition(db, connection, previous=previous, source=source, actor=actor)
