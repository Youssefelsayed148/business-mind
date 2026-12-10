"""WhatsApp Meta error code -> channel delivery `error_code` (Many `saas_error_mapping.py`).

Mapped by numeric code only, never by Meta's (localised) message text. The rows carry Many's
verification notes: all WhatsApp rows were "unverified" (third-party documentation only) when
Many wrote them; confirm against Meta's error-code page before relying on them.
"""

WINDOW_CLOSED = "window_closed"
TEMPLATE_REQUIRED = "template_required"
RECIPIENT_UNREACHABLE = "recipient_unreachable"
RATE_LIMITED = "rate_limited"
CHANNEL_DISCONNECTED = "channel_disconnected"
MESSAGE_TOO_LONG = "message_too_long"
UNKNOWN = "unknown"

_WHATSAPP: dict[int, str] = {
    131047: WINDOW_CLOSED,  # unverified: 24 h re-engagement window
    131026: RECIPIENT_UNREACHABLE,  # unverified: message undeliverable
    130429: RATE_LIMITED,  # unverified: Cloud API throughput limit
    131056: RATE_LIMITED,  # unverified and disputed: pair rate limit
    131058: TEMPLATE_REQUIRED,  # unverified: no source found
    190: CHANNEL_DISCONNECTED,  # unverified: invalid/expired access token
}
_WHATSAPP.update({code: TEMPLATE_REQUIRED for code in range(132000, 132016)})


def _as_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def map_meta_error(code: object) -> str:
    parsed = _as_int(code)
    return _WHATSAPP.get(parsed, UNKNOWN) if parsed is not None else UNKNOWN


def is_rate_limited(code: object, http_status: int | None = None) -> bool:
    return http_status == 429 or map_meta_error(code) == RATE_LIMITED


def status_error_detail(code: object) -> str:
    """Short, personal-data-free detail for a failed status (max 200)."""
    parsed = _as_int(code)
    return (f"meta code {parsed}" if parsed is not None else "meta error")[:200]
