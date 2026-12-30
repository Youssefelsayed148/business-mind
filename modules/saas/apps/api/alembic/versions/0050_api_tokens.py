"""MCP access: personal API tokens and the per-organization block (docs/PLAN-MCP-ACCESS.md).

Revision ID: 0050_api_tokens
Revises: 0048_meta_instagram_messaging

- api_tokens: one person's token; only the SHA-256 hash is stored.
- api_token_tenants: the organizations a token covers.
- tenants.mcp_access_blocked: the client Owner's refusal, default false.
Downgrade drops both tables and the column (every token is lost).
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0050_api_tokens"
down_revision = "0048_meta_instagram_messaging"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tenants",
        sa.Column(
            "mcp_access_blocked", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
    )
    op.create_table(
        "api_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("token_hash", sa.Text(), nullable=False, unique=True),
        sa.Column("prefix", sa.Text(), nullable=False),
        sa.Column("access_level", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "access_level IN ('read', 'write', 'owner')", name="ck_api_tokens_access_level"
        ),
    )
    op.create_index("ix_api_tokens_user_id", "api_tokens", ["user_id"])
    op.create_table(
        "api_token_tenants",
        sa.Column(
            "token_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("api_tokens.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )
    op.create_index("ix_api_token_tenants_tenant_id", "api_token_tenants", ["tenant_id"])


def downgrade() -> None:
    op.drop_table("api_token_tenants")
    op.drop_table("api_tokens")
    op.drop_column("tenants", "mcp_access_blocked")
