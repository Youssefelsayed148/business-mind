"""Graph API errors and Many's error classification (ported from Many ``errors.py``).

``classify_meta_error`` keeps Many's categories and order exactly: retryable (HTTP 5xx and
429), permission_error, token_error, policy_error, expired_private_reply, user_unreachable,
invalid_reference, and the retryable ``unclassified`` fallback (non-English messages).

``GraphError`` is the one exception type the OAuth/account calls raise. Message sends do not
raise; they return a ``GraphSendResult`` carrying the same classification.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

# Meta error codes Many treats as rate limits (``services/saas_error_mapping.py``):
# WhatsApp Cloud API throughput / pair limits, then Messenger app/user/page/custom limits.
WHATSAPP_RATE_LIMIT_CODES: frozenset[int] = frozenset({130429, 131056})
MESSENGER_RATE_LIMIT_CODES: frozenset[int] = frozenset({4, 17, 32, 613})
RATE_LIMIT_CODES: frozenset[int] = WHATSAPP_RATE_LIMIT_CODES | MESSENGER_RATE_LIMIT_CODES
# Invalid or expired access token / session (Many's token_error codes).
AUTH_EXPIRED_CODES: frozenset[int] = frozenset({190, 102})
# Permission codes (Many's permission_error codes).
PERMISSION_CODES: frozenset[int] = frozenset({200, 10})
# Private-reply window expired / comment too old (Many's expired_private_reply subcodes).
EXPIRED_PRIVATE_REPLY_SUBCODES: frozenset[int] = frozenset({2018278, 2018034})
# WhatsApp codes Many never retries, whatever the classification says (outreach/campaigns).
WHATSAPP_NEVER_RETRY_CODES: frozenset[int] = frozenset({131048, 131049})

REDACTED = "[REDACTED]"
# Real tokens and app secrets are far longer; replacing tiny strings would mangle text.
MIN_REDACT_LENGTH = 8


@dataclass(frozen=True)
class ErrorClassification:
    category: str
    retryable: bool
    description: str


def optional_int(value: object) -> int | None:
    """Meta sends codes as ints or numeric strings; anything else is unknown."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


def error_object(body: object) -> Mapping[str, Any]:
    """The ``error`` object of a Graph body, or an empty mapping."""
    if isinstance(body, Mapping):
        error = body.get("error")
        if isinstance(error, Mapping):
            return error
    return {}


def classify_meta_error(status_code: int, response_json: object) -> ErrorClassification:
    """Classify a Meta API error response into actionable categories (Many's rules)."""
    error = error_object(response_json)
    error_code = optional_int(error.get("code")) or 0
    error_subcode = optional_int(error.get("error_subcode")) or 0
    raw_message = error.get("message")
    error_msg = raw_message.lower() if isinstance(raw_message, str) else ""

    if status_code >= 500:
        return ErrorClassification("retryable", True, f"HTTP {status_code} server error")
    if status_code == 429:
        return ErrorClassification("retryable", True, "Rate limit hit (HTTP 429)")

    # Checked before token errors: "not authorized" would otherwise match the bare "auth".
    permission_keywords = ["permission", "not authorized", "denied", "insufficient permission"]
    if any(kw in error_msg for kw in permission_keywords) or error_code in PERMISSION_CODES:
        return ErrorClassification("permission_error", False, "Missing permission for this action")

    token_keywords = [
        "invalid token",
        "expired token",
        "session has expired",
        "access token",
        "auth",
    ]
    if any(kw in error_msg for kw in token_keywords) or error_code in AUTH_EXPIRED_CODES:
        return ErrorClassification("token_error", False, "Invalid or expired access token")

    policy_keywords = ["policy", "violation", "spam", "abuse"]
    if any(kw in error_msg for kw in policy_keywords):
        return ErrorClassification("policy_error", False, "Meta policy violation")

    expired_keywords = ["expired", "too old", "cannot reply", "private reply"]
    if (
        any(kw in error_msg for kw in expired_keywords)
        or error_subcode in EXPIRED_PRIVATE_REPLY_SUBCODES
    ):
        return ErrorClassification(
            "expired_private_reply", False, "Private reply window expired or comment too old"
        )

    unreachable_keywords = ["cannot message", "unreachable", "not available", "deleted"]
    if any(kw in error_msg for kw in unreachable_keywords):
        return ErrorClassification("user_unreachable", False, "Recipient is unreachable")

    invalid_ref_keywords = ["invalid", "does not exist", "not found", "cannot be found"]
    if any(kw in error_msg for kw in invalid_ref_keywords) and status_code in (400, 404):
        return ErrorClassification("invalid_reference", False, "Invalid comment or media reference")

    # Keyword lists are English-only; a localized message must be retried, not dropped.
    return ErrorClassification(
        "unclassified",
        True,
        f"Unclassified error (HTTP {status_code}, code {error_code}, subcode {error_subcode})",
    )


def redact(text: str, secrets: Iterable[str]) -> str:
    """Replace every secret at least ``MIN_REDACT_LENGTH`` long in ``text``."""
    for secret in secrets:
        if len(secret) >= MIN_REDACT_LENGTH:
            text = text.replace(secret, REDACTED)
    return text


class GraphError(Exception):
    """A Graph call failed: an error body, a bad HTTP status, or an unusable response.

    ``response_body`` is kept for callers that need Meta's details; it is never part of
    ``str()`` or ``repr()`` so it does not reach logs by accident.
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        response_body: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.response_body: dict[str, Any] = dict(response_body or {})
        error = error_object(self.response_body)
        self.meta_code = optional_int(error.get("code"))
        self.meta_subcode = optional_int(error.get("error_subcode"))

    @property
    def classification(self) -> ErrorClassification | None:
        if self.status_code is None:
            return None
        return classify_meta_error(self.status_code, self.response_body)

    @property
    def retryable(self) -> bool:
        classification = self.classification
        return bool(classification and classification.retryable)

    @property
    def is_rate_limited(self) -> bool:
        return self.status_code == 429 or self.meta_code in RATE_LIMIT_CODES

    @property
    def is_auth_expired(self) -> bool:
        return self.meta_code in AUTH_EXPIRED_CODES


class GraphOAuthError(GraphError):
    """OAuth-specific failure (code exchange, token verification, grants)."""


class GraphTransportError(GraphError):
    """No usable HTTP response: the request failed before Meta answered."""

    error_code = "http_error"

    @property
    def retryable(self) -> bool:
        return True


class GraphNetworkError(GraphTransportError):
    error_code = "network_error"


class GraphTimeoutError(GraphTransportError):
    """The request timed out; it may still have reached Meta (outcome unknown)."""

    error_code = "timeout"


class UnsafeGraphPath(ValueError):
    """A Graph path was refused (traversal, query or characters outside the allowlist)."""
