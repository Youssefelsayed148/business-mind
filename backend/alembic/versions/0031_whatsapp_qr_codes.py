"""WhatsApp message QR codes.

Revision ID: 0031_whatsapp_qr_codes
Revises: 0030_meta_account_erasure
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

revision = "0031_whatsapp_qr_codes"
down_revision = "0030_meta_account_erasure"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 0001 builds the schema from the current model metadata, so on a fresh
    # database the table can already exist by the time this runs.
    if sa.inspect(op.get_bind()).has_table("whatsapp_qr_codes"):
        return
    op.create_table(
        "whatsapp_qr_codes",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("workspace_id", pg.UUID(as_uuid=True), sa.ForeignKey("workspaces.id", name="fk_whatsapp_qr_codes_workspace_id"), nullable=False),
        sa.Column("whatsapp_account_id", pg.UUID(as_uuid=True), sa.ForeignKey("whatsapp_accounts.id", name="fk_whatsapp_qr_codes_account_id"), nullable=False),
        sa.Column("code", sa.String(32), nullable=False),
        sa.Column("label", sa.String(100), nullable=False),
        sa.Column("tag", sa.String(40), nullable=True),
        sa.Column("prefilled_message", sa.String(140), nullable=False),
        sa.Column("deep_link_url", sa.String(255), nullable=False),
        sa.Column("created_by", pg.UUID(as_uuid=True), sa.ForeignKey("users.id", name="fk_whatsapp_qr_codes_created_by"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("whatsapp_account_id", "code", name="uq_whatsapp_qr_codes_account_code"),
        sa.CheckConstraint("char_length(prefilled_message) BETWEEN 1 AND 140", name="ck_whatsapp_qr_codes_prefill_len"),
    )
    op.create_index("ix_whatsapp_qr_codes_workspace_account", "whatsapp_qr_codes", ["workspace_id", "whatsapp_account_id"])


def downgrade() -> None:
    op.drop_index("ix_whatsapp_qr_codes_workspace_account", table_name="whatsapp_qr_codes")
    op.drop_table("whatsapp_qr_codes")
