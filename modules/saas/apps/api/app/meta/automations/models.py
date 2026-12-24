"""Comment-to-DM automation tables (D4a, migration 0047_meta_comment_automations).

One set of tables for every platform (D0 section 3): Many's Instagram `campaigns`,
`campaign_keywords`, `comments`, `user_cooldowns` and their Facebook twins
`facebook_campaigns`, `facebook_campaign_keywords`, `facebook_comments`,
`facebook_user_cooldowns` become `comment_campaigns`, `comment_campaign_keywords`,
`channel_comments` and `campaign_cooldowns` with a `platform` column; Many's
`automation_logs` becomes the tenant-scoped `automation_logs`.

Every row carries `tenant_id`. Children reference their parent through
`(tenant_id, parent_id)`, so a row can never point at another tenant's campaign or account.
Instagram (D5b) plugs into the same tables: its account is a `meta_channel_accounts` row with
platform `instagram`; the follow-prompt columns are only used there.
"""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, utcnow

AUTOMATION_PLATFORMS = ("facebook", "instagram")
CAMPAIGN_STATUSES = ("draft", "active", "paused")
TARGET_SCOPES = ("any_post", "specific_post")
MATCH_TYPES = ("contains", "exact", "starts_with")
DELIVERY_MODES = ("instant", "follow_prompt")
COMMENT_STATUSES = (
    "received",
    "no_match",
    "cooldown",
    "queued",
    "sending",
    # Instagram follow gate (D5b, migration 0048): card sent, the DM waits for the tap.
    "prompt_sent",
    "sent",
    "failed",
    "expired",
    "skipped",
)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class CommentCampaign(Base):
    """One comment-to-DM automation on one connected Page or Instagram account."""

    __tablename__ = "comment_campaigns"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(nullable=False)
    # The meta_channel_accounts row (Page / Instagram account) the automation listens on.
    account_id: Mapped[UUID] = mapped_column(nullable=False)
    platform: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="draft")
    target_scope: Mapped[str] = mapped_column(Text, nullable=False, default="any_post")
    # Facebook post id / Instagram media id when target_scope is specific_post.
    target_post_id: Mapped[str | None] = mapped_column(Text)
    target_post_label: Mapped[str | None] = mapped_column(Text)
    target_post_url: Mapped[str | None] = mapped_column(Text)
    match_type: Mapped[str] = mapped_column(Text, nullable=False, default="contains")
    # The DM sent as the private reply ({username}, {campaign_name}, {keyword}, {link}).
    message_template: Mapped[str] = mapped_column(Text, nullable=False, default="")
    link_url: Mapped[str | None] = mapped_column(Text)
    cooldown_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=168)
    delivery_mode: Mapped[str] = mapped_column(Text, nullable=False, default="instant")
    # Public reply text (kept from Many; Facebook does not post it, see the processor).
    comment_reply_enabled: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default=text("false")
    )
    comment_reply_text: Mapped[str | None] = mapped_column(Text)
    # Instagram follow gate (D5b); unused for Facebook.
    follow_prompt_title: Mapped[str | None] = mapped_column(Text)
    follow_prompt_description: Mapped[str | None] = mapped_column(Text)
    follow_prompt_profile_url: Mapped[str | None] = mapped_column(Text)
    # Button texts on the card; empty means the English defaults in instagram/messaging.py.
    follow_prompt_button_label: Mapped[str | None] = mapped_column(Text)
    follow_prompt_profile_label: Mapped[str | None] = mapped_column(Text)
    total_triggers: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    successful_sends: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_sends: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["meta_channel_accounts.tenant_id", "meta_channel_accounts.id"],
            name="fk_comment_campaigns_account",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            _in("platform", AUTOMATION_PLATFORMS), name="ck_comment_campaigns_platform"
        ),
        CheckConstraint(_in("status", CAMPAIGN_STATUSES), name="ck_comment_campaigns_status"),
        CheckConstraint(_in("target_scope", TARGET_SCOPES), name="ck_comment_campaigns_scope"),
        CheckConstraint(_in("match_type", MATCH_TYPES), name="ck_comment_campaigns_match_type"),
        CheckConstraint(_in("delivery_mode", DELIVERY_MODES), name="ck_comment_campaigns_delivery"),
        CheckConstraint("cooldown_hours >= 0", name="ck_comment_campaigns_cooldown"),
        Index("uq_comment_campaigns_tenant_id", "tenant_id", "id", unique=True),
        Index("ix_comment_campaigns_account", "tenant_id", "account_id", "status"),
    )


