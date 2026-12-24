"""WhatsApp Cloud API message sends (Many ``whatsapp_client.py``).

``POST /{phone_number_id}/messages`` with a Bearer token, Many's payload shapes for plain text
and approved templates. ``send_options_message`` (reply buttons and lists) is new here: the v2
agent uses it. Media messages are not built.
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
from app.meta.graph.whatsapp_ids import mask_wa_id

logger = logging.getLogger(__name__)

# Cloud API limits for interactive messages.
MAX_BUTTONS = 3
BUTTON_TITLE = 20
MAX_LIST_ROWS = 10
LIST_TITLE = 24
LIST_DESCRIPTION = 72


def _first_message_id(body: Mapping[str, Any]) -> object:
    messages = body.get("messages")
    if isinstance(messages, list) and messages and isinstance(messages[0], Mapping):
        return messages[0].get("id")
    return None


class WhatsappCloudClient:
    def __init__(self, transport: GraphTransport, config: GraphConfig) -> None:
        self._transport = transport
        self._config = config

    def _send(
        self,
        *,
        operation: str,
        access_token: str,
        phone_number_id: str,
        recipient: str,
        payload: dict[str, Any],
        timeout_message: str,
    ) -> GraphSendResult:
        log_extra = {"recipient_wa_id": mask_wa_id(recipient)}
        try:
            response = self._transport.request(
                "POST", f"/{phone_number_id}/messages", json=payload, token=access_token
            )
        except GraphTransportError as exc:
            return send_result_from_transport_error(
                exc,
                timeout_message=timeout_message,
                logger=logger,
                operation=operation,
                log_extra=log_extra,
            )
        return send_result_from_response(
            response,
            access_token=access_token,
            fallback_message="WhatsApp Cloud API error",
            logger=logger,
            operation=operation,
            log_extra=log_extra,
            message_id=_first_message_id,
        )

    def send_text_message(
        self,
        access_token: str,
        phone_number_id: str,
        recipient_wa_id: str,
        text: str,
    ) -> GraphSendResult:
        """Plain text inside an open 24-hour conversation window."""
        if self._config.mock_sends:
            mock_id = f"mock_wa_{recipient_wa_id}"
            return GraphSendResult(
                success=True,
                provider_message_id=mock_id,
                raw_response={"recipient_wa_id": recipient_wa_id, "message_id": mock_id},
            )
        payload = {
            "messaging_product": "whatsapp",
            "to": recipient_wa_id,
            "type": "text",
            "text": {"body": text},
        }
        return self._send(
            operation="send_text_message",
            access_token=access_token,
            phone_number_id=phone_number_id,
            recipient=recipient_wa_id,
            payload=payload,
            timeout_message="Request timed out",
        )

    def send_options_message(
        self,
        access_token: str,
        phone_number_id: str,
        recipient_wa_id: str,
        text: str,
        options: Sequence[tuple[str, str]],
    ) -> GraphSendResult:
        """Text with choices (id, label) inside an open 24-hour window: up to 3 short ones as
        reply buttons, otherwise a list of up to 10. The full label of a list row that does
        not fit its title goes into the description."""
        if self._config.mock_sends:
            mock_id = f"mock_wa_{recipient_wa_id}"
            return GraphSendResult(
                success=True,
                provider_message_id=mock_id,
                raw_response={"recipient_wa_id": recipient_wa_id, "message_id": mock_id},
            )
        interactive: dict[str, Any] = {"body": {"text": text}}
        if len(options) <= MAX_BUTTONS and all(len(label) <= BUTTON_TITLE for _, label in options):
            interactive["type"] = "button"
            interactive["action"] = {
                "buttons": [
                    {"type": "reply", "reply": {"id": option_id, "title": label}}
                    for option_id, label in options
                ]
            }
        else:
            rows = []
            for option_id, label in options[:MAX_LIST_ROWS]:
                row = {"id": option_id, "title": shorten(label, LIST_TITLE)}
                if len(label) > LIST_TITLE:
                    row["description"] = shorten(label, LIST_DESCRIPTION)
                rows.append(row)
            arabic = any("\u0600" <= char <= "\u06ff" for char in text)
            choose = "اختر" if arabic else "Choose"
            interactive["type"] = "list"
            interactive["action"] = {
                "button": choose,
                "sections": [{"title": choose, "rows": rows}],
            }
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": recipient_wa_id,
            "type": "interactive",
            "interactive": interactive,
        }
        return self._send(
            operation="send_options_message",
            access_token=access_token,
            phone_number_id=phone_number_id,
            recipient=recipient_wa_id,
            payload=payload,
            timeout_message="Request timed out",
        )

    def send_template_message(
        self,
        access_token: str,
        phone_number_id: str,
        to: str,
        template_name: str,
        language: str,
        components: Sequence[Mapping[str, Any]],
    ) -> GraphSendResult:
        """An approved template. A timeout is not retryable: Meta may have delivered it."""
        if self._config.mock_sends:
            mock_id = "mock_wa_template_message"
            return GraphSendResult(
                success=True,
                provider_message_id=mock_id,
                raw_response={"messages": [{"id": mock_id}]},
            )
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "template",
            "template": {
                "name": template_name,
                "language": {"code": language},
                "components": [dict(component) for component in components],
            },
        }
        return self._send(
            operation="send_template_message",
            access_token=access_token,
            phone_number_id=phone_number_id,
            recipient=to,
            payload=payload,
            timeout_message="Request timed out; delivery outcome unknown",
        )
