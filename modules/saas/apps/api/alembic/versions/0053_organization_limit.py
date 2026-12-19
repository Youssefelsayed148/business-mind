"""How many organizations an account may belong to and still create one (agency accounts).

Revision ID: 0053_organization_limit
Revises: 0052_mcp_actions
"""

import sqlalchemy as sa

from alembic import op

revision = "0053_organization_limit"
down_revision = "0052_mcp_actions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("organization_limit", sa.Integer(), nullable=False, server_default=sa.text("1")),
    )
    op.create_check_constraint("ck_users_organization_limit", "users", "organization_limit >= 1")


def downgrade() -> None:
    op.drop_constraint("ck_users_organization_limit", "users", type_="check")
    op.drop_column("users", "organization_limit")
