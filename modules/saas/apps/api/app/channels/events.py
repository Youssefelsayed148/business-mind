"""The SaaS channel contract: payload validation shared by native Meta delivery.

``app.meta.delivery.store_contract_event`` validates every translated Meta event with
``_validate_payload`` and strips NUL characters with ``_remove_jsonb_nul`` before storing it.

D8 (switch-off): the signed ``POST /api/channels/manyosiris/events`` route that took events
from Many (HMAC check, rate limit, storage) is removed together with Many itself.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID


def _parse_time(value: Any) -> datetime:
    if not isinstance(value, str):
        raise ValueError("timestamp")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timestamp")
    return parsed.astimezone(UTC)


ORIGIN_FIELD_LIMITS = {
    "campaign_name": 120,
    "opening_message_text": 2000,
    "campaign_ref": 128,
}


def _validate_payload(
    payload: object, connection_id: UUID, connection_channel: str
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("object")
    if payload.get("version") != 1:
        raise ValueError("version")
    event_id = payload.get("event_id")
    event_type = payload.get("event_type")
    if not isinstance(event_id, str) or not 1 <= len(event_id) <= 128:
        raise ValueError("event_id")
    if not isinstance(event_type, str) or not 1 <= len(event_type) <= 100:
        raise ValueError("event_type")
    if payload.get("connection_id") != str(connection_id):
        raise ValueError("connection_id")
    _parse_time(payload.get("occurred_at"))
    if event_type == "message.received":
        contact = payload.get("contact", {})
        if not isinstance(contact, dict):
            raise ValueError("contact")
        required = (
            "channel",
            "external_contact_id",
            "external_conversation_id",
            "external_message_id",
        )
        if any(not isinstance(payload.get(key), str) or not payload[key] for key in required):
            raise ValueError("message identifiers")
        if payload["channel"] not in {"whatsapp", "messenger", "instagram"}:
            raise ValueError("channel")
        # Tenant, bot and channel all come from the connection (contract v1.1 A1).
        if payload["channel"] != connection_channel:
            raise ValueError("channel mismatch")
        if payload.get("type") not in {"text", "unsupported"}:
            raise ValueError("message type")
        text = payload.get("text", "")
        if not isinstance(text, str) or len(text) > 4000:
            raise ValueError("message text")
        if payload.get("type") == "text" and not text:
            raise ValueError("message text")
        for key, maximum in (("name", 200), ("phone", 100), ("handle", 200)):
            value = contact.get(key)
            if value is not None and not isinstance(value, str):
                raise ValueError("contact field")
            if isinstance(value, str) and len(value) > maximum:
                raise ValueError("contact field")
        _parse_time(payload.get("received_at"))
        origin = payload.get("origin")
        if origin is not None:
            if not isinstance(origin, dict):
                raise ValueError("origin")
            if not isinstance(origin.get("type", "campaign"), str):
                raise ValueError("origin")
            for key, maximum in ORIGIN_FIELD_LIMITS.items():
                value = origin.get(key)
                if value is not None and (not isinstance(value, str) or len(value) > maximum):
                    raise ValueError("origin")
    elif event_type == "contact.erasure":
        external_id = payload.get("external_contact_id")
        if (
            not event_id.strip()
            or "\x00" in event_id
            or not isinstance(external_id, str)
            or not external_id.strip()
            or "\x00" in external_id
        ):
            raise ValueError("external_contact_id")
        # Unknown fields remain forward-compatible, but aren't retained as an
        # accidental second copy of customer content in this erasure request.
        payload = {
            key: payload[key]
            for key in (
                "version",
                "event_id",
                "event_type",
                "connection_id",
                "occurred_at",
                "external_contact_id",
            )
        }
    elif event_type == "message.status":
        if not isinstance(payload.get("status"), str) or payload["status"] not in {
            "sent",
            "delivered",
            "read",
            "failed",
        }:
            raise ValueError("status")
        if not isinstance(payload.get("message_id") or payload.get("external_message_id"), str):
            raise ValueError("message identifier")
        if payload.get("error_code") is not None and not isinstance(payload["error_code"], str):
            raise ValueError("error_code")
        if payload.get("error_detail") is not None and (
            not isinstance(payload["error_detail"], str) or len(payload["error_detail"]) > 200
        ):
            raise ValueError("error_detail")
    elif event_type == "channel.status":
        if payload.get("status") not in {
            "connected",
            "token_expiring",
            "webhook_unhealthy",
            "token_expired",
            "disconnected",
        }:
            raise ValueError("status")
        if payload.get("detail") is not None and (
            not isinstance(payload["detail"], str) or len(payload["detail"]) > 200
        ):
            raise ValueError("detail")
    return payload


def _remove_jsonb_nul(value: Any) -> Any:
    """PostgreSQL JSONB cannot represent U+0000 in strings."""
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, list):
        return [_remove_jsonb_nul(item) for item in value]
    if isinstance(value, dict):
        return {key: _remove_jsonb_nul(item) for key, item in value.items()}
    return value
