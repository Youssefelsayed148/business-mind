"""Inbound Messenger processor for native Facebook Pages (D3a).

Ported from Many `workers/tasks._process_facebook_message_events` and
`_delegate_facebook_message`. Many's own AI turn (`_dispatch_facebook_ai_turn`) is NOT ported:
a customer message becomes a contract `message.received` event on the Page's native
connection and goes through the shared `channel_inbound` pipeline, so the Business Mind bot
answers (D0 decision 4), exactly like a Many-delegated Messenger message.

Identity: Messenger addresses a person by a page-scoped id (PSID). It is both the contact and
the thread id, so every message of one person to one Page lands in one conversation and the
reply goes back to that PSID. The comment author id (app-scoped, from Page feed webhooks) is a
different namespace; linking it to the PSID belongs to the comment-to-DM flow (D4a).

Payload accepted from the webhook receiver (`app/meta/webhooks/facebook.py`, kind `message`):
`sender_id`, `text`, `message_type` ("text" or "unsupported"), `mid`, `timestamp`.
A tapped agent button (quick reply payload `agent:...`) arrives here as a message with its
`postback_payload`. Other postbacks (kind `postback`) have no processor: Many had none either.
"""

import hashlib
import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.db.models import ChannelConnection, MetaChannelAccount
from app.meta.delivery import store_contract_event
from app.meta.events import MetaEvent, register_processor

logger = logging.getLogger(__name__)

MAX_PSID_LENGTH = 64


def event_time(value: object) -> datetime:
    """Messenger timestamps are epoch milliseconds."""
    try:
        number = float(str(value))
    except (TypeError, ValueError):
        return datetime.now(UTC)
    if number > 1e11:
        number /= 1000.0
    try:
        return datetime.fromtimestamp(number, tz=UTC)
    except (OSError, OverflowError, ValueError):
        return datetime.now(UTC)


def normalize_psid(value: object) -> str | None:
    text = str(value or "").strip()
    if not text or len(text) > MAX_PSID_LENGTH or not text.isdigit():
        return None
    return text


def message_event_id(psid: str, mid: str | None, timestamp: object, text: str) -> str:
    if mid:
        value = f"messenger:{mid}"
        if len(value) <= 128:
            return value
        return f"messenger:sha256:{hashlib.sha256(mid.encode('utf-8')).hexdigest()}"
    raw = "|".join((psid, str(timestamp or ""), text[:50]))
    return f"messenger-fallback:{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:32]}"


def _connection(db: OrmSession, account: MetaChannelAccount) -> ChannelConnection | None:
    return db.scalar(
        select(ChannelConnection).where(
            ChannelConnection.tenant_id == account.tenant_id,
            ChannelConnection.id == account.connection_id,
            ChannelConnection.mode == "native",
        )
    )


def process_message(
    db: OrmSession, settings: Settings, account: MetaChannelAccount, event: MetaEvent
) -> None:
    payload = event.payload
    psid = normalize_psid(payload.get("sender_id"))
    if psid is None or psid == account.external_id:
        logger.warning("Native Messenger message skipped: invalid sender id")
        return
    if account.status != "connected":
        # Disconnect / needs_reauth stop the bot (Many: "page is not connected").
        return
    connection = _connection(db, account)
    if connection is None:
        return
    raw_text = payload.get("text")
    text = raw_text.strip() if isinstance(raw_text, str) else ""
    message_type = (
        "text" if text and payload.get("message_type") != "unsupported" else "unsupported"
    )
    mid = payload.get("mid") if isinstance(payload.get("mid"), str) else None
    event_id = message_event_id(psid, mid, payload.get("timestamp"), text)
    received_at = (event.occurred_at or event_time(payload.get("timestamp"))).isoformat()
    contract: dict[str, Any] = {
        "version": 1,
        "event_id": event_id,
        "event_type": "message.received",
        "connection_id": str(connection.id),
        "occurred_at": received_at,
        "channel": "messenger",
        "external_contact_id": psid,
        "external_conversation_id": psid,
        "external_message_id": mid or event_id,
        "type": message_type,
        "text": text[:4000] if message_type == "text" else "",
        # The Messenger webhook carries no profile; names are not fetched (no extra Graph call).
        "contact": {},
        "received_at": received_at,
    }
    tapped = payload.get("postback_payload")
    if message_type == "text" and isinstance(tapped, str) and tapped.startswith("agent:"):
        contract["option_id"] = tapped[:100]
    store_contract_event(db, settings, connection, contract)


def register() -> None:
    register_processor("facebook", "message", process_message)
