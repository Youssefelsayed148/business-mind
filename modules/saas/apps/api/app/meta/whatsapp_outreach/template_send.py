"""The one approved template send of the outreach lane: a single test send to a contact with
manual consent proof (Many `routes_whatsapp_outreach.test_send` + `outreach_service`).

`evaluate_send` is the read-only policy (Many `evaluate_can_send` without the campaign
parts, which belong to D2c). Health freshness and the rolling daily recipient cap come with
the D2c health poll; here the account must be connected, not paused and not RED.
A timeout is never retried: Meta may have delivered the message.
"""

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.db.models import ChannelConnection, MetaChannelAccount
from app.meta.graph import WhatsappCloudClient, mask_wa_id, normalize_wa_id
from app.meta.whatsapp import client as graph_client
from app.meta.whatsapp.errors import map_meta_error
from app.meta.whatsapp.models import WhatsappConsent, WhatsappConsentEvent
from app.meta.whatsapp_outreach.consent_service import is_marketing_allowed
from app.meta.whatsapp_outreach.models import WhatsappTemplate

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SendDecision:
    allowed: bool
    reason_code: str | None = None


@dataclass(frozen=True)
class TestSendResult:
    accepted: bool
    reason_code: str | None = None
    provider_message_id: str | None = None


def has_manual_proof(db: OrmSession, row: WhatsappConsent) -> bool:
    """Latest manual grant by a signed-in user, with a non-empty proof note."""
    event = db.scalar(
        select(WhatsappConsentEvent)
        .where(
            WhatsappConsentEvent.tenant_id == row.tenant_id,
            WhatsappConsentEvent.consent_id == row.id,
            WhatsappConsentEvent.source == "manual",
            WhatsappConsentEvent.actor_user_id.is_not(None),
            WhatsappConsentEvent.event_type.in_(("opt_in", "resubscribe")),
        )
        .order_by(WhatsappConsentEvent.created_at.desc())
        .limit(1)
    )
    if event is None or row.marketing_consent != "opted_in":
        return False
    proof = event.evidence.get("proof") or event.evidence.get("note")
    return isinstance(proof, str) and bool(proof.strip())


def evaluate_send(
    row: WhatsappConsent,
    template: WhatsappTemplate,
    account: MetaChannelAccount,
    connection: ChannelConnection,
    *,
    now: datetime | None = None,
) -> SendDecision:
    settings: dict[str, Any] = dict(account.settings or {})
    checks: list[tuple[bool, str]] = [
        (normalize_wa_id(row.wa_id) == row.wa_id, "invalid_wa_id"),
        (
            row.tenant_id == account.tenant_id and row.connection_id == account.connection_id,
            "account_mismatch",
        ),
        (
            template.tenant_id == account.tenant_id
            and template.connection_id == account.connection_id,
            "outreach_scope_mismatch",
        ),
        (row.marketing_consent != "opted_out", "contact_opted_out"),
    ]
    for passed, reason in checks:
        if not passed:
            return SendDecision(False, reason)
    if template.category == "marketing" and not is_marketing_allowed(row, settings, now=now):
        return SendDecision(False, "marketing_consent_required")
    if (
        template.category == "utility"
        and row.marketing_consent == "unknown"
        and settings.get("transactional_utility_attested") is not True
    ):
        return SendDecision(False, "transactional_attestation_required")
    if template.status != "approved":
        paused = template.status in {"paused", "disabled"}
        return SendDecision(False, "template_paused" if paused else "template_not_approved")
    account_checks: list[tuple[bool, str]] = [
        (account.status == "connected" and connection.status == "active", "account_disconnected"),
        (settings.get("outreach_paused") is not True, "outreach_paused"),
        (str(settings.get("quality_rating") or "").upper() != "RED", "quality_red"),
    ]
    for passed, reason in account_checks:
        if not passed:
            return SendDecision(False, reason)
    return SendDecision(True)


def send_test_template(
    settings: Settings,
    *,
    account: MetaChannelAccount,
    access_token: str,
    row: WhatsappConsent,
    template: WhatsappTemplate,
    components: list[dict[str, Any]],
) -> TestSendResult:
    config = graph_client.graph_config(settings)
    with graph_client.graph_transport(config) as transport:
        result = WhatsappCloudClient(transport, config).send_template_message(
            access_token,
            account.external_id,
            row.wa_id,
            template.name,
            template.language,
            components,
        )
    if result.success and result.provider_message_id:
        return TestSendResult(True, provider_message_id=result.provider_message_id)
    if result.meta_error_code is None and result.error_code in {
        "timeout",
        "network_error",
        "http_error",
    }:
        reason = "delivery_unknown"
    else:
        reason = map_meta_error(result.meta_error_code)
    logger.warning(
        "WhatsApp template test send failed",
        extra={
            "account_id": str(account.id),
            "recipient_wa_id": mask_wa_id(row.wa_id),
            "reason_code": reason,
        },
    )
    return TestSendResult(False, reason_code=reason)
