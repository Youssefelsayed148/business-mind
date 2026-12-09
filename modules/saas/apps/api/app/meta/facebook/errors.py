"""Messenger Send API error code -> channel delivery `error_code` (Many `saas_error_mapping.py`).

Messenger and Instagram share Meta's Send API error model. Mapped by numeric code and subcode
only, never by Meta's (localised) message text. Many's verification notes are kept: rows marked
"unverified" came from third-party documentation; confirm against Meta's error-code page.
"""

WINDOW_CLOSED = "window_closed"
RECIPIENT_UNREACHABLE = "recipient_unreachable"
RATE_LIMITED = "rate_limited"
CHANNEL_DISCONNECTED = "channel_disconnected"
MESSAGE_TOO_LONG = "message_too_long"
UNKNOWN = "unknown"

_MESSENGER_CODES: dict[int, str] = {
    4: RATE_LIMITED,  # verified: application request limit reached
    17: RATE_LIMITED,  # unverified: user-level request limit
    32: RATE_LIMITED,  # unverified: page-level request limit
    613: RATE_LIMITED,  # unverified: custom rate limit
    190: CHANNEL_DISCONNECTED,  # unverified: invalid/expired access token
    102: CHANNEL_DISCONNECTED,  # unverified: session/API session error
}
# Subcodes: 10 / 2534022 "sent outside of allowed window" (verified); 2018278 (reported as
# code 10, unverified, subcode-only match on purpose); 100 / 2018001 "No matching user found"
# (verified).
_WINDOW_SUBCODE_ONLY = 2018278


def _as_int(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def map_meta_error(code: object, subcode: object = None) -> str:
    parsed, sub = _as_int(code), _as_int(subcode)
    if (parsed == 10 and sub == 2534022) or sub == _WINDOW_SUBCODE_ONLY:
        return WINDOW_CLOSED
    if parsed == 100 and sub == 2018001:
        return RECIPIENT_UNREACHABLE
    if parsed is None:
        return UNKNOWN
    return _MESSENGER_CODES.get(parsed, UNKNOWN)


def is_rate_limited(code: object, subcode: object = None, http_status: int | None = None) -> bool:
    return http_status == 429 or map_meta_error(code, subcode) == RATE_LIMITED
