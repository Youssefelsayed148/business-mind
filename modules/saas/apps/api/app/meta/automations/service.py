"""Database helpers shared by the automations API and the comment pipelines (all platforms).

Ported from Many `facebook_campaign_matcher.py` / `campaign_matcher.find_matching_campaigns`,
`facebook_comment_service.py` / `comment_service.py`, `facebook_cooldown_service.py` /
`cooldown_service.py`, `facebook_lead_service.py` (lead = Business Mind contact), the PSID
capture of `workers/tasks._record_facebook_psid` and `services/automation_log.log_action`.
Every query filters by tenant. Nothing here commits: callers own the transaction.
"""

import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as OrmSession

from app.core.audit import record_audit
from app.core.errors import ApiError
from app.db.models import (
    ChannelConnection,
    ChannelCredential,
    Contact,
    ContactIdentity,
    MetaChannelAccount,
)
from app.meta.automations.matching import (
    find_matching_keyword,
    normalize_comment,
    post_matches,
    render_template,
)
from app.meta.automations.models import (
    AutomationLog,
    CampaignCooldown,
    ChannelComment,
    CommentCampaign,
    CommentCampaignKeyword,
)
from app.meta.instagram.messaging import is_web_url

logger = logging.getLogger(__name__)

# Contact identity channel for each automation platform (contact_identities.channel).
IDENTITY_CHANNEL = {"facebook": "messenger", "instagram": "instagram"}
LEAD_SOURCE = "comment_to_dm"


