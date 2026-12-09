"""Meta `signed_request` verification (ported from Many `services/meta_compliance.py`).

Format: `base64url(HMAC-SHA256(payload_b64, app_secret)) + "." + payload_b64`. The payload must
declare `"algorithm": "HMAC-SHA256"` and carry a numeric app-scoped `user_id`. Any secret in
META_APP_SECRETS may sign (rotation); comparison is constant-time.
"""

import base64
import hashlib
import hmac
import json
import re
from collections.abc import Sequence
from typing import Any

MAX_SIGNED_REQUEST = 16_384
_B64URL = re.compile(r"[A-Za-z0-9_-]+")
PROVIDER_ID = re.compile(r"[0-9]{1,255}")


class InvalidSignedRequest(ValueError):
    """The callback is not a well-formed request signed by this app."""


def app_secrets(value: object | None) -> tuple[str, ...]:
    """Split META_APP_SECRETS (SecretStr or str, comma-separated) into usable secrets."""
    if value is None:
        return ()
    get_secret_value = getattr(value, "get_secret_value", None)
    raw = get_secret_value() if callable(get_secret_value) else str(value)
    if not isinstance(raw, str):
        return ()
    return tuple(part.strip() for part in raw.split(",") if part.strip())


def _decode(value: str) -> bytes:
    if not _B64URL.fullmatch(value):
        raise InvalidSignedRequest()
    try:
        decoded = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    except ValueError:
        raise InvalidSignedRequest() from None
    # Canonical encoding only: one payload has exactly one accepted spelling.
    if base64.urlsafe_b64encode(decoded).decode("ascii").rstrip("=") != value:
        raise InvalidSignedRequest()
    return decoded


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, item in pairs:
        if key in result:
            raise InvalidSignedRequest()
        result[key] = item
    return result


def verify_signed_request(value: object, secrets: Sequence[str]) -> str:
    """Return the authenticated app-scoped user id, never a Page/WABA/IG id guess."""
    try:
        if (
            not isinstance(value, str)
            or not 1 <= len(value) <= MAX_SIGNED_REQUEST
            or not secrets
            or value.count(".") != 1
        ):
            raise InvalidSignedRequest()
        signature_b64, encoded = value.split(".")
        signature = _decode(signature_b64)
        if len(signature) != 32:
            raise InvalidSignedRequest()
        matched = False
        for secret in secrets:
            expected = hmac.new(
                secret.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256
            ).digest()
            # Check every secret (no early exit) so timing does not reveal which one matched.
            matched = hmac.compare_digest(signature, expected) or matched
        if not matched:
            raise InvalidSignedRequest()
        payload = json.loads(_decode(encoded).decode("utf-8"), object_pairs_hook=_unique_object)
        if not isinstance(payload, dict) or payload.get("algorithm") != "HMAC-SHA256":
            raise InvalidSignedRequest()
        subject = payload.get("user_id")
        if not isinstance(subject, str) or not PROVIDER_ID.fullmatch(subject):
            raise InvalidSignedRequest()
        if "issued_at" in payload:
            issued_at = payload["issued_at"]
            if type(issued_at) is not int or issued_at < 0:
                raise InvalidSignedRequest()
        return subject
    except InvalidSignedRequest:
        raise
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise InvalidSignedRequest() from None
