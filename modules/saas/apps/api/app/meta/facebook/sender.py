"""Native Messenger sends: bot answers and agent replies (D3a).

Ported from Many `saas_outbound._deliver` / `_send` for platform "facebook": channel state,
the 24-hour standard messaging window (last customer message in this conversation) and the
recipient (the conversation's PSID, never guessed) are checked before anything is sent; the
send is `FacebookPageClient.send_direct_message` with the Page token. A send that may have
reached Meta (timeout, network error) is never retried; only a definite rate limit is.

Messenger delivery/read webhooks are not parsed (the receiver drops them, as Many did), so a
successful send reports `sent` through a contract `message.status` event, as Many's
delegated path did with `emit_message_status`.
"""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.agent.options import tappable
from app.core.config import Settings
from app.db.models import ChannelConnection, Message, MetaChannelAccount
from app.meta.credentials import CredentialMissing, read_credential
from app.meta.delivery import OutboundRequest, SendOutcome, register_sender, store_contract_event
from app.meta.facebook import client as graph_client
from app.meta.facebook.errors import (
    CHANNEL_DISCONNECTED,
    MESSAGE_TOO_LONG,
    UNKNOWN,
    WINDOW_CLOSED,
    is_rate_limited,
    map_meta_error,
)
from app.meta.facebook.processors import normalize_psid
from app.meta.graph import FacebookPageClient, GraphSendResult
from app.meta.graph.errors import AUTH_EXPIRED_CODES

logger = logging.getLogger(__name__)

WINDOW = timedelta(hours=24)
# Meta's Messenger text limit (characters); the reply splitter already keeps parts shorter.
TEXT_LIMIT = 2000
RATE_LIMIT_RETRY_SECONDS = 30.0
PAGE_TOKEN = "page_token"


def account_for_connection(
    db: OrmSession, connection: ChannelConnection
) -> MetaChannelAccount | None:
    return db.scalar(
        select(MetaChannelAccount).where(
            MetaChannelAccount.tenant_id == connection.tenant_id,
            MetaChannelAccount.connection_id == connection.id,
            MetaChannelAccount.platform == "facebook",
        )
    )


def last_customer_message_at(db: OrmSession, request: OutboundRequest) -> datetime | None:
    conversation = request.conversation
    return db.scalar(
        select(Message.created_at)
        .where(
            Message.tenant_id == conversation.tenant_id,
            Message.conversation_id == conversation.id,
            Message.sender_type == "visitor",
        )
        .order_by(Message.created_at.desc())
        .limit(1)
    )


def window_open(db: OrmSession, request: OutboundRequest, now: datetime | None = None) -> bool:
    last = last_customer_message_at(db, request)
    return last is not None and last >= (now or datetime.now(UTC)) - WINDOW


def send_text(
    db: OrmSession,
    settings: Settings,
    account: MetaChannelAccount,
    psid: str,
    text: str,
    options: Sequence[tuple[str, str]] = (),
) -> GraphSendResult | None:
    """One Send API text message with the Page token. None: no usable token."""
    try:
        token = read_credential(
            db,
            tenant_id=account.tenant_id,
            connection_id=account.connection_id,
            kind=PAGE_TOKEN,
            key_value=settings.meta_token_encryption_keys,
        )
    except (CredentialMissing, ValueError):
        return None
    config = graph_client.graph_config(settings)
    with graph_client.graph_transport(config) as transport:
        return FacebookPageClient(transport, config).send_direct_message(
            token, account.external_id, psid, text, options
        )


def mark_auth_expired(account: MetaChannelAccount, connection: ChannelConnection) -> None:
    now = datetime.now(UTC)
    account.status = "needs_reauth"
    account.updated_at = now
    connection.health_status = "degraded"
    connection.health_reason = "token_expired"
    connection.health_updated_at = now


def _report_sent(
    db: OrmSession, settings: Settings, request: OutboundRequest, provider_id: str
) -> None:
    store_contract_event(
        db,
        settings,
        request.connection,
        {
            "version": 1,
            "event_id": f"messenger-sent:{request.message.id}",
            "event_type": "message.status",
            "connection_id": str(request.connection.id),
            "occurred_at": datetime.now(UTC).isoformat(),
            "message_id": str(request.message.id),
            "external_message_id": provider_id,
            "status": "sent",
        },
    )


def send_reply(db: OrmSession, settings: Settings, request: OutboundRequest) -> SendOutcome:
    """The registered native sender for `channel_connections.channel == 'messenger'`."""
    connection = request.connection
    account = account_for_connection(db, connection)
    if account is None or account.status != "connected" or connection.status != "active":
        return SendOutcome("failed", error_code=CHANNEL_DISCONNECTED)
    psid = normalize_psid(request.recipient)
    if psid is None:
        return SendOutcome("failed", error_code="recipient_unreachable")
    if len(request.text) > TEXT_LIMIT:
        return SendOutcome("failed", error_code=MESSAGE_TOO_LONG)
    if not window_open(db, request):
        return SendOutcome("failed", error_code=WINDOW_CLOSED)
    try:
        result = send_text(db, settings, account, psid, request.text, tappable(request.message))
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
    if result.meta_error_code is None and result.error_code in {
        "network_error",
        "timeout",
        "http_error",
        "invalid_json",
    }:
        # No usable answer: it may have reached Meta, so it is not retried (Many's rule).
        return SendOutcome("failed", error_code=UNKNOWN)
    if is_rate_limited(result.meta_error_code, result.meta_error_subcode):
        return SendOutcome("retry", error_code="rate_limited", retry_after=RATE_LIMIT_RETRY_SECONDS)
    if result.meta_error_code in AUTH_EXPIRED_CODES:
        mark_auth_expired(account, connection)
        logger.warning(
            "Facebook Page token rejected; Page needs reconnecting",
            extra={"account_id": str(account.id)},
        )
    return SendOutcome(
        "failed", error_code=map_meta_error(result.meta_error_code, result.meta_error_subcode)
    )


def register() -> None:
    register_sender("messenger", send_reply)
