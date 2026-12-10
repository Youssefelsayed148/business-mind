"""Shared shapes and helpers for the Meta webhook parsers (ported from Many, logic only)."""

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.meta.events import Platform

JsonDict = dict[str, Any]


@dataclass(frozen=True)
class ParsedChange:
    """One deduplicated unit of a delivery (a message, status, comment, postback, ...).

    `event_key` is the raw Many-format key (for example `whatsapp_message:<wamid>`); it is
    hashed before it is stored, so identifiers and text never land in the dedupe column.
    """

    platform: Platform
    kind: str
    external_account_id: str
    event_key: str
    occurred_at: datetime | None = None
    payload: JsonDict = field(default_factory=dict)


def as_dict(value: object) -> JsonDict | None:
    return value if isinstance(value, dict) else None


def as_list(value: object) -> list[Any]:
    return value if isinstance(value, list) else []


def str_or_none(value: object) -> str | None:
    return None if value is None else str(value)


def short_digest(*parts: str | None, length: int = 32) -> str:
    raw = "|".join(part or "" for part in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:length]


def canonical_digest(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def parse_time(value: object) -> datetime | None:
    """Meta timestamps: unix seconds (str/int), unix milliseconds (Messenger) or ISO 8601."""
    if value is None or isinstance(value, bool):
        return None
    try:
        if isinstance(value, int | float) or (isinstance(value, str) and value.isdigit()):
            number = float(value)
            if number > 10**11:  # milliseconds
                number /= 1000
            return datetime.fromtimestamp(number, UTC)
        if isinstance(value, str):
            text = value.strip()
            if len(text) > 5 and text[-5] in "+-" and text[-4:].isdigit():
                text = f"{text[:-2]}:{text[-2:]}"  # +0000 -> +00:00
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    except (ValueError, OverflowError, OSError):
        return None
    return None
