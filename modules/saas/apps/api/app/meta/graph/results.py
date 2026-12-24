"""Outcome of a message send (Many ``MetaMessageResult`` + ``WhatsappMessageResult``).

Sends never raise for Meta or transport failures: workers decide on retries from
``retryable`` and the numeric Meta codes. Logs carry the operation, HTTP status and Meta
codes only: never tokens, message text, phone numbers or Meta's free-text error message.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from app.meta.graph.errors import (
    GraphTimeoutError,
    GraphTransportError,
    classify_meta_error,
    error_object,
    optional_int,
    redact,
)
from app.meta.graph.transport import GraphResponse


@dataclass(frozen=True)
class GraphSendResult:
    success: bool
    provider_message_id: str | None = None
    raw_response: dict[str, Any] = field(default_factory=dict, repr=False)
    error_code: str | None = None
    error_message: str | None = None
    retryable: bool = False
    meta_error_code: int | None = None
    meta_error_subcode: int | None = None


def send_result_from_transport_error(
    exc: GraphTransportError,
    *,
    timeout_message: str,
    logger: logging.Logger,
    operation: str,
    log_extra: Mapping[str, object] | None = None,
) -> GraphSendResult:
    """A send that never got an answer. Not retryable, as in Many: it may have been sent."""
    logger.warning(
        "Meta send transport error",
        extra={"operation": operation, "error_type": type(exc).__name__, **(log_extra or {})},
    )
    message = timeout_message if isinstance(exc, GraphTimeoutError) else exc.message
    return GraphSendResult(success=False, error_code=exc.error_code, error_message=message)


def send_result_from_response(
    response: GraphResponse,
    *,
    access_token: str,
    fallback_message: str,
    logger: logging.Logger,
    operation: str,
    log_extra: Mapping[str, object] | None = None,
    message_id: Callable[[Mapping[str, Any]], object],
) -> GraphSendResult:
    """Map a Graph answer to a send result with Many's classification."""
    status = response.status_code
    if not response.is_json:
        return GraphSendResult(
            success=False,
            error_code="invalid_json",
            error_message=f"Invalid JSON response (HTTP {status})",
            raw_response={"status_code": status},
        )
    data = response.body
    if not isinstance(data, Mapping):
        return GraphSendResult(
            success=False,
            error_code="invalid_response",
            error_message=f"Unexpected response shape (HTTP {status})",
            raw_response={"status_code": status},
        )
    body = dict(data)
    if response.is_error:
        classification = classify_meta_error(status, body)
        error = error_object(body)
        meta_code = optional_int(error.get("code"))
        meta_subcode = optional_int(error.get("error_subcode"))
        raw_message = error.get("message")
        error_message = (
            redact(raw_message, [access_token])
            if isinstance(raw_message, str)
            else fallback_message
        )
        logger.error(
            "Meta send API error",
            extra={
                "operation": operation,
                "status_code": status,
                "meta_error_code": meta_code,
                "meta_error_subcode": meta_subcode,
                "error_category": classification.category,
                **(log_extra or {}),
            },
        )
        return GraphSendResult(
            success=False,
            error_code=classification.category,
            error_message=error_message,
            raw_response=body,
            retryable=classification.retryable,
            meta_error_code=meta_code,
            meta_error_subcode=meta_subcode,
        )
    provider_id = message_id(body)
    return GraphSendResult(
        success=True,
        provider_message_id=provider_id if isinstance(provider_id, str) else None,
        raw_response=body,
    )


def shorten(label: str, limit: int) -> str:
    """A button title within Meta's length limit; the full label is found by the button id."""
    return label if len(label) <= limit else label[: limit - 1].rstrip() + "…"
