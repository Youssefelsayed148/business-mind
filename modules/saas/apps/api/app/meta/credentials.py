"""Encrypted Meta tokens per connection (Phase D, D0 decision 2).

MultiFernet over META_TOKEN_ENCRYPTION_KEYS (comma-separated, newest first). Many's single
TOKEN_ENCRYPTION_KEY can be listed here, so tokens copied from Many decrypt unchanged and are
re-encrypted under the newest key by `rotate_credential`. Tokens are never logged or returned
by an API.
"""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.db.base import utcnow
from app.db.models import ChannelCredential

_NAME = "META_TOKEN_ENCRYPTION_KEYS"


class CredentialMissing(LookupError):
    """No usable token is stored for this connection and kind."""


def token_keys(value: object | None) -> tuple[Fernet, ...]:
    if value is None:
        raise ValueError(f"{_NAME} is not configured.")
    get_secret_value = getattr(value, "get_secret_value", None)
    raw = get_secret_value() if callable(get_secret_value) else str(value)
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"{_NAME} is not configured.")
    try:
        keys = tuple(
            Fernet(part.strip().encode("ascii")) for part in raw.split(",") if part.strip()
        )
    except (ValueError, UnicodeEncodeError) as exc:
        raise ValueError(f"{_NAME} must contain Fernet keys.") from exc
    if not keys:
        raise ValueError(f"{_NAME} must contain at least one Fernet key.")
    return keys


def encrypt_token(token: str, key_value: object | None) -> str:
    if not token:
        raise ValueError("A non-empty token is required.")
    return MultiFernet(list(token_keys(key_value))).encrypt(token.encode("utf-8")).decode("ascii")


def decrypt_token(ciphertext: str, key_value: object | None) -> str:
    try:
        plain = MultiFernet(list(token_keys(key_value))).decrypt(ciphertext.encode("ascii"))
        return plain.decode("utf-8")
    except (InvalidToken, UnicodeDecodeError, UnicodeEncodeError) as exc:
        raise ValueError("Stored Meta token cannot be decrypted with the configured keys.") from exc


def store_credential(
    db: OrmSession,
    *,
    tenant_id: UUID,
    connection_id: UUID,
    kind: str,
    token: str,
    key_value: object | None,
    expires_at: datetime | None = None,
    scopes: Sequence[str] = (),
) -> ChannelCredential:
    """Insert or replace the token of one kind for a connection (caller commits)."""
    ciphertext = encrypt_token(token, key_value)
    row = db.execute(
        select(ChannelCredential)
        .where(
            ChannelCredential.tenant_id == tenant_id,
            ChannelCredential.connection_id == connection_id,
            ChannelCredential.kind == kind,
        )
        .with_for_update()
    ).scalar_one_or_none()
    now = utcnow()
    if row is None:
        row = ChannelCredential(
            tenant_id=tenant_id,
            connection_id=connection_id,
            kind=kind,
            ciphertext=ciphertext,
            key_version=1,
            expires_at=expires_at,
            scopes=list(scopes),
            created_at=now,
            updated_at=now,
        )
        db.add(row)
    else:
        row.ciphertext = ciphertext
        row.key_version += 1
        row.expires_at = expires_at
        row.scopes = list(scopes)
        row.updated_at = now
    db.flush()
    return row


def read_credential(
    db: OrmSession,
    *,
    tenant_id: UUID,
    connection_id: UUID,
    kind: str,
    key_value: object | None,
) -> str:
    """Return the plaintext token; tenant-scoped (another tenant's id finds nothing)."""
    row = db.execute(
        select(ChannelCredential).where(
            ChannelCredential.tenant_id == tenant_id,
            ChannelCredential.connection_id == connection_id,
            ChannelCredential.kind == kind,
        )
    ).scalar_one_or_none()
    if row is None:
        raise CredentialMissing(kind)
    return decrypt_token(row.ciphertext, key_value)


def rotate_credential(row: ChannelCredential, key_value: object | None) -> bool:
    """Re-encrypt under the newest key; returns True when the ciphertext changed."""
    keys = token_keys(key_value)
    current = row.ciphertext.encode("ascii")
    try:
        keys[0].decrypt(current)
        return False  # already under the newest key
    except InvalidToken:
        pass
    try:
        rotated = MultiFernet(list(keys)).rotate(current).decode("ascii")
    except InvalidToken as exc:
        raise ValueError("Stored Meta token cannot be decrypted with the configured keys.") from exc
    row.ciphertext = rotated
    row.key_version += 1
    row.updated_at = utcnow()
    return True
