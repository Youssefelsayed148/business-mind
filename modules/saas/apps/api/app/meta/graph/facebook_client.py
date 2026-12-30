"""Facebook Page messaging (Many ``facebook_client.py``).

Both sends are ``POST /{page_id}/messages`` with the Page token as the ``access_token``
query parameter (Many's auth style for Pages): a private reply targets
``recipient.comment_id`` (once per comment), a direct message targets ``recipient.id``
(a PSID inside the 24-hour window). The public comment reply is ``POST /{comment_id}/comments``
with the same Page token (Graph "Comments" edge; Many only did this for Instagram).
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Any

from app.meta.graph.config import GraphConfig
from app.meta.graph.errors import GraphTransportError
from app.meta.graph.results import (
    GraphSendResult,
    send_result_from_response,
    send_result_from_transport_error,
    shorten,
)
from app.meta.graph.transport import GraphTransport

logger = logging.getLogger(__name__)

# Send API limits for quick replies.
MAX_QUICK_REPLIES = 13
QUICK_REPLY_TITLE = 20


def _message_id(body: Mapping[str, Any]) -> object:
    return body.get("id") or body.get("message_id")


class FacebookPageClient:
    def __init__(self, transport: GraphTransport, config: GraphConfig) -> None:
        self._transport = transport
        self._config = config

    def _send(
        self, operation: str, access_token: str, page_id: str, payload: dict[str, Any]
    ) -> GraphSendResult:
        return self._post(operation, access_token, f"/{page_id}/messages", payload)

    def _post(
        self, operation: str, access_token: str, path: str, payload: dict[str, Any]
    ) -> GraphSendResult:
        try:
            response = self._transport.request(
                "POST",
                path,
                json=payload,
                token=access_token,
                token_location="query",
            )
        except GraphTransportError as exc:
            return send_result_from_transport_error(
                exc, timeout_message="Request timed out", logger=logger, operation=operation
            )
        return send_result_from_response(
            response,
            access_token=access_token,
            fallback_message="Facebook API error",
            logger=logger,
            operation=operation,
            message_id=_message_id,
        )

    def send_private_reply(
        self, access_token: str, page_id: str, comment_id: str, text: str
    ) -> GraphSendResult:
        """Private reply to a Page comment; Meta allows one per comment."""
        if self._config.mock_sends:
            # A realistic recipient_id: the real Send API returns the commenter's PSID,
            # which the lead flow stores; a literal "mock" would leave that path untested.
            mock_id = f"mock_fb_message_{comment_id}"
            return GraphSendResult(
                success=True,
                provider_message_id=mock_id,
                raw_response={"recipient_id": f"mock_psid_{comment_id}", "message_id": mock_id},
            )
        payload = {"recipient": {"comment_id": comment_id}, "message": {"text": text}}
        return self._send("send_private_reply", access_token, page_id, payload)

    def send_direct_message(
        self,
        access_token: str,
        page_id: str,
        recipient_id: str,
        text: str,
        options: Sequence[tuple[str, str]] = (),
    ) -> GraphSendResult:
        """Text to a PSID in an open conversation; ``options`` (id, label) are quick replies."""
        if self._config.mock_sends:
            mock_id = f"mock_fb_dm_{recipient_id}"
            return GraphSendResult(
                success=True,
                provider_message_id=mock_id,
                raw_response={"recipient_id": recipient_id, "message_id": mock_id},
            )
        message: dict[str, Any] = {"text": text}
        if options:
            message["quick_replies"] = [
                {
                    "content_type": "text",
                    "title": shorten(label, QUICK_REPLY_TITLE),
                    "payload": option_id,
                }
                for option_id, label in options[:MAX_QUICK_REPLIES]
            ]
        payload = {"recipient": {"id": recipient_id}, "message": message}
        return self._send("send_direct_message", access_token, page_id, payload)

    def reply_to_comment(self, access_token: str, comment_id: str, text: str) -> GraphSendResult:
        """Public reply under a Page comment (``POST /{comment_id}/comments``)."""
        if self._config.mock_sends:
            mock_id = f"mock_fb_comment_reply_{comment_id}"
            return GraphSendResult(
                success=True, provider_message_id=mock_id, raw_response={"id": mock_id}
            )
        return self._post(
            "fb_reply_to_comment", access_token, f"/{comment_id}/comments", {"message": text}
        )
