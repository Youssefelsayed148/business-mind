"""Sign-in for assistants: OAuth clients and codes, and refreshable connections.

Revision ID: 0051_mcp_oauth
Revises: 0050_api_tokens

A connection made by sign-in is an ``api_tokens`` row, so every existing revocation applies
to it. Downgrade removes the connections made this way.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0051_mcp_oauth"
down_revision = "0050_api_tokens"
branch_labels = None
depends_on = None

_TIME = sa.DateTime(timezone=True)
_UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "oauth_clients",
        sa.Column("client_id", sa.Text(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("redirect_uris", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", _TIME, nullable=False),
    )
    op.add_column("api_tokens", sa.Column("oauth_client_id", sa.Text(), nullable=True))
    op.add_column("api_tokens", sa.Column("access_expires_at", _TIME, nullable=True))
    op.add_column("api_tokens", sa.Column("refresh_hash", sa.Text(), nullable=True))
    op.add_column("api_tokens", sa.Column("previous_refresh_hash", sa.Text(), nullable=True))
    op.create_foreign_key(
        "fk_api_tokens_oauth_client",
        "api_tokens",
        "oauth_clients",
        ["oauth_client_id"],
        ["client_id"],
        ondelete="CASCADE",
    )
    op.create_index("ix_api_tokens_refresh_hash", "api_tokens", ["refresh_hash"], unique=True)
    op.create_index("ix_api_tokens_previous_refresh", "api_tokens", ["previous_refresh_hash"])
    op.create_table(
        "oauth_codes",
        sa.Column("code_hash", sa.Text(), primary_key=True),
        sa.Column(
            "client_id",
            sa.Text(),
            sa.ForeignKey("oauth_clients.client_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("redirect_uri", sa.Text(), nullable=False),
        sa.Column("code_challenge", sa.Text(), nullable=False),
        sa.Column("access_level", sa.Text(), nullable=False),
        sa.Column("tenant_ids", postgresql.JSONB(), nullable=False),
        sa.Column("expires_at", _TIME, nullable=False),
        sa.Column("used_at", _TIME, nullable=True),
        sa.Column(
            "token_id", _UUID, sa.ForeignKey("api_tokens.id", ondelete="SET NULL"), nullable=True
        ),
    )


def downgrade() -> None:
    op.drop_table("oauth_codes")
    op.execute("DELETE FROM api_tokens WHERE oauth_client_id IS NOT NULL")
    op.drop_index("ix_api_tokens_previous_refresh", table_name="api_tokens")
    op.drop_index("ix_api_tokens_refresh_hash", table_name="api_tokens")
    op.drop_constraint("fk_api_tokens_oauth_client", "api_tokens", type_="foreignkey")
    for column in (
        "previous_refresh_hash",
        "refresh_hash",
        "access_expires_at",
        "oauth_client_id",
    ):
        op.drop_column("api_tokens", column)
    op.drop_table("oauth_clients")
