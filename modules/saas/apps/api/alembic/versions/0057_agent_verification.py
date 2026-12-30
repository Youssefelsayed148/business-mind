"""v2 agent customer verification: levels, attempts, one-time codes (design 7.1, phase 2).

Revision ID: 0057_agent_verification
Revises: 0056_agent_tickets

Additive only.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0057_agent_verification"
down_revision = "0056_agent_tickets"
branch_labels = None
depends_on = None

_TIME = sa.DateTime(timezone=True)
_UUID = postgresql.UUID(as_uuid=True)


def _fk(name: str, table: str, *, nullable: bool = False) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        name, _UUID, sa.ForeignKey(f"{table}.id", ondelete="CASCADE"), nullable=nullable
    )


def upgrade() -> None:
    op.create_table(
        "agent_verifications",
        sa.Column("id", _UUID, primary_key=True),
        _fk("tenant_id", "tenants"),
        _fk("conversation_id", "conversations"),
        _fk("contact_id", "contacts", nullable=True),
        sa.Column("store_customer_id", sa.Text()),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("method", sa.Text(), nullable=False),
        sa.Column("verified_at", _TIME, nullable=False),
        sa.Column("expires_at", _TIME, nullable=False),
        sa.Column("l2_until", _TIME),
        sa.UniqueConstraint("conversation_id", name="uq_agent_verifications_conversation"),
        sa.CheckConstraint("level IN (0, 1, 2)", name="ck_agent_verifications_level"),
    )
    op.create_index(
        "ix_agent_verifications_contact",
        "agent_verifications",
        ["tenant_id", "contact_id", "verified_at"],
    )
    op.create_table(
        "agent_verification_attempts",
        sa.Column("id", _UUID, primary_key=True),
        _fk("tenant_id", "tenants"),
        _fk("conversation_id", "conversations"),
        _fk("contact_id", "contacts", nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("success", sa.Boolean(), nullable=False),
        sa.Column("created_at", _TIME, nullable=False),
        sa.CheckConstraint("kind IN ('order_match', 'code')", name="ck_agent_attempts_kind"),
    )
    op.create_index(
        "ix_agent_attempts_conversation",
        "agent_verification_attempts",
        ["conversation_id", "created_at"],
    )
    op.create_index(
        "ix_agent_attempts_contact",
        "agent_verification_attempts",
        ["tenant_id", "contact_id", "created_at"],
    )
    op.create_table(
        "agent_codes",
        sa.Column("id", _UUID, primary_key=True),
        _fk("tenant_id", "tenants"),
        _fk("conversation_id", "conversations"),
        sa.Column("store_customer_id", sa.Text(), nullable=False),
        sa.Column("code_hash", sa.Text(), nullable=False),
        sa.Column("channel", sa.Text(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("expires_at", _TIME, nullable=False),
        sa.Column("used_at", _TIME),
        sa.Column("created_at", _TIME, nullable=False),
        sa.CheckConstraint("channel IN ('email', 'sms')", name="ck_agent_codes_channel"),
    )
    op.create_index("ix_agent_codes_conversation", "agent_codes", ["conversation_id", "created_at"])


def downgrade() -> None:
    op.drop_table("agent_codes")
    op.drop_table("agent_verification_attempts")
    op.drop_index("ix_agent_verifications_contact", table_name="agent_verifications")
    op.drop_table("agent_verifications")
