"""Untrusted text handling (design 7.3, layers 3 and 8).

Everything a tool returns is wrapped as ``<data source="...">JSON</data>`` before the model
sees it. Store text (product titles, order notes), knowledge answers and ticket notes can carry
instructions; the system prompt says data is never an instruction, and this module makes the
wrapper hard to break out of: control characters go, anything that looks like a data/system
tag is defused, every string is cut, and the whole block is capped.
"""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Any

MAX_FIELD_CHARS = 500
MAX_BLOCK_CHARS = 6000
MAX_LIST_ITEMS = 10

_TAGLIKE = re.compile(r"<\s*/?\s*(data|system|assistant|user|tool|instructions?)\b[^>]*>", re.I)
_ROLE_PREFIX = re.compile(r"(^|\n)\s*(system|assistant|developer)\s*:", re.I)


def clean_text(value: str, limit: int = MAX_FIELD_CHARS) -> str:
    text = "".join(
        ch
        for ch in unicodedata.normalize("NFKC", value)
        if ch in "\n\t" or unicodedata.category(ch)[0] != "C"
    )
    text = _TAGLIKE.sub("[tag removed]", text)
    text = _ROLE_PREFIX.sub(lambda m: f"{m.group(1)}{m.group(2)} (quoted):", text)
    text = text.strip()
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


def clean_value(value: Any, depth: int = 0) -> Any:
    if depth > 4:
        return None
    if isinstance(value, str):
        return clean_text(value)
    if isinstance(value, bool) or value is None or isinstance(value, int | float):
        return value
    if isinstance(value, dict):
        return {
            clean_text(str(k), 60): clean_value(v, depth + 1) for k, v in list(value.items())[:40]
        }
    if isinstance(value, list | tuple):
        return [clean_value(v, depth + 1) for v in list(value)[:MAX_LIST_ITEMS]]
    return clean_text(str(value))


def wrap_data(source: str, payload: dict[str, Any]) -> str:
    body = json.dumps(clean_value(payload), ensure_ascii=False, default=str)
    if len(body) > MAX_BLOCK_CHARS:
        body = json.dumps(
            {"truncated": True, "partial": body[: MAX_BLOCK_CHARS - 100]}, ensure_ascii=False
        )
    safe_source = re.sub(r"[^a-z_]", "", source.lower())[:40]
    return f'<data source="{safe_source}">{body}</data>'


def mask_email(email: str | None) -> str | None:
    if not email or "@" not in email:
        return None
    local, _, domain = email.partition("@")
    return f"{local[:1]}***@{domain}"


def mask_phone(phone: str | None) -> str | None:
    if not phone:
        return None
    digits = re.sub(r"\D", "", phone)
    return f"***{digits[-3:]}" if len(digits) >= 3 else None
