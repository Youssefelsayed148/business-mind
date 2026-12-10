"""Outreach policy: account health, template variables and the send decision.

Ported from Many `outreach_service.evaluate_can_send` / `check_can_send` (refusal reasons and
their order), `whatsapp_tasks` (variable mapping) and `whatsapp_template_service` (placeholders
and component rendering). Many's account columns (quality rating, tier, outreach pause, health
time, CTWA consent, utility attestation, daily cap) live in `meta_channel_accounts.settings`,
next to the keys D2a already writes there.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session as OrmSession

from app.db.models import MetaChannelAccount
from app.meta.graph import normalize_wa_id
from app.meta.whatsapp.consent import in_free_entry_window
from app.meta.whatsapp.models import WhatsappConsent
from app.meta.whatsapp_campaigns.models import WhatsappCampaign, WhatsappCampaignRecipient

# Many settings defaults (WHATSAPP_* in Many `core/config.py`).
HEALTH_STALE_MINUTES = 60
DEFAULT_DAILY_CAP = 250
SENT_STATUSES = frozenset({"sending", "sent", "delivered", "read"})
FINISHED_STATUSES = frozenset({"sent", "delivered", "read"})
OUTCOME_UNKNOWN = "outcome_unknown"

TERMINAL_REFUSAL_REASONS = frozenset(
    {
        "contact_opted_out",
        "marketing_consent_required",
        "transactional_attestation_required",
        "invalid_wa_id",
        "account_mismatch",
        "template_not_approved",
        "template_paused",
        "template_category_unsupported",
        "already_sent_in_campaign",
        "variable_unresolved",
    }
)
DEFERRABLE_REFUSAL_REASONS = frozenset(
    {
        "outreach_disabled",
        "outreach_paused",
        "health_unknown",
        "health_stale",
        "quality_red",
        "account_disconnected",
        "daily_cap_reached",
        "campaign_not_running",
    }
)
# Deferrals that close the whole account (Many `_ACCOUNT_DEFERRALS`); others close the campaign.
ACCOUNT_DEFERRALS = frozenset(
    {
        "account_disconnected",
        "daily_cap_reached",
        "health_stale",
        "health_unknown",
        "outreach_paused",
        "quality_red",
    }
)

_VARIABLE = re.compile(r"{{\s*(\d+)\s*}}")


class VariableMappingError(ValueError):
    pass


@dataclass(frozen=True)
class SendDecision:
    allowed: bool
    reason_code: str | None = None
    deferrable: bool = False


# --- account health (settings JSON) ---------------------------------------------------------


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


@dataclass(frozen=True)
class AccountHealth:
    quality_rating: str | None
    messaging_limit_tier: str | None
    outreach_paused: bool
    outreach_paused_reason: str | None
    outreach_paused_at: datetime | None
    health_checked_at: datetime | None
    ctwa_counts_as_consent: bool
    transactional_utility_attested: bool
    outreach_daily_cap: int


def account_health(account: MetaChannelAccount) -> AccountHealth:
    raw = dict(account.settings or {})
    quality = raw.get("quality_rating")
    tier = raw.get("messaging_limit_tier")
    reason = raw.get("outreach_paused_reason")
    cap = raw.get("outreach_daily_cap")
    return AccountHealth(
        quality_rating=quality.upper() if isinstance(quality, str) and quality else None,
        messaging_limit_tier=tier if isinstance(tier, str) and tier else None,
        outreach_paused=raw.get("outreach_paused") is True,
        outreach_paused_reason=reason if isinstance(reason, str) else None,
        outreach_paused_at=_parse_time(raw.get("outreach_paused_at")),
        health_checked_at=_parse_time(raw.get("health_checked_at")),
        ctwa_counts_as_consent=raw.get("ctwa_counts_as_consent") is True,
        transactional_utility_attested=raw.get("transactional_utility_attested") is True,
        outreach_daily_cap=cap
        if isinstance(cap, int) and not isinstance(cap, bool) and cap > 0
        else DEFAULT_DAILY_CAP,
    )


def update_account_settings(account: MetaChannelAccount, **values: Any) -> None:
    """Merge values into the settings JSON (datetimes stored as ISO strings)."""
    current = dict(account.settings or {})
    for key, value in values.items():
        current[key] = value.isoformat() if isinstance(value, datetime) else value
    account.settings = current
    account.updated_at = datetime.now(UTC)


def pause_account_outreach(account: MetaChannelAccount, reason: str, now: datetime) -> None:
    health = account_health(account)
    update_account_settings(
        account,
        outreach_paused=True,
        outreach_paused_reason=reason,
        outreach_paused_at=health.outreach_paused_at or now,
    )


def health_reason(
    account: MetaChannelAccount, now: datetime, *, outreach_enabled: bool = True
) -> str | None:
    """The first reason the account may not start or resume a campaign (Many `_health_reason`)."""
    health = account_health(account)
    if not outreach_enabled:
        return "outreach_disabled"
    if account.status != "connected":
        return "account_disconnected"
    if health.health_checked_at is None:
        return "health_unknown"
    if health.health_checked_at < now - timedelta(minutes=HEALTH_STALE_MINUTES):
        return "health_stale"
    if health.quality_rating == "RED":
        return "quality_red"
    if health.outreach_paused:
        return "outreach_paused"
    return None


# --- templates and variables ----------------------------------------------------------------


def placeholder_indexes(components: list[dict[str, Any]]) -> set[int]:
    found: set[int] = set()
    for component in components:
        if isinstance(component, dict) and str(component.get("type", "")).lower() in {
            "header",
            "body",
        }:
            found.update(int(value) for value in _VARIABLE.findall(str(component.get("text", ""))))
    return found


def _mapping_by_index(mapping: object) -> dict[int, object]:
    if not isinstance(mapping, dict):
        raise VariableMappingError("variable_mapping_must_be_an_object_with_numeric_keys")
    try:
        return {int(key): value for key, value in mapping.items()}
    except (TypeError, ValueError) as exc:
        raise VariableMappingError("variable_mapping_must_be_an_object_with_numeric_keys") from exc


def _empty(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def validate_variable_mapping(mapping: object, components: list[dict[str, Any]]) -> None:
    """Structural check (Many `validate_campaign_variable_mapping`)."""
    expected = placeholder_indexes(components)
    by_index = _mapping_by_index(mapping)
    if set(by_index) != expected:
        raise VariableMappingError(
            f"variable_mapping_placeholders_mismatch: expected={sorted(expected)} "
            f"actual={sorted(by_index)}"
        )
    for index, spec in by_index.items():
        if not isinstance(spec, dict):
            value = spec
        elif spec.get("source") == "literal":
            value = spec.get("value")
        elif spec.get("source") == "contact.display_name":
            continue
        else:
            raise VariableMappingError(f"variable_{index}_source_unsupported")
        if _empty(value):
            raise VariableMappingError(f"variable_{index}_unresolved")


def resolve_variables(
    mapping: object, components: list[dict[str, Any]], display_name: str | None
) -> dict[int, object]:
    """Values per placeholder for one recipient. The native consent row has no display name
    yet (D2b links contacts), so `contact.display_name` resolves to its `fallback`."""
    validate_variable_mapping(mapping, components)
    resolved: dict[int, object] = {}
    for index, spec in _mapping_by_index(mapping).items():
        if not isinstance(spec, dict):
            value = spec
        elif spec.get("source") == "literal":
            value = spec.get("value")
        else:
            value = display_name or spec.get("fallback")
        if _empty(value):
            raise VariableMappingError(f"variable_{index}_unresolved")
        resolved[index] = value
    return resolved


def render_components(
    components: list[dict[str, Any]], values: dict[int, object]
) -> list[dict[str, Any]]:
    rendered: list[dict[str, Any]] = []
    for component in components:
        kind = str(component.get("type", "")).lower()
        if kind not in {"header", "body"}:
            continue
        indexes = sorted({int(v) for v in _VARIABLE.findall(str(component.get("text", "")))})
        if indexes:
            rendered.append(
                {
                    "type": kind,
                    "parameters": [{"type": "text", "text": str(values[i])} for i in indexes],
                }
            )
    return rendered


# --- send decision --------------------------------------------------------------------------


def marketing_allowed(
    consent: WhatsappConsent, health: AccountHealth, *, now: datetime | None = None
) -> bool:
    """Many `is_marketing_allowed`: opted in, or click-to-WhatsApp entry counts as consent."""
    if consent.marketing_consent == "opted_out":
        return False
    return consent.marketing_consent == "opted_in" or (
        health.ctwa_counts_as_consent and in_free_entry_window(consent, now=now)
    )


def daily_recipient_count(db: OrmSession, account: MetaChannelAccount, now: datetime) -> int:
    """Distinct WA ids sent (or possibly sent) by this account's campaigns in the last 24 h."""
    since = now - timedelta(hours=24)
    stamp = func.coalesce(WhatsappCampaignRecipient.sent_at, WhatsappCampaignRecipient.reserved_at)
    return int(
        db.scalar(
            select(func.count(func.distinct(WhatsappCampaignRecipient.wa_id)))
            .join(
                WhatsappCampaign,
                (WhatsappCampaign.tenant_id == WhatsappCampaignRecipient.tenant_id)
                & (WhatsappCampaign.id == WhatsappCampaignRecipient.campaign_id),
            )
            .where(
                WhatsappCampaign.tenant_id == account.tenant_id,
                WhatsappCampaign.account_id == account.id,
                or_(
                    WhatsappCampaignRecipient.status.in_(SENT_STATUSES),
                    WhatsappCampaignRecipient.error_code == OUTCOME_UNKNOWN,
                ),
                stamp >= since,
            )
        )
        or 0
    )


