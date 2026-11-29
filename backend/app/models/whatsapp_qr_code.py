import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class WhatsappQrCode(Base):
    """A Meta-managed message QR code / short link for a WhatsApp number.

    Meta owns the code; this row is Many's copy plus the label and the
    attribution tag. Deleting on Meta is permanent, so a deleted code keeps its
    row (deleted_at) for the audit trail.
    """

    __tablename__ = "whatsapp_qr_codes"
    __table_args__ = (
        UniqueConstraint("whatsapp_account_id", "code", name="uq_whatsapp_qr_codes_account_code"),
        CheckConstraint("char_length(prefilled_message) BETWEEN 1 AND 140", name="ck_whatsapp_qr_codes_prefill_len"),
        Index("ix_whatsapp_qr_codes_workspace_account", "workspace_id", "whatsapp_account_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("workspaces.id", name="fk_whatsapp_qr_codes_workspace_id"), nullable=False
    )
    whatsapp_account_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("whatsapp_accounts.id", name="fk_whatsapp_qr_codes_account_id"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    label: Mapped[str] = mapped_column(String(100), nullable=False)
    tag: Mapped[str | None] = mapped_column(String(40), nullable=True)
    prefilled_message: Mapped[str] = mapped_column(String(140), nullable=False)
    deep_link_url: Mapped[str] = mapped_column(String(255), nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", name="fk_whatsapp_qr_codes_created_by"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
