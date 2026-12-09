"""Outreach tables per native WhatsApp connection (Many `whatsapp_templates`,
`whatsapp_qr_codes`), tenant-scoped and cascading with the connection (migration 0045)."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, utcnow

TEMPLATE_CATEGORIES = ("marketing", "utility", "authentication")
TEMPLATE_STATUSES = ("draft", "pending", "approved", "rejected", "paused", "disabled", "deleted")


def _connection_fk(table: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["tenant_id", "connection_id"],
        ["channel_connections.tenant_id", "channel_connections.id"],
        name=f"fk_{table}_connection",
        ondelete="CASCADE",
    )


class WhatsappTemplate(Base):
    __tablename__ = "whatsapp_templates"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(nullable=False)
    connection_id: Mapped[UUID] = mapped_column(nullable=False)
    meta_template_id: Mapped[str | None] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="draft", server_default=text("'draft'")
    )
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    components: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    quality_score: Mapped[str | None] = mapped_column(Text)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    __table_args__ = (
        _connection_fk("whatsapp_templates"),
        CheckConstraint(
            "category IN ('marketing', 'utility', 'authentication')",
            name="ck_whatsapp_templates_category",
        ),
        CheckConstraint(
            "status IN ('draft', 'pending', 'approved', 'rejected', 'paused', 'disabled', "
            "'deleted')",
            name="ck_whatsapp_templates_status",
        ),
        Index(
            "uq_whatsapp_templates_connection_name_language",
            "connection_id",
            "name",
            "language",
            unique=True,
        ),
        Index("uq_whatsapp_templates_tenant_id", "tenant_id", "id", unique=True),
        Index("ix_whatsapp_templates_tenant", "tenant_id", "connection_id"),
    )


class WhatsappQrCode(Base):
    """A Meta-managed message QR code. Meta owns the code; a deleted code keeps its row
    (`deleted_at`) for the audit trail."""

    __tablename__ = "whatsapp_qr_codes"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(nullable=False)
    connection_id: Mapped[UUID] = mapped_column(nullable=False)
    code: Mapped[str] = mapped_column(Text, nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    tag: Mapped[str | None] = mapped_column(Text)
    prefilled_message: Mapped[str] = mapped_column(Text, nullable=False)
    deep_link_url: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        _connection_fk("whatsapp_qr_codes"),
        CheckConstraint(
            "char_length(prefilled_message) BETWEEN 1 AND 140",
            name="ck_whatsapp_qr_codes_prefill_len",
        ),
        CheckConstraint(
            "char_length(label) BETWEEN 1 AND 100", name="ck_whatsapp_qr_codes_label_len"
        ),
        Index("uq_whatsapp_qr_codes_connection_code", "connection_id", "code", unique=True),
        Index("ix_whatsapp_qr_codes_tenant", "tenant_id", "connection_id"),
    )
