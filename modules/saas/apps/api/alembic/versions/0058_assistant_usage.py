"""Platform assistant usage belongs to the organization, not to a bot.

Revision ID: 0058_assistant_usage
Revises: 0057_agent_verification

``usage_events.bot_id`` may be NULL, for ``ai_usage`` rows only. The composite foreign key to
``bots`` is not checked for those rows, so a foreign key to ``tenants`` removes them with their
organization. Downgrade deletes the organization-level rows.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0058_assistant_usage"
down_revision = "0057_agent_verification"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("usage_events", "bot_id", existing_type=postgresql.UUID(), nullable=True)
    op.create_check_constraint(
        "ck_usage_events_bot_required",
        "usage_events",
        "bot_id IS NOT NULL OR kind = 'ai_usage'",
    )
    op.create_foreign_key(
        "fk_usage_events_tenant",
        "usage_events",
        "tenants",
        ["tenant_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint("fk_usage_events_tenant", "usage_events", type_="foreignkey")
    op.drop_constraint("ck_usage_events_bot_required", "usage_events", type_="check")
    op.execute(sa.text("DELETE FROM usage_events WHERE bot_id IS NULL"))
    op.alter_column("usage_events", "bot_id", existing_type=postgresql.UUID(), nullable=False)
