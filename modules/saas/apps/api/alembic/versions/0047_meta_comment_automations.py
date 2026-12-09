"""Phase D4a: comment-to-DM automations for every platform (Facebook now, Instagram in D5b).

Revision ID: 0047_meta_comment_automations
Revises: 0046_meta_whatsapp_campaigns (originally 0044; re-chained at integration)

- comment_campaigns: one automation on one connected Page / Instagram account (platform column).
- comment_campaign_keywords: its normalized keywords (unique per campaign).
- channel_comments: received comments and their reply outcome (comment id unique per account).
- campaign_cooldowns: per campaign and commenter, until when no new reply is sent.
- automation_logs: tenant-scoped run log (ids only in details).

Downgrade drops the five tables (automations, received comments and the run log are lost).
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0047_meta_comment_automations"
down_revision = "0046_meta_whatsapp_campaigns"
branch_labels = None
depends_on = None


def _uuid(name: str, *args: object, **kw: object) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, postgresql.UUID(as_uuid=True), *args, **kw)  # type: ignore[arg-type]


def _ts(name: str, nullable: bool = True) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def _int(name: str, default: str = "0") -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.Integer(), nullable=False, server_default=sa.text(default))


def _text(name: str, nullable: bool = True) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.Text(), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "comment_campaigns",
        _uuid("id", primary_key=True),
        _uuid("tenant_id", nullable=False),
        _uuid("account_id", nullable=False),
        _text("platform", nullable=False),
        _text("name", nullable=False),
        _text("description"),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'draft'")),
        sa.Column("target_scope", sa.Text(), nullable=False, server_default=sa.text("'any_post'")),
        _text("target_post_id"),
        _text("target_post_label"),
        _text("target_post_url"),
        sa.Column("match_type", sa.Text(), nullable=False, server_default=sa.text("'contains'")),
        sa.Column("message_template", sa.Text(), nullable=False, server_default=sa.text("''")),
        _text("link_url"),
        _int("cooldown_hours", "168"),
        sa.Column(
            "delivery_mode", sa.Text(), nullable=False, server_default=sa.text("'instant'")
        ),
        sa.Column(
            "comment_reply_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        _text("comment_reply_text"),
        _text("follow_prompt_title"),
        _text("follow_prompt_description"),
        _text("follow_prompt_profile_url"),
        _int("total_triggers"),
        _int("successful_sends"),
        _int("failed_sends"),
        _uuid("created_by", sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        _ts("created_at", nullable=False),
        _ts("updated_at", nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["meta_channel_accounts.tenant_id", "meta_channel_accounts.id"],
            name="fk_comment_campaigns_account",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "platform IN ('facebook', 'instagram')", name="ck_comment_campaigns_platform"
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'active', 'paused')", name="ck_comment_campaigns_status"
        ),
        sa.CheckConstraint(
            "target_scope IN ('any_post', 'specific_post')", name="ck_comment_campaigns_scope"
        ),
        sa.CheckConstraint(
            "match_type IN ('contains', 'exact', 'starts_with')",
            name="ck_comment_campaigns_match_type",
        ),
        sa.CheckConstraint(
            "delivery_mode IN ('instant', 'follow_prompt')", name="ck_comment_campaigns_delivery"
        ),
        sa.CheckConstraint("cooldown_hours >= 0", name="ck_comment_campaigns_cooldown"),
    )
    op.create_index(
        "uq_comment_campaigns_tenant_id", "comment_campaigns", ["tenant_id", "id"], unique=True
    )
    op.create_index(
        "ix_comment_campaigns_account", "comment_campaigns", ["tenant_id", "account_id", "status"]
    )

    op.create_table(
        "comment_campaign_keywords",
        _uuid("id", primary_key=True),
        _uuid("tenant_id", nullable=False),
        _uuid("campaign_id", nullable=False),
        _text("normalized_keyword", nullable=False),
        _ts("created_at", nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "campaign_id"],
            ["comment_campaigns.tenant_id", "comment_campaigns.id"],
            name="fk_comment_campaign_keywords_campaign",
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "uq_comment_campaign_keywords_keyword",
        "comment_campaign_keywords",
        ["campaign_id", "normalized_keyword"],
        unique=True,
    )

    op.create_table(
        "channel_comments",
        _uuid("id", primary_key=True),
        _uuid("tenant_id", nullable=False),
        _uuid("account_id", nullable=False),
        _text("platform", nullable=False),
        _text("comment_id", nullable=False),
        _text("post_id"),
        _text("author_id"),
        _text("author_name"),
        _text("text"),
        _text("normalized_text"),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'received'")),
        _uuid(
            "campaign_id",
            sa.ForeignKey("comment_campaigns.id", ondelete="SET NULL"),
            nullable=True,
        ),
        _text("matched_keyword"),
        _uuid("contact_id", sa.ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True),
        _text("reply_text"),
        _text("provider_message_id"),
        _text("error_code"),
        _int("attempts"),
        _ts("received_at", nullable=False),
        _ts("replied_at"),
        _ts("updated_at", nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["meta_channel_accounts.tenant_id", "meta_channel_accounts.id"],
            name="fk_channel_comments_account",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "platform IN ('facebook', 'instagram')", name="ck_channel_comments_platform"
        ),
        sa.CheckConstraint(
            "status IN ('received', 'no_match', 'cooldown', 'queued', 'sending', 'sent', "
            "'failed', 'expired', 'skipped')",
            name="ck_channel_comments_status",
        ),
    )
    op.create_index(
        "uq_channel_comments_account_comment",
        "channel_comments",
        ["account_id", "comment_id"],
        unique=True,
    )
    op.create_index(
        "ix_channel_comments_campaign", "channel_comments", ["tenant_id", "campaign_id", "status"]
    )
    op.create_index(
        "ix_channel_comments_author", "channel_comments", ["tenant_id", "account_id", "author_id"]
    )

    op.create_table(
        "campaign_cooldowns",
        _uuid("id", primary_key=True),
        _uuid("tenant_id", nullable=False),
        _uuid("campaign_id", nullable=False),
        _text("author_id", nullable=False),
        _ts("expires_at", nullable=False),
        _ts("created_at", nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "campaign_id"],
            ["comment_campaigns.tenant_id", "comment_campaigns.id"],
            name="fk_campaign_cooldowns_campaign",
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "uq_campaign_cooldowns_campaign_author",
        "campaign_cooldowns",
        ["campaign_id", "author_id"],
        unique=True,
    )

    op.create_table(
        "automation_logs",
        _uuid("id", primary_key=True),
        _uuid("tenant_id", sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        _text("platform", nullable=False),
        _uuid(
            "campaign_id",
            sa.ForeignKey("comment_campaigns.id", ondelete="SET NULL"),
            nullable=True,
        ),
        _uuid(
            "account_id",
            sa.ForeignKey("meta_channel_accounts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        _text("action", nullable=False),
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        _ts("created_at", nullable=False),
    )
    op.create_index(
        "ix_automation_logs_campaign", "automation_logs", ["tenant_id", "campaign_id", "created_at"]
    )
    op.create_index("ix_automation_logs_tenant", "automation_logs", ["tenant_id", "created_at"])


def downgrade() -> None:
    op.drop_table("automation_logs")
    op.drop_table("campaign_cooldowns")
    op.drop_table("channel_comments")
    op.drop_table("comment_campaign_keywords")
    op.drop_table("comment_campaigns")
