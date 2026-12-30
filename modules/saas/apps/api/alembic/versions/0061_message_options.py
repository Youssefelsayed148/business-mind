"""Buttons and choices shown under an AI message.

Revision ID: 0061_message_options
Revises: 0060_agent_handover_summary
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0061_message_options"
down_revision = "0060_agent_handover_summary"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("messages", sa.Column("options", postgresql.JSONB(none_as_null=True)))


def downgrade() -> None:
    op.drop_column("messages", "options")
