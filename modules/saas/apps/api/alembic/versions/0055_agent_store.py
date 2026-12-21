"""v2 agent store connection: one Shopify or custom store per tenant (phase 2).

Revision ID: 0055_agent_store
Revises: 0054_agent_core

Additive only. The credential is a Fernet token (AGENT_STORE_ENCRYPTION_KEYS); no plain secret
is ever stored. No tenant has a row, so no store is connected anywhere.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0055_agent_store"
down_revision = "0054_agent_core"
branch_labels = None
depends_on = None

_TIME = sa.DateTime(timezone=True)
_UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "agent_store_connections",
        sa.Column(
            "tenant_id", _UUID, sa.ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("endpoint", sa.Text(), nullable=False),
        sa.Column("credential_encrypted", sa.Text(), nullable=False),
        sa.Column("api_version", sa.Text()),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'active'")),
        sa.Column("last_error_code", sa.Text()),
        sa.Column("created_by", _UUID, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("updated_by", _UUID, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", _TIME, nullable=False),
        sa.Column("updated_at", _TIME, nullable=False),
        sa.CheckConstraint("kind IN ('shopify', 'custom')", name="ck_agent_store_kind"),
        sa.CheckConstraint(
            "status IN ('active', 'error', 'disabled')", name="ck_agent_store_status"
        ),
    )


def downgrade() -> None:
    op.drop_table("agent_store_connections")
