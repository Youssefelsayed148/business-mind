"""WhatsApp Cloud API webhook parsing (`object == "whatsapp_business_account"`).

Ported from Many `integrations/meta/whatsapp_webhooks.py` (parsers and event keys) and
`services/whatsapp_webhook_service.py` (`_message_event_key`). Messages Many's text parser
drops are kept as `message_type == "unsupported"` (Many's delegated path), so the native
channel can still store them and flag a human.

Routing: messages and statuses are addressed to `metadata.phone_number_id`. Template status,
phone quality and account updates carry only the WhatsApp Business Account id (`entry.id`);
they are addressed to that id and stay unrouted until the event router can resolve a WABA.
"""

from collections.abc import Iterator

from app.meta.webhooks.common import (
    JsonDict,
    ParsedChange,
    as_dict,
    as_list,
    canonical_digest,
    parse_time,
    short_digest,
    str_or_none,
)

MESSAGE_STATUSES = frozenset({"sent", "delivered", "read", "failed", "deleted"})
RAW_ONLY_FIELDS = {
    "message_template_quality_update": "template_quality",
    "account_update": "account_update",
}
_REFERRAL_FIELDS = (
    "source_url",
    "source_id",
    "source_type",
    "headline",
    "body",
    "media_type",
    "image_url",
    "video_url",
    "thumbnail_url",
)


def _changes(payload: object) -> Iterator[tuple[str | None, str | None, str, JsonDict]]:
    body = as_dict(payload)
    if body is None:
        return
    for entry in as_list(body.get("entry")):
        if not isinstance(entry, dict):
            continue
        entry_id = str_or_none(entry.get("id"))
        entry_time = str_or_none(entry.get("time"))
        for change in as_list(entry.get("changes")):
            if not isinstance(change, dict):
                continue
            value = as_dict(change.get("value"))
            field = change.get("field")
            if value is None or not isinstance(field, str):
                continue
            yield entry_id, entry_time, field, value


def _phone_number_id(value: JsonDict) -> str | None:
    metadata = as_dict(value.get("metadata"))
    if metadata is None or metadata.get("phone_number_id") is None:
        return None
    return str(metadata["phone_number_id"]) or None


def _profile_names(value: JsonDict) -> dict[str, str]:
    result: dict[str, str] = {}
    for contact in as_list(value.get("contacts")):
        if not isinstance(contact, dict) or contact.get("wa_id") is None:
            continue
        profile = as_dict(contact.get("profile"))
        name = profile.get("name") if profile else None
        if isinstance(name, str) and name:
            result[str(contact["wa_id"])] = name
    return result


def message_text(message: JsonDict) -> tuple[str, str] | None:
    """(text, message_type), or None when Many's text parser has no reading for it."""
    message_type = message.get("type")
    if message_type == "text":
        text = as_dict(message.get("text"))
        body = text.get("body") if text else None
        return (body, "text") if isinstance(body, str) and body else None
    if message_type == "button":
        button = as_dict(message.get("button"))
        if button is None:
            return None
        value = button.get("payload") or button.get("text")
        return (str(value), "button") if value else None
    if message_type == "interactive":
        interactive = as_dict(message.get("interactive"))
        if interactive is None:
            return None
        interactive_type = interactive.get("type")
        if interactive_type not in {"button_reply", "list_reply"}:
            return None
        reply = as_dict(interactive.get(interactive_type))
        if reply is None:
            return None
        value = reply.get("id") or reply.get("title")
        return (str(value), f"interactive_{interactive_type}") if value else None
    # The envelope (from, id, timestamp, type) is enough for identity and the 24-hour window.
    if isinstance(message_type, str) and message_type:
        return "", message_type
    return None


def _referral(message: JsonDict) -> dict[str, str] | None:
    referral = as_dict(message.get("referral"))
    if referral is None:
        return None
    confirmed = {
        key: str(referral[key]) for key in _REFERRAL_FIELDS if referral.get(key) is not None
    }
    return confirmed or None


def message_event_key(
    message_id: str | None, wa_id: str, timestamp: str | None, message_type: str, text: str
) -> str:
    if message_id:
        return f"whatsapp_message:{message_id}"
    return "whatsapp_message_fallback:" + short_digest(wa_id, timestamp, message_type, text)


def _messages(value: JsonDict) -> list[ParsedChange]:
    phone_number_id = _phone_number_id(value)
    if not phone_number_id:
        return []
    profiles = _profile_names(value)
    out: list[ParsedChange] = []
    for message in as_list(value.get("messages")):
        if not isinstance(message, dict) or message.get("from") is None:
            continue
        parsed = message_text(message)
        text, message_type = parsed if parsed is not None else ("", "unsupported")
        sender = str(message["from"])
        message_id = str(message["id"]) if message.get("id") else None
        timestamp = str_or_none(message.get("timestamp"))
        out.append(
            ParsedChange(
                platform="whatsapp",
                kind="message",
                external_account_id=phone_number_id,
                event_key=message_event_key(message_id, sender, timestamp, message_type, text),
                occurred_at=parse_time(timestamp),
                payload={
                    "sender_wa_id": sender,
                    "sender_profile_name": profiles.get(sender),
                    "text": text,
                    "message_id": message_id,
                    "timestamp": timestamp,
                    "message_type": message_type,
                    "referral": _referral(message),
                    "raw": message,
                },
            )
        )
    return out


