"""Processors for WhatsApp Business Account (WABA) level webhook events.

Template status, phone quality and account updates are addressed to the WABA id, not to a phone
number. `app.meta.events.resolve_account` resolves a WABA id to an account only when every live
native account under it belongs to ONE tenant; these processors then act on that tenant's
accounts under the same WABA only, never on another tenant's.

Payloads are the parser's (`app.meta.webhooks.whatsapp.parse_whatsapp`):
- template_status: `event`, `message_template_name`, `message_template_language`;
- phone_quality: `display_phone_number`, `event`, `current_limit`;
- account_update: `{"field": "account_update", "raw": <Meta value>}`.
"""

import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.db.models import MetaChannelAccount
from app.meta.events import MetaEvent, register_processor
from app.meta.whatsapp.processors import process_account_quality
from app.meta.whatsapp_campaigns import engine, policy
from app.meta.whatsapp_campaigns.models import WhatsappCampaign

# Meta template events -> campaign template_status. FLAGGED keeps the current status (Meta
# still delivers a flagged template until it is paused).
TEMPLATE_EVENTS = {
    "APPROVED": "approved",
    "REJECTED": "rejected",
    "PENDING": "pending",
    "PAUSED": "paused",
    "DISABLED": "disabled",
    "PENDING_DELETION": "disabled",
    "DELETED": "missing",
}
# account_update events that restrict sending (unverified names, from Meta's webhook reference
# as Many recorded it raw only): outreach pauses until an operator resumes.
RESTRICTING_ACCOUNT_EVENTS = frozenset(
    {"DISABLED_UPDATE", "ACCOUNT_VIOLATION", "ACCOUNT_RESTRICTION"}
)
_DIGITS = re.compile(r"\D")


def _siblings(db: OrmSession, account: MetaChannelAccount) -> list[MetaChannelAccount]:
    """The same tenant's live WhatsApp accounts under this account's WABA."""
    if not account.parent_external_id:
        return [account]
    return list(
        db.scalars(
            select(MetaChannelAccount)
            .where(
                MetaChannelAccount.tenant_id == account.tenant_id,
                MetaChannelAccount.platform == "whatsapp",
                MetaChannelAccount.parent_external_id == account.parent_external_id,
                MetaChannelAccount.status != "disconnected",
            )
            .order_by(MetaChannelAccount.created_at, MetaChannelAccount.id)
        ).all()
    )


def process_template_status(
    db: OrmSession, settings: Settings, account: MetaChannelAccount, event: MetaEvent
) -> None:
    payload = event.payload
    status = TEMPLATE_EVENTS.get(str(payload.get("event") or "").upper())
    name = payload.get("message_template_name")
    if status is None or not isinstance(name, str) or not name:
        return
    language = payload.get("message_template_language")
    ids = [row.id for row in _siblings(db, account)]
    statement = select(WhatsappCampaign).where(
        WhatsappCampaign.tenant_id == account.tenant_id,
        WhatsappCampaign.account_id.in_(ids),
        WhatsappCampaign.template_name == name,
        WhatsappCampaign.status.in_(engine.LIVE_CAMPAIGNS),
    )
    if isinstance(language, str) and language:
        statement = statement.where(WhatsappCampaign.template_language == language)
    now = datetime.now(UTC)
    for campaign in db.scalars(statement):
        campaign.template_status = status
        campaign.template_synced_at = now
        campaign.updated_at = now


def _target_number(
    db: OrmSession, account: MetaChannelAccount, display: object
) -> MetaChannelAccount | None:
    siblings = _siblings(db, account)
    wanted = _DIGITS.sub("", str(display or ""))
    for row in siblings:
        stored = _DIGITS.sub("", str((row.settings or {}).get("display_phone_number") or ""))
        if wanted and stored == wanted:
            return row
    return siblings[0] if len(siblings) == 1 else None


def process_phone_quality(
    db: OrmSession, settings: Settings, account: MetaChannelAccount, event: MetaEvent
) -> None:
    """D2a's quality handler on the right number, then pause its running campaigns if flagged."""
    target = _target_number(db, account, event.payload.get("display_phone_number"))
    if target is None:
        return
    process_account_quality(db, settings, target, event)
    if policy.account_health(target).outreach_paused:
        engine.pause_running_campaigns(db, target, "account_health")


def process_account_update(
    db: OrmSession, settings: Settings, account: MetaChannelAccount, event: MetaEvent
) -> None:
    raw: dict[str, Any] = event.payload.get("raw") or {}
    name = str(raw.get("event") or "").upper()[:64] if isinstance(raw, dict) else ""
    if not name:
        return
    now = datetime.now(UTC)
    for row in _siblings(db, account):
        policy.update_account_settings(
            row, last_account_update_event=name, last_account_update_at=now
        )
        if name in RESTRICTING_ACCOUNT_EVENTS:
            policy.pause_account_outreach(row, f"account_update_{name.lower()}", now)
            engine.pause_running_campaigns(db, row, "account_health")


def register_waba_processors() -> None:
    register_processor("whatsapp", "template_status", process_template_status)
    register_processor("whatsapp", "phone_quality", process_phone_quality)
    register_processor("whatsapp", "account_update", process_account_update)
