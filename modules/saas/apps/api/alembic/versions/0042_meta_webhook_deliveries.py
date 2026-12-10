"""Phase D1b: stored Meta webhook deliveries, one row per change (docs/PHASE-D-PLAN.md).

Revision ID: 0042_meta_webhook_deliveries
Revises: 0041_meta_foundations

- New table meta_webhook_deliveries: per-change rows of a verified Meta delivery with a unique
  hashed dedupe key (Many's webhook_events + processed_webhook_events), the tenant once the
  addressed account resolved, the processing outcome and recovery/alert markers.

Downgrade refuses while rows exist (it would delete stored deliveries and dedupe keys).
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0042_meta_webhook_deliveries"
down_revision = "0041_meta_foundations"
branch_labels = None
depends_on = None


def _ts(name: str, nullable: bool = True) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "meta_webhook_deliveries",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("delivery_digest", sa.Text(), nullable=False),
        sa.Column("event_key", sa.Text(), nullable=False),
        sa.Column("object", sa.Text(), nullable=True),
        sa.Column("platform", sa.Text(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("external_account_id", sa.Text(), nullable=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("account_id", postgresql.UUID(as_uuid=True), nullable=True),
        _ts("occurred_at"),
        sa.Column("payload", postgresql.JSONB(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        _ts("received_at", nullable=False),
        _ts("processed_at"),
        _ts("requeued_at"),
        _ts("alerted_at"),
        sa.CheckConstraint(
            "status IN ('received', 'processed', 'ignored', 'unrouted', 'failed')",
            name="ck_meta_webhook_deliveries_status",
        ),
        sa.CheckConstraint(
            "platform IS NULL OR platform IN ('whatsapp', 'facebook', 'instagram')",
            name="ck_meta_webhook_deliveries_platform",
        ),
        sa.CheckConstraint(
            "status <> 'received' OR tenant_id IS NOT NULL",
            name="ck_meta_webhook_deliveries_routed",
        ),
    )
    op.create_index(
        "uq_meta_webhook_deliveries_event_key",
        "meta_webhook_deliveries",
        ["event_key"],
        unique=True,
    )
    op.create_index(
        "ix_meta_webhook_deliveries_status_received",
        "meta_webhook_deliveries",
        ["status", "received_at"],
    )
    op.create_index(
        "ix_meta_webhook_deliveries_tenant_received",
        "meta_webhook_deliveries",
        ["tenant_id", "received_at"],
    )
    op.create_index(
        "ix_meta_webhook_deliveries_digest", "meta_webhook_deliveries", ["delivery_digest"]
    )


def downgrade() -> None:
    rows = (
        op.get_bind().execute(sa.text("SELECT count(*) FROM meta_webhook_deliveries")).scalar_one()
    )
    if rows:
        raise RuntimeError(
            "Refusing to downgrade 0042: meta_webhook_deliveries has rows; "
            "remove them deliberately first."
        )
    op.drop_table("meta_webhook_deliveries")