def status_event_key(provider_message_id: str, status: str, timestamp: str | None) -> str:
    return ":".join(("whatsapp_status", provider_message_id, status, timestamp or ""))


def _statuses(value: JsonDict) -> list[ParsedChange]:
    out: list[ParsedChange] = []
    for status in as_list(value.get("statuses")):
        if not isinstance(status, dict):
            continue
        provider_id = status.get("id")
        status_name = status.get("status")
        if not provider_id or status_name not in MESSAGE_STATUSES:
            continue
        timestamp = str_or_none(status.get("timestamp"))
        errors = [item for item in as_list(status.get("errors")) if isinstance(item, dict)]
        out.append(
            ParsedChange(
                platform="whatsapp",
                kind="status",
                external_account_id=_phone_number_id(value) or "",
                event_key=status_event_key(str(provider_id), str(status_name), timestamp),
                occurred_at=parse_time(timestamp),
                payload={
                    "provider_message_id": str(provider_id),
                    "status": str(status_name),
                    "timestamp": timestamp,
                    "recipient_wa_id": str_or_none(status.get("recipient_id")),
                    "conversation": as_dict(status.get("conversation")),
                    "pricing": as_dict(status.get("pricing")),
                    "errors": errors,
                    "raw": status,
                },
            )
        )
    return out


def template_status_event_key(
    template_id: str | None,
    template_name: str | None,
    language: str | None,
    event: str,
    timestamp: str | None,
) -> str:
    entity = template_id or ":".join((template_name or "", language or ""))
    return ":".join(("whatsapp_template_status", entity, event, timestamp or ""))


def phone_quality_event_key(
    display_phone_number: str, event: str, current_limit: str | None, timestamp: str | None
) -> str:
    entity = short_digest(display_phone_number, length=24)
    return ":".join(("whatsapp_phone_quality", entity, event, current_limit or "", timestamp or ""))


def parse_whatsapp(payload: object) -> list[ParsedChange]:
    """Every supported change of a WhatsApp delivery, in payload order."""
    out: list[ParsedChange] = []
    for entry_id, entry_time, field, value in _changes(payload):
        if field == "messages":
            out.extend(_messages(value))
            out.extend(_statuses(value))
        elif field == "message_template_status_update" and value.get("event"):
            template_id = str_or_none(value.get("message_template_id"))
            template_name = str_or_none(value.get("message_template_name"))
            if template_id is None and template_name is None:
                continue
            language = str_or_none(value.get("message_template_language"))
            event = str(value["event"])
            out.append(
                ParsedChange(
                    platform="whatsapp",
                    kind="template_status",
                    external_account_id=entry_id or "",
                    event_key=template_status_event_key(
                        template_id, template_name, language, event, entry_time
                    ),
                    occurred_at=parse_time(entry_time),
                    payload={
                        "whatsapp_business_account_id": entry_id,
                        "event": event,
                        "message_template_id": template_id,
                        "message_template_name": template_name,
                        "message_template_language": language,
                        "reason": str_or_none(value.get("reason")),
                        "timestamp": entry_time,
                        "raw": value,
                    },
                )
            )
        elif field == "phone_number_quality_update":
            display = value.get("display_phone_number")
            event_name = value.get("event")
            if not display or not event_name:
                continue
            current_limit = str_or_none(value.get("current_limit"))
            out.append(
                ParsedChange(
                    platform="whatsapp",
                    kind="phone_quality",
                    external_account_id=entry_id or "",
                    event_key=phone_quality_event_key(
                        str(display), str(event_name), current_limit, entry_time
                    ),
                    occurred_at=parse_time(entry_time),
                    payload={
                        "whatsapp_business_account_id": entry_id,
                        "display_phone_number": str(display),
                        "event": str(event_name),
                        "current_limit": current_limit,
                        "timestamp": entry_time,
                        "raw": value,
                    },
                )
            )
        elif field in RAW_ONLY_FIELDS:
            out.append(
                ParsedChange(
                    platform="whatsapp",
                    kind=RAW_ONLY_FIELDS[field],
                    external_account_id=entry_id or "",
                    event_key=":".join(("whatsapp_raw", field, entry_id or "", entry_time or ""))
                    + ":"
                    + canonical_digest(value),
                    occurred_at=parse_time(entry_time),
                    payload={"field": field, "timestamp": entry_time, "raw": value},
                )
            )
    return out
