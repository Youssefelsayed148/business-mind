"""Per-recipient WhatsApp state for a native connection (Many `whatsapp_contacts`, D2a part).

One row per (connection, WA id): the 24-hour customer-service window, the click-to-WhatsApp
free entry window, the keyword consent state and the last opt-in welcome. The consent ledger,
imports and manual grants are D2b and build on this row.
"""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKeyConstraint, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, utcnow

CONSENT_STATES = ("unknown", "opted_in", "opted_out")


class WhatsappConsent(Base):
    __tablename__ = "whatsapp_consent"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(nullable=False)
    connection_id: Mapped[UUID] = mapped_column(nullable=False)
    wa_id: Mapped[str] = mapped_column(Text, nullable=False)
    marketing_consent: Mapped[str] = mapped_column(
        Text, nullable=False, default="unknown", server_default=text("'unknown'")
    )
    consent_source: Mapped[str | None] = mapped_column(Text)
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    opted_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_inbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    free_entry_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    welcome_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "connection_id"],
            ["channel_connections.tenant_id", "channel_connections.id"],
            name="fk_whatsapp_consent_connection",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "marketing_consent IN ('unknown', 'opted_in', 'opted_out')",
            name="ck_whatsapp_consent_state",
        ),
        Index("uq_whatsapp_consent_connection_wa", "connection_id", "wa_id", unique=True),
        Index("ix_whatsapp_consent_tenant", "tenant_id", "connection_id"),
    )
