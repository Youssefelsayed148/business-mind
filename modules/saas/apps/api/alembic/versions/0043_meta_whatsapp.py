"""Phase D2a: per-recipient WhatsApp window and consent state for native connections.

Revision ID: 0043_meta_whatsapp
Revises: 0042_meta_webhook_deliveries

New table whatsapp_consent (Many `whatsapp_contacts`, the window and keyword-consent part).
Downgrade drops it (rows exist only for native connections, which 0041's downgrade refuses).
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0043_meta_whatsapp"
down_revision = "0042_meta_webhook_deliveries"
branch_labels = None
depends_on = None


def _ts(name: str, nullable: bool = True) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "whatsapp_consent",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("connection_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("wa_id", sa.Text(), nullable=False),
        sa.Column(
            "marketing_consent", sa.Text(), nullable=False, server_default=sa.text("'unknown'")
        ),
        sa.Column("consent_source", sa.Text(), nullable=True),
        _ts("consent_at"),
        _ts("opted_out_at"),
        _ts("last_inbound_at"),
        _ts("free_entry_expires_at"),
        _ts("welcome_sent_at"),
        _ts("created_at", nullable=False),
        _ts("updated_at", nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "connection_id"],
            ["channel_connections.tenant_id", "channel_connections.id"],
            name="fk_whatsapp_consent_connection",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "marketing_consent IN ('unknown', 'opted_in', 'opted_out')",
            name="ck_whatsapp_consent_state",
        ),
    )
    op.create_index(
        "uq_whatsapp_consent_connection_wa",
        "whatsapp_consent",
        ["connection_id", "wa_id"],
        unique=True,
    )
    op.create_index(
        "ix_whatsapp_consent_tenant", "whatsapp_consent", ["tenant_id", "connection_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_whatsapp_consent_tenant", table_name="whatsapp_consent")
    op.drop_index("uq_whatsapp_consent_connection_wa", table_name="whatsapp_consent")
    op.drop_table("whatsapp_consent")
