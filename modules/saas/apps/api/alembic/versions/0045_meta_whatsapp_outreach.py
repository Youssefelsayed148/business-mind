"""Phase D2b: WhatsApp outreach (consent ledger, contact names, templates, QR codes).

Revision ID: 0045_meta_whatsapp_outreach
Revises: 0044_meta_compliance

- whatsapp_consent: new nullable `display_name` (CSV imports) and a unique (tenant_id, id)
  index so the ledger can carry a tenant-safe composite foreign key.
- whatsapp_consent_events: the append-only consent ledger (Many `whatsapp_consent_events`).
- whatsapp_templates: message templates per native connection (Many `whatsapp_templates`).
- whatsapp_qr_codes: Meta message QR codes per native connection (Many `whatsapp_qr_codes`).

Every new table hangs off `channel_connections` (tenant_id, id) with ON DELETE CASCADE, so a
hard-deleted connection takes its outreach data with it. Downgrade drops the three tables,
the index and the column (rows exist only for native connections).
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0045_meta_whatsapp_outreach"
down_revision = "0044_meta_compliance"
branch_labels = None
depends_on = None


def _uuid(name: str, nullable: bool = False) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, postgresql.UUID(as_uuid=True), nullable=nullable)


def _ts(name: str, nullable: bool = True) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def _connection_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["tenant_id", "connection_id"],
        ["channel_connections.tenant_id", "channel_connections.id"],
        name=f"fk_{table}_connection",
        ondelete="CASCADE",
    )


def upgrade() -> None:
    op.add_column("whatsapp_consent", sa.Column("display_name", sa.Text(), nullable=True))
    op.create_index(
        "uq_whatsapp_consent_tenant_id", "whatsapp_consent", ["tenant_id", "id"], unique=True
    )

    op.create_table(
        "whatsapp_consent_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _uuid("tenant_id"),
        _uuid("consent_id"),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column(
            "evidence",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "actor_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        _ts("created_at", nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "consent_id"],
            ["whatsapp_consent.tenant_id", "whatsapp_consent.id"],
            name="fk_whatsapp_consent_events_consent",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "event_type IN ('opt_in', 'opt_out', 'import', 'revoke', 'resubscribe', "
            "'opt_in_unverified')",
            name="ck_whatsapp_consent_events_type",
        ),
    )
    op.create_index(
        "ix_whatsapp_consent_events_consent",
        "whatsapp_consent_events",
        ["consent_id", "created_at"],
    )
    op.create_index("ix_whatsapp_consent_events_tenant", "whatsapp_consent_events", ["tenant_id"])

    op.create_table(
        "whatsapp_templates",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _uuid("tenant_id"),
        _uuid("connection_id"),
        sa.Column("meta_template_id", sa.Text(), nullable=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("language", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'draft'")),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column(
            "components",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("quality_score", sa.Text(), nullable=True),
        _ts("last_synced_at"),
        _ts("created_at", nullable=False),
        _ts("updated_at", nullable=False),
        _connection_fk("whatsapp_templates"),
        sa.CheckConstraint(
            "category IN ('marketing', 'utility', 'authentication')",
            name="ck_whatsapp_templates_category",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'pending', 'approved', 'rejected', 'paused', 'disabled', "
            "'deleted')",
            name="ck_whatsapp_templates_status",
        ),
    )
    op.create_index(
        "uq_whatsapp_templates_connection_name_language",
        "whatsapp_templates",
        ["connection_id", "name", "language"],
        unique=True,
    )
    op.create_index(
        "uq_whatsapp_templates_tenant_id", "whatsapp_templates", ["tenant_id", "id"], unique=True
    )
    op.create_index(
        "ix_whatsapp_templates_tenant", "whatsapp_templates", ["tenant_id", "connection_id"]
    )

    op.create_table(
        "whatsapp_qr_codes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _uuid("tenant_id"),
        _uuid("connection_id"),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("tag", sa.Text(), nullable=True),
        sa.Column("prefilled_message", sa.Text(), nullable=False),
        sa.Column("deep_link_url", sa.Text(), nullable=False),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        _ts("created_at", nullable=False),
        _ts("deleted_at"),
        _connection_fk("whatsapp_qr_codes"),
        sa.CheckConstraint(
            "char_length(prefilled_message) BETWEEN 1 AND 140",
            name="ck_whatsapp_qr_codes_prefill_len",
        ),
        sa.CheckConstraint(
            "char_length(label) BETWEEN 1 AND 100", name="ck_whatsapp_qr_codes_label_len"
        ),
    )
    op.create_index(
        "uq_whatsapp_qr_codes_connection_code",
        "whatsapp_qr_codes",
        ["connection_id", "code"],
        unique=True,
    )
    op.create_index(
        "ix_whatsapp_qr_codes_tenant", "whatsapp_qr_codes", ["tenant_id", "connection_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_whatsapp_qr_codes_tenant", table_name="whatsapp_qr_codes")
    op.drop_index("uq_whatsapp_qr_codes_connection_code", table_name="whatsapp_qr_codes")
    op.drop_table("whatsapp_qr_codes")
    op.drop_index("ix_whatsapp_templates_tenant", table_name="whatsapp_templates")
    op.drop_index("uq_whatsapp_templates_tenant_id", table_name="whatsapp_templates")
    op.drop_index("uq_whatsapp_templates_connection_name_language", table_name="whatsapp_templates")
    op.drop_table("whatsapp_templates")
    op.drop_index("ix_whatsapp_consent_events_tenant", table_name="whatsapp_consent_events")
    op.drop_index("ix_whatsapp_consent_events_consent", table_name="whatsapp_consent_events")
    op.drop_table("whatsapp_consent_events")
    op.drop_index("uq_whatsapp_consent_tenant_id", table_name="whatsapp_consent")
    op.drop_column("whatsapp_consent", "display_name")
