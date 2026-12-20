"""v2 agent core: settings, turns, refs, action ledger (docs/V2-AGENT-DESIGN.md, phase 1).

Revision ID: 0054_agent_core
Revises: 0053_organization_limit

Additive only. No tenant has a settings row, so the agent is off everywhere.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0054_agent_core"
down_revision = "0053_organization_limit"
branch_labels = None
depends_on = None

_TIME = sa.DateTime(timezone=True)
_UUID = postgresql.UUID(as_uuid=True)
_JSONB = postgresql.JSONB()


def _tenant() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "tenant_id", _UUID, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )


def _conversation() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "conversation_id",
        _UUID,
        sa.ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "agent_settings",
        sa.Column(
            "tenant_id", _UUID, sa.ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("autonomy", sa.Text(), nullable=False, server_default=sa.text("'shadow'")),
        sa.Column("tools", _JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("limits", _JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("updated_by", _UUID, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("updated_at", _TIME, nullable=False),
        sa.CheckConstraint(
            "autonomy IN ('shadow', 'supervised', 'autonomous')", name="ck_agent_settings_autonomy"
        ),
    )
    op.create_table(
        "agent_turns",
        sa.Column("id", _UUID, primary_key=True),
        _tenant(),
        _conversation(),
        sa.Column("visitor_message_id", _UUID, sa.ForeignKey("messages.id", ondelete="SET NULL")),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("steps", _JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("reply", sa.Text()),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("handover_reason", sa.Text()),
        sa.Column("model_calls", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", _TIME, nullable=False),
        sa.CheckConstraint(
            "mode IN ('shadow', 'supervised', 'autonomous')", name="ck_agent_turns_mode"
        ),
    )
    op.create_index(
        "ix_agent_turns_conversation",
        "agent_turns",
        ["tenant_id", "conversation_id", "created_at"],
    )
    op.create_table(
        "agent_refs",
        sa.Column("id", _UUID, primary_key=True),
        _tenant(),
        _conversation(),
        sa.Column("ref", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("created_at", _TIME, nullable=False),
        sa.UniqueConstraint("conversation_id", "ref", name="uq_agent_refs_ref"),
        sa.UniqueConstraint("conversation_id", "kind", "external_id", name="uq_agent_refs_object"),
        sa.CheckConstraint(
            "kind IN ('order', 'product', 'ticket', 'refund')", name="ck_agent_refs_kind"
        ),
    )
    op.create_table(
        "agent_actions",
        sa.Column("id", _UUID, primary_key=True),
        _tenant(),
        _conversation(),
        sa.Column("contact_id", _UUID, sa.ForeignKey("contacts.id", ondelete="SET NULL")),
        sa.Column("tool", sa.Text(), nullable=False),
        sa.Column("object_kind", sa.Text()),
        sa.Column("object_id", sa.Text()),
        sa.Column("arguments", _JSONB, nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("result_code", sa.Text()),
        sa.Column("result", _JSONB),
        sa.Column("confirmed_via", sa.Text()),
        sa.Column("decided_by", _UUID, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", _TIME, nullable=False),
        sa.Column("expires_at", _TIME, nullable=False),
        sa.Column("updated_at", _TIME, nullable=False),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_agent_actions_idempotency"),
        sa.CheckConstraint(
            "status IN ('proposed', 'confirmed', 'running', 'done', 'failed', 'expired', 'unknown')",
            name="ck_agent_actions_status",
        ),
    )
    op.create_index("ix_agent_actions_tenant", "agent_actions", ["tenant_id", "created_at"])
    op.create_index("ix_agent_actions_conversation", "agent_actions", ["conversation_id", "status"])


def downgrade() -> None:
    op.drop_table("agent_actions")
    op.drop_table("agent_refs")
    op.drop_index("ix_agent_turns_conversation", table_name="agent_turns")
    op.drop_table("agent_turns")
    op.drop_table("agent_settings")
