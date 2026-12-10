"""Native delivery seams shared by the Meta channel lanes (WhatsApp, Facebook, Instagram).

Inbound: `store_contract_event` stores a Meta delivery, already translated into the SaaS
channel contract shape (`message.received` / `message.status`), on its native connection and
enqueues the `channel_inbound` job, exactly as a Many-delivered event is stored by
`app/channels/events.py`. From there the existing inbox, contacts and bot pipeline run unchanged.

Outbound: `app/channels/outbound.py` hands a native connection's send to
`get_sender(connection.channel)`. Each lane registers one sender with `register_sender`.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.db.models import ChannelConnection, ChannelEvent, Conversation, Message

# --- outbound -------------------------------------------------------------------------------


@dataclass(frozen=True)
class OutboundRequest:
    """One stored reply part to deliver natively (already split to the channel limit)."""

    connection: ChannelConnection
    conversation: Conversation
    message: Message
    # The verified external contact id (conversation_recipient), never guessed.
    recipient: str
    text: str


@dataclass(frozen=True)
class SendOutcome:
    """`sent`: Meta accepted it (provider id). `failed`: permanent, `error_code` says why.
    `retry`: a definite rate limit or similar; the caller retries within the job budget."""

    status: Literal["sent", "failed", "retry"]
    provider_message_id: str | None = None
    error_code: str | None = None
    retry_after: float | None = None


Sender = Callable[[OrmSession, Settings, OutboundRequest], SendOutcome]

_SENDERS: dict[str, Sender] = {}


def register_sender(channel: str, fn: Sender) -> Sender:
    """Register the native sender for a `channel_connections.channel` value."""
    if channel in _SENDERS and _SENDERS[channel] is not fn:
        raise ValueError(f"A native sender for {channel!r} is already registered.")
    _SENDERS[channel] = fn
    return fn


def get_sender(channel: str) -> Sender | None:
    from app.meta.registry import load_meta_engine

    load_meta_engine()
    return _SENDERS.get(channel)


# --- inbound --------------------------------------------------------------------------------


def store_contract_event(
    db: OrmSession,
    settings: Settings,
    connection: ChannelConnection,
    payload: dict[str, Any],
) -> bool:
    """Validate, dedupe on (connection, event_id), store and enqueue one contract event.

    Returns False for a duplicate. The caller commits. Raises ValueError when the payload
    does not satisfy the contract (a lane bug, never customer input alone).
    """
    from app.channels.events import _remove_jsonb_nul, _validate_payload
    from app.jobs.queue import enqueue_job

    if connection.mode != "native":
        raise ValueError("Only native connections take events from the Meta engine.")
    clean = _remove_jsonb_nul(_validate_payload(payload, connection.id, connection.channel))
    existing = db.scalar(
        select(ChannelEvent.id).where(
            ChannelEvent.tenant_id == connection.tenant_id,
            ChannelEvent.connection_id == connection.id,
            ChannelEvent.event_id == clean["event_id"],
        )
    )
    if existing is not None:
        return False
    try:
        with db.begin_nested():
            event = ChannelEvent(
                tenant_id=connection.tenant_id,
                connection_id=connection.id,
                event_id=clean["event_id"],
                event_type=clean["event_type"],
                payload=clean,
                status="received",
            )
            db.add(event)
            db.flush()
            enqueue_job(
                db,
                tenant_id=connection.tenant_id,
                bot_id=connection.bot_id,
                job_type="channel_inbound",
                payload={"channel_event_id": str(event.id)},
                created_by=None,
                settings=settings,
            )
    except IntegrityError:
        return False
    connection.last_event_at = datetime.now(UTC)
    return True
