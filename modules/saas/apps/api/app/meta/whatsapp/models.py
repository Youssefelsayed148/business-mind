"""Per-recipient WhatsApp state for a native connection (Many `whatsapp_contacts`, D2a part).

One row per (connection, WA id): the 24-hour customer-service window, the click-to-WhatsApp
free entry window, the keyword consent state and the last opt-in welcome. D2b adds the display
name (imports) and the append-only consent ledger `whatsapp_consent_events` (Many
`whatsapp_consent_events`): every consent change, with its evidence, is one ledger row.
"""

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

CONSENT_STATES = ("unknown", "opted_in", "opted_out")
CONSENT_EVENT_TYPES = (
    "opt_in",
    "opt_out",
    "import",
    "revoke",
    "resubscribe",
    "opt_in_unverified",
)


class WhatsappConsent(Base):
    __tablename__ = "whatsapp_consent"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(nullable=False)
    connection_id: Mapped[UUID] = mapped_column(nullable=False)
    wa_id: Mapped[str] = mapped_column(Text, nullable=False)
    display_name: Mapped[str | None] = mapped_column(Text)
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
        Index("uq_whatsapp_consent_tenant_id", "tenant_id", "id", unique=True),
    )


class WhatsappConsentEvent(Base):
    """One consent ledger entry (append-only; legal evidence). Never updated or deleted by
    the application; removed only with its connection (hard delete)."""

    __tablename__ = "whatsapp_consent_events"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(nullable=False)
    consent_id: Mapped[UUID] = mapped_column(nullable=False)
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    actor_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "consent_id"],
            ["whatsapp_consent.tenant_id", "whatsapp_consent.id"],
            name="fk_whatsapp_consent_events_consent",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "event_type IN ('opt_in', 'opt_out', 'import', 'revoke', 'resubscribe', "
            "'opt_in_unverified')",
            name="ck_whatsapp_consent_events_type",
        ),
        Index("ix_whatsapp_consent_events_consent", "consent_id", "created_at"),
        Index("ix_whatsapp_consent_events_tenant", "tenant_id"),
    )
