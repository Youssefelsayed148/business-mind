"""Signed, short-lived confirmation tokens for assistant proposals (W6).

The assistant never changes anything. When it suggests turning an automation on or off, the
server builds a proposal from data IT read (never from model text) and signs it. Only a
confirm call from the same signed-in person, for the same organization, inside the lifetime,
can apply it. No table: the token carries everything and is verified, not looked up.
Applying is idempotent (it sets a state), so a replay inside the lifetime changes nothing new.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any
from uuid import UUID

from app.core.errors import ApiError

LIFETIME_SECONDS = 600
ACTIONS = ("turn_on", "turn_off")
PLATFORMS = ("instagram", "facebook", "whatsapp")


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(key: bytes, payload: bytes) -> bytes:
    return hmac.new(key, b"assistant-proposal.v1." + payload, hashlib.sha256).digest()


def issue(
    key: str,
    *,
    tenant_id: UUID,
    user_id: UUID,
    action: str,
    platform: str,
    automation_id: UUID,
    name: str,
    now: float | None = None,
) -> str:
    payload = json.dumps(
        {
            "t": str(tenant_id),
            "u": str(user_id),
            "a": action,
            "p": platform,
            "i": str(automation_id),
            "n": name[:120],
            "e": int((now if now is not None else time.time()) + LIFETIME_SECONDS),
        },
        separators=(",", ":"),
        sort_keys=True,
    ).encode()
    return f"{_b64(payload)}.{_b64(_sign(key.encode(), payload))}"


def _bad() -> ApiError:
    return ApiError(422, "PROPOSAL_INVALID", "This suggestion is no longer valid. Ask again.")


def verify(
    key: str, token: str, *, tenant_id: UUID, user_id: UUID, now: float | None = None
) -> dict[str, Any]:
    """The proposal's fields, or one generic error (never says which check failed)."""
    try:
        body, signature = token.split(".", 1)
        payload = _unb64(body)
        expected = _sign(key.encode(), payload)
        if not hmac.compare_digest(expected, _unb64(signature)):
            raise _bad()
        data = json.loads(payload)
        if data["t"] != str(tenant_id) or data["u"] != str(user_id):
            raise _bad()
        if int(data["e"]) < (now if now is not None else time.time()):
            raise _bad()
        if data["a"] not in ACTIONS or data["p"] not in PLATFORMS:
            raise _bad()
        UUID(data["i"])
    except ApiError:
        raise
    except Exception as exc:  # malformed base64/json/fields
        raise _bad() from exc
    return dict(data)
