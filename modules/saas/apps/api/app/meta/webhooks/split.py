"""Split one webhook delivery into per-change units by `payload["object"]`.

Mirrors Many's `process_webhook_event` object branch: `whatsapp_business_account`, `page` and
`instagram` reach their parsers; anything else yields nothing (Many: "skipped").
"""

from app.meta.events import Platform
from app.meta.webhooks.common import ParsedChange, as_dict
from app.meta.webhooks.facebook import parse_facebook
from app.meta.webhooks.instagram import parse_instagram
from app.meta.webhooks.whatsapp import parse_whatsapp

OBJECT_PLATFORMS: dict[str, Platform] = {
    "whatsapp_business_account": "whatsapp",
    "page": "facebook",
    "instagram": "instagram",
}


def delivery_object(payload: object) -> str | None:
    body = as_dict(payload)
    value = body.get("object") if body else None
    return value[:64] if isinstance(value, str) and value else None


def split_delivery(payload: object) -> tuple[Platform | None, list[ParsedChange]]:
    platform = OBJECT_PLATFORMS.get(delivery_object(payload) or "")
    if platform == "whatsapp":
        return platform, parse_whatsapp(payload)
    if platform == "facebook":
        return platform, parse_facebook(payload)
    if platform == "instagram":
        return platform, parse_instagram(payload)
    return None, []
