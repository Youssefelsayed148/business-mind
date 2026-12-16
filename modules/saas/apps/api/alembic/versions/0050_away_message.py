"""Away message: per-organization settings and the per-conversation send time.

Revision ID: 0050_away_message
Revises: 0048_meta_instagram_messaging

Additive only. Downgrade drops the table and the column.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0050_away_message"
down_revision = "0048_meta_instagram_messaging"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "away_messages",
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("timezone", sa.Text(), nullable=False),
        sa.Column("days", postgresql.JSONB(), nullable=False),
        sa.Column("start_time", sa.Text(), nullable=False),
        sa.Column("end_time", sa.Text(), nullable=False),
        sa.Column("message_en", sa.Text(), nullable=False),
        sa.Column("message_ar", sa.Text(), nullable=False),
        sa.Column("channels", postgresql.JSONB(), nullable=False),
        sa.Column("bot_outside_hours", sa.Text(), nullable=False),
        sa.Column("sent_count", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "bot_outside_hours IN ('answer', 'quiet')", name="ck_away_messages_bot_outside_hours"
        ),
    )
    op.add_column("conversations", sa.Column("away_sent_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("conversations", "away_sent_at")
    op.drop_table("away_messages")