def evaluate_can_send(
    db: OrmSession,
    *,
    campaign: WhatsappCampaign,
    account: MetaChannelAccount,
    consent: WhatsappConsent,
    recipient: WhatsappCampaignRecipient | None,
    now: datetime,
    outreach_enabled: bool = True,
    enforce_campaign_status: bool = True,
    enforce_daily_cap: bool = True,
) -> SendDecision:
    """Read-only, safe for dry runs. Terminal reasons first, then temporary gates."""
    health = account_health(account)
    terminal: list[tuple[bool, str]] = [
        (normalize_wa_id(consent.wa_id) == consent.wa_id, "invalid_wa_id"),
        (
            consent.tenant_id == account.tenant_id
            and consent.connection_id == account.connection_id
            and campaign.account_id == account.id
            and campaign.tenant_id == account.tenant_id,
            "account_mismatch",
        ),
        (consent.marketing_consent != "opted_out", "contact_opted_out"),
    ]
    for passed, reason in terminal:
        if not passed:
            return SendDecision(False, reason)
    category = campaign.template_category
    if category == "authentication":
        return SendDecision(False, "template_category_unsupported")
    if category == "marketing" and not marketing_allowed(consent, health, now=now):
        return SendDecision(False, "marketing_consent_required")
    if (
        category == "utility"
        and consent.marketing_consent == "unknown"
        and not health.transactional_utility_attested
    ):
        return SendDecision(False, "transactional_attestation_required")
    if campaign.template_status != "approved":
        reason = (
            "template_paused"
            if campaign.template_status in {"paused", "disabled"}
            else "template_not_approved"
        )
        return SendDecision(False, reason)
    if recipient is not None and recipient.status in FINISHED_STATUSES:
        return SendDecision(False, "already_sent_in_campaign")

    checked = health.health_checked_at
    deferrable: list[tuple[bool, str]] = [
        (outreach_enabled, "outreach_disabled"),
        (not enforce_campaign_status or campaign.status == "running", "campaign_not_running"),
        (account.status == "connected", "account_disconnected"),
        (not health.outreach_paused, "outreach_paused"),
        (checked is not None, "health_unknown"),
        (
            checked is not None and checked >= now - timedelta(minutes=HEALTH_STALE_MINUTES),
            "health_stale",
        ),
        (health.quality_rating is not None, "health_unknown"),
        (health.quality_rating != "RED", "quality_red"),
    ]
    for passed, reason in deferrable:
        if not passed:
            return SendDecision(False, reason, deferrable=True)
    if enforce_daily_cap and daily_recipient_count(db, account, now) >= health.outreach_daily_cap:
        return SendDecision(False, "daily_cap_reached", deferrable=True)
    return SendDecision(True)
