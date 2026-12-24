"""Inbound WhatsApp processors for native connections (D2a).

Ported from Many `whatsapp_webhook_service.py` (identity, windows, consent, statuses, phone
quality), `saas_inbound.py` (which messages are genuine customer messages and their text) and
`workers/tasks._process_whatsapp_message_events`. Many's own AI turn is NOT ported: a genuine
message becomes a contract `message.received` event on the native connection and goes through
the same `channel_inbound` pipeline as a Many-delivered one, so the Business Mind bot answers.

Payload accepted from the webhook receiver (`MetaEvent.payload`), either shape:
- message: Meta's raw `value.messages[i]` object (has `from`, `id`, `timestamp`, `type`), with
  an optional `profile_name`; or `{"message": <raw>, "profile_name": ...}`.
- status: Meta's raw `value.statuses[i]` object (`id`, `status`, `timestamp`, `errors`), or
  `{"status": <raw>}`.
- account_quality: Meta's `phone_number_quality_update` value (`event`, `current_limit`).
"""

import hashlib
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.db.models import ChannelConnection, MetaChannelAccount
from app.meta.delivery import store_contract_event
from app.meta.events import MetaEvent, register_processor
from app.meta.graph import mask_wa_id, normalize_wa_id
from app.meta.jobs import enqueue_meta_job
from app.meta.whatsapp.consent import apply_keyword_consent, touch_inbound
from app.meta.whatsapp.errors import map_meta_error, status_error_detail

logger = logging.getLogger(__name__)

WELCOME_JOB = "meta_whatsapp_opt_in_welcome"
# Message types that are not customer DMs (contract A5).
NOT_FORWARDED_TYPES = frozenset({"reaction", "system"})
# Button payloads owned by a Many/engine flow, not customer text (Many saas_inbound).
ENGINE_OWNED_PAYLOAD_PREFIXES = ("FOLLOW_CHECK:",)
AGENT_OPTION_PREFIX = "agent:"  # app/agent/options.py: a tapped agent button
CONTRACT_STATUSES = frozenset({"sent", "delivered", "read", "failed"})


@dataclass(frozen=True)
class InboundMessage:
    wa_id: str
    message_id: str | None
    timestamp: str | None
    message_type: str
    # Many's parser text: button payload / interactive id first (used for consent keywords).
    keyword_text: str
    # What the customer saw and chose: button text / reply title first (forwarded text).
    customer_text: str
    engine_owned: bool
    profile_name: str | None
    referral: bool


def event_time(value: object) -> datetime:
    try:
        return datetime.fromtimestamp(float(str(value)), tz=UTC)
    except (TypeError, ValueError, OSError, OverflowError):
        return datetime.now(UTC)


def _dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def parse_message(payload: dict[str, Any]) -> InboundMessage | None:
    # The receiver (app/meta/webhooks/whatsapp.py) stores the Meta message object under "raw";
    # older callers and tests pass it under "message" or as the payload itself.
    raw = _dict(payload.get("message")) or _dict(payload.get("raw")) or payload
    wa_id = normalize_wa_id(raw.get("from"))
    if wa_id is None:
        return None
    message_type = raw.get("type") if isinstance(raw.get("type"), str) else ""
    keyword_text = customer_text = ""
    engine_owned = False
    if message_type == "text":
        body = _dict(raw.get("text")).get("body")
        keyword_text = customer_text = body if isinstance(body, str) else ""
    elif message_type == "button":
        button = _dict(raw.get("button"))
        payload_value = str(button.get("payload") or "")
        label = str(button.get("text") or "")
        keyword_text = payload_value or label
        customer_text = label or payload_value
        engine_owned = payload_value.startswith(ENGINE_OWNED_PAYLOAD_PREFIXES)
    elif message_type == "interactive":
        interactive = _dict(raw.get("interactive"))
        kind = interactive.get("type")
        if kind in {"button_reply", "list_reply"}:
            reply = _dict(interactive.get(kind))
            reply_id = str(reply.get("id") or "")
            title = str(reply.get("title") or "")
            keyword_text = reply_id or title
            customer_text = title or reply_id
            engine_owned = reply_id.startswith(ENGINE_OWNED_PAYLOAD_PREFIXES)
            message_type = f"interactive_{kind}"
    profile_name = payload.get("profile_name") or payload.get("sender_profile_name")
    return InboundMessage(
        wa_id=wa_id,
        message_id=str(raw["id"]) if raw.get("id") else None,
        timestamp=str(raw["timestamp"]) if raw.get("timestamp") is not None else None,
        message_type=message_type or "unknown",
        keyword_text=keyword_text,
        customer_text=customer_text,
        engine_owned=engine_owned,
        profile_name=profile_name if isinstance(profile_name, str) and profile_name else None,
        referral=isinstance(raw.get("referral"), dict),
    )


def _event_id(prefix: str, *parts: str) -> str:
    value = ":".join((prefix, *parts))
    if len(value) <= 128:
        return value
    return f"{prefix}:sha256:{hashlib.sha256(value.encode('utf-8')).hexdigest()}"


