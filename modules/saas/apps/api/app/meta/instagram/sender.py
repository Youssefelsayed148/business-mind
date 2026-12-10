"""Native Instagram sends: bot answers and agent replies (D5b).

Logic carried from Many `saas_outbound._deliver` / `_send` for platform "instagram" and
`MetaMessagingClient.send_direct_message` (read only): channel state, the 24-hour standard
messaging window (last customer message in this conversation) and the recipient (the
conversation's IGSID, never guessed) are checked before anything is sent. A send that may have
reached Meta (timeout, network error) is never retried; only a definite rate limit is, within
the `channel_send` job budget, as the Messenger and WhatsApp senders do.

Instagram delivery/read webhooks are not parsed (the receiver drops them, as Many did), so a
successful send reports `sent` through a contract `message.status` event.
"""

import logging
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.db.models import ChannelConnection, MetaChannelAccount
from app.meta.delivery import OutboundRequest, SendOutcome, register_sender, store_contract_event
from app.meta.facebook.errors import (
    CHANNEL_DISCONNECTED,
    MESSAGE_TOO_LONG,
    UNKNOWN,
    WINDOW_CLOSED,
    is_rate_limited,
    map_meta_error,
)
from app.meta.facebook.sender import mark_auth_expired, window_open
from app.meta.graph import GraphSendResult
from app.meta.graph.errors import AUTH_EXPIRED_CODES
from app.meta.instagram.messaging import account_token, messaging_client
from app.meta.instagram.processors import normalize_igsid

logger = logging.getLogger(__name__)

# Meta's Instagram text limit is 1000 bytes (UTF-8); the reply splitter keeps parts shorter.
TEXT_BYTE_LIMIT = 1000
RATE_LIMIT_RETRY_SECONDS = 30.0
NO_ANSWER = frozenset({"network_error", "timeout", "http_error", "invalid_json"})


def account_for_connection(
    db: OrmSession, connection: ChannelConnection
) -> MetaChannelAccount | None:
    return db.scalar(
        select(MetaChannelAccount).where(
            MetaChannelAccount.tenant_id == connection.tenant_id,
            MetaChannelAccount.connection_id == connection.id,
            MetaChannelAccount.platform == "instagram",
        )
    )


def send_text(
    db: OrmSession, settings: Settings, account: MetaChannelAccount, igsid: str, text: str
) -> GraphSendResult | None:
    """One direct message with the account token. None: no usable token."""
    token = account_token(db, settings, account)
    if token is None:
        return None
    with messaging_client(settings, account) as client:
        return client.send_direct_message(token, account.external_id, igsid, text)


def _report_sent(
    db: OrmSession, settings: Settings, request: OutboundRequest, provider_id: str
) -> None:
    store_contract_event(
        db,
        settings,
        request.connection,
        {
            "version": 1,
            "event_id": f"instagram-sent:{request.message.id}",
            "event_type": "message.status",
            "connection_id": str(request.connection.id),
            "occurred_at": datetime.now(UTC).isoformat(),
            "message_id": str(request.message.id),
            "external_message_id": provider_id,
            "status": "sent",
        },
    )


def send_reply(db: OrmSession, settings: Settings, request: OutboundRequest) -> SendOutcome:
    """The registered native sender for `channel_connections.channel == 'instagram'`."""
    connection = request.connection
    account = account_for_connection(db, connection)
    if account is None or account.status != "connected" or connection.status != "active":
        return SendOutcome("failed", error_code=CHANNEL_DISCONNECTED)
    igsid = normalize_igsid(request.recipient)
    if igsid is None:
        return SendOutcome("failed", error_code="recipient_unreachable")
    if len(request.text.encode("utf-8")) > TEXT_BYTE_LIMIT:
        return SendOutcome("failed", error_code=MESSAGE_TOO_LONG)
    if not window_open(db, request):
        return SendOutcome("failed", error_code=WINDOW_CLOSED)
    try:
        result = send_text(db, settings, account, igsid, request.text)
    except ValueError:
        # Invalid Graph configuration (version, timeout): not fixable by retrying.
        return SendOutcome("failed", error_code=UNKNOWN)
    if result is None:
        return SendOutcome("failed", error_code=CHANNEL_DISCONNECTED)
    if result.success:
        if not result.provider_message_id:
            return SendOutcome("failed", error_code=UNKNOWN)
        _report_sent(db, settings, request, result.provider_message_id)
        return SendOutcome("sent", provider_message_id=result.provider_message_id)
    if result.meta_error_code is None and result.error_code in NO_ANSWER:
        # No usable answer: it may have reached Meta, so it is not retried (Many's rule).
        return SendOutcome("failed", error_code=UNKNOWN)
    if is_rate_limited(result.meta_error_code, result.meta_error_subcode):
        return SendOutcome("retry", error_code="rate_limited", retry_after=RATE_LIMIT_RETRY_SECONDS)
    if result.meta_error_code in AUTH_EXPIRED_CODES:
        mark_auth_expired(account, connection)
        logger.warning(
            "Instagram token rejected; account needs reconnecting",
            extra={"account_id": str(account.id)},
        )
    return SendOutcome(
        "failed", error_code=map_meta_error(result.meta_error_code, result.meta_error_subcode)
    )


def register() -> None:
    register_sender("instagram", send_reply)
