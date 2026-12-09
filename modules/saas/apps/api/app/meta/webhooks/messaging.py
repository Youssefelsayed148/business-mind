"""`entry[].messaging[]` classification shared by Messenger and Instagram messaging.

Ported from Many's `parse_*_postback_events`, `parse_*_message_events` and
`unsupported_messages.iter_unsupported_messaging_items`: the three parsers walk the same shape
and differ only in which items they keep. One walk, the same rules:
- postback: `postback.payload`, or a quick reply with a payload (`message.quick_reply.payload`);
- message: a customer message with text;
- unsupported: a customer message without text but with attachments, a sticker or
  `is_unsupported` (voice, image, ...).
Echoes of our own messages, reads, deliveries and reactions are dropped.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

from app.meta.webhooks.common import JsonDict, as_dict, as_list

MessagingKind = Literal["postback", "message", "unsupported"]


@dataclass(frozen=True)
class MessagingItem:
    kind: MessagingKind
    entry_id: str
    sender_id: str
    mid: str | None
    timestamp: object
    text: str
    postback_payload: str | None
    raw: JsonDict


def iter_messaging(payload: object) -> Iterator[MessagingItem]:
    body = as_dict(payload)
    if body is None:
        return
    for entry in as_list(body.get("entry")):
        if not isinstance(entry, dict):
            continue
        entry_id = str(entry.get("id", ""))
        for item in as_list(entry.get("messaging")):
            if not isinstance(item, dict):
                continue
            sender = as_dict(item.get("sender"))
            sender_id = str(sender.get("id", "")) if sender else ""
            if not sender_id:
                continue
            classified = _classify(item)
            if classified is None:
                continue
            kind, text, postback_payload, mid = classified
            yield MessagingItem(
                kind=kind,
                entry_id=entry_id,
                sender_id=sender_id,
                mid=mid,
                timestamp=item.get("timestamp"),
                text=text,
                postback_payload=postback_payload,
                raw=item,
            )


def _classify(item: JsonDict) -> tuple[MessagingKind, str, str | None, str | None] | None:
    postback = as_dict(item.get("postback"))
    if postback is not None and postback.get("payload"):
        mid = postback.get("mid")
        return "postback", "", str(postback["payload"]), str(mid) if mid else None
    message = as_dict(item.get("message"))
    if message is None or message.get("is_echo"):
        return None
    mid_value = message.get("mid")
    mid = str(mid_value) if mid_value else None
    quick_reply = as_dict(message.get("quick_reply"))
    if quick_reply is not None and quick_reply.get("payload"):
        return "postback", "", str(quick_reply["payload"]), mid
    text = message.get("text")
    if isinstance(text, str) and text:
        return "message", text, None, mid
    attachments = message.get("attachments")
    if (
        (isinstance(attachments, list) and attachments)
        or message.get("sticker_id")
        or message.get("is_unsupported")
    ):
        return "unsupported", "", None, mid
    return None


def dedup_suffix(item: MessagingItem) -> str:
    return item.mid or str(item.timestamp or "")
