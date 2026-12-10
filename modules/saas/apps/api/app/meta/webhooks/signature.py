"""`X-Hub-Signature-256` verification (ported from Many `verify_meta_signature`).

Meta signs a delivery with the secret of the app the subscription belongs to (the Facebook app
for Page/WhatsApp, the Instagram app for Instagram Login), so every configured secret in
`META_APP_SECRETS` (comma list) is tried. Secrets are never logged.
"""

import hashlib
import hmac

from pydantic import SecretStr


def app_secrets(value: SecretStr | None) -> tuple[str, ...]:
    if value is None:
        return ()
    parts = (part.strip() for part in value.get_secret_value().split(","))
    return tuple(dict.fromkeys(part for part in parts if part))


def verify_meta_signature(raw_body: bytes, signature_header: str | None, app_secret: str) -> bool:
    if not signature_header or not app_secret:
        return False
    scheme, sep, received = signature_header.partition("=")
    if not sep or scheme != "sha256" or not received or "=" in received:
        return False
    computed = hmac.new(app_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(received.encode("utf-8"), computed.encode("utf-8"))


def verify_any(raw_body: bytes, signature_header: str | None, secrets: tuple[str, ...]) -> bool:
    # Evaluate every secret (no short-circuit) so timing does not reveal which one matched.
    results = [verify_meta_signature(raw_body, signature_header, secret) for secret in secrets]
    return any(results)
