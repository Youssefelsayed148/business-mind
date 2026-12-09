"""Signed public opt-in links (Many `routes_whatsapp_outreach.opt_in_link`, re-pointed to
Business Mind).

Token: ``wa1.<account id hex>.<expiry epoch>.<HMAC-SHA256 b64url>``. The MAC covers the tenant,
the account, a per-account salt (`settings.opt_in_link_salt`) and the expiry, so rotating
the salt revokes every older link. The MAC key is derived from the first
META_TOKEN_ENCRYPTION_KEYS entry (no new secret); rotating that key also revokes links.
A token carries no personal data.
"""

import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from app.core.config import Settings

PREFIX = "wa1"
LINK_TTL = timedelta(days=30)  # Many WHATSAPP_OPT_IN_LINK_TTL_SECONDS
_LABEL = b"business-mind/whatsapp-opt-in-link/v1"


class OptInLinkUnavailable(RuntimeError):
    """No key material to sign links with (META_TOKEN_ENCRYPTION_KEYS missing)."""


@dataclass(frozen=True)
class ParsedToken:
    account_id: UUID
    expires_at: int
    signature: str


def _key(settings: Settings) -> bytes:
    secret = settings.meta_token_encryption_keys
    raw = secret.get_secret_value() if secret is not None else ""
    first = next((part.strip() for part in raw.split(",") if part.strip()), "")
    if not first:
        raise OptInLinkUnavailable("META_TOKEN_ENCRYPTION_KEYS is not configured.")
    return hmac.new(first.encode("utf-8"), _LABEL, hashlib.sha256).digest()


def _mac(settings: Settings, tenant_id: UUID, account_id: UUID, salt: str, expires: int) -> str:
    message = f"{PREFIX}|{tenant_id}|{account_id}|{salt}|{expires}".encode()
    digest = hmac.new(_key(settings), message, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def hash_ip(settings: Settings, ip: str) -> str:
    """Keyed hash of a client IP for evidence and rate-limit keys (never the raw IP)."""
    try:
        key = _key(settings)
    except OptInLinkUnavailable:
        key = _LABEL
    return hmac.new(key, f"ip|{ip}".encode(), hashlib.sha256).hexdigest()


def ensure_salt(account_settings: dict[str, Any], *, rotate: bool = False) -> dict[str, Any]:
    """Settings with a salt (a new one when `rotate` or when none exists)."""
    current = account_settings.get("opt_in_link_salt")
    if rotate or not isinstance(current, str) or not current:
        return {**account_settings, "opt_in_link_salt": secrets.token_urlsafe(16)}
    return account_settings


def issue(
    settings: Settings, *, tenant_id: UUID, account_id: UUID, salt: str, now: datetime | None = None
) -> tuple[str, datetime]:
    expires_at = (now or datetime.now(UTC)) + LINK_TTL
    expires = int(expires_at.timestamp())
    mac = _mac(settings, tenant_id, account_id, salt, expires)
    return f"{PREFIX}.{account_id.hex}.{expires}.{mac}", expires_at


def parse(token: str) -> ParsedToken | None:
    if len(token) > 256:
        return None
    parts = token.split(".")
    if len(parts) != 4 or parts[0] != PREFIX:
        return None
    try:
        account_id = UUID(hex=parts[1])
        expires = int(parts[2])
    except ValueError:
        return None
    return ParsedToken(account_id=account_id, expires_at=expires, signature=parts[3])


def verify(
    settings: Settings,
    parsed: ParsedToken,
    *,
    tenant_id: UUID,
    salt: object,
    now: datetime | None = None,
) -> bool:
    if not isinstance(salt, str) or not salt:
        return False
    if parsed.expires_at < int((now or datetime.now(UTC)).timestamp()):
        return False
    expected = _mac(settings, tenant_id, parsed.account_id, salt, parsed.expires_at)
    return hmac.compare_digest(expected, parsed.signature)
