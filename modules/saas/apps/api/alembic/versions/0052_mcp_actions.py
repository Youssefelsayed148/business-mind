"""Acting assistants: areas per connection and organization, and actions awaiting approval.

Revision ID: 0052_mcp_actions
Revises: 0051_mcp_oauth

Existing connections get no areas, so none can start changing things. Organizations start
with inbox and contacts off.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0052_mcp_actions"
down_revision = "0051_mcp_oauth"
branch_labels = None
depends_on = None

_TIME = sa.DateTime(timezone=True)
_UUID = postgresql.UUID(as_uuid=True)


def _list(name: str, default: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        name, postgresql.JSONB(), nullable=False, server_default=sa.text(f"'{default}'::jsonb")
    )


def upgrade() -> None:
    op.add_column("api_tokens", _list("areas", "[]"))
    op.add_column("oauth_codes", _list("areas", "[]"))
    op.add_column("tenants", _list("mcp_blocked_areas", '["inbox"]'))
    op.create_table(
        "mcp_actions",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column(
            "token_id", _UUID, sa.ForeignKey("api_tokens.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "tenant_id", _UUID, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("tool", sa.Text(), nullable=False),
        sa.Column("arguments", postgresql.JSONB(), nullable=False),
        sa.Column("approval", sa.Boolean(), nullable=False),
        # What the approver is shown, and a hash of the target as it was then.
        sa.Column("preview", postgresql.JSONB(), nullable=True),
        sa.Column("fingerprint", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("result_code", sa.Text(), nullable=True),
        sa.Column("result", postgresql.JSONB(), nullable=True),
        sa.Column("idempotency_key", sa.Text(), nullable=True),
        sa.Column("created_at", _TIME, nullable=False),
        sa.Column("expires_at", _TIME, nullable=False),
        sa.Column("decided_by", _UUID, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("decided_at", _TIME, nullable=True),
        sa.UniqueConstraint("token_id", "idempotency_key", name="uq_mcp_actions_idempotency"),
    )
    op.create_index("ix_mcp_actions_tenant", "mcp_actions", ["tenant_id", "created_at"])


def downgrade() -> None:
    op.drop_table("mcp_actions")
    op.drop_column("tenants", "mcp_blocked_areas")
    op.drop_column("oauth_codes", "areas")
    op.drop_column("api_tokens", "areas")
