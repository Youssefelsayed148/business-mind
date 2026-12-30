"""Keep the agent's handover summary for the person taking over.

Revision ID: 0060_agent_handover_summary
Revises: 0059_agent_shadow_job
"""

import sqlalchemy as sa

from alembic import op

revision = "0060_agent_handover_summary"
down_revision = "0059_agent_shadow_job"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_turns", sa.Column("handover_summary", sa.Text()))


def downgrade() -> None:
    op.drop_column("agent_turns", "handover_summary")