class CommentCampaignKeyword(Base):
    __tablename__ = "comment_campaign_keywords"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(nullable=False)
    campaign_id: Mapped[UUID] = mapped_column(nullable=False)
    normalized_keyword: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "campaign_id"],
            ["comment_campaigns.tenant_id", "comment_campaigns.id"],
            name="fk_comment_campaign_keywords_campaign",
            ondelete="CASCADE",
        ),
        Index(
            "uq_comment_campaign_keywords_keyword",
            "campaign_id",
            "normalized_keyword",
            unique=True,
        ),
    )


class ChannelComment(Base):
    """One received comment and the outcome of its automation (one private reply at most:
    Meta allows a single private reply per comment, Many's one-final-delivery rule)."""

    __tablename__ = "channel_comments"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(nullable=False)
    account_id: Mapped[UUID] = mapped_column(nullable=False)
    platform: Mapped[str] = mapped_column(Text, nullable=False)
    comment_id: Mapped[str] = mapped_column(Text, nullable=False)
    post_id: Mapped[str | None] = mapped_column(Text)
    # App-scoped (Facebook) or Instagram-scoped id of the commenter.
    author_id: Mapped[str | None] = mapped_column(Text)
    author_name: Mapped[str | None] = mapped_column(Text)
    text: Mapped[str | None] = mapped_column(Text)
    normalized_text: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="received")
    campaign_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("comment_campaigns.id", ondelete="SET NULL")
    )
    matched_keyword: Mapped[str | None] = mapped_column(Text)
    contact_id: Mapped[UUID | None] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"))
    reply_text: Mapped[str | None] = mapped_column(Text)
    provider_message_id: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    replied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["meta_channel_accounts.tenant_id", "meta_channel_accounts.id"],
            name="fk_channel_comments_account",
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("platform", AUTOMATION_PLATFORMS), name="ck_channel_comments_platform"),
        CheckConstraint(_in("status", COMMENT_STATUSES), name="ck_channel_comments_status"),
        # D0 decision 3: comment ids are unique per connection (one account per connection).
        Index("uq_channel_comments_account_comment", "account_id", "comment_id", unique=True),
        Index("ix_channel_comments_campaign", "tenant_id", "campaign_id", "status"),
        Index("ix_channel_comments_author", "tenant_id", "account_id", "author_id"),
    )


class CampaignCooldown(Base):
    """One person cannot trigger the same automation again before `expires_at`."""

    __tablename__ = "campaign_cooldowns"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(nullable=False)
    campaign_id: Mapped[UUID] = mapped_column(nullable=False)
    author_id: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "campaign_id"],
            ["comment_campaigns.tenant_id", "comment_campaigns.id"],
            name="fk_campaign_cooldowns_campaign",
            ondelete="CASCADE",
        ),
        Index("uq_campaign_cooldowns_campaign_author", "campaign_id", "author_id", unique=True),
    )


class AutomationLog(Base):
    """What an automation did (Many `automation_logs`), tenant-scoped, ids only in details."""

    __tablename__ = "automation_logs"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    platform: Mapped[str] = mapped_column(Text, nullable=False)
    campaign_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("comment_campaigns.id", ondelete="SET NULL")
    )
    account_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("meta_channel_accounts.id", ondelete="SET NULL")
    )
    action: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        Index("ix_automation_logs_campaign", "tenant_id", "campaign_id", "created_at"),
        Index("ix_automation_logs_tenant", "tenant_id", "created_at"),
    )
