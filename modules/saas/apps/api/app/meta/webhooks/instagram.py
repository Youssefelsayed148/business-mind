"""Instagram webhook parsing (`object == "instagram"`).

Logic carried from Many's `integrations/meta/webhooks.py` and the Instagram keys in
`workers/tasks.py` and `processed_event_service.build_event_key`. Those Many files are read
only; this module is new code and does not touch the frozen Instagram receive/dispatch/send
path. Nothing processes Instagram events natively until D5 registers processors.

Difference from Many: Many keys a postback by the follow-prompt message it answers (a database
lookup); a parser cannot do that, so the key here is the sender plus the tap's mid/timestamp.
"""

from app.meta.webhooks.common import ParsedChange, as_dict, as_list, parse_time, short_digest
from app.meta.webhooks.messaging import dedup_suffix, iter_messaging


def comment_event_key(
    comment_id: str | None,
    entry_id: str | None = None,
    media_id: str | None = None,
    commenter_id: str | None = None,
    comment_text: str | None = None,
) -> str:
    if comment_id:
        return f"ig_comment:{comment_id}"
    # Many passes field=None here; the empty slot keeps the digest byte-identical.
    return "ig_fallback:" + short_digest(entry_id, None, media_id, commenter_id, comment_text)


def _media_id(value: dict[str, object]) -> str | None:
    media_id = value.get("media_id")
    if media_id:
        return str(media_id)
    media = as_dict(value.get("media"))
    if media is not None and media.get("id"):
        return str(media["id"])
    return None


def _comments(payload: object) -> list[ParsedChange]:
    body = as_dict(payload)
    if body is None:
        return []
    out: list[ParsedChange] = []
    for entry in as_list(body.get("entry")):
        if not isinstance(entry, dict):
            continue
        ig_user_id = str(entry.get("id", ""))
        for change in as_list(entry.get("changes")):
            if not isinstance(change, dict):
                continue
            value = as_dict(change.get("value"))
            if value is None:
                continue
            if change.get("field", "") != "comments" and value.get("item", "") != "comment":
                continue
            media_id = _media_id(value)
            comment_id = str(value.get("id") or value.get("comment_id", ""))
            if not media_id or not comment_id:
                continue
            author = as_dict(value.get("from")) or {}
            commenter_id = str(author.get("id", "")) or str(value.get("sender_id", ""))
            text = str(value.get("text", "") or value.get("message", ""))
            out.append(
                ParsedChange(
                    platform="instagram",
                    kind="comment",
                    external_account_id=ig_user_id,
                    event_key=comment_event_key(
                        comment_id, ig_user_id, media_id, commenter_id, text
                    ),
                    occurred_at=parse_time(value.get("created_time")),
                    payload={
                        "media_id": media_id,
                        "comment_id": comment_id,
                        "commenter_ig_id": commenter_id,
                        "username": author.get("username") or value.get("sender_name"),
                        "comment_text": text,
                        "created_time": value.get("created_time"),
                        "raw": value,
                    },
                )
            )
    return out


def parse_instagram(payload: object) -> list[ParsedChange]:
    out = _comments(payload)
    for item in iter_messaging(payload):
        suffix = dedup_suffix(item)
        if item.kind == "postback":
            key = f"ig_postback:{item.sender_id}:{suffix}"
            kind = "postback"
        elif item.kind == "message":
            key = f"ig_message:{item.sender_id}:{suffix or item.text[:50]}"
            kind = "message"
        else:
            key = f"ig_message:{item.sender_id}:{suffix}"
            kind = "message"
        out.append(
            ParsedChange(
                platform="instagram",
                kind=kind,
                external_account_id=item.entry_id,
                event_key=key,
                occurred_at=parse_time(item.timestamp),
                payload={
                    "sender_ig_id": item.sender_id,
                    "text": item.text,
                    "message_type": "unsupported" if item.kind == "unsupported" else "text",
                    "postback_payload": item.postback_payload,
                    "mid": item.mid,
                    "timestamp": item.timestamp,
                    "raw": item.raw,
                },
            )
        )
    return out
