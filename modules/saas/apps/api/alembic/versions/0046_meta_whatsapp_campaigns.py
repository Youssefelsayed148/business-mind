"""Phase D2c: native WhatsApp campaigns, recipients and the per-account outreach bucket.

Revision ID: 0046_meta_whatsapp_campaigns
Revises: 0045_meta_whatsapp_outreach

New tables whatsapp_campaigns, whatsapp_campaign_recipients (Many's tables of the same name,
tenant-scoped, audience from whatsapp_consent) and whatsapp_outreach_buckets (Many's Redis token
bucket and defer gates, ADR-028 point 4). Downgrade drops them; rows exist only for native
WhatsApp accounts.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0046_meta_whatsapp_campaigns"
down_revision = "0045_meta_whatsapp_outreach"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
CAMPAIGN_STATUSES = "'draft', 'scheduled', 'running', 'paused', 'completed', 'cancelled', 'failed'"
RECIPIENT_STATUSES = (
    "'pending', 'sending', 'sent', 'delivered', 'read', 'failed', 'skipped_not_eligible'"
)
TEMPLATE_STATUSES = "'unknown', 'pending', 'approved', 'rejected', 'paused', 'disabled', 'missing'"


def _ts(name: str, nullable: bool = True) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def _count(name: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.Integer(), nullable=False, server_default=sa.text("0"))


def upgrade() -> None:
    op.create_table(
        "whatsapp_campaigns",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("account_id", UUID, nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'draft'")),
        sa.Column("template_name", sa.Text(), nullable=False),
        sa.Column("template_language", sa.Text(), nullable=False),
        sa.Column("template_category", sa.Text(), nullable=True),
        sa.Column(
            "template_status", sa.Text(), nullable=False, server_default=sa.text("'unknown'")
        ),
        sa.Column(
            "template_components",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        _ts("template_synced_at"),
        sa.Column(
            "variable_mapping",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "throttle_per_minute", sa.Integer(), nullable=False, server_default=sa.text("30")
        ),
        _ts("scheduled_at"),
        _ts("started_at"),
        _ts("completed_at"),
        sa.Column("paused_reason", sa.Text(), nullable=True),
        _ts("defer_until"),
        sa.Column("defer_reason", sa.Text(), nullable=True),
        _ts("last_dispatch_at"),
        _count("total_recipients"),
        _count("sent_count"),
        _count("delivered_count"),
        _count("read_count"),
        _count("failed_count"),
        _count("skipped_count"),
        sa.Column(
            "created_by", UUID, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
        ),
        _ts("created_at", nullable=False),
        _ts("updated_at", nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["meta_channel_accounts.tenant_id", "meta_channel_accounts.id"],
            name="fk_whatsapp_campaigns_account",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(f"status IN ({CAMPAIGN_STATUSES})", name="ck_whatsapp_campaigns_status"),
        sa.CheckConstraint(
            f"template_status IN ({TEMPLATE_STATUSES})", name="ck_whatsapp_campaigns_template"
        ),
        sa.CheckConstraint(
            "throttle_per_minute BETWEEN 1 AND 1000", name="ck_whatsapp_campaigns_throttle"
        ),
    )
    op.create_index(
        "uq_whatsapp_campaigns_tenant_id", "whatsapp_campaigns", ["tenant_id", "id"], unique=True
    )
    op.create_index(
        "ix_whatsapp_campaigns_tenant_account", "whatsapp_campaigns", ["tenant_id", "account_id"]
    )
    op.create_index("ix_whatsapp_campaigns_status", "whatsapp_campaigns", ["status"])

    op.create_table(
        "whatsapp_campaign_recipients",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("campaign_id", UUID, nullable=False),
        sa.Column(
            "consent_id",
            UUID,
            sa.ForeignKey("whatsapp_consent.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("wa_id", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'pending'")),
        _count("attempts"),
        sa.Column("provider_message_id", sa.Text(), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        _ts("reserved_at"),
        _ts("sent_at"),
        _ts("created_at", nullable=False),
        _ts("updated_at", nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "campaign_id"],
            ["whatsapp_campaigns.tenant_id", "whatsapp_campaigns.id"],
            name="fk_whatsapp_campaign_recipients_campaign",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            f"status IN ({RECIPIENT_STATUSES})", name="ck_whatsapp_campaign_recipients_status"
        ),
    )
    op.create_index(
        "uq_whatsapp_campaign_recipients_consent",
        "whatsapp_campaign_recipients",
        ["campaign_id", "consent_id"],
        unique=True,
    )
    op.create_index(
        "ix_whatsapp_campaign_recipients_status",
        "whatsapp_campaign_recipients",
        ["campaign_id", "status"],
    )
    op.create_index(
        "ix_whatsapp_campaign_recipients_provider",
        "whatsapp_campaign_recipients",
        ["provider_message_id"],
    )
    op.create_index(
        "ix_whatsapp_campaign_recipients_sending",
        "whatsapp_campaign_recipients",
        ["status", "reserved_at"],
    )

    op.create_table(
        "whatsapp_outreach_buckets",
        sa.Column(
            "account_id",
            UUID,
            sa.ForeignKey("meta_channel_accounts.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("tokens", sa.Float(), nullable=False),
        _ts("refilled_at", nullable=False),
        _ts("defer_until"),
        sa.Column("defer_reason", sa.Text(), nullable=True),
    )
    op.create_index(
        "ix_whatsapp_outreach_buckets_tenant", "whatsapp_outreach_buckets", ["tenant_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_whatsapp_outreach_buckets_tenant", table_name="whatsapp_outreach_buckets")
    op.drop_table("whatsapp_outreach_buckets")
    for name in (
        "ix_whatsapp_campaign_recipients_sending",
        "ix_whatsapp_campaign_recipients_provider",
        "ix_whatsapp_campaign_recipients_status",
        "uq_whatsapp_campaign_recipients_consent",
    ):
        op.drop_index(name, table_name="whatsapp_campaign_recipients")
    op.drop_table("whatsapp_campaign_recipients")
    for name in (
        "ix_whatsapp_campaigns_status",
        "ix_whatsapp_campaigns_tenant_account",
        "uq_whatsapp_campaigns_tenant_id",
    ):
        op.drop_index(name, table_name="whatsapp_campaigns")
    op.drop_table("whatsapp_campaigns")
