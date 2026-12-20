"""Encrypted storage of store credentials (Shopify token, custom-store signing key).

Same pattern as ``app/channels/secrets.py``: AGENT_STORE_ENCRYPTION_KEYS holds one or more
comma-separated Fernet keys; the first encrypts, all of them decrypt (rotation). A credential is
never logged, returned by the API, put in the audit or sent to the model.
"""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app.core.config import Settings
from app.core.errors import ApiError


class StoreKeysMissing(Exception):
    """AGENT_STORE_ENCRYPTION_KEYS is not set or does not hold a valid Fernet key."""


def _fernet(settings: Settings) -> MultiFernet:
    value = settings.agent_store_encryption_keys
    raw = value.get_secret_value() if value is not None else ""
    try:
        keys = [Fernet(part.strip().encode("ascii")) for part in raw.split(",") if part.strip()]
    except (ValueError, UnicodeEncodeError) as exc:
        raise StoreKeysMissing("AGENT_STORE_ENCRYPTION_KEYS must contain Fernet keys.") from exc
    if not keys:
        raise StoreKeysMissing("AGENT_STORE_ENCRYPTION_KEYS is not configured.")
    return MultiFernet(keys)


def keys_configured(settings: Settings) -> bool:
    try:
        _fernet(settings)
    except StoreKeysMissing:
        return False
    return True


def encrypt_credential(credential: str, settings: Settings) -> str:
    """Encrypt for storage. Without keys this is a 409 STORE_KEYS_MISSING for the API."""
    if not credential:
        raise ApiError(422, "VALIDATION_ERROR", "A credential is required.")
    try:
        fernet = _fernet(settings)
    except StoreKeysMissing:
        raise ApiError(
            409,
            "STORE_KEYS_MISSING",
            "Store connections are not available: encryption keys are not configured.",
        ) from None
    return fernet.encrypt(credential.encode("utf-8")).decode("ascii")


def decrypt_credential(ciphertext: str, settings: Settings) -> str:
    """Raises StoreKeysMissing when keys are absent or cannot decrypt the stored token."""
    fernet = _fernet(settings)
    try:
        return fernet.decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except (InvalidToken, UnicodeDecodeError, UnicodeEncodeError) as exc:
        raise StoreKeysMissing("Stored store credential cannot be decrypted.") from exc