def log_action(
    db: OrmSession,
    *,
    tenant_id: UUID,
    platform: str,
    action: str,
    campaign_id: UUID | None = None,
    account_id: UUID | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    db.add(
        AutomationLog(
            tenant_id=tenant_id,
            platform=platform,
            action=action,
            campaign_id=campaign_id,
            account_id=account_id,
            details=details or {},
        )
    )


def keywords_by_campaign(
    db: OrmSession, tenant_id: UUID, campaign_ids: list[UUID]
) -> dict[UUID, list[CommentCampaignKeyword]]:
    out: dict[UUID, list[CommentCampaignKeyword]] = defaultdict(list)
    if not campaign_ids:
        return out
    rows = db.scalars(
        select(CommentCampaignKeyword)
        .where(
            CommentCampaignKeyword.tenant_id == tenant_id,
            CommentCampaignKeyword.campaign_id.in_(campaign_ids),
        )
        .order_by(CommentCampaignKeyword.created_at, CommentCampaignKeyword.id)
    )
    for row in rows:
        out[row.campaign_id].append(row)
    return out


@dataclass(frozen=True)
class Match:
    campaign: CommentCampaign
    matched_keyword: str


def find_matching_campaigns(
    db: OrmSession, account: MetaChannelAccount, post_id: str | None, comment_text: str
) -> list[Match]:
    """Active automations of this account whose post scope and keywords match, oldest first."""
    campaigns = list(
        db.scalars(
            select(CommentCampaign)
            .where(
                CommentCampaign.tenant_id == account.tenant_id,
                CommentCampaign.account_id == account.id,
                CommentCampaign.platform == account.platform,
                CommentCampaign.status == "active",
            )
            .order_by(CommentCampaign.created_at, CommentCampaign.id)
        )
    )
    keywords = keywords_by_campaign(db, account.tenant_id, [c.id for c in campaigns])
    out: list[Match] = []
    for campaign in campaigns:
        if campaign.target_scope == "specific_post" and not campaign.target_post_id:
            logger.warning(
                "Active specific-post automation has no post and can never match",
                extra={"campaign_id": str(campaign.id)},
            )
            continue
        if not post_matches(campaign.target_scope, campaign.target_post_id, post_id):
            continue
        matched = find_matching_keyword(
            comment_text, [k.normalized_keyword for k in keywords[campaign.id]], campaign.match_type
        )
        if matched:
            out.append(Match(campaign=campaign, matched_keyword=matched))
    return out


def find_inactive_match(
    db: OrmSession, account: MetaChannelAccount, post_id: str | None, comment_text: str
) -> Match | None:
    """Many's diagnostic for a comment no active automation took: the oldest automation of
    this account that is NOT active (draft, paused, ...) but whose post scope and keywords
    would have matched. Only used to log `campaign_skipped_inactive`; never sends anything."""
    campaigns = list(
        db.scalars(
            select(CommentCampaign)
            .where(
                CommentCampaign.tenant_id == account.tenant_id,
                CommentCampaign.account_id == account.id,
                CommentCampaign.platform == account.platform,
                CommentCampaign.status != "active",
            )
            .order_by(CommentCampaign.created_at, CommentCampaign.id)
        )
    )
    keywords = keywords_by_campaign(db, account.tenant_id, [c.id for c in campaigns])
    for campaign in campaigns:
        if campaign.target_scope == "specific_post" and not campaign.target_post_id:
            continue
        if not post_matches(campaign.target_scope, campaign.target_post_id, post_id):
            continue
        matched = find_matching_keyword(
            comment_text, [k.normalized_keyword for k in keywords[campaign.id]], campaign.match_type
        )
        if matched:
            return Match(campaign=campaign, matched_keyword=matched)
    return None


def log_no_match(
    db: OrmSession,
    account: MetaChannelAccount,
    *,
    post_id: str | None,
    comment_text: str,
    base: dict[str, Any],
) -> None:
    """No active automation matched: Many logs `campaign_skipped_inactive` when an inactive
    one would have (automation log row plus a structured log line), else `campaign_no_match`."""
    inactive = find_inactive_match(db, account, post_id, comment_text)
    if inactive is None:
        log_action(
            db,
            tenant_id=account.tenant_id,
            platform=account.platform,
            action="campaign_no_match",
            account_id=account.id,
            details=base,
        )
        return
    details = {
        **base,
        "status": inactive.campaign.status,
        "matched_keyword": inactive.matched_keyword,
    }
    log_action(
        db,
        tenant_id=account.tenant_id,
        platform=account.platform,
        action="campaign_skipped_inactive",
        campaign_id=inactive.campaign.id,
        account_id=account.id,
        details=details,
    )
    logger.info(
        "campaign_skipped_inactive",
        extra={
            "event": "campaign_skipped_inactive",
            "tenant_id": str(account.tenant_id),
            "platform": account.platform,
            "account_id": str(account.id),
            "campaign_id": str(inactive.campaign.id),
            "comment_id": base.get("comment_id"),
            "campaign_status": inactive.campaign.status,
            "matched_keyword": inactive.matched_keyword,
        },
    )


def store_comment(
    db: OrmSession,
    account: MetaChannelAccount,
    *,
    comment_id: str,
    post_id: str | None,
    author_id: str | None,
    author_name: str | None,
    text: str,
) -> ChannelComment | None:
    """Insert one comment; None when this account already has it (a duplicate delivery)."""
    existing = db.scalar(
        select(ChannelComment.id).where(
            ChannelComment.tenant_id == account.tenant_id,
            ChannelComment.account_id == account.id,
            ChannelComment.comment_id == comment_id,
        )
    )
    if existing is not None:
        return None
    now = datetime.now(UTC)
    row = ChannelComment(
        tenant_id=account.tenant_id,
        account_id=account.id,
        platform=account.platform,
        comment_id=comment_id,
        post_id=post_id or None,
        author_id=author_id or None,
        author_name=(author_name or None) and str(author_name)[:255],
        text=text[:8000],
        normalized_text=normalize_comment(text)[:8000],
        status="received",
        received_at=now,
        updated_at=now,
    )
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError:
        return None
    return row


def in_cooldown(db: OrmSession, campaign: CommentCampaign, author_id: str) -> bool:
    expires = db.scalar(
        select(CampaignCooldown.expires_at).where(
            CampaignCooldown.tenant_id == campaign.tenant_id,
            CampaignCooldown.campaign_id == campaign.id,
            CampaignCooldown.author_id == author_id,
        )
    )
    return expires is not None and expires > datetime.now(UTC)


def record_cooldown(db: OrmSession, campaign: CommentCampaign, author_id: str) -> None:
    """Upsert the cooldown; a concurrent insert for the same person updates the winner's row."""
    if campaign.cooldown_hours <= 0:
        return
    expires = datetime.now(UTC) + timedelta(hours=campaign.cooldown_hours)

    def _existing() -> CampaignCooldown | None:
        return db.scalar(
            select(CampaignCooldown).where(
                CampaignCooldown.tenant_id == campaign.tenant_id,
                CampaignCooldown.campaign_id == campaign.id,
                CampaignCooldown.author_id == author_id,
            )
        )

    row = _existing()
    if row is not None:
        row.expires_at = expires
        return
    try:
        with db.begin_nested():
            db.add(
                CampaignCooldown(
                    tenant_id=campaign.tenant_id,
                    campaign_id=campaign.id,
                    author_id=author_id,
                    expires_at=expires,
                )
            )
            db.flush()
    except IntegrityError:
        winner = _existing()
        if winner is not None:
            winner.expires_at = expires


def lead_contact(
    db: OrmSession,
    *,
    account: MetaChannelAccount,
    connection: ChannelConnection,
    author_id: str,
    author_name: str | None,
) -> Contact:
    """The Business Mind contact for a commenter (Many's lead), created on the first match.

    A comment carries an app-scoped (Facebook) id, not the Messenger PSID, so it is not a
    contact identity: the commenter is found again through their earlier comments on this
    account. The PSID identity is added once the private reply reveals it.
    """
    previous = db.scalar(
        select(Contact)
        .join(
            ChannelComment,
            (ChannelComment.contact_id == Contact.id)
            & (ChannelComment.tenant_id == Contact.tenant_id),
        )
        .where(
            ChannelComment.tenant_id == account.tenant_id,
            ChannelComment.account_id == account.id,
            ChannelComment.author_id == author_id,
        )
        .order_by(ChannelComment.received_at.desc())
        .limit(1)
    )
    name = (author_name or "").strip()[:120] or None
    if previous is not None:
        fields = dict(previous.custom_fields or {})
        if name and fields.get("channel_name") != name:
            if previous.display_name in {"", "Channel visitor", fields.get("channel_name")}:
                previous.display_name = name
            fields["channel_name"] = name
            previous.custom_fields = fields
        previous.updated_at = datetime.now(UTC)
        return previous
    contact = Contact(
        tenant_id=account.tenant_id,
        display_name=name or "Channel visitor",
        source_channel=IDENTITY_CHANNEL[account.platform],
        location_id=connection.location_id,
        custom_fields={
            key: value
            for key, value in (("channel_name", name), ("lead_source", LEAD_SOURCE))
            if value
        },
    )
    db.add(contact)
    db.flush()
    return contact


def link_messaging_identity(
    db: OrmSession,
    *,
    account: MetaChannelAccount,
    connection: ChannelConnection,
    contact_id: UUID | None,
    external_id: str,
) -> bool:
    """Attach the person's messaging id (Messenger PSID) to the lead contact, so their reply
    lands on the same contact. Leaves both rows alone when another contact already holds the
    id (Many's rule). Returns True when an identity was added."""
    if contact_id is None:
        return False
    channel = IDENTITY_CHANNEL[account.platform]
    held = db.scalar(
        select(ContactIdentity).where(
            ContactIdentity.tenant_id == account.tenant_id,
            ContactIdentity.connection_id == connection.id,
            ContactIdentity.external_id == external_id,
        )
    )
    if held is not None:
        if held.contact_id != contact_id:
            logger.warning(
                "Messaging id already belongs to another contact; both left as they are",
                extra={"contact_id": str(contact_id), "existing_contact_id": str(held.contact_id)},
            )
        return False
    try:
        with db.begin_nested():
            db.add(
                ContactIdentity(
                    tenant_id=account.tenant_id,
                    contact_id=contact_id,
                    channel=channel,
                    external_id=external_id,
                    connection_id=connection.id,
                )
            )
            db.flush()
    except IntegrityError:
        return False
    return True


# --- turning an automation on or off (API and assistant) --------------------------------------

# Token kind that must exist before an automation of that platform can be turned on.
PLATFORM_TOKEN = {"facebook": "page_token", "instagram": "access_token"}


def check_can_activate(
    db: OrmSession, campaign: CommentCampaign, account: MetaChannelAccount
) -> None:
    """Many `_validate_campaign_can_activate`: keywords, a post when specific, a valid DM, a
    connected account with its token, and (Instagram) a complete follow prompt."""
    keywords = keywords_by_campaign(db, campaign.tenant_id, [campaign.id])[campaign.id]
    if not keywords:
        raise ApiError(422, "KEYWORDS_REQUIRED", "Add at least one keyword before turning it on.")
    if campaign.target_scope == "specific_post" and not campaign.target_post_id:
        raise ApiError(422, "POST_REQUIRED", "Choose a post before turning this automation on.")
    try:
        render_template(campaign.message_template, {"username": "there"})
    except ValueError as exc:
        raise ApiError(422, "INVALID_TEMPLATE", str(exc)) from None
    token = db.scalar(
        select(ChannelCredential.id).where(
            ChannelCredential.tenant_id == campaign.tenant_id,
            ChannelCredential.connection_id == account.connection_id,
            ChannelCredential.kind == PLATFORM_TOKEN.get(account.platform, ""),
        )
    )
    if account.status != "connected" or token is None:
        raise ApiError(
            422, "ACCOUNT_NOT_CONNECTED", "The account is not connected. Reconnect it first."
        )
    if campaign.delivery_mode == "follow_prompt" and not all(
        (value or "").strip()
        for value in (
            campaign.follow_prompt_title,
            campaign.follow_prompt_description,
            campaign.follow_prompt_profile_url,
        )
    ):
        raise ApiError(
            422,
            "FOLLOW_PROMPT_INCOMPLETE",
            "The follow prompt needs a title, text and profile link.",
        )
    if campaign.delivery_mode == "follow_prompt" and not is_web_url(
        campaign.follow_prompt_profile_url
    ):
        raise ApiError(422, "INVALID_PROFILE_URL", "The profile link must start with https://.")


def change_status(
    db: OrmSession,
    campaign: CommentCampaign,
    account: MetaChannelAccount,
    new_status: str,
    *,
    actor_user_id: UUID | None,
    via: str = "api",
) -> bool:
    """Turn an automation on ("active") or off ("paused"); True when it changed. Activation
    is validated first. Logged and audited; the caller commits."""
    if new_status == "active":
        check_can_activate(db, campaign, account)
    if campaign.status == new_status:
        return False
    campaign.status = new_status
    campaign.updated_at = datetime.now(UTC)
    verb = "activated" if new_status == "active" else "paused"
    log_action(
        db,
        tenant_id=campaign.tenant_id,
        platform=campaign.platform,
        action=f"campaign_{verb}",
        campaign_id=campaign.id,
        account_id=account.id,
        details={"via": via},
    )
    record_audit(
        db,
        action=f"meta_automation.{verb}",
        tenant_id=campaign.tenant_id,
        actor_user_id=actor_user_id,
        target_type="comment_campaign",
        target_id=str(campaign.id),
        metadata={"platform": campaign.platform, "via": via},
    )
    return True


def tenant_automations(db: OrmSession, tenant_id: UUID) -> list[CommentCampaign]:
    """Every comment automation of the tenant, newest change first (assistant listing)."""
    return list(
        db.scalars(
            select(CommentCampaign)
            .where(CommentCampaign.tenant_id == tenant_id)
            .order_by(CommentCampaign.updated_at.desc(), CommentCampaign.id)
        )
    )


def campaign_with_account(
    db: OrmSession, tenant_id: UUID, campaign_id: UUID, *, lock: bool = False
) -> tuple[CommentCampaign, MetaChannelAccount] | None:
    statement = select(CommentCampaign).where(
        CommentCampaign.tenant_id == tenant_id, CommentCampaign.id == campaign_id
    )
    if lock:
        statement = statement.with_for_update()
    campaign = db.scalar(statement)
    if campaign is None:
        return None
    account = db.scalar(
        select(MetaChannelAccount).where(
            MetaChannelAccount.tenant_id == tenant_id,
            MetaChannelAccount.id == campaign.account_id,
        )
    )
    return (campaign, account) if account is not None else None
