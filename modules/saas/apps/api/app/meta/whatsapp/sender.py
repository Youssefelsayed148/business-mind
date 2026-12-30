"""Native WhatsApp sends: inbox/bot replies and the keyword opt-in welcome (D2a).

Ported from Many `saas_outbound._deliver` (window, length and channel checks before any send,
error mapping, rate-limit-only retries) and `workers/tasks.send_whatsapp_opt_in_welcome`.
A send that may have reached Meta (timeout, network error) is never retried: retrying could
deliver it twice. Only a definite Meta rate limit is retried.
"""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.agent.options import tappable
from app.core.config import Settings
from app.db.models import ChannelConnection, Job, MetaChannelAccount
from app.meta.credentials import CredentialMissing, read_credential
from app.meta.delivery import OutboundRequest, SendOutcome, register_sender
from app.meta.graph import GraphSendResult, WhatsappCloudClient, mask_wa_id
from app.meta.graph.errors import AUTH_EXPIRED_CODES
from app.meta.jobs import register_job
from app.meta.whatsapp import client as graph_client
from app.meta.whatsapp.consent import (
    find_consent,
    in_service_window,
    opted_out_since_last_message,
    window_open,
)
from app.meta.whatsapp.errors import CHANNEL_DISCONNECTED, UNKNOWN, is_rate_limited, map_meta_error
from app.meta.whatsapp.models import WhatsappConsent

logger = logging.getLogger(__name__)

# Delivery error code (not one of Many's A3 codes): the customer's latest word was STOP.
RECIPIENT_OPTED_OUT = "recipient_opted_out"
WELCOME_INTERVAL = timedelta(hours=24)
RATE_LIMIT_RETRY_SECONDS = 30.0


def account_for_connection(
    db: OrmSession, connection: ChannelConnection
) -> MetaChannelAccount | None:
    return db.scalar(
        select(MetaChannelAccount).where(
            MetaChannelAccount.tenant_id == connection.tenant_id,
            MetaChannelAccount.connection_id == connection.id,
            MetaChannelAccount.platform == "whatsapp",
        )
    )


def send_text(
    db: OrmSession,
    settings: Settings,
    account: MetaChannelAccount,
    recipient_wa_id: str,
    text: str,
    options: Sequence[tuple[str, str]] = (),
) -> GraphSendResult | None:
    """One Cloud API text send with the account's stored token. None: no usable token."""
    try:
        token = read_credential(
            db,
            tenant_id=account.tenant_id,
            connection_id=account.connection_id,
            kind="access_token",
            key_value=settings.meta_token_encryption_keys,
        )
    except (CredentialMissing, ValueError):
        return None
    config = graph_client.graph_config(settings)
    with graph_client.graph_transport(config) as transport:
        client = WhatsappCloudClient(transport, config)
        if options:
            return client.send_options_message(
                token, account.external_id, recipient_wa_id, text, options
            )
        return client.send_text_message(token, account.external_id, recipient_wa_id, text)


def _mark_auth_expired(account: MetaChannelAccount, connection: ChannelConnection) -> None:
    now = datetime.now(UTC)
    account.status = "needs_reauth"
    account.updated_at = now
    connection.health_status = "degraded"
    connection.health_reason = "token_expired"
    connection.health_updated_at = now


def send_reply(db: OrmSession, settings: Settings, request: OutboundRequest) -> SendOutcome:
    """The registered native sender for `channel_connections.channel == 'whatsapp'`."""
    connection = request.connection
    account = account_for_connection(db, connection)
    if account is None or account.status != "connected":
        return SendOutcome("failed", error_code=CHANNEL_DISCONNECTED)
    consent = find_consent(db, connection, request.recipient)
    if opted_out_since_last_message(consent):
        return SendOutcome("failed", error_code=RECIPIENT_OPTED_OUT)
    if not window_open(consent):
        return SendOutcome("failed", error_code="window_closed")
    try:
        result = send_text(
            db, settings, account, request.recipient, request.text, tappable(request.message)
        )
    except ValueError:
        # Invalid Graph configuration (version, timeout): not fixable by retrying.
        return SendOutcome("failed", error_code=UNKNOWN)
    if result is None:
        return SendOutcome("failed", error_code=CHANNEL_DISCONNECTED)
    if result.success:
        if result.provider_message_id:
            return SendOutcome("sent", provider_message_id=result.provider_message_id)
        return SendOutcome("failed", error_code=UNKNOWN)
    if result.meta_error_code is None and result.error_code in {
        "network_error",
        "timeout",
        "http_error",
    }:
        # No answer: it may have reached Meta, so it is not retried (Many's rule).
        return SendOutcome("failed", error_code=UNKNOWN)
    if is_rate_limited(result.meta_error_code):
        return SendOutcome("retry", error_code="rate_limited", retry_after=RATE_LIMIT_RETRY_SECONDS)
    if result.meta_error_code in AUTH_EXPIRED_CODES:
        _mark_auth_expired(account, connection)
    return SendOutcome("failed", error_code=map_meta_error(result.meta_error_code))


def run_opt_in_welcome(db: OrmSession, job: Job, settings: Settings) -> str | None:
    """Reply to a keyword opt-in with the account's welcome text (no retry, as in Many).

    At most one welcome per contact per 24 h; only inside the window the opt-in just opened;
    never to an opted-out contact. The welcome is marked before the send, so a crash after
    the send cannot repeat it.
    """
    try:
        account_id = UUID(str(job.payload.get("account_id")))
        consent_id = UUID(str(job.payload.get("consent_id")))
    except (TypeError, ValueError):
        return None
    account = db.scalar(
        select(MetaChannelAccount).where(
            MetaChannelAccount.tenant_id == job.tenant_id,
            MetaChannelAccount.id == account_id,
            MetaChannelAccount.platform == "whatsapp",
        )
    )
    if account is None:
        return None
    consent = db.scalar(
        select(WhatsappConsent)
        .where(
            WhatsappConsent.tenant_id == job.tenant_id,
            WhatsappConsent.id == consent_id,
            WhatsappConsent.connection_id == account.connection_id,
        )
        .with_for_update()
    )
    connection = db.scalar(
        select(ChannelConnection).where(
            ChannelConnection.tenant_id == job.tenant_id,
            ChannelConnection.id == account.connection_id,
        )
    )
    text = str((account.settings or {}).get("opt_in_welcome_message") or "").strip()
    if consent is None or connection is None or not text:
        return None
    if (
        account.status != "connected"
        or connection.status != "active"
        or consent.marketing_consent == "opted_out"
        or not in_service_window(consent)
    ):
        return None
    now = datetime.now(UTC)
    if consent.welcome_sent_at is not None and consent.welcome_sent_at >= now - WELCOME_INTERVAL:
        return None
    consent.welcome_sent_at = now
    db.commit()
    try:
        result = send_text(db, settings, account, consent.wa_id, text[:4096])
    except ValueError:
        result = None
    if result is None or not result.success:
        logger.warning(
            "WhatsApp opt-in welcome send failed",
            extra={
                "account_id": str(account.id),
                "sender_wa_id": mask_wa_id(consent.wa_id),
                "error_code": result.error_code if result else "no_token",
            },
        )
    return None


def register() -> None:
    register_sender("whatsapp", send_reply)
    register_job("meta_whatsapp_opt_in_welcome", run_opt_in_welcome)
