"""Phase B: tenant lifecycle state and provider-neutral billing tables.

Revision ID: 0049_plans_entitlements (alembic_version holds at most 32 characters)
Revises: 0047_meta_comment_automations (originally 0044; re-chained at integration)

- tenants.lifecycle_state (trial, payment_required, active, past_due, suspended), default
  'active' so every existing organization keeps working; tenants.lifecycle_changed_at.
- billing_accounts: one organization's link to a payment provider (unused until D1).
- billing_events: provider webhook deliveries, unique on (provider, external_event_id).

Entitlement keys per plan are configuration (app/billing/entitlements.py), not a table.
Downgrade drops both tables and both columns (lifecycle states and stored events are lost).
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0049_plans_entitlements"
down_revision = "0047_meta_comment_automations"
branch_labels = None
depends_on = None


def _uuid(name: str, *args: object, **kw: object) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, postgresql.UUID(as_uuid=True), *args, **kw)  # type: ignore[arg-type]


def _ts(name: str, nullable: bool = True) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.add_column(
        "tenants",
        sa.Column("lifecycle_state", sa.Text(), nullable=False, server_default=sa.text("'active'")),
    )
    op.add_column("tenants", _ts("lifecycle_changed_at"))
    op.create_check_constraint(
        "ck_tenants_lifecycle_state",
        "tenants",
        "lifecycle_state IN ('trial', 'payment_required', 'active', 'past_due', 'suspended')",
    )
    op.create_table(
        "billing_accounts",
        _uuid("id", primary_key=True),
        _uuid("tenant_id", sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("external_customer_id", sa.Text(), nullable=True),
        sa.Column("external_subscription_id", sa.Text(), nullable=True),
        sa.Column("subscription_status", sa.Text(), nullable=True),
        _ts("current_period_end"),
        _ts("created_at", nullable=False),
        _ts("updated_at", nullable=False),
    )
    op.create_index("uq_billing_accounts_tenant", "billing_accounts", ["tenant_id"], unique=True)
    op.create_index(
        "uq_billing_accounts_tenant_id", "billing_accounts", ["tenant_id", "id"], unique=True
    )
    op.create_index(
        "uq_billing_accounts_provider_customer",
        "billing_accounts",
        ["provider", "external_customer_id"],
        unique=True,
        postgresql_where=sa.text("external_customer_id IS NOT NULL"),
    )
    op.create_table(
        "billing_events",
        _uuid("id", primary_key=True),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("external_event_id", sa.Text(), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=True),
        _uuid("tenant_id", sa.ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True),
        sa.Column(
            "payload",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'received'")),
        _ts("received_at", nullable=False),
        _ts("processed_at"),
        sa.CheckConstraint(
            "status IN ('received', 'processed', 'ignored', 'failed')",
            name="ck_billing_events_status",
        ),
    )
    op.create_index(
        "uq_billing_events_provider_event",
        "billing_events",
        ["provider", "external_event_id"],
        unique=True,
    )
    op.create_index("ix_billing_events_tenant", "billing_events", ["tenant_id", "received_at"])


def downgrade() -> None:
    op.drop_index("ix_billing_events_tenant", table_name="billing_events")
    op.drop_index("uq_billing_events_provider_event", table_name="billing_events")
    op.drop_table("billing_events")
    op.drop_index("uq_billing_accounts_provider_customer", table_name="billing_accounts")
    op.drop_index("uq_billing_accounts_tenant_id", table_name="billing_accounts")
    op.drop_index("uq_billing_accounts_tenant", table_name="billing_accounts")
    op.drop_table("billing_accounts")
    op.drop_constraint("ck_tenants_lifecycle_state", "tenants", type_="check")
    op.drop_column("tenants", "lifecycle_changed_at")
    op.drop_column("tenants", "lifecycle_state")
