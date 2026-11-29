"""WhatsApp opt-in welcome message.

Revision ID: 0032_whatsapp_opt_in_welcome
Revises: 0031_whatsapp_qr_codes
"""
from alembic import op
import sqlalchemy as sa

revision = "0032_whatsapp_opt_in_welcome"
down_revision = "0031_whatsapp_qr_codes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 0001 builds the schema from current model metadata, so on a fresh
    # database the column can already exist.
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("whatsapp_accounts")}
    if "opt_in_welcome_message" in columns:
        return
    op.add_column("whatsapp_accounts", sa.Column("opt_in_welcome_message", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("whatsapp_accounts", "opt_in_welcome_message")
