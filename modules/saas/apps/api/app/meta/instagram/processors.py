"""Inbound Instagram DM processor for native accounts (D5b).

Logic carried from Many `workers/tasks.py` (the Instagram message loop of
`process_webhook_event`, `_delegate_instagram_message`, `_process_delegated_instagram_unsupported`)
and `integrations/meta/unsupported_messages.py` (read only; the frozen Instagram files are not
touched). Many's own AI turn, its per-account cold-DM gate and campaign-level AI switch are NOT
ported: a customer DM becomes a contract `message.received` event on the account's native
connection and goes through the shared `channel_inbound` pipeline, so the Business Mind bot
answers (D0 decision 4), exactly like a Many-delegated Instagram DM. The connection's
`ai_enabled` switch decides whether the bot answers.

Identity: Instagram addresses a person by an Instagram-scoped id (IGSID). It is both the contact
and the thread id, so every DM of one person to one account lands in one conversation and the
reply goes back to that IGSID. A comment author is addressed by the same id (Many keys the lead
on it), so a commenter who later writes lands on the comment lead (`automations/instagram.py`).

Payload accepted from the webhook receiver (`app/meta/webhooks/instagram.py`, kind `message`):
`sender_ig_id`, `text`, `message_type` ("text" or "unsupported": voice, image, sticker, share,
`is_unsupported`), `mid`, `timestamp`. Echoes, reads and reactions never reach here.
Postbacks (kind `postback`) are the follow-gate taps, handled in `automations/instagram.py`.
The DM webhook carries no profile. As in Many (the cold-DM lead), the sender's @username is
looked up once, through the account's Graph client (`GET /{igsid}?fields=username`), when this
IGSID has no identity on the connection yet; it goes to the contract as `contact.handle`, which
becomes the new contact's display name. A failed lookup only means no name: the message is
always stored. A lead from a comment already has the commenter's username (no lookup).
"""

import hashlib
import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.db.models import ChannelConnection, ContactIdentity, MetaChannelAccount
from app.meta.delivery import store_contract_event
from app.meta.events import MetaEvent, register_processor
from app.meta.facebook.processors import event_time
from app.meta.instagram.messaging import lookup_username

logger = logging.getLogger(__name__)

MAX_IGSID_LENGTH = 64


def normalize_igsid(value: object) -> str | None:
    text = str(value or "").strip()
    if not text or len(text) > MAX_IGSID_LENGTH or not text.isdigit():
        return None
    return text


def message_event_id(igsid: str, mid: str | None, timestamp: object, text: str) -> str:
    if mid:
        value = f"instagram:{mid}"
        if len(value) <= 128:
            return value
        return f"instagram:sha256:{hashlib.sha256(mid.encode('utf-8')).hexdigest()}"
    raw = "|".join((igsid, str(timestamp or ""), text[:50]))
    return f"instagram-fallback:{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:32]}"


def native_connection(db: OrmSession, account: MetaChannelAccount) -> ChannelConnection | None:
    return db.scalar(
        select(ChannelConnection).where(
            ChannelConnection.tenant_id == account.tenant_id,
            ChannelConnection.id == account.connection_id,
            ChannelConnection.mode == "native",
        )
    )


def known_sender(db: OrmSession, connection: ChannelConnection, igsid: str) -> bool:
    return (
        db.scalar(
            select(ContactIdentity.id).where(
                ContactIdentity.tenant_id == connection.tenant_id,
                ContactIdentity.connection_id == connection.id,
                ContactIdentity.external_id == igsid,
            )
        )
        is not None
    )


def process_message(
    db: OrmSession, settings: Settings, account: MetaChannelAccount, event: MetaEvent
) -> None:
    """The registered `instagram/message` processor. Never commits (the router's job does)."""
    payload = event.payload
    igsid = normalize_igsid(payload.get("sender_ig_id"))
    if igsid is None or igsid == account.external_id:
        logger.warning("Native Instagram message skipped: invalid sender id")
        return
    if account.status != "connected":
        # Disconnected / needs_reauth accounts take no messages (Many: "not connected").
        return
    connection = native_connection(db, account)
    if connection is None:
        return
    raw_text = payload.get("text")
    text = raw_text.strip() if isinstance(raw_text, str) else ""
    message_type = (
        "text" if text and payload.get("message_type") != "unsupported" else "unsupported"
    )
    mid = payload.get("mid") if isinstance(payload.get("mid"), str) else None
    event_id = message_event_id(igsid, mid, payload.get("timestamp"), text)
    received_at = (event.occurred_at or event_time(payload.get("timestamp"))).isoformat()
    contact: dict[str, Any] = {}
    if not known_sender(db, connection, igsid):
        username = lookup_username(db, settings, account, igsid)
        if username:
            contact["handle"] = username
    contract: dict[str, Any] = {
        "version": 1,
        "event_id": event_id,
        "event_type": "message.received",
        "connection_id": str(connection.id),
        "occurred_at": received_at,
        "channel": "instagram",
        "external_contact_id": igsid,
        "external_conversation_id": igsid,
        "external_message_id": mid or event_id,
        "type": message_type,
        "text": text[:4000] if message_type == "text" else "",
        "contact": contact,
        "received_at": received_at,
    }
    store_contract_event(db, settings, connection, contract)


def register() -> None:
    register_processor("instagram", "message", process_message)
