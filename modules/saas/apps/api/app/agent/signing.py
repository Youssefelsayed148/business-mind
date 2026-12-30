"""Signed confirmation tokens and short confirm codes for agent actions (design 7.3 layer 4).

A token binds tenant, conversation, contact, action id and expiry. Verifying it does not apply
anything: the ledger row must also still be ``proposed`` and unexpired (single use).
On channels without buttons the customer types ``YES 4821``: the 4-digit code is derived from
the action id with the same key, so it cannot be guessed from the reply text alone.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from uuid import UUID

_DOMAIN = b"agent-action.v1."


class BadToken(Exception):
    pass


@dataclass(frozen=True)
class TokenClaims:
    tenant_id: UUID
    conversation_id: UUID
    action_id: UUID
    expires_at: int


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _mac(key: str, payload: bytes) -> bytes:
    return hmac.new(key.encode(), _DOMAIN + payload, hashlib.sha256).digest()


def issue(
    key: str, *, tenant_id: UUID, conversation_id: UUID, action_id: UUID, expires_at: int
) -> str:
    payload = json.dumps(
        {"t": str(tenant_id), "c": str(conversation_id), "a": str(action_id), "e": expires_at},
        separators=(",", ":"),
        sort_keys=True,
    ).encode()
    return f"{_b64(payload)}.{_b64(_mac(key, payload))}"


def verify(key: str, token: str, *, now: float | None = None) -> TokenClaims:
    try:
        body, sig = token.split(".", 1)
        payload = _unb64(body)
        if not hmac.compare_digest(_unb64(sig), _mac(key, payload)):
            raise BadToken("signature")
        data = json.loads(payload)
        claims = TokenClaims(UUID(data["t"]), UUID(data["c"]), UUID(data["a"]), int(data["e"]))
    except BadToken:
        raise
    except Exception as exc:  # malformed in any way: one generic failure
        raise BadToken("malformed") from exc
    if claims.expires_at < (now if now is not None else time.time()):
        raise BadToken("expired")
    return claims


def confirm_code(key: str, action_id: UUID) -> str:
    digest = hmac.new(key.encode(), b"agent-code.v1." + action_id.bytes, hashlib.sha256).digest()
    return f"{int.from_bytes(digest[:4], 'big') % 10000:04d}"