def _message_event_id(message: InboundMessage) -> str:
    if message.message_id:
        return _event_id("whatsapp", message.message_id)
    raw = "|".join(
        (message.wa_id, message.timestamp or "", message.message_type, message.keyword_text)
    )
    return f"whatsapp-fallback:{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:32]}"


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
    message = parse_message(event.payload)
    if message is None:
        logger.warning("Native WhatsApp message skipped: invalid WA ID")
        return
    connection = _connection(db, account)
    if connection is None:
        return
    when = event_time(message.timestamp)
    consent = touch_inbound(db, connection, message.wa_id, when, referral=message.referral)
    action = apply_keyword_consent(
        consent,
        text=message.keyword_text,
        account_settings=dict(account.settings or {}),
        event_time=when,
        message_id=message.message_id,
    )
    if action in {"opt_in", "opt_out"}:
        # Consent commands are control messages, never bot prompts (Many contract A5).
        welcome = str((account.settings or {}).get("opt_in_welcome_message") or "").strip()
        if action == "opt_in" and welcome:
            db.flush()
            enqueue_meta_job(
                db,
                tenant_id=account.tenant_id,
                job_type=WELCOME_JOB,
                payload={"account_id": str(account.id), "consent_id": str(consent.id)},
                settings=settings,
                max_attempts=1,
            )
        logger.info(
            "Native WhatsApp consent command handled",
            extra={
                "account_id": str(account.id),
                "sender_wa_id": mask_wa_id(message.wa_id),
                "consent_action": action,
            },
        )
        return
    if message.message_type in NOT_FORWARDED_TYPES or message.engine_owned:
        return
    text = message.customer_text.strip()
    received_at = when.isoformat()
    payload: dict[str, Any] = {
        "version": 1,
        "event_id": _message_event_id(message),
        "event_type": "message.received",
        "connection_id": str(connection.id),
        "occurred_at": received_at,
        "channel": "whatsapp",
        # One thread per customer per number: the WA id is both the contact and the thread.
        "external_contact_id": message.wa_id,
        "external_conversation_id": message.wa_id,
        "external_message_id": message.message_id or _message_event_id(message),
        "type": "text" if text else "unsupported",
        "text": text[:4000],
        "contact": {
            "name": message.profile_name[:200] if message.profile_name else None,
            "phone": f"+{message.wa_id}",
        },
        "received_at": received_at,
    }
    if text and message.message_type.startswith("interactive_"):
        if message.keyword_text.startswith(AGENT_OPTION_PREFIX):
            payload["option_id"] = message.keyword_text[:100]
    store_contract_event(db, settings, connection, payload)


def _status_object(payload: dict[str, Any]) -> dict[str, Any]:
    nested = payload.get("status")
    return nested if isinstance(nested, dict) else payload


def process_status(
    db: OrmSession, settings: Settings, account: MetaChannelAccount, event: MetaEvent
) -> None:
    raw = _status_object(event.payload)
    provider_id = raw.get("id") or raw.get("provider_message_id")
    status = raw.get("status")
    if not isinstance(provider_id, str) or not provider_id or status not in CONTRACT_STATUSES:
        # 'deleted' and unknown statuses have no contract meaning.
        return
    connection = _connection(db, account)
    if connection is None:
        return
    payload: dict[str, Any] = {
        "version": 1,
        "event_id": _event_id("whatsapp-status", provider_id, str(status)),
        "event_type": "message.status",
        "connection_id": str(connection.id),
        "occurred_at": event_time(raw.get("timestamp")).isoformat(),
        "external_message_id": provider_id,
        "status": status,
    }
    if status == "failed":
        errors = raw.get("errors")
        first = errors[0] if isinstance(errors, list) and errors else {}
        first = first if isinstance(first, dict) else {}
        payload["error_code"] = map_meta_error(first.get("code"))
        payload["error_detail"] = status_error_detail(first.get("code"))
    store_contract_event(db, settings, connection, payload)


def process_account_quality(
    db: OrmSession, settings: Settings, account: MetaChannelAccount, event: MetaEvent
) -> None:
    """Phone quality update: record the tier; FLAGGED/DOWNGRADE pauses outreach (D2c reads it)."""
    value = event.payload
    name = str(value.get("event") or "").upper()
    current = dict(account.settings or {})
    limit = value.get("current_limit")
    if isinstance(limit, str) and limit:
        current["messaging_limit_tier"] = limit[:64]
    if name in {"FLAGGED", "DOWNGRADE"}:
        if not current.get("outreach_paused"):
            current["outreach_paused_at"] = datetime.now(UTC).isoformat()
        current["outreach_paused"] = True
        current["outreach_paused_reason"] = "phone_number_flagged"
    if current != (account.settings or {}):
        account.settings = current
        account.updated_at = datetime.now(UTC)


def register() -> None:
    register_processor("whatsapp", "message", process_message)
    register_processor("whatsapp", "status", process_status)
    register_processor("whatsapp", "account_quality", process_account_quality)
