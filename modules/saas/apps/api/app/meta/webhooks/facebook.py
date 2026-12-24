"""Facebook Page webhook parsing (`object == "page"`), ported from Many's
`integrations/meta/facebook_webhooks.py`, `unsupported_messages.py` and the event keys used in
`workers/tasks.py` (`_process_facebook_comment_events`, `_process_facebook_message_events`).

Only new comments (`field == "feed"`, `item == "comment"`, `verb == "add"`) are kept: Facebook
also notifies edits and deletions on the same field.
"""

from app.meta.webhooks.common import ParsedChange, as_dict, as_list, parse_time
from app.meta.webhooks.messaging import dedup_suffix, iter_messaging


def comment_event_key(comment_id: str) -> str:
    return f"fb_comment:{comment_id}"


def _comments(payload: object) -> list[ParsedChange]:
    body = as_dict(payload)
    if body is None:
        return []
    out: list[ParsedChange] = []
    for entry in as_list(body.get("entry")):
        if not isinstance(entry, dict):
            continue
        page_id = str(entry.get("id", ""))
        for change in as_list(entry.get("changes")):
            if not isinstance(change, dict):
                continue
            value = as_dict(change.get("value"))
            if value is None or change.get("field") != "feed" or value.get("item") != "comment":
                continue
            if value.get("verb", "add") != "add":
                continue
            comment_id = str(value.get("comment_id", ""))
            post_id = str(value.get("post_id", ""))
            if not comment_id or not post_id:
                continue
            author = as_dict(value.get("from"))
            out.append(
                ParsedChange(
                    platform="facebook",
                    kind="comment",
                    external_account_id=page_id,
                    event_key=comment_event_key(comment_id),
                    occurred_at=parse_time(value.get("created_time")),
                    payload={
                        "post_id": post_id,
                        "comment_id": comment_id,
                        "commenter_id": str(author.get("id", "")) if author else "",
                        "commenter_name": author.get("name") if author else None,
                        "comment_text": str(value.get("message", "")),
                        "created_time": value.get("created_time"),
                        "raw": value,
                    },
                )
            )
    return out


def parse_facebook(payload: object) -> list[ParsedChange]:
    out = _comments(payload)
    for item in iter_messaging(payload):
        suffix = dedup_suffix(item)
        text = item.text
        if item.kind == "postback" and (item.postback_payload or "").startswith("agent:"):
            # The customer tapped a button of the v2 agent: an ordinary message with its label.
            message = as_dict(item.raw.get("message")) or {}
            text = str(message.get("text") or "")
            key = f"facebook_message:{item.sender_id}:{suffix}"
            kind = "message"
        elif item.kind == "postback":
            key = f"facebook_postback:{item.sender_id}:{suffix}"
            kind = "postback"
        elif item.kind == "message":
            key = f"facebook_message:{item.sender_id}:{suffix or item.text[:50]}"
            kind = "message"
        else:
            key = f"facebook_message:{item.sender_id}:{suffix}"
            kind = "message"
        out.append(
            ParsedChange(
                platform="facebook",
                kind=kind,
                external_account_id=item.entry_id,
                event_key=key,
                occurred_at=parse_time(item.timestamp),
                payload={
                    "sender_id": item.sender_id,
                    "text": text,
                    "message_type": "unsupported" if item.kind == "unsupported" else "text",
                    "postback_payload": item.postback_payload,
                    "mid": item.mid,
                    "timestamp": item.timestamp,
                    "raw": item.raw,
                },
            )
        )
    return out
